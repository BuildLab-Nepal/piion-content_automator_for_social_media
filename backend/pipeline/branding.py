"""Project branding and per-template customization, resolved into one render context.

Every render of a shared template (gallery, editor, drafts, validation, PNG export) goes through
``resolve_render`` so the same brand, settings and sample/draft content produce the same HTML.
Shared template files are never modified; project-specific values live in ``BrandProfile`` and
``TemplateCustomization`` and are merged at render time.
"""

import base64
import hashlib
import re
from functools import lru_cache
from struct import unpack

from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from rest_framework.exceptions import ValidationError

from .models import BrandAsset, BrandProfile, TemplateCustomization, TemplateVersion
from .rendering import (
    CATALOG, DEFAULT_COLOR, EDITORIAL, LEGACY, catalog_formats, catalog_source, fixture_payload, render_card,
    validate_template_source,
)


COLOR = re.compile(r"#[0-9a-fA-F]{6}")
WEBSITE = re.compile(r"(?:https?://)?[A-Za-z0-9](?:[A-Za-z0-9-]{0,62}\.)+[A-Za-z]{2,24}(?::\d{2,5})?(?:/[^\s<>\"'`]*)?")
PHONE = re.compile(r"\+?[0-9][0-9 ().-]{2,30}")
HANDLE = re.compile(r"@?([A-Za-z0-9_.-]{1,60})")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
HANDLE_PLATFORMS = ["facebook", "instagram", "linkedin", "x", "tiktok", "youtube"]
LOGO_SLOTS = {"primary": "primary_logo", "secondary": "secondary_logo"}
MAX_LOGO_SIDE = 2000
LOGO_MIME = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}
MAX_ASSET_BYTES = 1024 * 1024
MAX_ASSET_SIDE = 4000
MAX_ASSETS = 60
# Image slots a template can show, by the editorial field it fills.
IMAGE_PROPERTIES = {
    "featured_image": {"key": "settings.featured_asset", "type": "image", "default": None, "label": "Main image"},
    "secondary_image": {"key": "settings.secondary_asset", "type": "image", "default": None, "label": "Second image"},
}
IMAGE_TARGETS = {prop["key"]: field for field, prop in IMAGE_PROPERTIES.items()}

# Fixed local font stacks: templates forbid url() and @import, so only installed fonts are used.
# Quote-free (templates strip quote characters) and still valid CSS family lists.
FONT_STACKS = {
    "inter": "Inter, Manrope, Noto Sans Devanagari, Devanagari Sangam MN, system-ui, sans-serif",
    "system": "system-ui, -apple-system, Segoe UI, Roboto, Noto Sans Devanagari, sans-serif",
    "serif": "Georgia, Noto Serif, Noto Serif Devanagari, Times New Roman, serif",
    "rounded": "SF Pro Rounded, Nunito, Varela Round, Arial Rounded MT Bold, system-ui, sans-serif",
    "mono": "SF Mono, Menlo, Consolas, Liberation Mono, monospace",
    "devanagari": "Noto Sans Devanagari, Devanagari Sangam MN, Kohinoor Devanagari, Mukta, sans-serif",
}
BRAND_DEFAULTS = {
    "tagline": "", "secondary_color": "#111827", "background_color": "#FFFFFF", "text_color": "#111827",
    "website": "", "phone": "", "email": "", "address": "", "font_key": "inter",
}
# Fallback only for a setting a template does not declare; the manifests' editable_properties
# defaults are the source of truth (see manifest_settings_defaults below).
FALLBACK_SETTINGS = {
    "logo_position": "left", "show_logo": True, "show_tagline": True, "show_footer": True,
    "show_contact": True, "show_handles": False, "use_brand_colors": False,
}


def manifest_settings_defaults():
    reference = (LEGACY.get("news-card") or {}).get("editable_properties") or []
    declared = {
        prop["key"].removeprefix("settings."): prop["default"]
        for prop in reference
        if isinstance(prop, dict) and str(prop.get("key", "")).startswith("settings.")
        and prop.get("default") is not None and prop["key"] != "settings.format"
    }
    return {**FALLBACK_SETTINGS, **declared}


SETTINGS_DEFAULTS = manifest_settings_defaults()
# Render-time clipping so long brand values never overflow a card.
BRAND_LIMITS = {"name": 48, "tagline": 80, "website": 40, "phone": 32, "email": 60, "address": 90}
TEXT_LIMITS = {"brand.name": 120, "brand.tagline": 120, "brand.website": 200, "brand.phone": 32,
               "brand.email": 254, "brand.address": 200}
