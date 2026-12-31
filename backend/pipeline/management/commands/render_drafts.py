from collections import Counter

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from pipeline.render_worker import pending_renders, render_snapshot


class Command(BaseCommand):
    help = "Render one bounded batch of eligible draft PNGs outside the web request."

    def add_arguments(self, parser):
        parser.add_argument("--limit", type=int, default=10, help="Maximum snapshot count to try in this pass (1–100).")
        parser.add_argument("--after-id", type=int, default=0, help="Resume scanning after a printed snapshot ID.")

    def handle(self, *args, **options):
        if not (settings.RENDER_PNG and settings.BACKGROUND_RENDER):
            raise CommandError("Enable both PNG capture and background rendering before running this command.")

        limit = options["limit"]
        after_id = options["after_id"]
        if not 1 <= limit <= 100 or after_id < 0:
            raise CommandError("Choose a limit between 1 and 100 and a nonnegative snapshot ID.")

        snapshot_ids = list(pending_renders(after_id).values_list("pk", flat=True)[:limit])
        results = Counter(render_snapshot(snapshot_id) for snapshot_id in snapshot_ids)
        if results["failed"]:
            self.stderr.write("Some previews could not render. Another pass can retry them.")
        self.stdout.write(
            f"Rendered {results['rendered']}, failed {results['failed']}, skipped {results['skipped']}. "
            f"Last snapshot ID: {snapshot_ids[-1] if snapshot_ids else after_id}."
        )
