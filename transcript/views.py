from django.shortcuts import render

# Create your views here.
import re
import json
from datetime import datetime
from rest_framework.decorators import api_view
from rest_framework.response import Response
from .models import Project, Transcript, SentimentAnalysis, SentimentTimeline, SpeakerSentiment, FlaggedSection
from groq import Groq
from django.conf import settings
import time
import random

client = Groq(api_key=settings.GROQ_API_KEY)


def estimate_tokens(text):
    """Roughly estimate token count (1 token ≈ 4 characters for English text)."""
    return len(text) // 4


def make_groq_request(messages, max_retries=4, base_delay=2.0):
    """Make Groq API request with retry logic and rate limit handling."""
    for attempt in range(max_retries):
        try:
            response = client.chat.completions.create(
                model="llama-3.1-8b-instant",
                messages=messages,
                temperature=0.3,
                max_tokens=600  # Increased token limit for queries and bigger extractions
            )
            return response.choices[0].message.content
        except Exception as e:
            error_msg = str(e).lower()
            
            # Check for rate limit errors unconditionally if wait is needed
            if "rate limit" in error_msg or "tokens per minute" in error_msg or "429" in error_msg:
                wait_time = 4.0  # Default wait time higher to be safe
                if "please try again in" in error_msg:
                    try:
                        import re
                        match = re.search(r'(\d+\.?\d*)s', error_msg)
                        if match:
                            wait_time = float(match.group(1)) + 1.0  # Add more buffer
                    except:
                        pass
                
                if attempt < max_retries - 1:
                    print(f"Rate limit hit, waiting {wait_time:.1f}s before retry {attempt + 1}/{max_retries}")
                    time.sleep(wait_time)
                    continue
                else:
                    print(f"Rate limit exceeded constantly: {str(e)}")
                    # Return a fallback JSON structure or text depending on the prompt
                    if "JSON" in messages[0]["content"] or "json" in messages[0]["content"]:
                        return "{\"decisions\":[], \"action_items\":[]}"
                    return "Sorry, the AI service is currently experiencing high traffic (rate limit exceeded). Please try again later."
            else:
                # For other errors, use exponential backoff
                delay = base_delay * (2 ** attempt) + random.uniform(0, 1)
                if attempt < max_retries - 1:
                    print(f"API error (attempt {attempt + 1}/{max_retries}): {e}")
                    time.sleep(delay)
                    continue
                else:
                    # Return fallback on other errors too to avoid 500s
                    print(f"API error terminal: {e}")
                    if "JSON" in messages[0]["content"] or "json" in messages[0]["content"]:
                        return "{\"decisions\":[], \"action_items\":[]}"
                    return "Sorry, there was an error communicating with the AI service. Please try again."
    
    if "JSON" in messages[0]["content"] or "json" in messages[0]["content"]:
        return "{\"decisions\":[], \"action_items\":[]}"
    return "Service unavailable."


