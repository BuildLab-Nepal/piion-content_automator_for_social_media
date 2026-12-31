import json
import subprocess
import sys

from django.conf import settings
from rest_framework.exceptions import ValidationError

from .extract_pdf import MAX_FILE_BYTES
from .fixtures import FIXTURE_FEEDS
from .models import Source, SourceItem


def extract_paper(upload):
    if upload.size > MAX_FILE_BYTES or not upload.name.lower().endswith(".pdf"):
        raise ValidationError({"file": "Upload a valid PDF up to 8 MB."})
    try:
        process = subprocess.run(
            [sys.executable, "-m", "pipeline.extract_pdf"],
            input=upload.read(MAX_FILE_BYTES + 1),
            capture_output=True,
            cwd=settings.BASE_DIR,
            timeout=8,
            check=True,
        )
        result = json.loads(process.stdout)
    except (subprocess.SubprocessError, ValueError):
        raise ValidationError({"file": "This PDF did not finish processing. Try a smaller export."}) from None
    if "error" in result:
        raise ValidationError({"file": result["error"]})
    return result["pages"]


def collect_fixture(source):
    entries = FIXTURE_FEEDS.get(source.url)
    if entries is None:
        return
    for index, (title, summary, url) in enumerate(entries):
        SourceItem.objects.get_or_create(
            source=source,
            origin_key=str(index),
            defaults={"title": title, "summary": summary, "url": url},
        )
    source.status = Source.Status.ACTIVE
    source.save(update_fields=["status"])

