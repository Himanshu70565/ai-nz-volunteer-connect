from django.core.management.base import BaseCommand

from opportunities.services import send_due_reminders


class Command(BaseCommand):
    help = "Send due event reminders (run every 15 minutes, e.g. via cron). Safe to run repeatedly."

    def handle(self, *args, **opts):
        self.stdout.write(f"Reminders sent: {send_due_reminders()}")
