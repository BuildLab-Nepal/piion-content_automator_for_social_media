"""Shared guards for the local brief commands used by the Claude Code prepare-context skill."""

import os

from django.conf import settings
from django.core.management.base import CommandError

from .models import Workspace


def local_workspace(slug):
    if not settings.DEMO_MODE or not os.environ.get("SOCIAL_STUDIO_DB"):
        raise CommandError("Set SOCIAL_STUDIO_DEMO=1 and SOCIAL_STUDIO_DB to the local database to use brief commands.")
    workspace = Workspace.objects.filter(slug=slug).first()
    if workspace is None:
        raise CommandError(f"No workspace with slug {slug!r}.")
    return workspace
