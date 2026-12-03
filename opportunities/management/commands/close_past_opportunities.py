from django.core.management.base import BaseCommand

from opportunities.services import close_past_opportunities


class Command(BaseCommand):
    help = "Move finished opportunities out of the active listings (run hourly)."

    def handle(self, *args, **opts):
        self.stdout.write(f"Expired: {close_past_opportunities()}")