def analyze_sentiment_timeline(content):
    """Analyze sentiment over time segments with optimized token usage."""
    try:
        # Clean content - remove header information before analysis
        lines = content.split('\n')
        dialogue_lines = []

        for line in lines:
            line = line.strip()
            # Skip header lines (Date, Participants, etc.)
            if line.startswith('Date:') or line.startswith('Participants:') or line.startswith('Weekly') or not line:
                continue
            # Only include lines with speaker dialogue (contain ':')
            if ':' in line and len(line.split(':')[0].strip()) < 30:
                dialogue_lines.append(line)

        # Join cleaned dialogue
        cleaned_content = '\n'.join(dialogue_lines)

        # Split content into smaller segments (reduce from 500 to 200 words)
        words = cleaned_content.split()
        segment_size = 150  # Even smaller chunks for better analysis
        
        segments = []
        for i in range(0, len(words), segment_size):
            segment_text = ' '.join(words[i:i + segment_size])
            if segment_text.strip() and len(segment_text) > 50:  # Minimum length check
                segments.append({
                    'start_time': f"{i//100}:00",  # Approximate time
                    'text': segment_text[:500],  # Limit text length
                    'segment_id': len(segments)
                })
        
        # Limit to maximum 10 segments to control token usage
        segments = segments[:10]
        
        # Analyze each segment with optimized prompt
        timeline_data = []
        for segment in segments:
            try:
                # More specific prompt for better sentiment detection
                messages = [
                    {
                        "role": "system",
                        "content": "Analyze the sentiment of this meeting dialogue segment. Focus on positive language like 'good progress', 'great work', 'exciting', 'perfect'. Return ONLY valid JSON: {\"sentiment\":\"positive/negative/neutral\", \"emotion\":\"enthusiastic/frustrated/agreeable/conflicted/uncertain\", \"intensity\":1-5}",
                    },
                    {
                        "role": "user",
                        "content": f"Analyze this meeting segment: {segment['text'][:300]}",
                    },
                ]
                
                result = make_groq_request(messages)
                
                try:
                    sentiment_data = json.loads(result)
                    timeline_data.append({
                        'time': segment['start_time'],
                        'sentiment': sentiment_data.get('sentiment', 'neutral'),
                        'confidence': 0.7,  # Default confidence
                        'emotion': sentiment_data.get('emotion', 'neutral'),
                        'intensity': min(sentiment_data.get('intensity', 3), 5),  # Cap at 5
                        'segment_text': segment['text'][:150] + '...' if len(segment['text']) > 150 else segment['text']
                    })
                except json.JSONDecodeError:
                    # Fallback for parsing errors
                    timeline_data.append({
                        'time': segment['start_time'],
                        'sentiment': 'neutral',
                        'confidence': 0.5,
                        'emotion': 'neutral',
                        'intensity': 3,
                        'segment_text': segment['text'][:150] + '...' if len(segment['text']) > 150 else segment['text']
                    })
                    
            except Exception as e:
                print(f"Error analyzing segment {segment['segment_id']}: {e}")
                # Add default entry for failed segments
                timeline_data.append({
                    'time': segment['start_time'],
                    'sentiment': 'neutral',
                    'confidence': 0.5,
                    'emotion': 'neutral',
                    'intensity': 3,
                    'segment_text': segment['text'][:150] + '...' if len(segment['text']) > 150 else segment['text']
                })
        
        return timeline_data
    except Exception as e:
        print(f"Sentiment timeline analysis error: {e}")
        return []


