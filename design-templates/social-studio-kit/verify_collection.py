"""Validate the shipped templates against the brand customization contract.

Default (no Django, no browser):
    backend/.venv/bin/python -I design-templates/social-studio-kit/verify_collection.py

It checks every kit template and the three legacy cards for hardcoded brand values, the trusted
markup allowlist, the 64 KB limit and the manifests, then renders each one with the sandboxed
Jinja settings used by the backend (autoescape, StrictUndefined) across empty, filled, logo
placement, color and escaping cases.

Optional Chromium layout pass (uses the backend's offline capture worker):
    SOCIAL_STUDIO_CHROMIUM_CHANNEL=chrome backend/.venv/bin/python -I \
        design-templates/social-studio-kit/verify_collection.py --browser [keys...]
Add --write to save PNG previews and refresh test-report.json and gallery.html.
"""

import argparse
import base64
import hashlib
import json
import re
import sys
from collections import Counter
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from struct import unpack

from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT.parent
sys.path.insert(0, str(ROOT.parents[1] / "backend"))

from pipeline.template_samples import editorial_fixture  # noqa: E402  (plain module, no Django)

MAX_HTML_BYTES = 64 * 1024
MAX_PNG_BYTES = 2 * 1024 * 1024
PNG_HEADER = b"\x89PNG\r\n\x1a\n"
PREVIEW_FORMATS = {"square": (1080, 1080), "portrait": (1080, 1350), "landscape": (1200, 627), "story": (1080, 1920)}
TEMPLATE_SOURCES = {"{{ featured_image }}", "{{ secondary_image }}", "{{ logo }}",
                    "{{ brand.logo_url }}", "{{ brand.secondary_logo_url }}"}
ENVIRONMENT = SandboxedEnvironment(autoescape=True, undefined=StrictUndefined)

