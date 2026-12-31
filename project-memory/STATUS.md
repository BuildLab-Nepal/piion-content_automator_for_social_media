# Social Studio checkpoint

Updated 2026-12-13.

## Scope and decisions

- Product requirements come from [plan.md](../plan.md) and the user. The attached source PDF supplies technical background. [IMPLEMENTATION.md](../IMPLEMENTATION.md) explains how the intended system fits together.
- Each application project is an isolated workspace. A paper is an uploaded source PDF with page-referenced provenance. GitHub creation, installation and repository linking are outside the current work.
- The first runtime iteration uses a Next.js UI, Django API, a local development database, fixture content, human approval and mock Facebook/LinkedIn delivery. PostgreSQL, background processing services, and live Composio authorization belong to later milestones.
- Keep real publication separate from the development flow. Treat RSS, papers and HTML as input data and retain provenance.

## Iteration 1

The acceptance path is create or open a workspace, add a fixture feed or upload a paper, generate a draft, submit it, approve its exact revision, schedule two mock deliveries and verify their statuses independently.

| Work item | Status |
| --- | --- |
| Figma core UI and architecture | Five core screens and two FigJam diagrams verified in the earlier design pass. |
| Figma management expansion | Overview, Projects, Add project, Project setup, Sources & papers, Add source and Source checks were written. Figma reported its Starter MCP limit before the additional frames and management prototype wiring. |
| Runtime API and UI | The Django and Next.js vertical slice is implemented. Project setup, RSS fixtures, PDF page extraction, caption editing, HTML previews, review, scheduling and mock results run locally. |
| Agent setup | Four role definitions are installed under `.codex/agents/` and mirrored in `env/agents/`. Claude Code role wrappers under `.claude/agents/` use the same definitions and project files. TOML and wrapper references were checked locally. |

### Verified

- `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline` passed both Django test cases. The migration check found no missing migrations.
- The API smoke script ran through the Next.js proxy. It uploaded a synthetic PDF, retained page provenance, returned a draft for changes, rejected stale approval and duplicate-scheduled no extra jobs. The mock dispatcher returned independent Facebook and LinkedIn results.
- A browser session created a project, loaded the RSS fixture, generated and reviewed a draft, and scheduled both destinations. Publishing was checked at desktop width and a real 390px viewport.
- `npm run build` from `frontend/` passed. Local start and verification commands are in [README.md](../README.md).

### Remaining runtime work

Development uses an isolated SQLite database, a local demo identity, synchronous bounded intake, deterministic draft text, and an escaped HTML preview. Adding an arbitrary feed currently registers it without network collection. Paper excerpts and page references are stored, with original PDF storage still pending. The current revision counter enforces review but does not store an immutable history. Live feeds, production membership and authorization, model-backed generation, Chromium PNG assets, Celery dispatch, and Composio publishing are planned increments.

## Iteration 2

Three reviewed HTML layouts can be registered per workspace, versioned, previewed, validated and activated. New draft and review events retain their revision snapshot, template version, exact content, and prior review decision. Optional Chromium rendering is local-demo-only. The browser runs with its Chromium sandbox, offline context, blocked network routing and JavaScript disabled. PNG and HTML are served by workspace-scoped preview endpoints.

- Verified a real 1080 × 1080 PNG with `python3 scripts/smoke_test.py --png` against an isolated local API. The smoke also verified PDF provenance, rejected a stale approval, and confirmed two deduplicated scheduled delivery jobs. A separate data migration check verified an existing approval and its HTML survived.
- The local demo was migrated with its data backed up under ignored `output/demo/`. biiQuiz contains a validated News & updates version and PNG sample.
- Eight Django tests passed, including request size and demo host boundary regressions. The Next.js production build and migration check passed.
- The pre-fix source audit found two low-severity issues in forwarded Host validation and upload limits. The current code enforces both boundaries and requires an exact revision in schedule requests. The rerun of `pip-audit` found no known vulnerabilities after upgrading Django REST Framework to 3.18.3. `npm audit --omit=dev` reported zero known vulnerabilities. Django's deployment check still recommends HSTS subdomains and preload, which require a confirmed domain policy.

## Iteration 3

