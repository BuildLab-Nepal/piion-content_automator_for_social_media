"""Generate the standalone CSS and HTML from the editorial layout recipes."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CSS = (ROOT / "editorial.css").read_text()
PALETTES = {
    "paper": ("#faf8f1", "#252626", "#926c44", "#321a11"),
    "sand": ("#f2e9d8", "#2c211d", "#a4502f", "#251711"),
    "ice": ("#ecf1f5", "#182c46", "#3f7790", "#12273d"),
    "mint": ("#e7eee3", "#21312a", "#498672", "#14271d"),
    "ink": ("#152535", "#f7f4eb", "#79d3cc", "#fff8de"),
    "film": ("#171c27", "#fff5e5", "#d3a36b", "#fff1d5"),
    "archive": ("#eee8db", "#27262b", "#b7643b", "#3c2219"),
}
NE_SECTIONS = {
    "news": "समाचार र जानकारी", "in-depth-story": "गहन रिपोर्टिङ", "nepali-news": "नेपाली समाचार",
    "education": "शिक्षा", "statistics": "तथ्याङ्क", "explainers": "व्याख्या", "interviews": "कुराकानी",
    "business": "व्यापार र अर्थतन्त्र", "technology": "प्रविधि", "community": "समुदाय र जीवनशैली",
    "promotional": "उत्पादन र सेवा", "social-stories": "छोटो कथा",
}
PORTRAIT_SQUARE = ["square", "portrait"]
STORY = ["portrait", "story"]
WIDE = set("alert masthead stamp manifesto callout deadline fact number score market newswire banner cta essay district".split())
IMAGE = {
    "photo-top", "image-right", "image-left", "magazine", "cinema", "investigate", "archive", "portrait-story",
    "district", "frontpage", "dispatch", "cutout", "feature", "quote-photo", "collage", "showcase", "showcase-band", "vertical-photo",
}
VARIATIONS = {
    "story-data": ".metrics{columns:2;column-gap:3vmin;border:0;padding:0}.metric{break-inside:avoid}",
    "story-closing-cta": "main{align-content:end;border:0;border-top:2px solid var(--stroke);padding-inline:0}.cta{box-shadow:none}",
    "story-why-it-matters": "main:not(.split){grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr)}.copy{--headline:5.3vmin}.panel{padding:2vmin}",
    "story-expert": ".panel{border-top:0;border-left:3px solid var(--accent);border-bottom:0}.copy{max-width:80%}",
    "story-timeline": ".list{margin-left:11vmin}.row{grid-template-columns:8vmin minmax(0,1fr)}",
    "story-evidence": ".list{margin-top:1vmin;border-block:3px double var(--stroke)}.row:nth-child(odd){background:transparent}",
    "key-metrics": ".tiles{grid-template-columns:repeat(3,minmax(0,1fr))}.tile{border-width:0 0 .6vmin;background:var(--tint)}",
    "step-by-step": ".list{grid-template-columns:repeat(2,minmax(0,1fr))}.row{grid-template-columns:4vmin minmax(0,1fr)}",
}
COPY = """<section class="copy"><p class="kicker">{{ category or (ne_label if language == 'ne' else en_label) }}{% if subcategory %} · {{ subcategory }}{% endif %}</p>
<h1>{{ title }}</h1>{% if subtitle %}<p class="subtitle">{{ subtitle }}</p>{% endif %}
<p class="text">{{ summary }}</p></section>"""
COPY_HEAD = COPY.replace('<p class="text">{{ summary }}</p>', "")
BODY = '<p class="text">{{ summary }}</p>'
META = '{% if date or author %}<div class="meta">{% if date %}<span>{{ date }}</span>{% endif %}{% if author %}<span>{{ author }}</span>{% endif %}</div>{% endif %}'
VALUE = '{% if value %}<p class="big">{{ value }}</p>{% endif %}'
CTA = '{% if cta %}<p class="cta">{{ cta }}</p>{% endif %}'
QUOTE = """{% if quote %}<section class="panel"><p class="quotation">{{ quote }}</p>{% if speaker %}<p class="minor">{{ speaker }}</p>{% endif %}</section>{% endif %}"""
MARK = '<span class="motif"></span>'
RULE = '<span class="eyebrow"></span>'
LIST = """{% if entries %}<section class="list">{% for item in entries %}<div class="row"><span class="index">{{ '%02d' | format(loop.index) }}</span>
<p class="datum"><strong>{{ item.label }}</strong>{% if item.detail %}<small>{{ item.detail }}</small>{% endif %}</p></div>{% endfor %}</section>{% endif %}"""
METRICS = """{% if entries %}<section class="metrics">{% for item in entries %}<div class="metric bar-{{ loop.index }}">
<div class="metric-line"><strong>{{ item.label }}</strong><span>{{ item.detail }}</span></div><div class="track"></div>
</div>{% endfor %}</section>{% endif %}"""
TILES = """{% if entries %}<section class="tiles">{% for item in entries %}<div class="tile">
<strong>{{ item.label }}</strong>{% if item.detail %}<p>{{ item.detail }}</p>{% endif %}</div>{% endfor %}</section>{% endif %}"""
RING = '{% if entries and value %}<div class="ring bar-1"><strong>{{ value }}</strong></div><p class="minor">{{ entries[0].label }} · {{ entries[0].detail }}</p>{% endif %}'
METER = '{% if entries %}<div class="track bar-1"></div>{% endif %}'


SCHEMA_VERSION = 1
LOGO_POSITIONS = ("left", "center", "right")
FONT_KEYS = ("inter", "system", "serif", "rounded", "mono", "devanagari")
# Layouts whose composition is centered start with a centered brand header.
CENTERED = {"finale": "center", "vertical-notice": "center", "seal": "center"}
BRAND_FIELDS = [
    "brand.name", "brand.tagline", "brand.logo_url", "brand.secondary_logo_url", "brand.primary_color",
    "brand.secondary_color", "brand.background_color", "brand.text_color", "brand.website", "brand.phone",
    "brand.email", "brand.address", "brand.handles", "brand.font_stack",
]
# Shared brand contract (see README). Values come from the project's brand settings merged with the
# per-project template overrides; the shared HTML never contains a brand name, logo or contact detail.
BRAND_PREFIX = (
    "{% set logo_position = settings.logo_position if settings.logo_position in ['left', 'center', 'right'] else 'left' %}"
    "{% set handles = brand.handles | selectattr('handle') | list if settings.show_handles and brand.handles else [] %}"
    "{% set has_contact = settings.show_contact and (brand.website or brand.phone or brand.email or brand.address) %}"
    "{% set has_brand_footer = settings.show_footer and (has_contact or handles or (settings.show_logo and brand.secondary_logo_url)) %}"
)
# Quotes are removed from the font list because autoescaping would turn them into entities inside <style>.
BRAND_OVERRIDES = (
    "{% if brand.font_stack %}:root{--sans:{{ brand.font_stack | replace('\"', '') | replace(\"'\", '') }}}{% endif %}\n"
    "{% if settings.use_brand_colors %}:root { "
    "{% if brand.background_color %}--paper:{{ brand.background_color }};{% endif %}"
    "{% if brand.text_color %}--ink:{{ brand.text_color }};{% endif %}"
    "{% if brand.secondary_color %}--signal:{{ brand.secondary_color }};--contrast:{{ brand.secondary_color }};{% endif %}"
    "}{% endif %}"
)
BRAND_HEADER = (
    '<header class="brand logo-{{ logo_position }}"><div class="wordmark">'
    '{% if settings.show_logo %}{% if brand.logo_url %}<img class="logo" src="{{ brand.logo_url }}" alt="">'
    '{% else %}<span class="mark"></span>{% endif %}{% endif %}'
    '<div class="brand-text">{% if brand.name %}<span class="brand-name">{{ brand.name }}</span>{% endif %}'
    '{% if settings.show_tagline and brand.tagline %}<small class="tagline">{{ brand.tagline }}</small>{% endif %}</div>'
    '</div>{% if slide %}<span class="slide">{{ slide }}</span>{% endif %}</header>'
)
# Source and image credits are attribution and stay visible; the brand contact group follows the settings.
# Every optional value renders its own element only when it is non-empty, so nothing leaves a gap or separator.
BRAND_FOOTER = (
    '{% if source or credit or has_brand_footer %}<footer>'
    '{% if source or credit %}<div class="footnote">{% if source %}<span class="source">{{ source }}</span>{% endif %}'
    '{% if credit %}<span class="credit">{{ credit }}</span>{% endif %}</div>{% endif %}'
    '{% if has_brand_footer %}<div class="contact">'
    '{% if settings.show_logo and brand.secondary_logo_url %}<img class="logo secondary-logo" src="{{ brand.secondary_logo_url }}" alt="">{% endif %}'
    '{% if has_contact %}{% if brand.website %}<span class="contact-item website">{{ brand.website }}</span>{% endif %}'
    '{% if brand.phone %}<span class="contact-item phone">{{ brand.phone }}</span>{% endif %}'
    '{% if brand.email %}<span class="contact-item email">{{ brand.email }}</span>{% endif %}'
    '{% if brand.address %}<span class="contact-item address">{{ brand.address }}</span>{% endif %}{% endif %}'
    '{% for item in handles %}<span class="contact-item handle">{% if item.platform %}<small class="handle-platform">{{ item.platform }}</small>{% endif %}{{ item.handle }}</span>{% endfor %}'
    '</div>{% endif %}</footer>{% endif %}'
)


def photo(css="", image="featured_image"):
    return (f'<figure class="photo {css}">'
            + "{% if " + image + " %}<img src=\"{{ " + image + " }}\" alt=\"\">{% endif %}"
            + "</figure>")


# Distinct compositions combine only the shared brand, text, imagery and source components.
LAYOUTS = {
    "alert": ("hero", RULE + COPY + META, "main{border-left:1.1vmin solid var(--accent);padding-left:4vmin} .kicker{font-size:2.6vmin}"),
    "photo-top": ("photo-stack", photo() + COPY, ".photo{border-bottom:.7vmin solid var(--accent)}"),
    "masthead": ("serif", COPY + META, "main{border-block:3px double var(--stroke);padding-block:2vmin}.copy{--headline:7.4vmin}"),
    "image-right": ("split split-right", COPY + photo(), ".photo{border-right:1vmin solid var(--accent)}"),
    "ticker": ("headline-plus", META + COPY + RULE, "main{align-content:end}.meta{justify-content:space-between;border-block:1px solid var(--stroke);padding:1.5vmin 0}.kicker{color:#ffd191}"),
    "digest": ("headline-plus", COPY + LIST, ".row{grid-template-columns:11vmin minmax(0,1fr)}.index{font-size:3.4vmin}"),
    "magazine": ("photo-stack serif", photo() + COPY, ".photo{margin-inline:5vmin;outline:1px solid var(--stroke);outline-offset:1vmin}.copy{max-width:88%;padding-top:1vmin}"),
    "stamp": ("", MARK + COPY + META, ".motif{width:7vmin;height:7vmin}main{align-content:end}"),
    "cinema": ("bleed serif", COPY + META, ".copy{--headline:8.2vmin}.brand{border-bottom:0}"),
    "manifesto": ("serif", COPY + RULE, "main{padding-inline:5vmin;align-content:center}.copy{--headline:9vmin}.eyebrow{width:17vmin}"),
    "investigate": ("split split-right", COPY + photo("split-photo"), "main:before{content:'';position:absolute;inset:0 auto 0 -2.5vmin;border-left:2px solid var(--accent)}.photo{filter:saturate(.5)}"),
    "archive": ("split split-left serif", photo("split-photo") + '<div class="copy">' + META + COPY + '</div>', ".photo{border:1vmin solid #fffcf0;outline:1px solid var(--stroke);box-shadow:1.2vmin 1.5vmin 0 var(--tint)}"),
    "callout": ("serif", COPY_HEAD + f'<section class="panel">{BODY}</section>', ".panel{background:var(--tint);border-left:.75vmin solid var(--accent)}"),
    "findings": ("headline-plus", COPY + LIST, ".index{background:var(--ink);color:var(--paper);padding:.5em}.row{align-items:start}"),
    "ledger": ("headline-plus", COPY + LIST, ".row{grid-template-columns:7vmin minmax(0,1fr);padding-block:1.45vmin}.row:nth-child(odd){background:var(--tint)}.row .index{padding-left:1.5vmin}"),
    "bars": ("headline-plus", COPY + METRICS, ".metrics{border-left:2px solid var(--stroke);padding-left:1.5vmin}.metric{font-size:2.4vmin}"),
    "timeline": ("headline-plus", COPY + LIST, ".list{border-left:2px solid var(--accent);margin-left:.6vmin;padding-left:2vmin}.row{position:relative;border-top:0}.row:before{content:'';position:absolute;left:-2.6vmin;top:1.6vmin;background:var(--accent);width:1.15vmin;height:1.15vmin;border-radius:50%}"),
    "interview": ("", COPY + QUOTE, ".panel{border-inline:0}.quotation{--headline:5.45vmin}.panel .minor{margin-top:1vmin}"),
    "portrait-story": ("split split-left serif", photo() + COPY, ".photo{border-radius:48% 48% 0 0}.copy{--headline:5.6vmin}"),
    "horizon": ("serif", COPY + MARK, "main{align-content:end;padding-bottom:5vmin}.motif{position:absolute;inset:1vmin 1vmin auto auto;width:18vmin;height:5vmin;transform:skew(-27deg);border-width:0 0 .6vmin}"),
    "finale": ("serif", RULE + COPY, "main{align-content:end;text-align:center}.copy{margin:auto;max-width:86%}.text,.eyebrow{margin:auto}"),
    "references": ("headline-plus", COPY + LIST, ".row{border-top-style:dotted;grid-template-columns:9vmin minmax(0,1fr)}.index{font-family:monospace}"),
    "cta": ("", COPY + CTA, "main{padding:4vmin;border:1px solid var(--stroke);align-content:center}.cta{box-shadow:.6vmin .6vmin 0 var(--accent)}"),
    "image-left": ("split split-left", photo() + COPY, ".photo{border-bottom:1vmin solid var(--accent)}"),
    "district": ("photo-stack", photo() + COPY, "main{grid-template-columns:minmax(0,1fr);grid-template-rows:auto minmax(0,1fr)}.photo{grid-row:2}.copy{grid-row:1;--headline:5vmin}"),
    "frontpage": ("photo-stack serif", photo() + COPY, ".photo{filter:grayscale(1);border-block:1px solid var(--stroke)}.copy{--headline:6.2vmin}"),
    "pinboard": ("", MARK + COPY + META, "main{padding:4vmin;background:var(--tint);border-top:1.5vmin solid var(--accent)}.motif{transform:none;width:3vmin;height:3vmin}"),
    "notice": ("", COPY + META, "main{outline:1px solid var(--stroke);outline-offset:-1.7vmin;border:1px solid var(--stroke);padding:5vmin}.copy{--headline:6vmin}"),
    "essay": ("serif", COPY + META, "main{padding-left:8vmin;border-left:3px double var(--stroke)}.copy{--headline:7.4vmin}"),
    "deadline": ("", VALUE + COPY + META, "main{grid-template-columns:minmax(0,1fr);align-content:end}.big{font-size:10vmin;border-bottom:.5vmin solid var(--accent);padding-bottom:1vmin}"),
    "ticket": ("", COPY + META + CTA, "main{background:var(--tint);padding:5vmin}.meta{border-top:2px dashed var(--stroke);padding-top:2vmin}"),
    "steps": ("headline-plus", COPY + LIST, ".list{gap:1.2vmin}.row{border-top:0;background:var(--tint);padding:.9vmin 1.4vmin}.index{font-size:2.7vmin}"),
    "quiz": ("headline-plus", COPY + TILES, ".tile{border:1px solid var(--stroke);border-left:.65vmin solid var(--accent)}.tile p{font-size:2.3vmin}"),
    "briefing": ("headline-plus", COPY + LIST, ".row{border-top-style:dashed}.index{border:1px solid var(--stroke);text-align:center}"),
    "fact": ("serif", RULE + COPY_HEAD + '<section class="panel">' + BODY + "</section>", ".panel{border:0;background:var(--tint)}.copy{--headline:7.2vmin}"),
    "score": ("", '<div class="panel">' + VALUE + COPY + "</div>" + META, ".panel{background:var(--tint);border-top:.85vmin solid var(--accent)}.big{font-size:8vmin;margin-bottom:1.4vmin}"),
    "shelf": ("headline-plus", COPY + LIST, ".row{padding:.95vmin 1vmin;border-left:.55vmin solid var(--accent)}.row:nth-child(even){background:var(--tint)}"),
    "number": ("", VALUE + COPY, ".big{font-size:17vmin}.copy{--headline:5.6vmin}"),
    "versus": ("headline-plus", COPY + TILES, ".tile{min-height:12vmin;background:transparent;border:1px solid var(--stroke);border-top:.75vmin solid var(--accent);font-size:3vmin}.tiles{gap:1.8vmin}"),
    "meter": ("", VALUE + METER + COPY, ".track{height:3.3vmin}.big{font-size:15vmin}.copy{--headline:5.4vmin}"),
    "ranking": ("headline-plus", COPY + LIST, ".row{grid-template-columns:10vmin minmax(0,1fr)}.index{text-align:center;font-size:3vmin;border-right:1px solid var(--stroke)}"),
    "matrix": ("headline-plus", COPY + TILES, ".tile{border:1px solid var(--stroke);background:transparent}.tile strong{font-size:3.7vmin}.tile p{color:var(--accent-ink);font-size:2.2vmin}"),
    "donut": ("", RING + COPY, "main{justify-items:start}.copy{--headline:5.6vmin}.ring{margin-bottom:1vmin}"),
    "question": ("", COPY_HEAD + "<section class=\"panel\">" + BODY + "</section>", ".copy{--headline:7.3vmin}.panel{background:var(--ink);color:var(--paper);border:0}"),
    "mechanism": ("headline-plus", COPY + TILES, ".tiles{border-top:2px solid var(--stroke);padding-top:1.3vmin}.tile{font-size:2.6vmin;border-top:0;border-inline-start:.6vmin solid var(--accent)}"),
    "verdict": ("headline-plus", COPY + LIST, "main{border-top:.8vmin solid var(--accent);padding-top:2.5vmin}.row{grid-template-columns:6vmin minmax(0,1fr);background:var(--tint);padding-inline:1vmin}"),
    "quote-photo": ("split split-left", photo() + '<section class="copy">' + COPY + QUOTE + "</section>", ".photo{border-radius:50% 50% 2vmin 2vmin}.panel{border:0;padding:0}.quotation{font-size:4.2vmin}html[lang=ne] .quotation{font-size:3.6vmin}"),
    "blockquote": ("serif", QUOTE + COPY, ".panel{border:0;border-left:.7vmin solid var(--accent);padding:2vmin 0 2vmin 3vmin}.copy{--headline:4.7vmin}"),
    "opinion": ("serif", COPY + QUOTE, ".panel{border:0;background:var(--tint)}.quotation{font-size:4.1vmin}"),
    "market": ("headline-plus", COPY + METRICS, ".metrics{font:750 2.2vmin/1.4 monospace;border-block:1px solid var(--stroke);padding:1vmin}.track{height:.65vmin}"),
    "newswire": ("", META + COPY, "main{border-top:.65vmin solid var(--ink);padding-top:2vmin}.meta{font-family:monospace;color:var(--accent-ink)}"),
    "analysis": ("headline-plus serif", COPY + LIST, ".copy{border-bottom:.78vmin solid var(--accent);padding-bottom:2vmin}.index{font-style:italic}"),
    "cutout": ("split split-right", COPY + photo("split-photo"), ".photo{clip-path:polygon(8% 0,100% 0,100% 86%,83% 100%,0 100%,0 14%);background:var(--tint)}.photo img{object-fit:contain}"),
    "dispatch": ("photo-stack", photo() + COPY, ".photo{outline:1px solid var(--stroke);outline-offset:-1vmin}.kicker{letter-spacing:.17em}"),
    "feature": ("split split-right", COPY + photo("split-photo"), ".photo{border:1.1vmin solid var(--tint);outline:1px solid var(--stroke)}"),
    "blueprint": ("headline-plus", MARK + COPY + TILES, "main{padding:3vmin;align-content:center;background:repeating-linear-gradient(0deg,transparent,transparent 2vmin,#fff2 2.1vmin),repeating-linear-gradient(90deg,transparent,transparent 2vmin,#fff2 2.1vmin)}.motif{width:6vmin;height:6vmin}"),
    "seal": ("", MARK + COPY + VALUE, ".motif{border-radius:50%;border-style:double;transform:none;width:12vmin;height:12vmin}.big{font-size:8vmin}"),
    "event": ("", VALUE + COPY + META, "main{padding-left:3vmin;border-left:1.05vmin solid var(--accent)}.meta{background:var(--tint);padding:.8em}.big{font-size:9vmin}"),
    "burst": ("", COPY + MARK + META, "main{align-content:center;background:radial-gradient(ellipse at 100% 100%,var(--tint),transparent 55%)}.motif{position:absolute;right:3vmin;bottom:5vmin;transform:rotate(30deg);border-width:0 1.2vmin 1.2vmin 0}"),
    "collage": ("photo-stack serif", '<div class="diptych">' + photo() + photo("secondary", "secondary_image") + "</div>" + COPY, ".diptych{display:grid;grid-template-columns:1.5fr 1fr;gap:1.2vmin;height:100%}.secondary{align-self:end;height:83%}"),
    "showcase": ("photo-stack", photo() + COPY + CTA, ".photo{border-radius:35% 35% 0 0;background:var(--tint)}.photo img{object-fit:contain}main{grid-template-rows:minmax(0,1fr) auto auto}"),
    "benefit": ("headline-plus", COPY + TILES + CTA, ".tile{border:0;border-left:1vmin solid var(--accent);background:var(--tint)}"),
    "banner": ("", COPY + CTA, "main{border-block:2vmin solid var(--accent);padding-block:2vmin}.copy{--headline:7.6vmin}"),
    "testimonial": ("serif", COPY + QUOTE, "main{padding:4vmin;border:3px double var(--stroke)}.panel{border:0;padding:0}.quotation{font-size:4.8vmin}"),
    "showcase-band": ("photo-stack", photo() + COPY, ".photo{margin-inline:calc(-1 * var(--edge));border-block:1vmin solid var(--accent)}"),
    "vertical-news": ("", META + RULE + COPY, "main{align-content:center;border-left:.75vmin solid var(--accent);padding-left:3vmin}.copy{--headline:8vmin}"),
    "vertical-photo": ("bleed serif", COPY + META, "main{align-content:end}.copy{--headline:8.4vmin}"),
    "vertical-notice": ("", MARK + COPY + VALUE + META, "main{text-align:center;justify-items:center}.motif{transform:none}.text{margin:auto}.big{font-size:9vmin}"),
    "vertical-cta": ("", COPY + CTA, "main{align-content:end;padding-bottom:9vmin}.copy{--headline:8.8vmin}.cta{padding-inline:2.4vmin}"),
}


def compile_template(section, key, name, layout, palette):
    classes, contents, custom_css = LAYOUTS[layout]
    paper, ink, signal, contrast = PALETTES[palette]
    main_classes = " ".join(value for value in classes.split() if value not in {"hero", "bleed", "serif"})
    card_classes = " ".join(value for value in classes.split() if value in {"bleed", "serif"})
    hero = photo("full") if layout in {"cinema", "vertical-photo"} else ""
    # The source stays standalone. CSS is embedded once per reviewed HTML file.
    prefix = f'{{% set en_label = {json.dumps(name)} %}}{{% set ne_label = {json.dumps(NE_SECTIONS[section], ensure_ascii=False)} %}}'
    variants = """
    {% for item in entries %}.bar-{{ loop.index }} { --value: {{ item.value }}%; }{% endfor %}
    @media (max-height: 700px) { .card { --edge: 5vmin; } .copy { --headline: 6.2vmin; } }
    .dense main { gap: 1.65vmin; }
    .dense h1 { font-size: calc(var(--headline) * .74); }
    .dense .copy { gap: 1.15vmin; }
    .dense .text { font-size: 2.48vmin; }
    .dense .quotation { font-size: 3.65vmin; }
    .dense .big { font-size: 8.7vmin; }
    .dense .row { padding-block: .55vmin; }
    .dense .tile { padding: 1.1vmin; }
    .dense .panel { padding: 1.9vmin; }
    .dense .ring { width: 20vmin; }
    .dense .ring strong { font-size: 4.8vmin; }
    .dense .cta { font-size: 2.4vmin; padding: .65em 1em; }
