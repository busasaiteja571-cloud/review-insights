from django.db import models


class Review(models.Model):
    review_id = models.CharField(max_length=64, unique=True)
    date = models.DateField()
    city = models.CharField(max_length=100, blank=True)
    platform = models.CharField(max_length=20, blank=True)
    rating = models.PositiveSmallIntegerField(null=True)
    text = models.TextField()

    class Meta:
        ordering = ["review_id"]


class Theme(models.Model):
    name = models.CharField(max_length=100, unique=True)


class SubTheme(models.Model):
    theme = models.ForeignKey(Theme, on_delete=models.CASCADE, related_name="sub_themes")
    name = models.CharField(max_length=100)

    class Meta:
        unique_together = [("theme", "name")]


class ReviewTheme(models.Model):
    """One row per (review, sub-theme): which topic a review mentions and how the customer feels about it."""

    SENTIMENTS = [("positive", "positive"), ("negative", "negative"), ("neutral", "neutral")]
    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="labels")
    sub_theme = models.ForeignKey(SubTheme, on_delete=models.CASCADE, related_name="labels")
    sentiment = models.CharField(max_length=10, choices=SENTIMENTS)

    class Meta:
        unique_together = [("review", "sub_theme")]


class AnalysisRun(models.Model):
    """Tracks the background theme-finding job so the API/UI can report progress."""

    PENDING, RUNNING, DONE, FAILED, NO_KEY = "pending", "running", "done", "failed", "no_key"
    status = models.CharField(max_length=10, default=PENDING)
    total = models.PositiveIntegerField(default=0)
    processed = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