def analyze_speaker_sentiment(content):
    """Analyze sentiment per speaker with optimized token usage."""
    try:
        # Clean content - remove header and extract only dialogue
        lines = content.split('\n')
        dialogue_lines = []

        # Sections to skip that have colons but aren't speaker dialogue
        metadata_keywords = ['Decisions', 'Action Items', 'Action Item', 'Decision', 'Responsible', 'Due Date', 'Task:', 'Summary', 'Next Goal', 'Date:', 'Participants:']
        
        for line in lines:
            line = line.strip()
            
            # Skip header lines and empty lines
            if (line.startswith('Date:') or line.startswith('Participants:') or
                line.startswith('Weekly') or not line or len(line) < 10):
                continue
            
            # Skip metadata lines
            is_metadata = any(line.startswith(kw) for kw in metadata_keywords)
            if is_metadata:
                continue
                
            dialogue_lines.append(line)

        # Extract speaker turns from cleaned content
        speaker_segments = {}
        current_speaker = None
        current_text = []

        for line in dialogue_lines:
            # Check if line starts with speaker name (format: "Name: dialogue" or "Name mentioned...")
            has_colon = ':' in line
            
            if has_colon and len(line.split(':')[0].strip()) < 30:
                # Save previous speaker segment
                if current_speaker and current_text:
                    speaker_segments.setdefault(current_speaker, []).extend(current_text)

                # Start new speaker segment
                parts = line.split(':', 1)
                speaker_name = parts[0].strip()

                # Skip header-like lines that aren't actual speakers
                header_keywords = ['Date', 'Participants', 'Weekly', 'Meeting', 'Transcript', 'Discussion']
                is_header = any(keyword in speaker_name for keyword in header_keywords)

                # Validate speaker name
                name_valid = (len(speaker_name) <= 20 and len(speaker_name) >= 2 and
                             speaker_name.replace(' ', '').replace('(', '').replace(')', '').replace('-', '').replace('–', '').replace('–', '').isalnum())

                if not is_header and name_valid:
                    current_speaker = speaker_name
                    current_text = [parts[1].strip()] if len(parts) > 1 and parts[1].strip() else []
                else:
                    current_speaker = None
                    current_text = []
            elif current_speaker:
                current_text.append(line)
        
        # Save last speaker segment
        if current_speaker and current_text:
            speaker_segments.setdefault(current_speaker, []).extend(current_text)
        
        # Analyze sentiment for each speaker (limit to top 5 speakers by word count)
        speaker_analysis = []
        speaker_items = list(speaker_segments.items())
        
        # Sort by total words and take top 5
        speaker_items.sort(key=lambda x: len(' '.join(x[1]).split()), reverse=True)
        speaker_items = speaker_items[:5]
        
        for speaker, texts in speaker_items:
            combined_text = ' '.join(texts)
            word_count = len(combined_text.split())
            
            if word_count < 5:  # Skip if too short
                continue
                
            try:
                # More specific prompt for speaker analysis
                messages = [
                    {
                        "role": "system",
                        "content": "Analyze this speaker's sentiment in a meeting context. Look for positive words like 'good', 'great', 'exciting', 'perfect', 'completed', 'finished'. Return ONLY valid JSON: {\"sentiment\":\"positive/negative/neutral\", \"emotion\":\"enthusiastic/frustrated/agreeable/conflicted/uncertain\", \"phrases\":[\"key phrase 1\",\"key phrase 2\"]}",
                    },
                    {
                        "role": "user",
                        "content": f"Speaker '{speaker}' said: {combined_text[:400]}",
                    },
                ]
                
                result = make_groq_request(messages)
                
                try:
                    sentiment_data = json.loads(result)
                    speaker_analysis.append({
                        'speaker': speaker,
                        'sentiment': sentiment_data.get('sentiment', 'neutral'),
                        'confidence': 0.7,
                        'dominant_emotion': sentiment_data.get('emotion', 'neutral'),
                        'total_words': word_count,
                        'key_phrases': sentiment_data.get('phrases', [])[:2]  # Limit to 2 phrases
                    })
                except json.JSONDecodeError:
                    speaker_analysis.append({
                        'speaker': speaker,
                        'sentiment': 'neutral',
                        'confidence': 0.5,
                        'dominant_emotion': 'neutral',
                        'total_words': word_count,
                        'key_phrases': []
                    })
                    
            except Exception as e:
                print(f"Error analyzing speaker {speaker}: {e}")
                speaker_analysis.append({
                    'speaker': speaker,
                    'sentiment': 'neutral',
                    'confidence': 0.5,
                    'dominant_emotion': 'neutral',
                    'total_words': word_count,
                    'key_phrases': []
                })
        
        return speaker_analysis
    except Exception as e:
        print(f"Speaker sentiment analysis error: {e}")
        return []


