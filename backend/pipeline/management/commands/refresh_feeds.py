from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from rest_framework.exceptions import APIException

from ...fixtures import FIXTURE_FEEDS
from ...models import Source, Workspace
from ...rss import fetch_feed, store_entries


class Command(BaseCommand):
    help = "Refresh a bounded batch of configured live RSS or Atom sources."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", help="Refresh only this workspace slug.")
        parser.add_argument("--after-id", type=int, default=0, help="Continue after the previous batch's last source ID.")
        parser.add_argument("--limit", type=int, default=50, help="Maximum sources to refresh (1–50).")

    def handle(self, *args, **options):
        limit = options["limit"]
        after_id = options["after_id"]
        slug = options["workspace"]
        if not 1 <= limit <= 50 or after_id < 0:
            raise CommandError("Use a limit between 1 and 50 and a non-negative source ID.")

        sources = Source.objects.filter(kind=Source.Kind.RSS, pk__gt=after_id).exclude(url__in=FIXTURE_FEEDS)
        if slug:
            if not Workspace.objects.filter(slug=slug).exists():
                raise CommandError("Workspace not found.")
            sources = sources.filter(workspace__slug=slug)

        batch = list(sources.order_by("pk")[:limit + 1])
        failures = 0
        for source in batch[:limit]:
            try:
                entries = fetch_feed(source.url)
            except APIException as exc:
                failures += 1
                self.stderr.write(f"Source {source.pk} in workspace {source.workspace_id} failed (HTTP {exc.status_code}).")
                continue
            with transaction.atomic():
                store_entries(source, entries)

        if len(batch) > limit:
            self.stdout.write(f"More sources can be refreshed with --after-id {batch[limit - 1].pk}.")
        self.stdout.write(f"Refreshed {min(len(batch), limit) - failures} live feed(s).")
        if failures:
            raise CommandError(f"{failures} live feed(s) failed to refresh.")
