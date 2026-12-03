from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    action = models.CharField(max_length=60)
    entity_type = models.CharField(max_length=40)
    entity_id = models.CharField(max_length=40)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["entity_type", "entity_id"])]

    def __str__(self):
        return f"{self.action} {self.entity_type}:{self.entity_id}"


def audit(actor, action, entity, **metadata):
    return AuditLog.objects.create(
        actor=actor if (actor and actor.is_authenticated) else None, action=action,
        entity_type=entity.__class__.__name__.lower(), entity_id=str(entity.pk), metadata=metadata,
    )


class Report(models.Model):
    """A listing someone has flagged for review by administrators."""

    OPEN, RESOLVED, DISMISSED = "open", "resolved", "dismissed"
    REASONS = [("inaccurate", "Inaccurate or misleading"), ("safety", "Safety concern"), ("spam", "Spam or not real volunteering"),
               ("discrimination", "Discriminatory content"), ("other", "Something else")]

    opportunity = models.ForeignKey("opportunities.Opportunity", on_delete=models.CASCADE, related_name="reports")
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    reason = models.CharField(max_length=20, choices=REASONS)
    details = models.TextField(blank=True, max_length=2000)
    status = models.CharField(max_length=10, default=OPEN)
    resolution_note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