Acceptance check: with demo authentication disabled, sign in with Django sessions and verify that an editor can submit a fixture revision, a reviewer can decide that exact revision, the owner can schedule it, and a nonmember cannot list the workspace or retrieve its previews. Verify CSRF protection and membership removal. Run the existing local demo flow as a regression check.

- Existing workspace owners retain their access. The new `workspace_member` command grants or revokes editor and reviewer roles for existing Django accounts. Editors prepare and submit drafts. Reviewers decide the submitted revision. Owners can perform both roles, schedule approved revisions, and manage LinkedIn. Both review decisions require an explicit revision.
- `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline -v 2` passed 11 tests, including the session flow with demo authentication disabled. It verified stale approval, CSRF, reviewer attribution, cross-workspace preview denial, membership revocation, and owner scheduling. The existing LinkedIn test used a mocked provider.
- `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py makemigrations --check --dry-run` found no missing migrations. `npm run build` from `frontend/` passed.
- `python3 scripts/smoke_test.py --api http://127.0.0.1:3765/api --templates` passed through an isolated Next.js proxy with a disposable SQLite database and PNG capture disabled. Headless Chrome also verified account sign-in and sign-out, editor intake and submission, reviewer approval at 390 px, and owner mock scheduling through the studio. The browser check used loopback HTTP. Deployment HTTPS routing and the existing local demo database were outside this verification.

Next action: run `rg -n 'capture_png|draft_art|RENDER_PNG' backend/pipeline backend/studio` and trace the synchronous PNG callers before designing the background render job. The next acceptance check is a bounded worker that renders each requested revision, retries a recoverable failure, and keeps an obsolete result from becoming the current preview.

## Multi-project automation acceptance

- In a disposable database, create six workspaces and attach one website feed to each. Refresh the feeds through the normal worker entry point, confirm each workspace receives only its own items, and confirm a repeated refresh creates no duplicates.
- Render a requested revision in a background process. Exercise a recoverable failure and an edit that overtakes a running render. A late result must never become the new revision’s preview.
- Verify a different Facebook Page for each workspace with a mocked provider. Before enabling scheduled live publishing, confirm the worker sends only the approved revision to its assigned Page, rejects a changed connection, and records uncertain delivery outcomes for reconciliation.
- Obtain separate approval before applying schema changes to an existing database or sending any live test post.

## Facebook Page setup in the studio (2026-12-17)

Acceptance: a project owner connects Facebook in **Integrations**, then picks the Page in **Facebook Page** with no shell exports, and the status check reports `ready`.

- `FacebookPage` model (migration `0007_facebookpage`, additive) stores the chosen Page per workspace. `GET/POST /api/workspaces/<id>/facebook/pages/` lists the workspace's own Composio connection's Pages (no Page tokens or account IDs in the response) and saves a Page only if the account can create content on it and has `pages_manage_posts`.
- `SOCIAL_STUDIO_FACEBOOK_BINDINGS` still takes precedence when set. Facebook key, auth config and toolkit version now also come from `env/local.env` in demo mode. `workspace_user` moved to `composio_config.py`.
- `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline` ran 36 tests, OK (6 new in `test_facebook.FacebookPageSetupTests`). `makemigrations --check` found no changes. `npm run build` in `frontend/` succeeded.
- With the user's approval of the UI setup, `0007` was applied to the local `backend/local.sqlite3` after a backup at `output/local.sqlite3.before-0007.bak`.
- Live read-only check: the real project key and Facebook auth config are accepted; biiQuiz reports `not_connected` because the existing Facebook connection was made from the Composio dashboard under a different user. A Connect Link was issued for biiQuiz.
- Gap: the composio SDK installed in both venvs is 1.0.0-rc2 while `backend/requirements-composio.txt` pins `<0.14`. Undecided.
- Next action: authorize Facebook through the biiQuiz Connect Link, choose the Page in **Facebook Page**, and confirm the status check reports `ready`. No live post until separately approved.

## Workspace Integrations

Acceptance check is to select and verify a social profile inside one project, then switch projects and confirm the selection is isolated. Facebook lists the eligible Pages for the active project and stores one assigned Page.

