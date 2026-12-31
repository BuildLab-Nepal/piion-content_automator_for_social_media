from django.db import transaction
from django.db.models import F
from rest_framework.exceptions import ValidationError

from .models import Draft, DraftRevision
from .rendering import capture_png
from .revisions import snapshot_checksum


MAX_ATTEMPTS = 3


def pending_renders(after_id=0):
    return DraftRevision.objects.filter(
        pk__gt=after_id,
        draft__revision=F("number"),
        draft__status=Draft.Status.DRAFT,
        preview_png__isnull=True,
        review_decision__isnull=True,
    ).order_by("pk")


def render_snapshot(snapshot_id):
    snapshot = pending_renders().filter(pk=snapshot_id).select_related("template_version").defer("preview_png").first()
    if snapshot is None:
        return "skipped"

    render_format = (snapshot.render_config or {}).get("format") or (
        snapshot.template_version.format if snapshot.template_version_id else "square"
    )
    for _ in range(MAX_ATTEMPTS):
        if not pending_renders().filter(pk=snapshot.pk, checksum=snapshot.checksum).exists():
            return "skipped"
        try:
            png = capture_png(snapshot.preview_html, render_format)
            if png is None:
                raise ValidationError("PNG capture is disabled.")
        except (ValidationError, OSError):
            continue
        return "rendered" if save_render(snapshot, png) else "skipped"
    return "failed"


@transaction.atomic
def save_render(snapshot, png):
    # Match the draft lock taken by editing and submission before writing the asset.
    draft = Draft.objects.select_for_update().filter(pk=snapshot.draft_id).first()
    if draft is None or draft.revision != snapshot.number or draft.status != Draft.Status.DRAFT:
        return False

    updated = DraftRevision.objects.filter(
        pk=snapshot.pk,
        checksum=snapshot.checksum,
        preview_png__isnull=True,
        review_decision__isnull=True,
    ).update(preview_png=png, checksum=snapshot_checksum(snapshot, png))
    return bool(updated)
