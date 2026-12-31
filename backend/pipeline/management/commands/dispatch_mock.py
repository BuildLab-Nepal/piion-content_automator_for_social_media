from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline.publisher import publish_due


class Command(BaseCommand):
    help = "Record mock delivery results locally without making provider requests."

    def add_arguments(self, parser):
        parser.add_argument("--include-future", action="store_true", help="Simulate the clock reaching scheduled times.")

    def handle(self, *args, **options):
        if not settings.DEMO_MODE:
            raise CommandError("Set SOCIAL_STUDIO_DEMO=1 to dispatch mock deliveries.")
        summary = publish_due(live=False, include_future=options["include_future"])
        delivered = summary.get("mock_published", 0)
        self.stdout.write(f"Recorded {delivered} mock delivery result(s).")
