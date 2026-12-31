from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pipeline.authentication import DEMO_USERNAME
from pipeline.models import Source, Workspace
from pipeline.services import collect_fixture


class Command(BaseCommand):
    help = "Seed the local biiQuiz project and its offline RSS feed."

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEMO_MODE:
            raise CommandError("Set SOCIAL_STUDIO_DEMO=1 to seed local fixtures.")
        demo, _ = get_user_model().objects.get_or_create(username=DEMO_USERNAME)
        workspace, _ = Workspace.objects.get_or_create(slug="biiquiz", defaults={"name": "biiQuiz", "owner": demo})
        if workspace.owner_id != demo.pk:
            raise CommandError("The biiquiz slug is already assigned to another account.")
        source, _ = Source.objects.get_or_create(
            kind=Source.Kind.RSS,
            workspace=workspace,
            url="https://example.org/education.xml",
            defaults={"title": "Education news feed"},
        )
        collect_fixture(source)
        self.stdout.write(f"{workspace.name}: {source.items.count()} fixture items")
