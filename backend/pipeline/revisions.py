import hashlib

from django.conf import settings

from .models import DraftRevision, WorkspaceTemplate
from .rendering import CATALOG, DEFAULT_TEMPLATE, capture_png, checksum


def default_version(workspace):
    active = WorkspaceTemplate.objects.filter(workspace=workspace, active_version__isnull=False)
    preferred = active.filter(key=DEFAULT_TEMPLATE).values_list("active_version_id", flat=True).first()
    return preferred or active.order_by("pk").values_list("active_version_id", flat=True).first()


def draft_template_key(draft):
    brief = getattr(draft.item, "brief", None) if draft.item_id else None
    key = getattr(brief, "template_key", "") or ""
    return key if key in CATALOG else DEFAULT_TEMPLATE


def draft_art(workspace, draft):
    """Render a new draft revision with the project's current brand and template customization.

    Returns ``(html, png, render_config)``. Only called for new revisions; stored snapshots are never re-rendered.
    """
    from .branding import resolve_render

    version = draft.template_version
    content = {"title": draft.title, "summary": draft.summary, "source": draft.item.source.title}
    if version is not None:
        html, config = resolve_render(
            workspace, version.template.key if version.template.key in CATALOG else DEFAULT_TEMPLATE,
            content=content, render_format=version.format, source_html=version.source_html,
            fallback_color=version.primary_color, template_version_id=version.pk,
        )
    else:
        html, config = resolve_render(workspace, draft_template_key(draft), content=content)
    render_format = config["format"]
    return html, None if settings.BACKGROUND_RENDER else capture_png(html, render_format), config


def record_snapshot(draft, preview_png, render_config=None):
    source = draft.item.source
    snapshot = DraftRevision(
        draft=draft,
        number=draft.revision,
        title=draft.title,
        summary=draft.summary,
        caption=draft.caption,
        destinations=sorted(draft.destinations),
        source=source.title,
        source_url=draft.item.url,
        source_page=draft.item.page,
        template_version_id=draft.template_version_id,
        preview_html=draft.preview_html,
        preview_png=preview_png,
        render_config=render_config,
    )
    snapshot.checksum = snapshot_checksum(snapshot, preview_png)
    snapshot.save(force_insert=True)
    return snapshot


def snapshot_checksum(snapshot, preview_png):
    fingerprint = {
        field: getattr(snapshot, field) for field in (
            "number", "title", "summary", "caption", "destinations", "source",
            "source_url", "source_page", "template_version_id", "preview_html",
        )
    }
    fingerprint["preview_png_sha256"] = hashlib.sha256(preview_png).hexdigest() if preview_png else None
    if snapshot.render_config is not None:
        # Only revisions recorded with project branding carry a config, so older checksums stay valid.
        fingerprint["render_config"] = snapshot.render_config
    return checksum(fingerprint)
