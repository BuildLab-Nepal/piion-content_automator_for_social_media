"""Content briefs: validated context for a source item, and the drafts built from it."""

import re

from django.db.models import Count
from rest_framework import serializers, status
from rest_framework.exceptions import APIException

from .models import (
    ContentBrief, Delivery, Draft, FacebookPage, LinkedInConnection, SocialDestination, SourceItem, TemplateVersion,
    WorkspaceTemplate,
)
from .rendering import CATALOG
from .revisions import default_version, draft_art, record_snapshot


STAGES = [
    "needs_brief", "brief_ready", "draft", "in_review", "changes_requested", "approved", "scheduled",
]
PLATFORM_CAPTION_LIMITS = {"facebook": 3000, "linkedin": 3000, "instagram": 2200, "tiktok": 2200, "x": 280}
PLATFORMS = [("facebook", "Facebook"), ("linkedin", "LinkedIn"), ("instagram", "Instagram"), ("tiktok", "TikTok")]
EDITABLE_DRAFT = {Draft.Status.DRAFT, Draft.Status.CHANGES_REQUESTED}
MAX_HASHTAGS = 10
MAX_DRAFT_CAPTION = 3000
HASHTAG = re.compile(r"#?([A-Za-z0-9_]{1,100})")
BRIEF_FIELDS = [
    "angle", "key_points", "headline", "summary", "caption", "platform_captions", "hashtags", "template_key",
    "prepared_by",
]


