# Social Studio editorial collection

77 original HTML/CSS layouts in 12 categories. The collection includes 15 coordinated documentary, investigative, and explanatory frames. [Browse rendered previews](gallery.html) or open **Templates** in Social Studio to search, filter, customize a layout with the active project's branding, and activate it.

## Files

| Location | Contents |
| --- | --- |
| [templates/](templates/) | Standalone Jinja HTML with complete inline CSS, organized by editorial category |
| [manifest.json](manifest.json), [../legacy-manifest.json](../legacy-manifest.json) | Stable keys, `editable_properties`, editorial purpose, layout fields, formats, languages, carousel order, and research pointers |
| [previews/](previews/) | Chromium PNGs for all 77 layouts and the three original Studio templates. They were rendered before the brand contract; refresh them with `--browser --write`. |
| [samples/](samples/) | Fictional English and Nepali context, plus local JPEG illustrations |
| [reference-kit/](reference-kit/) | Supplied 24-layout kit preserved as design reference with its original examples and renderer |
| [RESEARCH.md](RESEARCH.md) | Editorial evidence, public research URLs, and design decisions |
| [test-report.json](test-report.json) | Results from the rendering matrix |

## Template contract

Social Studio renders every template with one sandboxed Jinja environment (autoescape, `StrictUndefined`) in `backend/pipeline/rendering.py`. Gallery previews, the template editor, pipeline drafts, final HTML, PNG export and publishing assets all use that renderer with the same resolved context. Every key below must be present, and an unset optional value is `""`.

| Variable | Contents |
| --- | --- |
| `brand.name`, `brand.tagline` | Project brand name and optional tagline |
| `brand.logo_url`, `brand.secondary_logo_url` | Inline `data:image/...` URIs (PNG, JPEG or WebP), or `""` |
| `brand.primary_color`, `brand.secondary_color`, `brand.background_color`, `brand.text_color` | `#RRGGBB` values, or `""` |
| `brand.website`, `brand.phone`, `brand.email`, `brand.address` | Contact details, or `""` |
| `brand.handles` | List of `{platform, handle}`. Both keys are required, and an entry with an empty handle is skipped. |
| `brand.font_stack`, `brand.font_key` | A local CSS font-family list (no `url()`) and its key: `inter`, `system`, `serif`, `rounded`, `mono` or `devanagari` |
| `settings.format` | Selected format |
| `settings.logo_position` | `left`, `center` or `right`. Other values fall back to `left`. |
| `settings.show_logo`, `show_tagline`, `show_footer`, `show_contact`, `show_handles`, `use_brand_colors` | Booleans |
| Content (flat) | `title`, `summary`, `source`, `subtitle`, `category`, `subcategory`, `author`, `date`, `quote`, `speaker`, `value`, `credit`, `cta`, `slide`, `featured_image`, `secondary_image`, `focus`, `entries`, `language`, `render_format`. `content.*` aliases the same values. |

Templates never contain a brand name, logo, contact detail or brand color. The verifier rejects literal brand names, email addresses, URLs, phone numbers, embedded images and the legacy flat brand variables (`brand_name`, `primary_color`, `logo`, `website`). The backend still passes those flat values for historical template snapshots.

How templates use the contract:

- **Header.** `<header class="brand logo-{left|center|right}">` shows the logo when `show_logo` is true and `brand.logo_url` is set. If there is no logo, a small accent mark takes its place. The brand name follows, then the tagline when `show_tagline` is true and a tagline exists.
- **Footer.** The source and image credit are attribution and always stay. The brand contact group renders only when `show_footer` is true and has something to show. Within it, the secondary logo, website, phone, email and address (when `show_contact` is true) and handles (when `show_handles` is true) each render only when they are non-empty. Separators come from CSS (`.contact-item + .contact-item:before`), so a missing value leaves no element, gap or stray separator. With no source, no credit and no contact data, there is no `<footer>` at all.
- **Colors.** `--brand` is always `brand.primary_color` and falls back to the layout palette if it is empty. Each layout keeps its own design palette (paper, ink and signal). When `use_brand_colors` is true, non-empty `background_color`, `text_color` and `secondary_color` replace the paper, ink and secondary accent. Full-bleed photo layouts keep light text over the photo so it stays legible.
- **Typography.** A non-empty `brand.font_stack` replaces the sans-serif stack through `--sans`. Quotes are removed from the list because autoescaping would turn them into entities inside `<style>`. Serif headline layouts keep their serif face.
- **Markup.** Only the allowlisted tags and `lang`, `charset`, `name`, `content` and `class` attributes are permitted, with no inline `style`, scripts, `url(` or `@import`. `<img src>` must be exactly `{{ featured_image }}`, `{{ secondary_image }}`, `{{ logo }}`, `{{ brand.logo_url }}` or `{{ brand.secondary_logo_url }}`. Each template is at most 64 KB.