CONTENT_KEYS = {
    "content.headline": "title", "content.description": "summary", "content.source": "source",
    "content.subtitle": "subtitle", "content.category": "category", "content.subcategory": "subcategory",
    "content.author": "author", "content.date": "date", "content.quote": "quote", "content.speaker": "speaker",
    "content.value": "value", "content.credit": "credit", "content.cta": "cta",
}
PROPERTY_TYPES = {"boolean", "color", "enum", "text", "font", "image"}


# ---------------------------------------------------------------------------- brand values

def clean_text(value):
    return CONTROL.sub("", value).strip()


def check_website(value):
    if value and not WEBSITE.fullmatch(value):
        raise ValidationError("Enter a website such as example.org or https://example.org/page.")
    return value


def check_phone(value):
    if value and not PHONE.fullmatch(value):
        raise ValidationError("Enter a phone number using digits, spaces, +, (, ), . or -.")
    return value


def check_email(value):
    if value:
        try:
            validate_email(value)
        except DjangoValidationError:
            raise ValidationError("Enter a valid email address.") from None
    return value


FIELD_CHECKS = {"website": check_website, "phone": check_phone, "email": check_email}


def default_primary(workspace):
    color = TemplateVersion.objects.filter(template__workspace=workspace).order_by("-created_at", "-pk").values_list(
        "primary_color", flat=True,
    ).first()
    return color if color and COLOR.fullmatch(color) else DEFAULT_COLOR


def profile_for(workspace):
    return BrandProfile.objects.filter(workspace=workspace).first()


def unsaved_profile(workspace, fallback_color=None):
    """Defaults shown before a project saves its brand; never written on read."""
    return BrandProfile(
        workspace=workspace, name=workspace.name,
        primary_color=fallback_color or default_primary(workspace),
        social_handles={}, **{key: value for key, value in BRAND_DEFAULTS.items()},
    )


def logo_data_uri(profile, slot):
    data = getattr(profile, LOGO_SLOTS[slot])
    mime = getattr(profile, f"{LOGO_SLOTS[slot]}_mime")
    if not data or mime not in LOGO_MIME.values():
        return ""
    return f"data:{mime};base64,{base64.b64encode(bytes(data)).decode('ascii')}"


def logo_digest(profile, slot):
    data = getattr(profile, LOGO_SLOTS[slot])
    return hashlib.sha256(bytes(data)).hexdigest() if data else None


def uri_digest(uri):
    if not uri:
        return None
    return hashlib.sha256(base64.b64decode(uri.partition(",")[2])).hexdigest()


def handles_list(handles):
    return [
        {"platform": platform, "handle": handles[platform]}
        for platform in HANDLE_PLATFORMS if isinstance(handles.get(platform), str) and handles[platform]
    ]


def brand_values(profile):
    """The nested ``brand`` render context for a profile (saved or unsaved), logos inline."""
    return {
        "name": profile.name, "tagline": profile.tagline,
        "logo_url": logo_data_uri(profile, "primary"), "secondary_logo_url": logo_data_uri(profile, "secondary"),
        "primary_color": profile.primary_color, "secondary_color": profile.secondary_color,
        "background_color": profile.background_color, "text_color": profile.text_color,
        "website": profile.website, "phone": profile.phone, "email": profile.email, "address": profile.address,
        "handles": handles_list(profile.social_handles or {}),
        "font_key": profile.font_key if profile.font_key in FONT_STACKS else "inter",
    }


# ---------------------------------------------------------------------------- logo uploads

