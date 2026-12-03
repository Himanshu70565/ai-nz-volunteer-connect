from django.conf import settings
from django.db import models


class Notification(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    type = models.CharField(max_length=40)
    title = models.CharField(max_length=160)
    message = models.TextField(max_length=1000)
    link = models.CharField(max_length=200, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "read_at"])]


class EmailLog(models.Model):
    """Every email we try to send. `dedupe_key` makes sending idempotent:
    a confirmation for registration 42 can only ever be delivered once, and a
    failed one keeps its full content so it can be retried safely."""

    PENDING, SENT, FAILED, DEV = "pending", "sent", "failed", "dev_logged"
    STATUSES = [(PENDING, "Pending"), (SENT, "Sent"), (FAILED, "Failed"), (DEV, "Not sent (development mode)")]

    dedupe_key = models.CharField(max_length=120, unique=True)
    recipient = models.EmailField()
    template_type = models.CharField(max_length=40)
    reference_id = models.CharField(max_length=40, blank=True)
    subject = models.CharField(max_length=200)
    text_body = models.TextField()
    html_body = models.TextField(blank=True)
    attachment_name = models.CharField(max_length=80, blank=True)
    attachment_content = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default=PENDING, db_index=True)
    provider_id = models.CharField(max_length=80, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    error_message = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.template_type} → {self.recipient} ({self.status})"