### Customization and overrides

Each entry in [manifest.json](manifest.json), and in [../legacy-manifest.json](../legacy-manifest.json) for `news-card`, `tip-card` and `insight-card`, declares `editable_properties`: a list of `{key, type, default, options?, label}`. The type is `boolean`, `color`, `enum`, `text` or `font`. Both files carry `"editable_properties_schema_version": 1`. The properties are logo placement (a layout's default, with `center` for centered compositions), the six visibility and color toggles, format (the template's own formats, defaulting to `default_format`), and brand name, the four colors and font key. A `null` default means the project's brand setting applies.

Users never modify these shared files. The backend stores each project's brand profile and per-template overrides in the database, scoped by project ID. At render time it resolves the context in this order: manifest defaults, then project brand, then template overrides. It then renders the unchanged shared HTML. Approved and scheduled revisions keep their rendered snapshot, so a later brand or template change does not alter them.

The current editor and version registry use square 1080 × 1080, portrait 1080 × 1350, and the existing 1200 × 627 landscape size, according to each layout’s manifest. The four story layouts also ship 1080 × 1920 story-size renders in the offline collection and are selectable as portrait in Studio. Keep all 15 in-depth slides at the same selected size for a carousel.

Headline and supporting text use the existing renderer’s limits. Square and portrait take up to 130 headline characters and 250 summary characters. Landscape takes up to 90 and 130 respectively. Longer copy invokes a denser typographic scale within those limits. The typography uses local fonts. On another render host, install Noto Sans Devanagari and Noto Serif Devanagari to improve layout consistency. macOS system Devanagari fonts supplied the native fallback in the render check.

The preview photos were generated with built-in ImageGen and are labeled illustrative. The abbreviated news copy, quotes, and figures are fictional samples. Supply rights-cleared, locally approved raster data for real content.

- [Valley illustration](samples/editorial-valley.jpg). The prompt called for a fictional Nepal mid-hills landscape at blue hour, with terraced slopes, riverside stone houses, mist, warm lights, a distant figure, and space on either side for cropping.
- [Portrait illustration](samples/editorial-portrait.jpg). The prompt called for a fictional Nepali bookshop owner standing in a doorway, with warm natural light, centered hands and face, and subdued shadows.

## Regenerate and verify

Edit [recipes.txt](recipes.txt), the shared [editorial.css](editorial.css) or the brand header and footer snippets in [build_collection.py](build_collection.py). Then rebuild the 77 HTML files, `manifest.json` and `../legacy-manifest.json` from the repository root. Do not hand-edit generated templates. The three legacy cards are maintained by hand with the same header and footer markup.

```sh
python3 design-templates/social-studio-kit/build_collection.py
backend/.venv/bin/python -I design-templates/social-studio-kit/verify_collection.py
```

The default verification needs no Django or browser. For every kit template and legacy card, it checks the source allowlist, size, absence of hardcoded brand values and use of the nested contract, and validates both manifests. It then renders each template with sandboxed Jinja for these cases:

- Empty optional fields: no footer, contact, tagline or logo elements, and no empty elements.
- Every field filled: every value appears, and an empty handle is skipped.
- Partial contact details.
- All three logo placements, and normalization of an unknown placement.
- Each visibility toggle.
- Brand colors.
- Font stack escaping.
- HTML escaping of brand text.
- Isolation between two brands (biiQuiz and BuildLab).
- Nepali text.

Add `--browser` (with `SOCIAL_STUDIO_CHROMIUM_CHANNEL=chrome`) to render filled, empty, centered-with-brand-colors and Nepali cases in every declared format. This uses the backend's offline Chromium worker and checks overflow, dimensions and PNG capture. Add `--write` as well to save previews and refresh `test-report.json` and `gallery.html`.