# Brand values that must never appear in shared HTML (they come from project settings instead).
HARDCODED = [
    (re.compile(r"biiquiz|buildlab|field journal", re.I), "brand name"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"), "email address"),
    (re.compile(r"https?://|www\.", re.I), "web address"),
    (re.compile(r"\+?\d[\d ()-]{7,}\d"), "phone number"),
    (re.compile(r"#282efe", re.I), "biiQuiz brand color"),
    (re.compile(r"data:image/", re.I), "embedded logo"),
]
# Legacy flat brand variables replaced by the nested brand.* contract.
LEGACY_BRAND_VARS = re.compile(r"(?<![\w.])(brand_name|primary_color|logo|website)(?![\w])")
REQUIRED_REFERENCES = [
    "brand.name", "brand.tagline", "brand.logo_url", "brand.secondary_logo_url", "brand.primary_color",
    "brand.secondary_color", "brand.background_color", "brand.text_color", "brand.website", "brand.phone",
    "brand.email", "brand.address", "brand.handles", "brand.font_stack", "settings.logo_position",
    "settings.show_logo", "settings.show_tagline", "settings.show_footer", "settings.show_contact",
    "settings.show_handles", "settings.use_brand_colors",
]
REQUIRED_PROPERTIES = {
    "settings.logo_position": "enum", "settings.show_logo": "boolean", "settings.show_tagline": "boolean",
    "settings.show_footer": "boolean", "settings.show_contact": "boolean", "settings.show_handles": "boolean",
    "settings.use_brand_colors": "boolean", "settings.format": "enum", "brand.name": "text",
    "brand.primary_color": "color", "brand.secondary_color": "color", "brand.background_color": "color",
    "brand.text_color": "color", "brand.font_key": "font",
}
FONT_KEYS = ["inter", "system", "serif", "rounded", "mono", "devanagari"]
# 1x1 PNGs used as fake logos.
PIXEL = "data:image/png;base64," + base64.b64encode(bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d4944415478da63f8cfc0f01f0005000201a5ddc2a40000000049454e44ae426082")).decode()
EMPTY_ELEMENT = re.compile(r"<(span|div|footer|small|section|p|strong)(?: class=\"([^\"]*)\")?>\s*</\1>")
DECORATIVE_EMPTY = {"mark", "motif", "eyebrow", "track", "track bar-1"}


class CheckCardMarkup(HTMLParser):
    """Copy of backend/pipeline/rendering.py's allowlist, with the brand logo sources."""

    tags = {
        "html", "head", "meta", "title", "style", "body", "article", "header", "main", "h1", "h2",
        "p", "footer", "div", "section", "span", "strong", "small", "figure", "figcaption", "img",
    }
    attributes = {"lang", "charset", "name", "content", "class"}

    def __init__(self, rendered=False):
        super().__init__()
        self.rendered = rendered

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            values = dict(attrs)
            src = values.get("src") or ""
            allowed = src.startswith("data:image/") if self.rendered else src in TEMPLATE_SOURCES
            valid = set(values) <= {"src", "alt", "class"} and len(values) == len(attrs) and allowed
        else:
            valid = tag in self.tags and all(attribute in self.attributes for attribute, _ in attrs)
        if not valid:
            raise ValueError(f"unsupported markup <{tag} {attrs}>")


def validate_source(source):
    if len(source.encode("utf-8")) > MAX_HTML_BYTES:
        raise ValueError("template exceeds 64 KB")
    if re.search(r"url\s*\(|@import", source, flags=re.I):
        raise ValueError("style references an external asset")
    if re.search(r"<script|\son\w+\s*=|style\s*=", source, flags=re.I):
        raise ValueError("script, event handler or inline style attribute")
    CheckCardMarkup().feed(source)


def hardcoded_values(source):
    found = []
    # Only literal text outside Jinja expressions can carry a fixed brand value.
    literal = re.sub(r"{{.*?}}|{%.*?%}", "", source, flags=re.S)
    for pattern, label in HARDCODED:
        found += [f"{label}: {match}" for match in pattern.findall(literal)]
    for block in re.findall(r"{{.*?}}|{%.*?%}", source, flags=re.S):
        found += [f"legacy flat variable: {name}" for name in LEGACY_BRAND_VARS.findall(block)]
    return found


def brand_values(filled, name="Northwind Lab"):
    if not filled:
        return {
            "name": name, "tagline": "", "logo_url": "", "secondary_logo_url": "", "primary_color": "#9B4831",
            "secondary_color": "", "background_color": "", "text_color": "", "website": "", "phone": "",
            "email": "", "address": "", "handles": [], "font_stack": "", "font_key": "",
        }
    return {
        "name": name, "tagline": "Learn something every day", "logo_url": PIXEL, "secondary_logo_url": PIXEL,
        "primary_color": "#9B4831", "secondary_color": "#1F6F5C", "background_color": "#FBF6EA",
        "text_color": "#1A1A2E", "website": "northwind.example", "phone": "+1 555 0100",
        "email": "hello@northwind.example", "address": "12 Harbour Road",
        "handles": [{"platform": "facebook", "handle": "@northwind"}, {"platform": "x", "handle": "@nwlab"},
                    {"platform": "tiktok", "handle": ""}],
        "font_stack": "\"Noto Sans\", Inter, system-ui, sans-serif", "font_key": "inter",
    }


def settings_values(fmt, **overrides):
    values = {"format": fmt, "logo_position": "left", "show_logo": True, "show_tagline": True,
              "show_footer": True, "show_contact": True, "show_handles": True, "use_brand_colors": False}
    values.update(overrides)
    return values


def build_context(entry, *, fmt, language="en", filled=True, source=True, brand=None, settings=None):
    """Mirror of the backend render context: flat legacy values plus brand, settings and content."""
    flat = {
        "title": "An update", "summary": "See the latest information.", "source": "Editorial demo",
        "subtitle": "", "category": "", "subcategory": "", "author": "", "date": "", "quote": "", "speaker": "",
        "value": "", "credit": "", "cta": "", "slide": "", "featured_image": "", "secondary_image": "",
        "focus": "50% 50%", "entries": [], "language": language, "render_format": fmt,
    }
    if entry is not None:
        payload = editorial_fixture(ROOT, entry, language)
        flat.update(title=payload["title"], summary=payload["summary"], source=payload["source"])
        for key, value in payload["editorial"].items():
            if key in flat:
                flat[key] = value
        flat["entries"] = [{"label": item["label"], "detail": item.get("detail", ""), "value": item.get("value", 0)}
                           for item in flat["entries"]]
    if not source:
        flat.update(source="", credit="")
    brand = brand or brand_values(filled)
    context = dict(flat)
    context.update(
        brand=brand, settings=settings or settings_values(fmt), content=dict(flat),
        brand_name=brand["name"], primary_color=brand["primary_color"], logo=brand["logo_url"],
        website=brand["website"],
    )
    return context


def render(source, context):
    return ENVIRONMENT.from_string(source).render(**context)


def check_rendered(html):
    CheckCardMarkup(rendered=True).feed(html)
    for tag, classes in EMPTY_ELEMENT.findall(html):
        if classes not in DECORATIVE_EMPTY:
            raise ValueError(f"empty <{tag} class={classes!r}> left in output")
    if "&#34;" in html.split("</style>")[0] or "&#39;" in html.split("</style>")[0]:
        raise ValueError("escaped quote inside <style>")


def contract_checks(key, entry, source):
    """Return a list of failure strings for one template."""
    failures = []
    fmt = entry["default_format"] if entry else "square"

    def case(name, test):
        try:
            test()
        except Exception as error:  # noqa: BLE001 - report every failing case
            failures.append(f"{name}: {error}")

    def expect(condition, message):
        if not condition:
            raise ValueError(message)

    case("source", lambda: validate_source(source))
    found = hardcoded_values(source)
    if found:
        failures.append("hardcoded: " + "; ".join(sorted(set(found))))
    missing = [ref for ref in REQUIRED_REFERENCES if ref not in source]
    if missing:
        failures.append("missing brand references: " + ", ".join(missing))

    def empty():
        html = render(source, build_context(entry, fmt=fmt, filled=False, source=False))
        check_rendered(html)
        for marker in ("<footer", 'class="contact', 'class="tagline', 'class="logo', "@northwind"):
            expect(marker not in html, f"{marker} rendered with empty optional fields")
        expect("Northwind Lab" in html, "brand name missing")

    def empty_with_source():
        html = render(source, build_context(entry, fmt=fmt, filled=False))
        check_rendered(html)
        expect('class="contact' not in html, "contact group rendered without contact details")

    def filled():
        brand = brand_values(True)
        html = render(source, build_context(entry, fmt=fmt))
        check_rendered(html)
        for value in ("Northwind Lab", brand["tagline"], brand["website"], brand["phone"], brand["email"],
                      brand["address"], "@northwind", "@nwlab", "#9B4831"):
            expect(escape(value) in html, f"{value!r} missing")
        expect(html.count(f'src="{PIXEL}"') >= 2, "primary and secondary logo missing")
        expect(html.count('class="contact-item') == 6, "unexpected contact item count (empty handle must be skipped)")
        expect("--sans:Noto Sans, Inter" in html, "brand font stack not applied")
        expect("#FBF6EA" not in html, "brand background applied while use_brand_colors is off")

    def partial():
        brand = brand_values(False)
        brand["phone"] = "+1 555 0100"
        html = render(source, build_context(entry, fmt=fmt, brand=brand))
        check_rendered(html)
        expect(html.count('class="contact-item') == 1, "only the phone should render")
        expect("contact-item website" not in html and "contact-item email" not in html, "empty contact rendered")

    def positions():
        for position in ("left", "center", "right"):
            html = render(source, build_context(entry, fmt=fmt, settings=settings_values(fmt, logo_position=position)))
            expect(f'class="brand logo-{position}"' in html, f"logo-{position} class missing")
        html = render(source, build_context(entry, fmt=fmt, settings=settings_values(fmt, logo_position="x\" onload")))
        expect('class="brand logo-left"' in html, "unknown logo position not normalized")

    def toggles():
        html = render(source, build_context(entry, fmt=fmt, settings=settings_values(
            fmt, show_logo=False, show_tagline=False, show_footer=False, show_handles=False)))
        check_rendered(html)
        for marker in ('class="logo', 'class="tagline', 'class="contact', "@northwind"):
            expect(marker not in html, f"{marker} rendered while disabled")
        html = render(source, build_context(entry, fmt=fmt, settings=settings_values(fmt, show_contact=False)))
        expect("northwind.example" not in html and "@northwind" in html, "show_contact must hide only contact details")

    def colors():
        html = render(source, build_context(entry, fmt=fmt, settings=settings_values(fmt, use_brand_colors=True)))
        for value in ("--paper:#FBF6EA", "--ink:#1A1A2E", "--signal:#1F6F5C"):
            expect(value in html, f"{value} missing with use_brand_colors")

    def escaping():
        brand = brand_values(True, name="<script>alert(1)</script>")
        brand["website"] = "<img src=x onerror=alert(1)>"
        html = render(source, build_context(entry, fmt=fmt, brand=brand))
        expect("<script" not in html and "<img src=x" not in html, "user brand text was not escaped")
        check_rendered(html)

    def isolation():
        first = render(source, build_context(entry, fmt=fmt, brand=brand_values(True, name="biiQuiz")))
        second = render(source, build_context(entry, fmt=fmt, brand=brand_values(True, name="BuildLab")))
        expect("biiQuiz" in first and "BuildLab" not in first, "first brand render leaked")
        expect("BuildLab" in second and "biiQuiz" not in second, "second brand render leaked")

    def nepali():
        if entry is not None:
            check_rendered(render(source, build_context(entry, fmt=fmt, language="ne")))

    for name, test in [("empty", empty), ("empty+source", empty_with_source), ("filled", filled),
                       ("partial contact", partial), ("logo positions", positions), ("toggles", toggles),
                       ("brand colors", colors), ("escaping", escaping), ("isolation", isolation),
                       ("nepali", nepali)]:
        case(name, test)
    return failures


def manifest_checks(manifest, legacy):
    failures = []
    for label, data in (("manifest.json", manifest), ("legacy-manifest.json", legacy)):
        if data.get("editable_properties_schema_version") != 1:
            failures.append(f"{label}: editable_properties_schema_version must be 1")
        for entry in data["templates"]:
            properties = {item["key"]: item for item in entry.get("editable_properties", [])}
            for key, kind in REQUIRED_PROPERTIES.items():
                item = properties.get(key)
                if not item or item["type"] != kind or "default" not in item or not item.get("label"):
                    failures.append(f"{label} {entry['id']}: {key} missing or malformed")
            fmt = properties.get("settings.format", {})
            if fmt.get("options") != entry["formats"] or fmt.get("default") != entry["default_format"]:
                failures.append(f"{label} {entry['id']}: settings.format does not match formats")
            if properties.get("settings.logo_position", {}).get("options") != ["left", "center", "right"]:
                failures.append(f"{label} {entry['id']}: logo_position options")
            if properties.get("brand.font_key", {}).get("options") != FONT_KEYS:
                failures.append(f"{label} {entry['id']}: font options")
            if properties.get("settings.use_brand_colors", {}).get("default") is not False:
                failures.append(f"{label} {entry['id']}: use_brand_colors must default to false")
    ids = [entry["id"] for entry in legacy["templates"]]
    if ids != ["news-card", "tip-card", "insight-card"]:
        failures.append(f"legacy-manifest.json ids {ids}")
    return failures


def catalog():
    manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
    legacy = json.loads((TEMPLATES / "legacy-manifest.json").read_text(encoding="utf-8"))
    items = {entry["id"]: (None, TEMPLATES / entry["html"]) for entry in legacy["templates"]}
    items.update({entry["id"]: (entry, ROOT / entry["html"]) for entry in manifest["templates"]})
    return manifest, legacy, items


# ---------------------------------------------------------------- optional Chromium pass

MEASURE = """() => {
  const rect = (e) => e.getBoundingClientRect();
  const foot = document.querySelector("footer");
  const limit = foot ? rect(foot).top : innerHeight;
  const content = [...document.querySelectorAll("main .copy,main .text,main .panel,main .list,main .metrics,main .tile,main .big,main .cta,main .ring,main .photo,footer,.brand")];
  const bad = [];
  if (document.documentElement.scrollWidth > innerWidth + 1) bad.push("document width");
  for (const el of content) {
    const box = rect(el);
    const isFrame = el.tagName === "FOOTER" || el.classList.contains("brand");
    if ((!isFrame && box.bottom > limit + 2) || box.top < 0 || box.left < -1 || box.right > innerWidth + 1 || box.bottom > innerHeight + 1) bad.push(el.className + el.tagName + " position");
    if (el.scrollWidth > el.clientWidth + 2 && !el.classList.contains("photo")) bad.push(el.className + " width");
  }
  for (const img of document.images) {
    if (!img.complete || !img.naturalWidth) bad.push("unloaded raster");
  }
  return [...new Set(bad)];
}"""


def browser_pass(items, keys, write):
    from pipeline.capture_card import isolated_browser, load_card, open_card, snapshot

    failures, checked = [], 0
    with isolated_browser() as browser:
        for index, key in enumerate(keys, start=1):
            entry, path = items[key]
            source = path.read_text(encoding="utf-8")
            formats = entry["formats"] if entry else ["square", "portrait", "landscape"]
            for fmt in formats:
                width, height = PREVIEW_FORMATS[fmt]
                with open_card(browser, width, height) as context:
                    page = context.new_page()
                    cases = [("filled", build_context(entry, fmt=fmt)),
                             ("empty", build_context(entry, fmt=fmt, filled=False, source=False)),
                             ("centered", build_context(entry, fmt=fmt, settings=settings_values(fmt, logo_position="center", use_brand_colors=True)))]
                    if entry:
                        cases.append(("nepali", build_context(entry, fmt=fmt, language="ne")))
                    for name, values in cases:
                        try:
                            load_card(page, render(source, values))
                            errors = page.evaluate(MEASURE)
                            if errors:
                                raise ValueError(", ".join(errors))
                            if name == "filled":
                                png = snapshot(page)
                                if not png.startswith(PNG_HEADER) or unpack(">II", png[16:24]) != (width, height) or len(png) > MAX_PNG_BYTES:
                                    raise ValueError("unexpected or oversized PNG")
                                if write and entry and fmt == entry["default_format"]:
                                    (ROOT / "previews" / f"{key}.png").write_bytes(png)
                            checked += 1
                        except Exception as error:  # noqa: BLE001
                            failures.append({"key": key, "format": fmt, "case": name, "failure": str(error)})
            if index % 10 == 0:
                print(f"Browser-checked {index} templates, {len(failures)} failed cases", flush=True)
    return checked, failures


def write_gallery(manifest):
    sections = {}
    for entry in manifest["templates"]:
        sections.setdefault(entry["category"], []).append(
            f'<figure><img loading="lazy" src="{entry["preview"]}" alt=""><figcaption><strong>{escape(entry["name"])}</strong>'
            f'<p>{escape(entry["description"])}</p><small>{" · ".join(entry["formats"])}</small></figcaption></figure>'
        )
    body = "\n".join(f'<section><h2>{escape(name)}</h2><div class="grid">{"".join(cards)}</div></section>'
                     for name, cards in sections.items())
    (ROOT / "gallery.html").write_text(f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Social Studio editorial collection</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;padding:clamp(1rem,4vw,4rem);background:#f4f3ee;color:#222;font:1rem/1.45 system-ui}}
h1,h2{{font-family:Georgia,serif}}h1{{font-size:clamp(2rem,4vw,4rem);margin:.3em 0}}
section{{padding-top:2rem}}section h2{{border-bottom:1px solid #c7c2b9;padding-bottom:.4rem}}
.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,14rem),1fr));gap:1rem}}
figure{{margin:0;background:#fff;border:1px solid #dedad0}}img{{display:block;width:100%;height:14rem;object-fit:contain;background:#e5e1d9}}
figcaption{{padding:.85rem}}p{{margin:.5em 0}}small{{color:#525453}}
</style>
<header><h1>Editorial template collection</h1><p>Social Studio · {len(manifest["templates"])} original templates · Chromium sample renders</p></header>
<main>{body}</main></html>
""", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", action="store_true", help="Also run the Chromium layout pass.")
    parser.add_argument("--write", action="store_true", help="With --browser: save previews and the test report.")
    parser.add_argument("keys", nargs="*", help="Check only these template keys.")
    args = parser.parse_args()
    manifest, legacy, items = catalog()
    keys = args.keys or list(items)
    contract, hashes = {}, {}
    for key in keys:
        entry, path = items[key]
        source = path.read_text(encoding="utf-8")
        hashes[key] = hashlib.sha256(source.encode()).hexdigest()
        problems = contract_checks(key, entry, source)
        if problems:
            contract[key] = problems
    manifest_problems = manifest_checks(manifest, legacy)
    report = {
        "templates": len(hashes), "distinct_html": len(set(hashes.values())),
        "contract_failures": contract, "manifest_failures": manifest_problems,
        "editorial_categories": dict(Counter(entry["category"] for entry in manifest["templates"])),
        "checks": ["source allowlist and 64 KB", "no hardcoded brand/contact values", "nested brand contract",
                   "empty optional fields leave no elements", "filled fields all render", "logo placement classes",
                   "toggles", "brand colors", "font stack", "escaping", "brand isolation", "English and Nepali",
                   "editable_properties manifests"],
    }
    if args.browser:
        checked, failures = browser_pass(items, keys, args.write)
        report.update(browser_cases=checked, browser_failures=failures)
        if args.write and not args.keys:
            (ROOT / "test-report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
            write_gallery(manifest)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    failed = contract or manifest_problems or report.get("browser_failures") or len(set(hashes.values())) != len(hashes)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