- **Integrations** uses the existing Composio project key and the shared workspace identity. LinkedIn, Instagram and TikTok use hosted authorization and a read-only profile check before assignment. Removing a selection leaves the authorization available for reuse. Facebook integrates the existing Page picker.
- Additive migration `0008_social_destination` stores the selected profile and a pending replacement per workspace and platform. The existing configured LinkedIn author remains available alongside a selected personal profile. Publishing still checks the approved revision, PNG, account, author and duplicate guard.
- `SOCIAL_STUDIO_DEMO=1 SOCIAL_STUDIO_DB=/tmp/social-studio-tests-unused.sqlite3 backend/.venv/bin/python backend/manage.py test pipeline -v 1` passed 41 tests. `makemigrations --check --dry-run` found no changes. `npm run build` in `frontend/` passed.
- A 390px Chromium check through an isolated Next.js proxy and disposable SQLite covered hosted-link display, LinkedIn and Instagram selection, removal and reuse, workspace switching, missing TikTok setup and choosing one of two mocked Facebook Pages. No social posts were sent.
- Read-only auth-config requests accepted the existing Composio key. The inspected project has enabled LinkedIn and Instagram configs and no enabled custom TikTok config. The checked backend virtual environment uses Composio 0.13.1. Existing databases were outside this migration check.
- Next action after approval is to back up the intended local SQLite database, apply `0008`, then open **Integrations** and complete a real LinkedIn or Instagram authorization. Verify the returned profile before using it. TikTok requires the custom OAuth setup described in the README.

## Simplified UI and cleanup (2026-12-17, Claude Code)

