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
    due_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        r = f"Action: {self.text[:50]}"
        if self.responsible:
            r += f" ({self.responsible})"
        return r