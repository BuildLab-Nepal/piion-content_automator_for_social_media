from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from pipeline.models import Workspace, WorkspaceMember


class Command(BaseCommand):
    help = "Grant, change or revoke a workspace role for an existing user."

    def add_arguments(self, parser):
        parser.add_argument("workspace_slug")
        parser.add_argument("username")
        parser.add_argument("role", choices=[*WorkspaceMember.Role.values, "revoke"])

    @transaction.atomic
    def handle(self, *args, **options):
        workspace = Workspace.objects.filter(slug=options["workspace_slug"]).first()
        user = get_user_model().objects.filter(username=options["username"]).first()
        if workspace is None or user is None:
            raise CommandError("The workspace and user must already exist.")
        if workspace.owner_id == user.pk:
            raise CommandError("The workspace owner's access is managed by workspace ownership.")
        role = options["role"]
        members = WorkspaceMember.objects.filter(workspace=workspace, user=user)
        if role == "revoke":
            members.delete()
            self.stdout.write("Membership removed.")
        else:
            members.update_or_create(workspace=workspace, user=user, defaults={"role": role})
            self.stdout.write(f"Workspace role set to {role}.")
