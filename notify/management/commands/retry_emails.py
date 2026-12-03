from django.core.management.base import BaseCommand

from notify.email import retry_failed


class Command(BaseCommand):
    help = "Retry failed emails (idempotent; never re-sends a delivered email)."

    def handle(self, *args, **opts):
        self.stdout.write(f"Delivered on retry: {retry_failed()}")
