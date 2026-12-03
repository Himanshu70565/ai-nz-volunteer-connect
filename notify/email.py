"""Email delivery adapter.

- With RESEND_API_KEY: sends through Resend.
- Without it (development): the email is stored in EmailLog with status
  `dev_logged` and printed to the console. It is NOT reported as sent.

`queue_email` is idempotent on `dedupe_key`: calling it twice for the same
event never produces two deliveries. Failures are recorded, never raised, so
a provider outage can't lose a registration. `retry_failed` re-attempts them.
"""
import logging

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import EmailLog

log = logging.getLogger("notify")
MAX_ATTEMPTS = 5


def provider_configured():
    return bool(settings.RESEND_API_KEY)


def _deliver(entry: EmailLog):
    entry.attempts += 1
    if not provider_configured():
        entry.status = EmailLog.DEV
        log.info("[dev email, not sent] to=%s subject=%s\n%s", entry.recipient, entry.subject, entry.text_body)
        entry.save()
        return entry
    try:
        import resend

        resend.api_key = settings.RESEND_API_KEY
        params = {"from": settings.EMAIL_FROM, "to": [entry.recipient], "subject": entry.subject, "text": entry.text_body}
        if entry.html_body:
            params["html"] = entry.html_body
        if entry.attachment_name:
            params["attachments"] = [{"filename": entry.attachment_name, "content": list(entry.attachment_content.encode()),
                                      "content_type": "text/calendar; charset=utf-8; method=PUBLISH"}]
        result = resend.Emails.send(params)
        entry.provider_id = (result or {}).get("id", "") if isinstance(result, dict) else str(getattr(result, "id", ""))
        entry.status, entry.sent_at, entry.error_message = EmailLog.SENT, timezone.now(), ""
    except Exception as e:  # provider down, bad key, network: record and move on
        entry.status, entry.error_message = EmailLog.FAILED, f"{type(e).__name__}: {e}"[:2000]
        log.warning("Email to %s failed (attempt %s): %s", entry.recipient, entry.attempts, e)
    entry.save()
    return entry


def queue_email(*, dedupe_key, to, template_type, subject, text, html="", reference_id="", attachment=None):
    """Create the log row (once) and attempt delivery. Returns the EmailLog."""
    try:
        with transaction.atomic():
            entry = EmailLog.objects.create(
                dedupe_key=dedupe_key[:120], recipient=to, template_type=template_type, reference_id=str(reference_id),
                subject=subject[:200], text_body=text, html_body=html,
                attachment_name=attachment[0] if attachment else "", attachment_content=attachment[1] if attachment else "",
            )
    except IntegrityError:
        return EmailLog.objects.get(dedupe_key=dedupe_key[:120])  # already queued: never send twice
    return _deliver(entry)


def retry_failed():
    sent = 0
    for entry in EmailLog.objects.filter(status__in=[EmailLog.FAILED, EmailLog.PENDING], attempts__lt=MAX_ATTEMPTS):
        # Re-read under lock so two workers can't double-send.
        with transaction.atomic():
            fresh = EmailLog.objects.select_for_update(skip_locked=True).filter(pk=entry.pk, status__in=[EmailLog.FAILED, EmailLog.PENDING]).first()
            if fresh:
                sent += _deliver(fresh).status == EmailLog.SENT
    return sent


class DjangoEmailBackend(BaseEmailBackend):
    """Routes Django's built-in mails (password reset) through the same adapter."""

    def send_messages(self, email_messages):
        count = 0
        for m in email_messages:
            for rcpt in m.to:
                entry = queue_email(dedupe_key=f"django:{timezone.now().timestamp()}:{rcpt}:{count}", to=rcpt,
                                    template_type="account", subject=m.subject, text=m.body)
                count += entry.status in (EmailLog.SENT, EmailLog.DEV)
        return count