"""
    colors = ":root{--paper:%s;--ink:%s;--signal:%s;--contrast:%s;--brand:{{ brand.primary_color or '%s' }};--focus:{{ focus }}}" % (
        paper, ink, signal, contrast, signal)
    return f"""<!doctype html>
{prefix}{BRAND_PREFIX}
<html lang="{{{{ language }}}}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{{{ title }}}}</title>
<style>
{colors}
{CSS}
{BRAND_OVERRIDES}
{custom_css}
{VARIATIONS.get(key, "")}
{variants}
</style></head>
<body><article class="card {card_classes} {{{{ render_format }}}}-format{{% if title|length > 82 or summary|length > 174 %}} dense{{% endif %}}">
{hero}
{BRAND_HEADER}
<main class="{main_classes}">{contents}</main>
{BRAND_FOOTER}
</article></body></html>
"""


def editable_properties(formats, default_format, logo_position="left"):
    """Customization controls a project may override; the shared file never changes."""
    return [
        {"key": "settings.logo_position", "type": "enum", "default": logo_position,
         "options": list(LOGO_POSITIONS), "label": "Logo placement"},
        {"key": "settings.show_logo", "type": "boolean", "default": True, "label": "Show logo"},
        {"key": "settings.show_tagline", "type": "boolean", "default": True, "label": "Show tagline"},
        {"key": "settings.show_footer", "type": "boolean", "default": True, "label": "Show brand footer"},
        {"key": "settings.show_contact", "type": "boolean", "default": True, "label": "Show contact details"},
        {"key": "settings.show_handles", "type": "boolean", "default": False, "label": "Show social handles"},
        {"key": "settings.use_brand_colors", "type": "boolean", "default": False,
         "label": "Use brand background, text and secondary colors"},
        {"key": "settings.format", "type": "enum", "default": default_format, "options": list(formats), "label": "Format"},
        {"key": "brand.name", "type": "text", "default": None, "label": "Brand name"},
        {"key": "brand.primary_color", "type": "color", "default": None, "label": "Primary color"},
        {"key": "brand.secondary_color", "type": "color", "default": None, "label": "Secondary color"},
        {"key": "brand.background_color", "type": "color", "default": None, "label": "Background color"},
        {"key": "brand.text_color", "type": "color", "default": None, "label": "Text color"},
        {"key": "brand.font_key", "type": "font", "default": None, "options": list(FONT_KEYS), "label": "Typography"},
    ]


LEGACY = [
    {"id": "news-card", "name": "News & updates", "html": "news-card.html", "logo_position": "left"},
    {"id": "tip-card", "name": "Educational tips", "html": "tip-card.html", "logo_position": "left"},
    {"id": "insight-card", "name": "Statistics & insights", "html": "insight-card.html", "logo_position": "left"},
]
LEGACY_FORMATS = ["square", "portrait", "landscape"]


def write_legacy_manifest():
    templates = [{
        "id": item["id"], "name": item["name"], "html": item["html"], "formats": LEGACY_FORMATS,
        "default_format": "square", "fields": ["title", "summary", "source"], "brand_fields": BRAND_FIELDS,
        "editable_properties": editable_properties(LEGACY_FORMATS, "square", item["logo_position"]),
    } for item in LEGACY]
    manifest = {"editable_properties_schema_version": SCHEMA_VERSION, "templates": templates}
    (ROOT.parent / "legacy-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")


def main():
    entries = []
    slide = 0
    for line in (ROOT / "recipes.txt").read_text().splitlines():
        if line.startswith("["):
            section, category, citations = line[1:-1].split("|")
            folder = ROOT / "templates" / section
            folder.mkdir(exist_ok=True)
            continue
        if not line.strip():
            continue
        key, name, layout, palette, title, note = line.split("|")
        formats = STORY if section == "social-stories" else [*PORTRAIT_SQUARE, *(["landscape"] if layout in WIDE else [])]
        default = "story" if section == "social-stories" else "square"
        if section == "in-depth-story":
            slide += 1
        path = folder / f"{key}.html"
        path.write_text(compile_template(section, key, name, layout, palette), encoding="utf-8")
        fields = ["title", "summary", "source", "category", "subcategory", "subtitle", "credit", "language", "slide"]
        if layout in IMAGE:
            fields += ["featured_image", "focus"]
        if layout == "collage":
            fields += ["secondary_image"]
        source = LAYOUTS[layout][1]
        if "entries" in source:
            fields.append("entries")
        fields += [field for field in ("quote", "speaker", "value", "cta", "date", "author") if field in source]
        entries.append({
            "id": key, "name": name, "category": category, "category_id": section,
            "description": note, "html": path.relative_to(ROOT).as_posix(), "formats": formats,
            "default_format": default, "languages": ["en", "ne"], "layout": layout,
            "fields": fields, "sample_title": title, "preview": f"previews/{key}.png",
            "reference": citations.split(","), **({"slide": slide} if section == "in-depth-story" else {}),
            "brand_fields": BRAND_FIELDS,
            "editable_properties": editable_properties(formats, default, CENTERED.get(layout, "left")),
        })
    manifest = {"editable_properties_schema_version": SCHEMA_VERSION, "formats": {"square": [1080, 1080], "portrait": [1080, 1350], "landscape": [1200, 627], "story": [1080, 1920]}, "templates": entries}
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    write_legacy_manifest()


if __name__ == "__main__":
    main()
