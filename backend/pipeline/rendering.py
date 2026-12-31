import hashlib
import json
import os
import re
import signal
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from struct import unpack

from django.conf import settings
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment
from rest_framework.exceptions import ValidationError


CATALOG = {
    "news-card": ("News & updates", "news-card.html"),
    "tip-card": ("Educational tips", "tip-card.html"),
    "insight-card": ("Statistics & insights", "insight-card.html"),
}
FORMATS = {"square": (1080, 1080), "portrait": (1080, 1350), "landscape": (1200, 627)}
PREVIEW_FORMATS = {**FORMATS, "story": (1080, 1920)}
TEMPLATE_ROOT = Path(__file__).resolve().parents[2] / "design-templates"
KIT_ROOT = TEMPLATE_ROOT / "social-studio-kit"
KIT = json.loads((KIT_ROOT / "manifest.json").read_text(encoding="utf-8"))
EDITORIAL = {entry["id"]: entry for entry in KIT["templates"]}
CATALOG.update({
    key: (entry["name"], f"social-studio-kit/{entry['html']}")
    for key, entry in EDITORIAL.items()
})
try:
    # Editable properties for the three original cards, maintained next to their HTML.
    LEGACY = {
        entry["id"]: entry
        for entry in json.loads((TEMPLATE_ROOT / "legacy-manifest.json").read_text(encoding="utf-8"))["templates"]
        if entry.get("id") in CATALOG and entry["id"] not in EDITORIAL
    }
except (OSError, ValueError, KeyError, TypeError):
    LEGACY = {}
DEFAULT_COLOR = "#282EFE"
DEFAULT_TEMPLATE = "news-card"
MAX_PNG_BYTES = 2 * 1024 * 1024
MAX_HTML_BYTES = 64 * 1024
# Inline images: up to 1 MB of bytes as base64 (project library images), plus the data: prefix.
MAX_ASSET_URI = 1_400_000
PNG_HEADER = b"\x89PNG\r\n\x1a\n"

_ENVIRONMENT = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)


class CheckCardMarkup(HTMLParser):
    tags = {
        "html", "head", "meta", "title", "style", "body", "article", "header", "main", "h1", "h2", "h3",
        "p", "footer", "div", "section", "span", "strong", "small", "figure", "figcaption", "img",
        "address", "aside", "nav", "ul", "ol", "li", "em", "b", "i", "br",
    }
    image_sources = {
        "{{ featured_image }}", "{{ secondary_image }}", "{{ logo }}",
        "{{ brand.logo_url }}", "{{ brand.secondary_logo_url }}",
    }
    attributes = {"lang", "charset", "name", "content", "class"}

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            values = dict(attrs)
            valid = (
                set(values) <= {"src", "alt", "class"} and len(values) == len(attrs)
                and values.get("src") in self.image_sources
            )
        else:
            valid = tag in self.tags and all(attribute in self.attributes for attribute, _ in attrs)
        if not valid:
            raise ValidationError("The trusted template includes unsupported markup.")


def checksum(data):
    value = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def catalog_source(key):
    filename = CATALOG[key][1]
    return (settings.BASE_DIR.parent / "design-templates" / filename).read_text(encoding="utf-8")


def catalog_formats(key):
    return [name for name in EDITORIAL[key]["formats"] if name in FORMATS] if key in EDITORIAL else list(FORMATS)


