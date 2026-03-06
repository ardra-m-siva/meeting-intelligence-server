from django.db import models

# Create your models here.

class Project(models.Model):
    name = models.CharField(max_length=255)

    def __str__(self):
        return self.name


class Transcript(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="transcripts")
    file_name = models.CharField(max_length=255)
    content = models.TextField()

    meeting_date = models.DateField(null=True, blank=True)
    speaker_count = models.IntegerField(default=0)
    word_count = models.IntegerField(default=0)

    uploaded_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.file_name


class Decision(models.Model):
    transcript = models.ForeignKey(Transcript, on_delete=models.CASCADE, related_name="decisions")
    text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Decision: {self.text[:50]}"


class ActionItem(models.Model):
    transcript = models.ForeignKey(Transcript, on_delete=models.CASCADE, related_name="action_items")
    text = models.TextField()
    responsible = models.CharField(max_length=255, null=True, blank=True)
    due_date = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        r = f"Action: {self.text[:50]}"
        if self.responsible:
            r += f" ({self.responsible})"
        return r


class SentimentAnalysis(models.Model):
    """Stores sentiment analysis metadata for a transcript."""
    transcript = models.OneToOneField(Transcript, on_delete=models.CASCADE, related_name="sentiment_analysis")
    analysis_status = models.CharField(max_length=20, choices=[
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed')
    ], default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    processing_time = models.FloatField(null=True, blank=True)  # in seconds

    def __str__(self):
        return f"Sentiment Analysis for {self.transcript.file_name}"


class SentimentTimeline(models.Model):
    """Stores sentiment timeline data points."""
    analysis = models.ForeignKey(SentimentAnalysis, on_delete=models.CASCADE, related_name="timeline")
    time = models.CharField(max_length=10)  # e.g., "0:00", "5:00"
    sentiment = models.CharField(max_length=20)  # positive, negative, neutral
    confidence = models.FloatField()
    emotion = models.CharField(max_length=20)  # enthusiastic, frustrated, etc.
    intensity = models.IntegerField()  # 1-5
    segment_text = models.TextField()

    class Meta:
        ordering = ['time']

    def __str__(self):
        return f"{self.time}: {self.sentiment} ({self.emotion})"


class SpeakerSentiment(models.Model):
    """Stores sentiment analysis per speaker."""
    analysis = models.ForeignKey(SentimentAnalysis, on_delete=models.CASCADE, related_name="speakers")
    speaker = models.CharField(max_length=255)
    sentiment = models.CharField(max_length=20)
    confidence = models.FloatField()
    dominant_emotion = models.CharField(max_length=20)
    total_words = models.IntegerField()
    key_phrases = models.JSONField(default=list)  # Store as JSON array

    def __str__(self):
        return f"{self.speaker}: {self.sentiment}"


class FlaggedSection(models.Model):
    """Stores flagged sections with high emotional content."""
    analysis = models.ForeignKey(SentimentAnalysis, on_delete=models.CASCADE, related_name="flagged_sections")
    time = models.CharField(max_length=10)
    emotion = models.CharField(max_length=20)
    intensity = models.IntegerField()
    sentiment = models.CharField(max_length=20)
    text_preview = models.TextField()
    flag_reason = models.CharField(max_length=255)

    class Meta:
        ordering = ['time']

    def __str__(self):
        return f"Flagged at {self.time}: {self.flag_reason}"