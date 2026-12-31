import hashlib
import json

from django.db import migrations


def backfill_current_revisions(apps, schema_editor):
    database = schema_editor.connection.alias
    Draft = apps.get_model("pipeline", "Draft")
    DraftRevision = apps.get_model("pipeline", "DraftRevision")
    existing = Draft.objects.using(database).select_related("item__source").iterator(chunk_size=100)
    for draft in existing:
        snapshot = {
            "number": draft.revision,
            "title": draft.title,
            "summary": draft.summary,
            "caption": draft.caption,
            "destinations": sorted(draft.destinations),
            "source": draft.item.source.title,
            "source_url": draft.item.url,
            "source_page": draft.item.page,
            "template_version_id": None,
            "preview_html": draft.preview_html,
        }
        fingerprint = json.dumps(
            {**snapshot, "preview_png_sha256": None}, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        DraftRevision.objects.using(database).create(
            draft_id=draft.pk, checksum=hashlib.sha256(fingerprint).hexdigest(), **snapshot,
        )


class Migration(migrations.Migration):
    dependencies = [("pipeline", "0002_templateversion_draft_template_version_and_more")]
    operations = [migrations.RunPython(backfill_current_revisions, migrations.RunPython.noop)]