def validate_template_source(source):
    if len(source.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValidationError("Template exceeds the allowed size.")
    if re.search(r"url\s*\(|@import", source, flags=re.IGNORECASE):
        raise ValidationError("Template styles cannot reference external assets.")
    CheckCardMarkup().feed(source)


def render_card(source_html, *, brand_name, title, summary, source, primary_color, render_format, editorial=None,
                brand=None, layout=None):
    """Render trusted template markup. ``brand`` and ``layout`` come from ``branding.resolve_render``;
    without them the nested ``brand``/``settings``/``content`` variables mirror the flat legacy values."""
    if not re.fullmatch(r"#[\da-fA-F]{6}", primary_color):
        raise ValidationError({"primary_color": "Enter a six-digit hex color such as #282EFE."})

    is_landscape = render_format == "landscape"
    values = {
        "brand_name": clipped(brand_name, 48),
        "title": clipped(title, 90 if is_landscape else 130),
        "summary": clipped(summary, 130 if is_landscape else 250),
        "source": clipped(source, 65),
        "primary_color": primary_color,
    }
    editorial = editorial or {}
    values.update(
        language=editorial.get("language") if editorial.get("language") in {"en", "ne"}
        else ("ne" if re.search(r"[\u0900-\u097f]", title + summary) else "en"),
        render_format=render_format,
    )
    for key, limit in {
        "subtitle": 80, "category": 32, "subcategory": 32, "author": 44, "date": 24, "quote": 135,
        "speaker": 45, "value": 26, "credit": 65, "website": 35, "cta": 35, "slide": 12,
    }.items():
        values[key] = clipped(str(editorial.get(key) or ""), limit)
    for key in ("featured_image", "secondary_image", "logo"):
        asset = editorial.get(key) or ""
        if asset and ((key != "logo" and len(asset) > MAX_ASSET_URI)
                      or not re.fullmatch(r"data:image/(?:jpeg|png|webp);base64,[A-Za-z0-9+/]+={0,2}", asset)):
            raise ValidationError("Use a bounded inline raster asset.")
        values[key] = asset
    focus = editorial.get("focus", "50% 50%")
    values["focus"] = focus if re.fullmatch(r"(?:100|[0-9]{1,2})% (?:100|[0-9]{1,2})%", focus) else "50% 50%"
    values["entries"] = [
        {"label": clipped(str(entry["label"]), 34), "detail": clipped(str(entry.get("detail", "")), 54),
         "value": max(0, min(100, int(entry.get("value", 0))))}
        for entry in editorial.get("entries", [])[:4]
    ]
    values.update(nested_context(values, brand, layout))
    return _ENVIRONMENT.from_string(source_html).render(**values)


NESTED_CONTENT = [
    "source", "subtitle", "category", "subcategory", "author", "date", "quote", "speaker", "value", "credit",
    "cta", "slide", "featured_image", "secondary_image", "entries", "language", "focus",
]


def nested_context(values, brand, layout):
    """Nested ``brand``, ``settings`` and ``content`` aliases of the flat render variables."""
    from .branding import BRAND_DEFAULTS, FONT_STACKS, SETTINGS_DEFAULTS

    if brand is None:
        brand = {
            "name": values["brand_name"], "tagline": "", "logo_url": values["logo"], "secondary_logo_url": "",
            "primary_color": values["primary_color"], **{
                key: BRAND_DEFAULTS[key] for key in ("secondary_color", "background_color", "text_color")
            },
            "website": values["website"], "phone": "", "email": "", "address": "", "handles": [],
            "font_key": "inter", "font_stack": FONT_STACKS["inter"],
        }
    settings_values = {"format": values["render_format"], **SETTINGS_DEFAULTS, **(layout or {})}
    content = {"headline": values["title"], "description": values["summary"]}
    content.update({key: values[key] for key in NESTED_CONTENT})
    return {"brand": brand, "settings": settings_values, "content": content}


def clipped(value, limit):
    if len(value) <= limit:
        return value
    return value[:limit - 1].rstrip() + "…"


def fixture_payload(key=None):
    if key in EDITORIAL:
        from .template_samples import editorial_fixture

        return editorial_fixture(KIT_ROOT, EDITORIAL[key])
    path = settings.BASE_DIR.parent / "design-templates" / "news-card.fixture.json"
    sample = json.loads(path.read_text(encoding="utf-8"))
    sample.pop("primary_color")
    return sample


def capture_png(html, render_format):
    if not settings.RENDER_PNG:
        return None

    width, height = PREVIEW_FORMATS[render_format]
    request = json.dumps({"html": html, "width": width, "height": height}).encode("utf-8")
    with subprocess.Popen(
        [sys.executable, "-m", "pipeline.capture_card"],
        cwd=Path(settings.BASE_DIR),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    ) as process:
        try:
            output, _ = process.communicate(input=request, timeout=18)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise ValidationError("The isolated browser did not finish rendering.") from None

        if process.returncode != 0:
            raise ValidationError("The render worker could not produce a preview PNG.")

    header_ok = (
        24 <= len(output) <= MAX_PNG_BYTES
        and output.startswith(PNG_HEADER)
        and output[12:16] == b"IHDR"
        and unpack(">II", output[16:24]) == (width, height)
    )
    if not header_ok:
        raise ValidationError("The renderer returned an invalid or oversized PNG.")
    return output