- `frontend/app/studio.css` rewritten: light sidebar, one accent (`--primary` #4f46e5), neutral greys, lighter tables and outline secondary buttons. Class names unchanged; no JS edited, because Codex was editing `studio.js` and `integrations.js` at the time. Screenshots at 1440px and 390px checked; `npm run build` succeeded.
- Removed root `0`, `run_local.md` (README covers setup) and `frontend/pnpm-lock.yaml` (npm is the documented package manager). `.vscode` interpreter now points at `backend/.venv`; the root `.venv` holds the same 73 packages and is left for the user to delete.
- Deferred: grouping `frontend/app` files into `components/` and `integrations/` needs import edits in `studio.js` and `integrations.js`; do it after Codex commits.
- Blocker seen: `/api/workspaces/1/integrations/` returns 500 on `backend/local.sqlite3` because Codex's migration `0008_social_destination` is not applied there.

## Pipeline UI (2026-12-17, Claude Code frontend agent)

Acceptance: from `#pipeline`, write or receive a brief, create the draft, preview per platform, submit, approve and schedule, with every step visible on one item page; old hashes redirect.

- Navigation is Pipeline (default), Sources, Templates, Platforms (owner), Publishing, Projects. `#overview #inbox #studio #review #schedule` redirect to `#pipeline` (with a stage hint); `#integrations #facebook #linkedin` redirect to `#platforms`.
- `frontend/app/pipeline.js`: platform strip (GET `pipeline/`; Facebook shows "Connected · choose a Page" when `social-connections/facebook/` is active but no Page is chosen), stage tabs counted from the item list, item list, and a five-step detail (Source, Brief with `/prepare-context <slug> <id>` + manual form, Design with template/text edit, apply-brief and PNG pending polling, Review with per-platform mock, destinations, submit, approve, request changes, Publish with schedule, LinkedIn live publish component and deliveries) plus collapsed revision history.
- Templates page is a layout gallery using `POST templates/quick-setup/`; the old registry/version tools sit under "Advanced". Overview, Inbox, Drafts/Approval Queue and Schedule components were removed from `views.js` after their behaviour moved into the Pipeline.
- Verified: `npm run build` passed. Headless Chrome via `backend/.venv` against an isolated backend on a disposable DB copy (harness settings added port 3765 to dev origins) ran brief → draft → submit → approve → schedule, quick-setup, and legacy redirects at 1440×900 and 390×844 with no console errors and no horizontal overflow. No live posts were sent.
- Next action: open `http://127.0.0.1:3000/#pipeline` with the shared backend running, run `/prepare-context biiquiz` and confirm the prepared briefs appear under "Brief ready".

## Content pipeline integration (2026-12-17, Claude Code lead + 3 agents)

Flow: Source item → ContentBrief (Claude via `/prepare-context`, or edited in the UI) → draft rendered with the brief's template (real PNG) → review → schedule/publish.

- Backend: `ContentBrief` (migration `0009`, applied to `backend/local.sqlite3` after `output/local.sqlite3.before-0009.bak`; `0008` applied after `output/local.sqlite3.before-0008.bak`). New `briefs.py`, items carry `brief` + `stage`, `GET/PUT items/<id>/brief/`, `POST items/<id>/brief/apply/`, `POST templates/quick-setup/`, `GET pipeline/`. Commands `brief_queue` and `save_brief` (need `SOCIAL_STUDIO_DEMO=1` and `SOCIAL_STUDIO_DB`). Demo settings read only the render keys from `env/local.env`; PNG rendering is on locally.
- Skill: `.agents/skills/prepare-context/` (SKILL.md + brief.schema.json), symlinked from `.claude/skills/`. Saves briefs only; never schedules or publishes.
- Frontend: Pipeline is the home page (`pipeline.js`); Templates is a layout gallery using quick-setup; Platforms (`platforms.js`, `platforms.css`) shows every platform's status and the Facebook Page choice inline.
- Verified: `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline` → 52 tests OK; `makemigrations --check` → no changes; `npm run build` OK; `brief_queue --workspace biiquiz` lists 2 items; screenshots of Pipeline, Templates and Platforms at 1440px and 390px with no page errors.
- Live state: biiQuiz Facebook account is active through Composio with two postable Pages; no Page chosen yet. A test draft (id 1, "Digital learning in Nepal") was created and approved by the demo user at 17:03 UTC during agent testing; nothing scheduled or published. The user decides whether to keep it.
- Not yet verified: a real `/prepare-context` run writing briefs, reviewer/editor-only views, and request-changes in the browser.
- Next action: choose the Facebook Page in Platforms, run `/prepare-context biiquiz` in Claude Code, then review a brief-based draft in Pipeline.

## Scheduled publishing worker (2026-12-17, Claude Code publishing agent)

Acceptance: a due scheduled delivery is claimed once, sent to its own workspace's destination (or simulated), and ends Published/Mock published, Failed (with a safe reason) or Uncertain; failed can be retried, uncertain only with confirmation; schedule refuses unready destinations in live mode.

- Root cause of the "scheduled but never posted" report: no worker ran at the scheduled time, the only processor (`dispatch_mock`) just relabelled rows, and Facebook had no posting path.
- Backend: `Delivery` gains `sending/published/failed/uncertain`, `attempts`, `last_error`, `post_url`, `claimed_at`, `sent_at` (migration `0010_delivery_tracking`, additive). New `pipeline/publisher.py` (`publish_due`, `destination_readiness`, `live_publishing_enabled`), command `publish_due [--loop] [--interval N] [--once]`; `dispatch_mock` delegates with live off. `POST deliveries/<id>/retry/` (owner; uncertain needs `confirm_not_posted`). `pipeline/` returns `live_publishing`, `can_publish` and per-platform `ready`/`ready_reason`. Deliveries include the new fields and `workspace_id`. LinkedIn send code is shared between Publish now and the worker (`live_api.send_linkedin_post`, `scheduled_linkedin_target`).
- Mode: `SOCIAL_STUDIO_LIVE_PUBLISH` read through `configuration_values` on every pass/request; only exact `1` is live; exported env overrides `env/local.env`. `manage.py test` forces it to `0` in settings; tests opt in explicitly.
- Facebook tool: `FACEBOOK_CREATE_PHOTO_POST`, version `20261211_01`, arguments `page_id`, `message`, `photo` (file_uploadable local path staged in a temp dir), `published: true`; reply `data.id` / `data.post_id`. Verified read-only via `client.tools.list/retrieve` with the project key. No content-creating tool was executed.
- Verified: `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline` → 73 tests OK (21 new in `test_publisher.py`); `makemigrations --check --dry-run` → no changes; `npm run build` OK. `publish_due --once` in simulated mode on a scratch copy → `simulated: 4 mock published`, second pass `nothing due`. Headless Chrome against an isolated backend on a scratch copy (1440px, 390px): mode banner, status pills, View post, error text, Retry and confirm-gated Retry anyway; no page errors or overflow.
- Local DB: `0010` applied to `backend/local.sqlite3` after `output/local.sqlite3.before-0010.bak`. Deliveries 1–4 untouched (`scheduled`, 0 attempts).
- Gaps: Publishing page refreshes itself every 20 s but the Pipeline step uses `studio.js` data, so it shows retry results after the next studio refresh. No cancel/unschedule action exists. No real post has been sent, so the live Facebook response shape is verified against the schema only.
- Next action: decide what should happen to the four overdue deliveries before starting `publish_due --loop` with live on (it will post deliveries 1 and 3 to the BiiQuiz Page immediately; 2 and 4 fail because LinkedIn is not connected).

## Editorial HTML template collection

Acceptance check is to preview the catalog, filter by category and format, activate a layout using a project color, and render an actual draft or validation image through the existing renderer.

- Relocated the supplied kit to `design-templates/social-studio-kit/reference-kit/` inside the expanded kit. The new catalog has 77 standalone layouts in 12 categories, including a 15-frame editorial carousel. The three original layouts remain in the catalog with their original keys.
- The existing Templates page displays workspace-scoped sample PNGs and supports search, categories, format filters, and quick setup. Catalog formats constrain the existing version creation endpoints. Project color and name flow into validation, and draft rendering retains its existing contract. No database migration is required.
- `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python design-templates/social-studio-kit/verify_collection.py --write` passed 864 cases, including English and Nepali, short and long text, raster and missing images, and all declared formats. Generated 80 catalog previews. Landscape remains 1200 × 627. The 1080 × 1920 story format is available offline, with the existing portrait format selectable in Studio.
- Django pipeline suite passed 74 tests. The migration dry-run found no changes. The Next.js build passed. Chromium through Next.js and an isolated Django database checked 1440px and 390px widths and verified activation with a real 1080 × 1350 portrait PNG.
- Next action is to open **Templates**, filter to **In-Depth Stories**, and activate the desired layout for the target project. The kit includes the public source research and regeneration commands.

## Multi-brand template customization: backend (2026-12-18, Claude Code pipeline agent)

Acceptance: biiQuiz and BuildLab render every catalog template with their own brand; logo, contact and per-template customization flow into preview HTML, drafts and PNG input; approved/scheduled snapshots never change.

- Additive migration `0011_brand_customization`: `BrandProfile` (one per workspace, logos as bytes + MIME), `TemplateCustomization` (unique workspace + template_key), `DraftRevision.render_config` (NULL for older revisions). Not applied to `backend/local.sqlite3`: needs the user's approval (a live `publish_due --loop` uses it). Until it is applied, new code against that DB fails on draft queries.
- One resolver: `pipeline/branding.py::resolve_render`, used by catalog previews, editor previews, quick-setup validation, `revisions.draft_art` and the catalog PNG endpoint. Publishing keeps using the stored revision PNG.
- API: `brand/`, `brand/logos/<primary|secondary>/`, `templates/catalog/`, `templates/catalog/<key>/{preview,image,customization,sample}/`.
- Verified: `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py test pipeline` ran 85 tests, OK (11 new in `test_branding.py`). `makemigrations --check` found no changes. On a scratch DB copy (live off, port 8766) the BuildLab logo and brand showed in previews, and a real 1080x1080 catalog PNG was captured.
- Next action: with approval, `cp backend/local.sqlite3 output/local.sqlite3.before-0011.bak`, then run `SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py migrate pipeline` and restart the dev server and publisher.

## Larger project logos

- Removed the 100 KB check for primary and secondary logos. The shared multipart upload budget, raster validation, and 2000 × 2000 pixel limit apply. The PNG worker reads the complete request from its parent so larger logos also work during rendering.
- `SOCIAL_STUDIO_DEMO=1 SOCIAL_STUDIO_DB=/tmp/social-studio-logo-test.sqlite3 backend/.venv/bin/python backend/manage.py test pipeline` passed 87 tests. The migration dry-run found no changes and `npm run build` passed. A disposable local database and Chromium verified a real 1080 × 1350 PNG after uploading 1.5 MiB and 512 KiB logos.
- To verify in the editor, upload a PNG over 100 KB to both logo slots in **Story announcement**, then open the rendered preview.

## How to resume

Open this same folder in the other tool. Ask it to read `project-memory/STATUS.md`, `AGENTS.md` and `IMPLEMENTATION.md`, inspect the current code, and continue from the first unfinished acceptance check. If using a different machine or checkout, carry these files and the working tree over together. Vendor chat history and quota do not transfer.

Copyable restart request:

> Read the project checkpoint and confirm the working tree. Continue the first unfinished vertical slice using the matching Social Studio agent. Run the listed acceptance check, then record what passed, what is still blocked and the next action in the checkpoint.

## Resume the Figma management pass

Keep the seven existing management frames. When Figma is available again, inspect the live file and confirm none of the remaining frames have already been built. [Saved Figma Plugin API input](figma-management-pass.js) covers Templates, HTML template editing and validation, Media Library, Calendar, Automation, Analytics, Integrations and Settings. Run it through the Figma connector for the existing design file. Use its returned IDs with [the first pass navigation mapping](figma-management-navigation.json) to wire and verify navigation. Review the new screens visually and update the design status here.

## 2026-12-18 Brand customization UI (frontend)

- Added the Brand page (`#brand`, `frontend/app/brand.js`) and the editor (`#templates/<key>`, `frontend/app/template-editor.js`). The gallery has a Customize button and shows the project-branded HTML preview, loading at most 4 at a time.
- Routing in `studio.js` now supports nested routes. The Brand, Templates and editor pages stay open when you switch project and reload for the new one.
- The Pipeline brief picker lists all 80 catalog layouts.
- Checked on a scratch DB copy with 0011 applied, live off, on ports :8765 and :3765:
  - biiQuiz → BuildLab switch updates the gallery;
  - customizations persist after a reload, stay separate per project, and Reset clears them;
  - empty contact fields are hidden;
  - 1440 and 390 px layouts.
  - `npm run build` OK.
- Not verified: editor as a reviewer; "Set as project default" clicked in a browser; a draft PNG rendered from a customized layout.
- Contract gap: the preview POST cannot express "clear a saved override". The UI sends the default value instead. Better fix: `null` = drop.
- 2026-12-18: the user approved; backed up to `output/local.sqlite3.before-0011.bak` and applied 0011 to `backend/local.sqlite3` (3 revisions and 4 deliveries kept, render_config NULL). Restarted :8000; brand, catalog, preview and image endpoints return 200 (PNG 1080x1080).
- NEXT ACTION: the user restarts `publish_due --loop`; then create one draft from a customized layout and confirm its PNG uses the customization.

## 2026-12-18 Logo and image uploads in the template editor

- User feedback: the editor had no image upload, and "logo and assets" must be permanent.
- The editor now has a "Logo & images" section:
  - primary and secondary logo upload, replace and remove, saved straight to `BrandProfile`;
  - an image picker for layouts that declare `featured_image` / `secondary_image` (18 and 1 templates), adding `settings.featured_asset` / `settings.secondary_asset` (type `image`).
- The Brand page has an "Image library" section. The library is the new model `BrandAsset`:
  - migration `0012_brand_assets`, additive;
  - PNG/JPEG/WebP checked from the bytes, ≤1 MB, ≤4000 px, 60 per project.
- API:
  - `brand/assets/` GET/POST;
  - `brand/assets/<id>/` GET/DELETE. DELETE also removes references from customizations; rendered revisions keep their copy.
- Rendering:
  - `render_card` inline asset limit raised from 148000 to 1.4M chars;
  - the resolver fills `featured_image` from the chosen asset;
  - `render_config.images_sha256` records the asset.
- Preview POST: `null` now drops a saved override. This fixed the UI agent's contract gap; the editor sends null for cleared values.
- Checks:
  - `SOCIAL_STUDIO_DEMO=1 .venv/bin/python manage.py test pipeline`: 86 OK;
  - `makemigrations --check`: clean;
  - `npm run build`: OK;
  - browser check on a scratch DB copy (:8765/:3765, live off): logo upload in the editor appeared in the preview; image upload, save and reload kept the selection; the library listed 1 item; the PNG endpoint returned 1080×1080 with the logo and photo.
- NEXT ACTION: after user approval, back up the DB to `output/local.sqlite3.before-0012.bak` and apply 0012 to `backend/local.sqlite3`. Until then, the image library endpoints on :8000 return 500 (logo upload works).
