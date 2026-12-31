# Social Studio — Editorial HTML library v1

24 original HTML templates with embedded CSS, Django-compatible variable syntax and sample contexts. No publisher logos, internal code or photography is included. The preview artwork is an original illustrative SVG; sample statistics, notices and quotations are explicitly demonstrations, not current news. Replace them with verified content and rights-cleared images. The example renderer deliberately accepts raster data URIs only, so rasterize the demonstration SVG or use a trusted PNG before using the Django renderer.

## Start here
- Open `gallery.html` to browse the sample PNGs and individual rendered HTML demos.
- Copy `templates/` and `manifest.json` into your Django project; copy `previews/` into your template-library media directory.
- `examples/contexts.json` contains complete sample briefs. The `{{ field }}` and `{% for ... %}` placeholders are filled by the backend, not in Next.js.
- `render.py` is an integration example, not a deployed service. Install Django and Playwright, then Chromium (`pip install django playwright` and `playwright install --with-deps chromium`). Install Noto Sans Devanagari, Noto Serif Devanagari and Noto Sans on the worker through your OS package manager. Fonts are not bundled. Use the same pinned browser/font versions in all environments.
- `test-report.json` records a Chromium/Jinja2 sample-render test (all 24 templates × 3 formats); Django is not installed in the authoring environment and the Django worker has not been executed here.

## Design contract
Formats: square 1080×1080, portrait 1080×1350, story 1080×1920. Story safe-area margins are approximate and must be checked in the target platform preview. Each template has layout-specific image placements, type scale, footer, brand mark/logo, and color properties. Image-led dark layouts include a CSS fade. Templates are static graphics, not animated video; adapt to a video pipeline separately.

Brand fields: brand_name, brand_initial, logo_url (optional), brand_primary, on_primary, brand_highlight, brand_surface, brand_text, footer_text. Validate hex tokens and ensure contrast. `language` is `ne` or `en`; `image_focus` is e.g. `50% 35%`. Use native Unicode Nepali, not legacy font encodings. Prefer ≤90-character headlines, 1–2 concise summary sentences, and 2–4 short items; these are editorial budgets, not guarantees of fit. Renderer rejects overflow; send to editor for rewriting, changing format or splitting into additional cards. Do not silently truncate news. Use source_label and image_credit for display; also retain source URLs, licenses and evidence in DB.

## Existing architecture integration
Django owns template registry, project brand configuration, source provenance, brief validation, rendering, moderation and publishing. Next.js displays previews and forms, never runs arbitrary templates as trusted DOM. Render thumbnails server-side or show a sandboxed iframe with scripts disabled. Keep template source deploy-managed; if allowing author-edited templates, isolate rendering in a separate worker with strict allowlists and no network or secrets. Do not hand AI arbitrary HTML/CSS or server-side templates to execute. Ingest approved images separately with SSRF protections, byte limits, content-type validation and re-encoding; pass only trusted data URIs to the worker. No external requests during rendering.

Suggested model additions (adapt to existing models, don't duplicate): TemplateDefinition (slug, category, current_version, supported_formats, preview_key), TemplateVersion (immutable HTML/hash, schema_version, fields), ProjectTemplate (project, template, enabled, brand overrides, default format), RenderJob (project, draft, template_version, format, context snapshot, status, artifact, validation errors), SourceEvidence (draft, URL, publisher, retrieved_at, claim, image rights). Pin template version, project brand snapshot and context when approving a draft. Editing content invalidates approval. Publishing should use approved immutable artifacts and project-scoped platform accounts.

Suggested endpoints (illustrative): GET /api/templates/?category=News&project=...; POST /api/drafts/{id}/render/; GET /api/render-jobs/{id}/; POST /api/drafts/{id}/approve/; POST /api/drafts/{id}/schedule/. Reuse current authentication, tenancy, queue and posting endpoints. For a render request pass template_id, format and brief_id; resolve the project and trusted brand server-side. For a carousel render ordered slides independently at the same size and approve together.

## Routing examples
- Verified short headline with licensed photo: news-photo; without image: news-text.
- Nepali headline: nepali-headline; community achievement: community-update.
- Investigation or long-form reporting: deep-story-cover → deep-story-context → investigation → timeline or comparison → story-cta.
- Explainer: explainer-cover → explainer-steps → big-stat or bar-chart → story-cta.
- Exam notice: exam-notice; practice: daily-mcq; learning tips: study-tips.
- Fact-check only when supported by evidence: fact-check. Correction: correction; retain original post ID, reason and corrected facts.
- Story (platform format): photo-story or any compatible template with format=story. A long-form story is a narrative category, not an aspect ratio.

## Editorial safeguards
Verify claims, dates, names, direct quotes and statistics against primary sources where possible; store source URL and publish/event times separately. Do not invent visuals of actual news events. Distinguish illustrative images and genuine photographs. Preserve credits and licenses; public accessibility does not grant reposting rights. Clearly label opinion, corrections, sponsored content and AI illustrations where applicable. No publication without human review. Use official publishing APIs with the account's permissions and verify actual platform acceptance; the HTML renderer does not publish itself.

## Research links (format inspiration, not copied templates)
- BBC News social design system: https://andrewharris.tv/project_bbc-news-social-media-design-system.html
- BBC graphical storytelling automation: https://wan-ifra.org/2021/06/how-bbc-news-labs-uses-ai-powered-content-automation-to-engage-young-audiences/
- CNN off-platform branding designer portfolio: https://taylorsu.info/CNN-Off-Platform-Rebranding
- AJ Labs data graphics: https://www.aljazeera.com/news/2024/11/4/us-election-2024-how-does-the-us-measures-up-to-the-rest-of-the-world
- IDS Nepal: https://www.idsnepal.com/about
- RONB coverage: https://kathmandupost.com/art-culture/2020/02/19/here-s-how-the-popular-routine-of-nepal-banda-runs
- Herne Katha: https://hernekatha.com/
- Kantipur: https://ekantipur.com/ ; Onlinekhabar: https://www.onlinekhabar.com/ ; Setopati: https://www.setopati.com/ ; Ukeraa: https://www.ukeraa.com/
The design reference research used public websites, articles and design portfolios; a complete Instagram/Facebook post scrape and exact visual measurements were not available. The palette and CSS are original design decisions.
