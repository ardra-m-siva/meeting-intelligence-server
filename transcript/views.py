from django.shortcuts import render

# Create your views here.
import re
import json
from datetime import datetime
from rest_framework.decorators import api_view
from rest_framework.response import Response
from .models import Project, Transcript
from groq import Groq
from django.conf import settings

client = Groq(api_key=settings.GROQ_API_KEY)



def clean_vtt(content):
    lines = content.splitlines()
    transcript_lines = []

    for line in lines:
        if re.match(r"\d{2}:\d{2}:\d{2}\.\d{3}", line):
            continue
        if line.strip() == "" or "WEBVTT" in line:
            continue
        transcript_lines.append(line.strip())

    return "\n".join(transcript_lines)


def extract_speakers(content):
    speakers = set()
    for line in content.splitlines():
        if ":" in line:
            possible_speaker = line.split(":")[0].strip()
            if len(possible_speaker) < 30:
                speakers.add(possible_speaker)
    return len(speakers)


def extract_decisions_from_text(content):
    """Use Groq to extract decisions from transcript."""
    try:
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "system",
                    "content": "You are an expert at identifying key decisions from meeting transcripts. Extract all distinct decisions mentioned. Return as JSON array of strings.",
                },
                {
                    "role": "user",
                    "content": f"Extract decisions from this transcript:\n\n{content}",
                },
            ],
            temperature=0.3,
        )
        result = response.choices[0].message.content
        try:
            decisions = json.loads(result)
            return decisions if isinstance(decisions, list) else []
        except json.JSONDecodeError:
            return []
    except Exception as e:
        print(f"Groq API error: {e}")
        return []


def extract_action_items_from_text(content):
    """Use Groq to extract action items from transcript."""
    try:
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "system",
                    "content": "You are an expert at identifying action items from meeting transcripts. Extract all action items with who is responsible, what they need to do, and when (if mentioned). Return as JSON array of objects with 'text', 'responsible', and 'due_date' fields.",
                },
                {
                    "role": "user",
                    "content": f"Extract action items from this transcript:\n\n{content}",
                },
            ],
            temperature=0.3,
        )
        result = response.choices[0].message.content
        try:
            items = json.loads(result)
            return items if isinstance(items, list) else []
        except json.JSONDecodeError:
            return []
    except Exception as e:
        print(f"Groq API error: {e}")
        return []


def detect_meeting_date(content):
    date_patterns = [
        r"\d{4}-\d{2}-\d{2}",
        r"\d{2}/\d{2}/\d{4}",
    ]

    for pattern in date_patterns:
        match = re.search(pattern, content)
        if match:
            try:
                return datetime.strptime(match.group(), "%Y-%m-%d").date()
            except:
                try:
                    return datetime.strptime(match.group(), "%d/%m/%Y").date()
                except:
                    pass
    return None


@api_view(['POST'])
def upload_transcript(request):
    files = request.FILES.getlist('files')
    project_name = request.data.get("project")

    if not files or not project_name:
        return Response({"error": "Project name and files required"}, status=400)

    # projects act as the primary grouping key for transcripts
    project, _ = Project.objects.get_or_create(name=project_name)

    summaries = []

    for file in files:
        content = file.read().decode("utf-8")

        # convert WebVTT into plain text if necessary
        if file.name.endswith(".vtt"):
            content = clean_vtt(content)

        word_count = len(content.split())
        speaker_count = extract_speakers(content)
        meeting_date = detect_meeting_date(content)

        transcript_obj = Transcript.objects.create(
            project=project,
            file_name=file.name,
            content=content,
            meeting_date=meeting_date,
            speaker_count=speaker_count,
            word_count=word_count,
        )

        # perform extraction and persist
        decisions = extract_decisions_from_text(content)
        for d in decisions:
            # import locally to avoid circular import
            from .models import Decision
            Decision.objects.create(transcript=transcript_obj, text=d)

        actions = extract_action_items_from_text(content)
        for ai in actions:
            from .models import ActionItem
            ActionItem.objects.create(
                transcript=transcript_obj,
                text=ai['text'],
                responsible=ai.get('responsible'),
                due_date=ai.get('due_date'),
            )

        # build the summary that will be returned immediately after upload
        summaries.append({
            "file_name": transcript_obj.file_name,
            "meeting_date": transcript_obj.meeting_date,
            "speaker_count": transcript_obj.speaker_count,
            "word_count": transcript_obj.word_count,
            "decisions": decisions,
            "action_items": actions,
        })

    return Response({
        "project": project.name,
        "files": summaries
    })