def identify_flagged_sections(content):
    """Identify sections with high emotional intensity using timeline data."""
    try:
        timeline_data = analyze_sentiment_timeline(content)
        
        flagged_sections = []
        for segment in timeline_data:
            # Flag sections with high intensity or negative sentiment
            should_flag = (
                segment['intensity'] >= 4 or 
                segment['sentiment'] == 'negative' or
                segment['emotion'] in ['frustrated', 'conflicted']
            )
            
            if should_flag:
                flagged_sections.append({
                    'time': segment['time'],
                    'emotion': segment['emotion'],
                    'intensity': segment['intensity'],
                    'sentiment': segment['sentiment'],
                    'text_preview': segment['segment_text'],
                    'flag_reason': 'High emotional intensity' if segment['intensity'] >= 4 else f"{segment['emotion'].title()} tone detected"
                })
        
        # Limit to top 5 most intense sections
        flagged_sections.sort(key=lambda x: x['intensity'], reverse=True)
        return flagged_sections[:5]
        
    except Exception as e:
        print(f"Flagged sections analysis error: {e}")
        return []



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


def extract_decisions_and_actions(content):
    """Use Groq to extract both decisions and action items in one call with optimized token usage."""
    try:
        # Expand content length to 15000 characters to capture full context
        content = content[:15000]
        
        messages = [
            {
                "role": "system",
                "content": (
                    "Extract key decisions and action items from this meeting transcript. "
                    "Return ONLY valid JSON in this exact format, with no markdown formatting or other text:\n"
                    "{\n"
                    "  \"decisions\": [\"Decision 1\", \"Decision 2\"],\n"
                    "  \"action_items\": [\n"
                    "    {\"text\": \"Task description\", \"responsible\": \"Person name or null\", \"due_date\": \"Date or null\"}\n"
                    "  ]\n"
                    "}"
                ),
            },
            {
                "role": "user",
                "content": f"Transcript:\n{content}",
            },
        ]
        
        result = make_groq_request(messages)
        try:
            # Clean up potential markdown blocks from Llama 3
            if result.startswith("```json"):
                result = result[7:]
            if result.startswith("```"):
                result = result[3:]
            if result.endswith("```"):
                result = result[:-3]
                
            data = json.loads(result.strip())
            
            decisions = data.get("decisions", []) if isinstance(data.get("decisions"), list) else []
            action_items = data.get("action_items", []) if isinstance(data.get("action_items"), list) else []
            
            return decisions, action_items
        except json.JSONDecodeError as e:
            print(f"JSON Parsing Error: {e} - Raw result: {result}")
            return [], []
    except Exception as e:
        print(f"Groq API error: {e}")
        return [], []