def sniff_image(data):
    """Return (kind, width, height) for PNG, JPEG or WebP bytes, judged by content only."""
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR" and len(data) >= 33:
        if not data.endswith(b"IEND\xaeB`\x82"):
            raise ValidationError("The PNG file is incomplete.")
        return ("png", *unpack(">II", data[16:24]))
    if data.startswith(b"\xff\xd8\xff"):
        if not data.rstrip(b"\x00").endswith(b"\xff\xd9"):
            raise ValidationError("The JPEG file is incomplete.")
        index = 2
        while index + 4 <= len(data):
            if data[index] != 0xFF:
                break
            marker = data[index + 1]
            if marker == 0xFF:
                index += 1
                continue
            if marker in {0xD8, 0x01} or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            (length,) = unpack(">H", data[index + 2:index + 4])
            if marker in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                if index + 9 > len(data):
                    break
                height, width = unpack(">HH", data[index + 5:index + 9])
                return "jpeg", width, height
            if length < 2:
                break
            index += 2 + length
        raise ValidationError("The JPEG file has no readable image size.")
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        (riff_size,) = unpack("<I", data[4:8])
        if riff_size + 8 > len(data) + 1:
            raise ValidationError("The WebP file is incomplete.")
        chunk = data[12:16]
        if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            return "webp", unpack("<H", data[26:28])[0] & 0x3FFF, unpack("<H", data[28:30])[0] & 0x3FFF
        if chunk == b"VP8L" and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            return "webp", (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
        if chunk == b"VP8X":
            return "webp", int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        raise ValidationError("The WebP file has no readable image size.")
    raise ValidationError("Upload a PNG, JPEG or WebP image. SVG and other files are not accepted.")


def validate_logo(upload):
    if upload is None:
        raise ValidationError({"file": "Attach the logo as the multipart field 'file'."})
    # Multipart middleware and the streaming upload handler bound the request.
    data = upload.read()
    try:
        kind, width, height = sniff_image(data)
    except ValidationError as error:
        raise ValidationError({"file": error.detail}) from None
    if not (0 < width <= MAX_LOGO_SIDE and 0 < height <= MAX_LOGO_SIDE):
        raise ValidationError({"file": "Logos must be at most 2000 × 2000 pixels."})
    return data, LOGO_MIME[kind], width, height


def validate_asset(upload):
    if upload is None:
        raise ValidationError({"file": "Attach the image as the multipart field 'file'."})
    if upload.size > MAX_ASSET_BYTES:
        raise ValidationError({"file": "Images must be 1 MB or smaller."})
    data = upload.read(MAX_ASSET_BYTES + 1)
    if len(data) > MAX_ASSET_BYTES:
        raise ValidationError({"file": "Images must be 1 MB or smaller."})
    try:
        kind, width, height = sniff_image(data)
    except ValidationError as error:
        raise ValidationError({"file": error.detail}) from None
    if not (0 < width <= MAX_ASSET_SIDE and 0 < height <= MAX_ASSET_SIDE):
        raise ValidationError({"file": "Images must be at most 4000 × 4000 pixels."})
    return data, LOGO_MIME[kind], width, height


def asset_data_uri(asset):
    return f"data:{asset.mime};base64,{base64.b64encode(bytes(asset.data)).decode('ascii')}"


def check_assets(workspace, overrides):
    """Image properties may only point at this workspace's own assets."""
    errors = {}
    for name, value in overrides.items():
        if name in IMAGE_TARGETS and value is not None and not BrandAsset.objects.filter(
            workspace=workspace, pk=value,
        ).exists():
            errors[name] = "Choose an image from this project's library."
    if errors:
        raise ValidationError({"overrides": errors})


# ---------------------------------------------------------------------------- editable properties

def default_properties(key):
    """Used only when neither manifest declares properties for a key: the legacy reference set."""
    reference = (LEGACY.get("news-card") or {}).get("editable_properties")
    if reference:
        return [dict(prop) for prop in reference if isinstance(prop, dict)]
    entry = EDITORIAL.get(key, {})
    formats = catalog_formats(key)
    default_format = entry.get("default_format", "square")
    return [
        {"key": "settings.format", "type": "enum", "options": formats,
         "default": default_format if default_format in formats else formats[0]},
        {"key": "settings.logo_position", "type": "enum", "options": ["left", "center", "right"], "default": "left"},
        {"key": "settings.show_logo", "type": "boolean", "default": True},
        {"key": "settings.show_tagline", "type": "boolean", "default": True},
        {"key": "settings.show_footer", "type": "boolean", "default": True},
        {"key": "settings.show_contact", "type": "boolean", "default": True},
        {"key": "settings.show_handles", "type": "boolean", "default": False},
        {"key": "settings.use_brand_colors", "type": "boolean", "default": False},
        {"key": "brand.primary_color", "type": "color", "default": None},
        {"key": "brand.secondary_color", "type": "color", "default": None},
        {"key": "brand.background_color", "type": "color", "default": None},
        {"key": "brand.text_color", "type": "color", "default": None},
        {"key": "brand.font_key", "type": "font", "options": list(FONT_STACKS), "default": None},
    ]


def editable_properties(key):
    declared = (EDITORIAL.get(key) or LEGACY.get(key) or {}).get("editable_properties")
    properties = declared if isinstance(declared, list) and declared else default_properties(key)
    result = []
    for prop in properties:
        if not isinstance(prop, dict) or prop.get("type") not in PROPERTY_TYPES or not isinstance(prop.get("key"), str):
            continue
        prop = dict(prop)
        if prop["key"] == "settings.format":
            prop["options"] = [value for value in prop.get("options") or catalog_formats(key) if value in catalog_formats(key)]
        if prop["type"] == "font":
            prop["options"] = [value for value in prop.get("options") or FONT_STACKS if value in FONT_STACKS]
        result.append(prop)
    fields = (EDITORIAL.get(key) or {}).get("fields") or []
    declared_keys = {prop["key"] for prop in result}
    for field, prop in IMAGE_PROPERTIES.items():
        if field in fields and prop["key"] not in declared_keys:
            result.append(dict(prop))
    return result


def check_property(prop, value):
    kind = prop["type"]
    if kind == "boolean":
        if not isinstance(value, bool):
            raise ValidationError("Use true or false.")
        return value
    if kind == "image":
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValidationError("Choose an image from the project's library.")
        return value
    if not isinstance(value, str):
        raise ValidationError("Use a text value.")
    if kind == "color":
        if not COLOR.fullmatch(value):
            raise ValidationError("Enter a six-digit hex color such as #282EFE.")
        return value.upper()
    if kind in {"enum", "font"}:
        if value not in (prop.get("options") or []):
            raise ValidationError("Choose one of the listed options.")
        return value
    value = clean_text(value)
    limit = TEXT_LIMITS.get(prop["key"], min(int(prop.get("max_length") or 120), 300))
    if len(value) > limit:
        raise ValidationError(f"Ensure this value has at most {limit} characters.")
    field = prop["key"].removeprefix("brand.")
    if prop["key"].startswith("brand.") and field in FIELD_CHECKS:
        FIELD_CHECKS[field](value)
    if prop["key"] == "brand.name" and not value:
        raise ValidationError("The brand name cannot be empty.")
    return value


def validate_overrides(key, overrides, *, allow_content=False):
    """Validate customization values against the template's editable properties. Null removes a value."""
    if not isinstance(overrides, dict):
        raise ValidationError({"overrides": "Send an object of property keys and values."})
    properties = {prop["key"]: prop for prop in editable_properties(key)}
    if allow_content:
        for content_key in CONTENT_KEYS:
            properties.setdefault(content_key, {"key": content_key, "type": "text", "max_length": 300})
    errors, clean = {}, {}
    for name, value in overrides.items():
        prop = properties.get(name)
        if prop is None or name.startswith("brand.logo") or name.startswith("brand.secondary_logo") or (
            name.startswith("content.") and not allow_content
        ) or name.split(".")[0] not in {"brand", "settings", "content"}:
            errors[name] = "This property is not editable for this template."
            continue
        if value is None:
            continue
        try:
            clean[name] = check_property(prop, value)
        except ValidationError as error:
            errors[name] = error.detail[0] if isinstance(error.detail, list) else error.detail
    if errors:
        raise ValidationError({"overrides": errors})
    return clean


def saved_overrides(workspace, key):
    return TemplateCustomization.objects.filter(workspace=workspace, template_key=key).values_list(
        "overrides", flat=True,
    ).first()


def saved_customizations(workspace):
    return dict(TemplateCustomization.objects.filter(workspace=workspace).values_list("template_key", "overrides"))


# ---------------------------------------------------------------------------- resolver

@lru_cache(maxsize=256)
def checked_source(source_html):
    validate_template_source(source_html)
    return True


def sample_content(key):
    sample = fixture_payload(key)
    sample.pop("brand_name", None)
    return sample


def resolve_render(workspace, template_key, *, overrides=None, content=None, render_format=None,
                   source_html=None, fallback_color=None, template_version_id=None, saved=None):
    """Render a template for a workspace with its brand, saved customization and optional unsaved overrides.

    ``content`` is ``{"title", "summary", "source", "editorial"?}``; ``None`` uses the sample fixture.
    ``source_html`` renders a stored TemplateVersion with the same context. Returns ``(html, render_config)``.
    """
    if template_key not in CATALOG:
        raise ValidationError({"template_key": "Choose a template from the catalog."})
    if saved is None:
        saved = saved_overrides(workspace, template_key) or {}
    try:
        saved = validate_overrides(template_key, saved)
    except ValidationError:
        # A stored value that the template no longer declares is ignored rather than breaking renders.
        properties = {prop["key"] for prop in editable_properties(template_key)}
        saved = {name: value for name, value in saved.items() if name in properties}
        saved = validate_overrides(template_key, saved)
    unsaved = validate_overrides(template_key, overrides or {}, allow_content=True)
    # In an unsaved preview, null means "drop the saved value" (e.g. the user just removed an image).
    dropped = {name for name, value in (overrides or {}).items() if value is None}
    merged = {name: value for name, value in {**saved, **unsaved}.items() if name not in dropped}
    properties = editable_properties(template_key)

    profile = profile_for(workspace)
    brand = brand_values(profile or unsaved_profile(workspace, fallback_color))
    layout = dict(SETTINGS_DEFAULTS)
    for prop in properties:
        if prop["key"].startswith("settings.") and prop.get("default") is not None:
            layout[prop["key"].removeprefix("settings.")] = prop["default"]
    for name, value in merged.items():
        group, _, field = name.partition(".")
        if group == "settings":
            layout[field] = value
        elif group == "brand":
            brand[field] = value

    formats = catalog_formats(template_key)
    chosen = render_format or layout.get("format")
    if chosen not in formats:
        chosen = EDITORIAL.get(template_key, {}).get("default_format", formats[0])
        chosen = chosen if chosen in formats else formats[0]
    layout["format"] = chosen

    if not layout["show_logo"]:
        brand.update(logo_url="", secondary_logo_url="")
    if not layout["show_contact"]:
        brand.update(website="", phone="", email="", address="")
    if not layout["show_handles"]:
        brand["handles"] = []
    if not layout["show_tagline"]:
        brand["tagline"] = ""
    brand["font_stack"] = FONT_STACKS.get(brand["font_key"], FONT_STACKS["inter"])
    for field, limit in BRAND_LIMITS.items():
        if len(brand[field]) > limit:
            brand[field] = brand[field][:limit - 1].rstrip() + "…"

    payload = sample_content(template_key) if content is None else {
        "title": content.get("title", ""), "summary": content.get("summary", ""),
        "source": content.get("source", ""), "editorial": dict(content.get("editorial") or {}),
    }
    editorial = dict(payload.get("editorial") or {})
    for name, value in merged.items():
        if name in CONTENT_KEYS:
            target = CONTENT_KEYS[name]
            if target in {"title", "summary", "source"}:
                payload[target] = value
            else:
                editorial[target] = value
    editorial["website"] = brand["website"]
    editorial["logo"] = brand["logo_url"]
    image_digests = {}
    chosen_images = {name: value for name, value in merged.items() if name in IMAGE_TARGETS}
    if chosen_images:
        assets = {asset.pk: asset for asset in BrandAsset.objects.filter(workspace=workspace, pk__in=chosen_images.values())}
        for name, asset_id in chosen_images.items():
            asset = assets.get(asset_id)
            if asset is None:
                continue  # A deleted image falls back to the template's own image.
            editorial[IMAGE_TARGETS[name]] = asset_data_uri(asset)
            image_digests[name.removeprefix("settings.")] = asset.sha256
            if IMAGE_TARGETS[name] == "featured_image" and content is None:
                editorial.pop("credit", None)

    source = source_html if source_html is not None else catalog_source(template_key)
    checked_source(source)
    html = render_card(
        source, brand_name=brand["name"], title=payload["title"], summary=payload["summary"],
        source=payload["source"], primary_color=brand["primary_color"], render_format=chosen,
        editorial=editorial, brand=brand, layout=layout,
    )
    config = {
        "template_key": template_key,
        "template_version_id": template_version_id,
        "format": chosen,
        "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
        "brand_profile_saved": profile is not None,
        "brand": {
            **{name: value for name, value in brand.items() if name not in {"logo_url", "secondary_logo_url"}},
            "logo_sha256": uri_digest(brand["logo_url"]),
            "secondary_logo_sha256": uri_digest(brand["secondary_logo_url"]),
        },
        "settings": layout,
        "images_sha256": image_digests,
        "overrides": merged,
    }
    return html, config