@api_view(['GET'])
def list_transcripts(request):
    """Return transcripts grouped by project (and optionally filtered).

    Query parameters:
      * project - filter by project name
      * date    - filter by meeting_date in YYYY-MM-DD format

    The response is a mapping from project name to list of summaries so
    callers can easily reference stored transcripts later.
    """
    project_name = request.query_params.get('project')
    meeting_date = request.query_params.get('date')

    qs = Transcript.objects.select_related('project').all()
    if project_name:
        qs = qs.filter(project__name=project_name)
    if meeting_date:
        qs = qs.filter(meeting_date=meeting_date)

    grouped = {}
    for t in qs:
        grouped.setdefault(t.project.name, []).append({
            "id": t.id,
            "file_name": t.file_name,
            "meeting_date": t.meeting_date,
            "speaker_count": t.speaker_count,
            "word_count": t.word_count,
            "uploaded_at": t.uploaded_at,
        })

    return Response(grouped)


@api_view(['GET'])
def transcript_items(request, transcript_id):
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)

    decisions = [
        {"id": d.id, "text": d.text} for d in t.decisions.all()
    ]
    actions = [
        {"id": a.id, "text": a.text, "responsible": a.responsible, "due_date": a.due_date}
        for a in t.action_items.all()
    ]
    return Response({"decisions": decisions, "action_items": actions})


@api_view(['GET'])
def export_items(request, transcript_id):
    fmt = request.query_params.get('format', 'csv').lower()
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)

    decisions = t.decisions.all()
    actions = t.action_items.all()

    if fmt == 'csv':
        import csv
        from django.http import HttpResponse

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="transcript_{transcript_id}_items.csv"'
        writer = csv.writer(response)
        writer.writerow(['Type', 'Text', 'Responsible', 'Due Date'])
        for d in decisions:
            writer.writerow(['decision', d.text, '', ''])
        for a in actions:
            writer.writerow(['action', a.text, a.responsible or '', a.due_date or ''])
        return response
    else:
        return Response({"error": "format not supported"}, status=400)


@api_view(['POST'])
def query_transcripts(request):
    """Process natural language queries across all transcripts.
    
    Request body:
        {
            "query": "User's question",
            "project": "Optional project filter"
        }
    
    Response includes answer with cited sources from transcripts.
    """
    query = request.data.get("query")
    project_name = request.data.get("project")
    
    if not query:
        return Response({"error": "Query is required"}, status=400)
    
    # Get relevant transcripts
    qs = Transcript.objects.select_related('project').all()
    if project_name:
        qs = qs.filter(project__name=project_name)
    
    if not qs.exists():
        return Response({
            "answer": "No transcripts found to query.",
            "sources": []
        })
    
    # Build context from transcripts with metadata
    transcript_contexts = []
    for t in qs:
        # Truncate content if too long to stay within token limits
        content = t.content[:3000]  # Limit to 3000 chars per transcript
        transcript_contexts.append({
            "id": t.id,
            "file_name": t.file_name,
            "project": t.project.name,
            "meeting_date": str(t.meeting_date),
            "content": content
        })
    
    # Prepare context string
    context_str = "Meeting Transcripts Context:\n\n"
    for tc in transcript_contexts:
        context_str += f"[Transcript ID: {tc['id']} | File: {tc['file_name']} | Project: {tc['project']} | Date: {tc['meeting_date']}]\n"
        context_str += tc['content'] + "\n\n"
    
    # Use Groq to answer the question
    try:
        response = client.chat.completions.create(
            model="llama-3.1-8b-instant",
            messages=[
                {
                    "role": "system",
                    "content": "You are an intelligent assistant that answers questions based on meeting transcripts. Always cite your sources by mentioning which meeting/transcript your information came from. If you reference specific speakers or quotes, be accurate. Format your response clearly and include source citations.",
                },
                {
                    "role": "user",
                    "content": f"{context_str}\n\nQuestion: {query}\n\nPlease answer the question based on the transcripts above and cite which transcript(s) and parts of the conversation your answer comes from.",
                },
            ],
            temperature=0.7,
        )
        
        answer = response.choices[0].message.content
        
        # Extract which transcripts were mentioned in the answer
        source_ids = []
        for tc in transcript_contexts:
            if str(tc['id']) in answer or tc['file_name'] in answer:
                source_ids.append({
                    "id": tc['id'],
                    "file_name": tc['file_name'],
                    "project": tc['project'],
                    "meeting_date": tc['meeting_date']
                })
        
        return Response({
            "answer": answer,
            "sources": source_ids,
            "query": query
        })
        
    except Exception as e:
        return Response({"error": f"Error querying transcripts: {str(e)}"}, status=500)