def detect_meeting_date(content):
    """Extract meeting date from transcript content.
    
    Supports multiple date formats:
    - YYYY-MM-DD (2023-05-01)
    - MM/DD/YYYY (05/01/2023)
    - DD/MM/YYYY (01/05/2023)
    - MMMM DD, YYYY (March 05, 2023)
    - DD MMMM YYYY (05 March 2023)
    """
    
    # Month name to number mapping (ordered by length for better matching)
    month_names = [
        ('january', 1), ('february', 2), ('march', 3), ('april', 4),
        ('may', 5), ('june', 6), ('july', 7), ('august', 8),
        ('september', 9), ('october', 10), ('november', 11), ('december', 12),
        ('jan', 1), ('feb', 2), ('mar', 3), ('apr', 4),
        ('jun', 6), ('jul', 7), ('aug', 8), ('sep', 9),
        ('oct', 10), ('nov', 11), ('dec', 12),
    ]
    
    # Try ISO format first (YYYY-MM-DD) - most precise
    iso_match = re.search(r"\d{4}-\d{2}-\d{2}", content)
    if iso_match:
        try:
            date_obj = datetime.strptime(iso_match.group(), "%Y-%m-%d").date()
            print(f"Detected date (ISO): {date_obj}")
            return date_obj
        except ValueError as e:
            print(f"Failed to parse ISO date: {e}")
    
    # Try slash format (MM/DD/YYYY or DD/MM/YYYY)
    slash_match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", content)
    if slash_match:
        try:
            part1, part2, year = int(slash_match.group(1)), int(slash_match.group(2)), int(slash_match.group(3))
            
            # Determine format based on values
            if part1 > 12 and part2 <= 12:
                # Must be DD/MM/YYYY
                date_obj = datetime(year, part2, part1).date()
            elif part2 > 12 and part1 <= 12:
                # Must be MM/DD/YYYY
                date_obj = datetime(year, part1, part2).date()
            else:
                # Ambiguous - default to MM/DD/YYYY (US format)
                date_obj = datetime(year, part1, part2).date()
            
            print(f"Detected date (slash): {date_obj}")
            return date_obj
        except (ValueError, IndexError) as e:
            print(f"Failed to parse slash date: {e}")
    
    # Try word format with month names (e.g., "March 5, 2023" or "5 March 2023")
    word_match = re.search(r"(\d{1,2})\s+([a-zA-Z]+)\s+(\d{4})|([a-zA-Z]+)\s+(\d{1,2}),?\s+(\d{4})", content, re.IGNORECASE)
    if word_match:
        try:
            groups = word_match.groups()
            
            # Determine format based on which groups matched
            if groups[0]:  # "5 March 2023" format (day month year)
                day = int(groups[0])
                month_name = groups[1].lower()
                year = int(groups[2])
            else:  # "March 5, 2023" format (month day year)
                month_name = groups[3].lower()
                day = int(groups[4])
                year = int(groups[5])
            
            # Find matching month number
            month = None
            for name, num in month_names:
                if month_name.startswith(name):
                    month = num
                    break
            
            if month and 1 <= day <= 31 and 1900 <= year <= 2100:
                date_obj = datetime(year, month, day).date()
                print(f"Detected date (word): {date_obj}")
                return date_obj
        except (ValueError, IndexError) as e:
            print(f"Failed to parse word date: {e}")
    
    print("No date found in content")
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
        decisions, actions = extract_decisions_and_actions(content)
        
        for d in decisions:
            # import locally to avoid circular import
            from .models import Decision
            Decision.objects.create(transcript=transcript_obj, text=d)

        for ai in actions:
            from .models import ActionItem
            ActionItem.objects.create(
                transcript=transcript_obj,
                text=ai.get('text', ''),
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

    from django.db.models import Count
    qs = Transcript.objects.select_related('project').annotate(
        decisions_count=Count('decisions', distinct=True),
        action_items_count=Count('action_items', distinct=True)
    ).order_by('-uploaded_at').all()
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
            "decisions_count": t.decisions_count,
            "action_items_count": t.action_items_count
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
    print(f"EXPORT ITEMS ACCESSED for id: {transcript_id}")
    fmt = request.query_params.get('export_format', 'csv').lower()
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
    
    # Build context from transcripts with expanded allowance
    transcript_contexts = []
    for t in qs:
        # Use a larger slice to keep meeting context intact
        content = t.content[:15000]
        transcript_contexts.append({
            "id": t.id,
            "file_name": t.file_name,
            "project": t.project.name,
            "meeting_date": str(t.meeting_date),
            "content": content
        })
    
    # Limit to top 5 most relevant transcripts (if needed) to control large token usage
    transcript_contexts = transcript_contexts[:5]
    
    # Prepare context string with shorter format
    context_str = "Transcripts:\n"
    for tc in transcript_contexts:
        context_str += f"[{tc['id']}: {tc['file_name']}]\n{tc['content']}\n\n"
    
    # Use optimized request function
    try:
        messages = [
            {
                "role": "system",
                "content": "Answer questions about meeting transcripts. Cite sources by transcript ID/filename. Be concise.",
            },
            {
                "role": "user",
                "content": f"Context:\n{context_str}\nQuestion: {query}\nAnswer with sources:",
            },
        ]
        
        answer = make_groq_request(messages)
        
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






@api_view(['GET'])
def transcript_sentiment(request, transcript_id):
    """Get sentiment timeline analysis for a transcript."""
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)
    
    force_refresh = request.query_params.get('refresh', 'false').lower() == 'true'
    
    # Check if analysis exists, is completed, AND has timeline data
    analysis = getattr(t, 'sentiment_analysis', None)
    if analysis and analysis.analysis_status == 'completed' and analysis.timeline.exists() and not force_refresh:
        # Return cached results
        timeline_data = [
            {
                'time': item.time,
                'sentiment': item.sentiment,
                'confidence': item.confidence,
                'emotion': item.emotion,
                'intensity': item.intensity,
                'segment_text': item.segment_text
            }
            for item in analysis.timeline.all()
        ]
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "timeline": timeline_data,
            "cached": True
        })
    
    # Create or update analysis record
    if not analysis:
        analysis = SentimentAnalysis.objects.create(transcript=t, analysis_status='processing')
    else:
        analysis.analysis_status = 'processing'
        analysis.save()
    
    try:
        # Run analysis
        import time
        start_time = time.time()
        timeline_data = analyze_sentiment_timeline(t.content)
        processing_time = time.time() - start_time
        
        # Clear existing timeline data and save new data
        analysis.timeline.all().delete()
        for segment in timeline_data:
            SentimentTimeline.objects.create(
                analysis=analysis,
                time=segment['time'],
                sentiment=segment['sentiment'],
                confidence=segment['confidence'],
                emotion=segment['emotion'],
                intensity=segment['intensity'],
                segment_text=segment['segment_text']
            )
        
        # Update analysis status
        analysis.analysis_status = 'completed'
        analysis.processing_time = processing_time
        analysis.save()
        
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "timeline": timeline_data,
            "cached": False,
            "processing_time": processing_time
        })
        
    except Exception as e:
        analysis.analysis_status = 'failed'
        analysis.save()
        return Response({"error": f"Analysis failed: {str(e)}"}, status=500)


