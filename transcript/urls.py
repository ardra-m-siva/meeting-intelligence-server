from django.urls import path
from .views import (
    upload_transcript,
    list_transcripts,
    transcript_items,
    export_items,
    query_transcripts,
    transcript_sentiment,
    transcript_speaker_sentiment,
    transcript_flagged_sections,
    delete_transcript,
)

urlpatterns = [
    path('upload/', upload_transcript, name='upload_transcript'),
    path('list/', list_transcripts, name='list_transcripts'),
    path('transcript/<int:transcript_id>/items/', transcript_items, name='transcript_items'),
    path('transcript/<int:transcript_id>/items/export/', export_items, name='export_items'),
    path('transcript/<int:transcript_id>/delete/', delete_transcript, name='delete_transcript'),
    path('query/', query_transcripts, name='query_transcripts'),
    path('transcript/<int:transcript_id>/sentiment/', transcript_sentiment, name='transcript_sentiment'),
    path('transcript/<int:transcript_id>/speaker-sentiment/', transcript_speaker_sentiment, name='transcript_speaker_sentiment'),
    path('transcript/<int:transcript_id>/flagged-sections/', transcript_flagged_sections, name='transcript_flagged_sections'),
]