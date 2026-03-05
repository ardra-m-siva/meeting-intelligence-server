from django.urls import path
from .views import (
    upload_transcript,
    list_transcripts,
    transcript_items,
    export_items,
    query_transcripts,
)

urlpatterns = [
    path('upload/', upload_transcript, name='upload_transcript'),
    path('list/', list_transcripts, name='list_transcripts'),
    path('transcript/<int:transcript_id>/items/', transcript_items, name='transcript_items'),
    path('transcript/<int:transcript_id>/items/export/', export_items, name='export_items'),
    path('query/', query_transcripts, name='query_transcripts'),
]