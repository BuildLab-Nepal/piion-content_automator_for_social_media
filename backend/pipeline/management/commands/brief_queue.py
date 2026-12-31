import json

from django.core.management.base import BaseCommand
from django.db.models import Q

from pipeline.briefs import brief_data, platform_status
from pipeline.briefs_cli import local_workspace
from pipeline.models import Draft, SourceItem
from pipeline.branding import profile_for, saved_customizations, unsaved_profile
from pipeline.rendering import CATALOG, EDITORIAL, catalog_formats


class Command(BaseCommand):
    help = "Print a workspace's source items that still need a content brief, as JSON (local demo only)."

    def add_arguments(self, parser):
        parser.add_argument("--workspace", required=True, help="Workspace slug.")
        parser.add_argument("--all", action="store_true", help="Include items that already have a brief or a draft.")

    def handle(self, *args, **options):
        workspace = local_workspace(options["workspace"])
        items = SourceItem.objects.filter(source__workspace=workspace).select_related("source", "brief")
        if not options["all"]:
            items = items.filter(brief__isnull=True).filter(Q(draft__isnull=True) | Q(draft__status=Draft.Status.DRAFT))
        payload = {
            "workspace": {"id": workspace.pk, "slug": workspace.slug, "name": workspace.name},
            "brand": brand_summary(workspace),
            "templates": catalog_summary(workspace),
            "platforms": platform_status(workspace, include_account=True),
            "items": [
                {
                    "id": item.pk, "title": item.title, "summary": item.summary, "url": item.url,
                    "source": item.source.title, "page": item.page, "brief": brief_data(getattr(item, "brief", None)),
                }
                for item in items
            ],
        }
        self.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2))


def brand_summary(workspace):
    """Read-only branding context for the agent. Logo bytes are never included."""
    saved = profile_for(workspace)
    profile = saved or unsaved_profile(workspace)
    return {
        "name": profile.name, "tagline": profile.tagline, "primary_color": profile.primary_color,
        "website": profile.website, "has_logo": bool(profile.primary_logo), "saved": saved is not None,
        "read_only": True,
    }


def catalog_summary(workspace):
    customized = saved_customizations(workspace)
    return [
        {
            "key": key, "name": name,
            "category": EDITORIAL.get(key, {}).get("category", "Original layouts"),
            "description": EDITORIAL.get(key, {}).get("description", ""),
            "formats": catalog_formats(key),
            "customized": key in customized,
        }
        for key, (name, _) in CATALOG.items()
    ]