@api_view(['GET'])
def transcript_speaker_sentiment(request, transcript_id):
    """Get per-speaker sentiment analysis for a transcript."""
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)
    
    force_refresh = request.query_params.get('refresh', 'false').lower() == 'true'
    
    # Check if analysis exists, is completed, AND has speaker data
    analysis = getattr(t, 'sentiment_analysis', None)
    if analysis and analysis.analysis_status == 'completed' and analysis.speakers.exists() and not force_refresh:
        # Return cached results only if speakers actually exist
        speaker_data = [
            {
                'speaker': item.speaker,
                'sentiment': item.sentiment,
                'confidence': item.confidence,
                'dominant_emotion': item.dominant_emotion,
                'total_words': item.total_words,
                'key_phrases': item.key_phrases
            }
            for item in analysis.speakers.all()
        ]
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "speakers": speaker_data,
            "cached": True
        })
    
    # Create or update analysis record if it doesn't exist
    if not analysis:
        analysis = SentimentAnalysis.objects.create(transcript=t, analysis_status='processing')
    elif analysis.analysis_status != 'processing':
        analysis.analysis_status = 'processing'
        analysis.save()
    
    try:
        # Run analysis (reuse existing analysis if already processing)
        if not analysis.speakers.exists():
            import time
            start_time = time.time()
            speaker_data = analyze_speaker_sentiment(t.content)
            processing_time = time.time() - start_time
            
            # Clear existing speaker data and save new data
            analysis.speakers.all().delete()
            for speaker in speaker_data:
                SpeakerSentiment.objects.create(
                    analysis=analysis,
                    speaker=speaker['speaker'],
                    sentiment=speaker['sentiment'],
                    confidence=speaker['confidence'],
                    dominant_emotion=speaker['dominant_emotion'],
                    total_words=speaker['total_words'],
                    key_phrases=speaker['key_phrases']
                )
            
            # Update analysis with processing time and mark as completed
            analysis.processing_time = processing_time
            analysis.analysis_status = 'completed'
            analysis.save()
        else:
            # Already has speakers, just mark as completed if not already
            if analysis.analysis_status != 'completed':
                analysis.analysis_status = 'completed'
                analysis.save()
        
        # Get the speaker data (whether newly created or existing)
        speaker_data = [
            {
                'speaker': item.speaker,
                'sentiment': item.sentiment,
                'confidence': item.confidence,
                'dominant_emotion': item.dominant_emotion,
                'total_words': item.total_words,
                'key_phrases': item.key_phrases
            }
            for item in analysis.speakers.all()
        ]
        
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "speakers": speaker_data,
            "cached": False
        })
        
    except Exception as e:
        if analysis:
            analysis.analysis_status = 'failed'
            analysis.save()
        return Response({"error": f"Analysis failed: {str(e)}"}, status=500)