class DraftLocked(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "This draft is in review, approved or scheduled. Request changes before applying a new brief."
    default_code = "conflict"


class BriefSerializer(serializers.Serializer):
    angle = serializers.CharField(max_length=300)
    key_points = serializers.ListField(
        child=serializers.CharField(max_length=200), min_length=1, max_length=6,
    )
    headline = serializers.CharField(max_length=130)
    summary = serializers.CharField(max_length=600)
    caption = serializers.CharField(max_length=3000)
    platform_captions = serializers.DictField(child=serializers.CharField(allow_blank=True), required=False, default=dict)
    hashtags = serializers.ListField(
        child=serializers.CharField(max_length=101), max_length=MAX_HASHTAGS, required=False, default=list,
    )
    template_key = serializers.ChoiceField(choices=["", *CATALOG], required=False, default="")
    prepared_by = serializers.CharField(max_length=60, required=False, default="editor")
    updated_at = serializers.DateTimeField(read_only=True)

    def validate(self, attrs):
        # updated_at is accepted (and ignored) so a GET result can be sent back unchanged.
        unknown = set(self.initial_data) - set(BRIEF_FIELDS) - {"updated_at"}
        if unknown:
            raise serializers.ValidationError({name: "Unknown field." for name in sorted(unknown)})
        if len(brief_caption(attrs["caption"], attrs["hashtags"])) > MAX_DRAFT_CAPTION:
            raise serializers.ValidationError({"caption": "Caption and hashtags together exceed 3000 characters."})
        return attrs

    def validate_platform_captions(self, value):
        unknown = set(value) - set(PLATFORM_CAPTION_LIMITS)
        if unknown:
            raise serializers.ValidationError(f"Unsupported platforms: {', '.join(sorted(unknown))}.")
        errors = {
            platform: f"Ensure this field has no more than {PLATFORM_CAPTION_LIMITS[platform]} characters."
            for platform, text in value.items() if len(text.strip()) > PLATFORM_CAPTION_LIMITS[platform]
        }
        if errors:
            raise serializers.ValidationError(errors)
        return {platform: text.strip() for platform, text in value.items() if text.strip()}

    def validate_hashtags(self, value):
        tags = []
        for raw in value:
            match = HASHTAG.fullmatch(raw.strip())
            if match is None:
                raise serializers.ValidationError(
                    f"Hashtag {raw!r} may contain only letters, digits and underscores after an optional '#'.",
                )
            tag = f"#{match.group(1)}"
            if tag.lower() not in {existing.lower() for existing in tags}:
                tags.append(tag)
        return tags


def brief_data(brief):
    return BriefSerializer(brief).data if brief is not None else None


def item_brief(item):
    return getattr(item, "brief", None)


def item_stage(item):
    draft = getattr(item, "draft", None)
    if draft is not None:
        return draft.status
    return "brief_ready" if item_brief(item) is not None else "needs_brief"


def save_brief(item, data):
    brief, _ = ContentBrief.objects.update_or_create(item=item, defaults={field: data[field] for field in BRIEF_FIELDS})
    item.brief = brief
    return brief


def brief_caption(caption, hashtags):
    return f"{caption}\n\n{' '.join(hashtags)}" if hashtags else caption


def brief_template_version(workspace, brief):
    if brief.template_key:
        version_id = WorkspaceTemplate.objects.filter(
            workspace=workspace, key=brief.template_key, active_version__status=TemplateVersion.Status.VALIDATED,
        ).values_list("active_version_id", flat=True).first()
        # Without an activated version the brief's catalog template renders directly (see draft_art).
        return version_id
    return default_version(workspace)


def brief_draft_fields(workspace, brief):
    return {
        "title": brief.headline,
        "summary": brief.summary,
        "caption": brief_caption(brief.caption, brief.hashtags),
        "template_version_id": brief_template_version(workspace, brief),
    }


def create_draft(workspace, item):
    """Create an item's first draft, from its brief when it has one."""
    brief = item_brief(item)
    if brief is not None:
        fields = brief_draft_fields(workspace, brief)
    else:
        fields = {
            "title": item.title,
            "summary": item.summary,
            "caption": f"{item.title}\n\n{item.summary}\n\nSource: {item.url or item.source.title}",
            "template_version_id": default_version(workspace),
        }
    draft = Draft(item=item, destinations=list(Delivery.Destination.values), **fields)
    draft.preview_html, png, config = draft_art(workspace, draft)
    draft.save()
    record_snapshot(draft, png, config)
    return draft


def revise_draft(workspace, draft, updates):
    """Store changed fields as a new revision that needs a fresh review. Returns whether anything changed."""
    if not any(getattr(draft, field) != value for field, value in updates.items()):
        return False
    for field, value in updates.items():
        setattr(draft, field, value)
    draft.revision += 1
    draft.approved_revision = None
    draft.status = Draft.Status.DRAFT
    draft.preview_html, png, config = draft_art(workspace, draft)
    draft.save()
    record_snapshot(draft, png, config)
    return True


def apply_brief(workspace, item):
    """Write the item's brief into its draft as a new revision, or create the draft. Call inside a transaction."""
    draft = Draft.objects.select_for_update().select_related("item__source").filter(item=item).first()
    if draft is None:
        return create_draft(workspace, item), True
    if draft.status not in EDITABLE_DRAFT:
        raise DraftLocked()
    revise_draft(workspace, draft, brief_draft_fields(workspace, item_brief(item)))
    return draft, False


def platform_status(workspace, *, include_account):
    """Stored connection state only; never calls a provider."""
    destinations = {
        row.platform: row for row in SocialDestination.objects.filter(workspace=workspace).exclude(account_ref="")
    }
    page = FacebookPage.objects.filter(workspace=workspace).values_list("page_name", flat=True).first()
    legacy_linkedin = LinkedInConnection.objects.filter(workspace=workspace).exclude(account_ref="").exists()
    rows = []
    for platform, name in PLATFORMS:
        if platform == "facebook":
            connected, account = page is not None, page
        else:
            selected = destinations.get(platform)
            connected = selected is not None or (platform == "linkedin" and legacy_linkedin)
            account = selected.profile_name if selected is not None else None
        rows.append({
            "id": platform, "name": name, "connected": connected,
            "account": (account or None) if include_account else None,
        })
    return rows


def stage_counts(workspace):
    counts = dict.fromkeys(STAGES, 0)
    drafts = Draft.objects.filter(item__source__workspace=workspace).values("status").annotate(total=Count("pk"))
    for row in drafts:
        counts[row["status"]] = row["total"]
    pending = SourceItem.objects.filter(source__workspace=workspace, draft__isnull=True)
    counts["brief_ready"] = pending.filter(brief__isnull=False).count()
    counts["needs_brief"] = pending.filter(brief__isnull=True).count()
    return counts