@api_view(['GET'])
def transcript_flagged_sections(request, transcript_id):
    """Get flagged sections with high emotional content."""
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)
    
    force_refresh = request.query_params.get('refresh', 'false').lower() == 'true'
    
    # Check if analysis exists, is completed, AND has flagged section data
    analysis = getattr(t, 'sentiment_analysis', None)
    if analysis and analysis.analysis_status == 'completed' and analysis.flagged_sections.exists() and not force_refresh:
        # Return cached results
        flagged_data = [
            {
                'time': item.time,
                'emotion': item.emotion,
                'intensity': item.intensity,
                'sentiment': item.sentiment,
                'text_preview': item.text_preview,
                'flag_reason': item.flag_reason
            }
            for item in analysis.flagged_sections.all()
        ]
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "flagged_sections": flagged_data,
            "cached": True
        })
    
    # Create or update analysis record if it doesn't exist
    if not analysis:
        analysis = SentimentAnalysis.objects.create(transcript=t, analysis_status='processing')
    elif analysis.analysis_status != 'processing':
        analysis.analysis_status = 'processing'
        analysis.save()
    
    try:
        # Run analysis (reuse existing analysis if already processing)
        if not analysis.flagged_sections.exists():
            flagged_data = identify_flagged_sections(t.content)
            
            # Clear existing flagged sections and save new data
            analysis.flagged_sections.all().delete()
            for section in flagged_data:
                FlaggedSection.objects.create(
                    analysis=analysis,
                    time=section['time'],
                    emotion=section['emotion'],
                    intensity=section['intensity'],
                    sentiment=section['sentiment'],
                    text_preview=section['text_preview'],
                    flag_reason=section['flag_reason']
                )
            
            # Mark analysis as completed
            analysis.analysis_status = 'completed'
            analysis.save()
        else:
            # Already has flagged sections, just mark as completed if not already
            if analysis.analysis_status != 'completed':
                analysis.analysis_status = 'completed'
                analysis.save()
        
        # Get the flagged data (whether newly created or existing)
        flagged_data = [
            {
                'time': item.time,
                'emotion': item.emotion,
                'intensity': item.intensity,
                'sentiment': item.sentiment,
                'text_preview': item.text_preview,
                'flag_reason': item.flag_reason
            }
            for item in analysis.flagged_sections.all()
        ]
        
        return Response({
            "transcript_id": transcript_id,
            "file_name": t.file_name,
            "flagged_sections": flagged_data,
            "cached": False
        })
        
    except Exception as e:
        if analysis:
            analysis.analysis_status = 'failed'
            analysis.save()
        return Response({"error": f"Analysis failed: {str(e)}"}, status=500)


@api_view(['DELETE'])
def delete_transcript(request, transcript_id):
    """Delete a transcript and all associated data."""
    try:
        t = Transcript.objects.get(id=transcript_id)
    except Transcript.DoesNotExist:
        return Response({"error": "Transcript not found"}, status=404)
    
    try:
        file_name = t.file_name
        t.delete()
        return Response({
            "message": f"Transcript '{file_name}' deleted successfully",
            "transcript_id": transcript_id
        })
    except Exception as e:
        return Response({"error": f"Failed to delete transcript: {str(e)}"}, status=500)
