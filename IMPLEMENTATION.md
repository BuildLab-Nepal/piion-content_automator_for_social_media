# Social Studio implementation handoff

[Editable Figma UI](https://www.figma.com/design/It7jS8eFXFmM6HCnGwICAf?node-id=8-56) · [System architecture and publishing flow](https://www.figma.com/board/KI4Ilo1CGjRnUZGAumcUL2) · [Product plan](plan.md)

This document covers the target design. See [README.md](README.md) for the running local iteration and [the project checkpoint](project-memory/STATUS.md) for verified behavior and open work.

## Product boundaries

The source PDF describes RSS collection, HTML-to-image rendering and social publishing through Composio. The project plan adds brand workspaces, AI caption and summary generation, mandatory human approval and an explicit publishing queue. This handoff adds project setup and manual paper intake. A paper is modeled as a PDF or similar source document supplying evidence for posts, with PDF as the first supported format.

Treat a product project as a workspace in the application. Each workspace has its own members, sources, files, templates, rules, connected profiles and posts. Start with biiQuiz and the Facebook/LinkedIn workflow. Adding five or six projects uses the same data model and services. Each project can choose different configuration without separate deployments. Team members switch workspaces before acting. Existing source-code repositories can evolve separately from the product workspace model.

## Services and ownership

| Service | Owns |
| --- | --- |
| Next.js and Tailwind/shadcn | Workspace routing, setup, form validation feedback, editors, review and publishing history |
| Django REST modular monolith | Membership, configuration, revision rules, review decisions, account metadata and API |
| PostgreSQL | System of record, workspace boundaries, business IDs, schedule and attempt state |
| Celery, Redis and Celery Beat | Background collection, extraction, generation, image rendering and deterministic dispatch |
| Private media storage | Uploaded PDFs and project assets, extracted files as needed, rendered previews and PNGs |
| Composio | Hosted social authorization and provider API access through a server-side adapter |

Run the API and workers as separate processes from the same backend codebase. Start with the planned Django modules. Keep deployment secrets in the server environment and store only provider reference IDs and status in the database. Never infer connection status from a user returning to the browser.

## UI and its data contracts

| Surface | Build behavior |
| --- | --- |
| Projects and setup | List accessible workspaces. Create a name, unique slug and time zone. Show next steps for sources, branding and accounts. Resolve and authorize the workspace on each route. |
| Overview | Show project-scoped counts and actionable errors, with links to inbox, review and integrations. |
| Sources & papers | Add, validate and pause RSS sources. Upload one PDF into private storage, track extraction, and review a page-referenced excerpt. Show corrupt, encrypted, oversized or image-only documents with a recoverable status. |
| Content Inbox and Studio | List validated source items. Open provenance, generate a draft, edit caption and summary, choose a template and preview the image. Save each reviewable revision. |
| Templates and Media Library | Author or upload trusted HTML, validate with fixtures, preview and activate versions. Show file types, provenance and processing states. Keep the upcoming video as a media asset with its own capability and processing state. |
| Approval Queue | Present the exact caption, image, source attribution and selected destinations. An authorized reviewer approves or requests changes. Editing approved inputs creates a revision that requires review. |
| Calendar and Publishing | Show local times, individual platform deliveries, attempt details, reconnection and retry eligibility. Keep successfully delivered jobs independent from failed sibling jobs. |
| Automation, Analytics, Settings and Integrations | Manage triggered rules, delivery metrics, workspace membership and defaults, and Composio connections. Start analytics with delivery outcomes. |

Use workspace-scoped API prefixes such as `/api/workspaces/{workspace_id}/`. Resolve role membership first. Verify each linked record belongs to that workspace, including references supplied in a request body. Return stable state codes, field errors, and IDs for queued jobs so the UI can reflect progress or reconnect. Example operations follow.

| Method and route within the workspace | Result |
| --- | --- |
| `POST sources/rss/` | Creates an inactive source and queues validation |
| `POST sources/papers/` | Accepts an authorized upload and returns the document plus extraction job ID |
| `POST source-items/{id}/drafts/` | Queues summary and caption generation |
| `POST templates/{id}/versions/` | Creates an immutable draft template version |
| `POST template-versions/{id}/previews/` | Queues validation and PNG generation against a fixture |
| `POST template-versions/{id}/activate/` | Activates a successfully validated version |
| `POST drafts/{id}/revisions/` | Saves a draft revision with caption, template version and destinations |
| `POST revisions/{id}/review-requests/` | Submits the rendered revision for human review |
| `POST review-requests/{id}/decision/` | Records approve or request changes with reviewer identity |
| `POST revisions/{id}/schedule/` | Creates one delivery per approved account in a transaction |
| `POST deliveries/{id}/retry/` | Queues an eligible failed delivery after authorization and revalidation |
| `POST social-accounts/connect/` | Starts authorization and returns a provider-hosted link |

## Data model and state transitions

- `Workspace` owns `WorkspaceMember`, `BrandKit`, `ContentSource`, `PaperDocument`, `Template`, `MediaAsset`, `SocialAccount`, and `AutomationRule`. Use workspace-scoped uniqueness where applicable. Store document assets privately and authorize every download.
- `SourceItem` records either an RSS entry with canonical URL and feed identity or a paper excerpt with document and page references. Deduplicate recurring RSS items using a stable external ID or normalized URL. Keep extracted paper text and any generation inputs bounded.
- `ContentDraft` has immutable `DraftRevision` records. A revision records content, attribution, template version, rendered asset and intended destinations. `ApprovalRequest` binds to that revision and records the review decision and reviewer. Transactionally reject stale or unauthorized approvals.
- `ScheduledPost` represents delivery to one account. Uniqueness and idempotency cover one schedule intent and destination. `PublishAttempt` records each dispatch result, error code, external ID when known, and redacted diagnostics. Store an audit trail of review, scheduling, reconnection and retry operations.

Keep the following states independent.

```text
Paper:    uploaded → extracting → ready | needs_review | failed
Template: draft → validating → validated → active
Revision: draft → rendering → ready_for_review → in_review → approved | changes_requested
Delivery: scheduled → queued → publishing → published | retry_wait | failed | needs_reconnect
```

When changes are requested, create an editable successor revision. If users edit after approval, any undispatched jobs tied to an invalidated approval must be blocked or cancelled transactionally. Published history remains traceable to the revision that was sent. Store scheduled times in UTC, alongside the workspace time zone used for display. Reject ambiguous or nonexistent local times in zones with daylight saving.

## Paper and feed intake

1. Create a project, authorize the caller, and select the active workspace.
2. For RSS, accept only supported HTTP(S) URLs. Resolve and validate the actual network destination, including redirects. Block local and private targets and cap response size, redirects, time and item count. Normalize title, summary, source and link. Use allowlisted feeds for the first deployment.
3. For papers, store the upload privately with a pending extraction record. Validate actual file type and size, extract in an isolated worker, and preserve page numbers. Review extracted content before it enters the inbox. Record image-only documents as needing review until OCR is implemented. Retain rights and attribution for excerpts and images.
4. Send bounded source text as untrusted data to the generation service. Use structured outputs and preserve human review. A repeated task must reuse or reconcile the existing source record.

## Add HTML to an automation

1. Use [news-card.html](design-templates/news-card.html) as a trusted project template and [the JSON fixture](design-templates/news-card.fixture.json) for a sample render. The renderer validates required text fields and accepts `primary_color` only in hex format before interpolation. Keep layout and caption generation as separate pieces.
2. In the intended UI, open **Templates → Add HTML template**, choose the format, provide the HTML and validate a sample. Persist the inputs, rendering outcome, checksum and the created version. Validate overflow and reject missing variables.
3. Render trusted template code with a restricted Jinja2 configuration, strict undefined variables and HTML autoescaping. Reject active content and external URL references. Run Chromium with scripting and network access disabled in an isolated worker. Apply an execution timeout, resource limits and an explicit viewport. Provide approved assets by workspace ID through a controlled resolver. Store the PNG and its template version.
4. Activate the validated version, then open **Automation → Edit rule**. Select the source or category, trigger frequency, explicit template version, output format, posting caps and destination accounts. Require human approval before scheduling. Changes to the active template leave existing revisions and queued jobs bound to their original versions.

Example rule fields for a development fixture:

```json
{
  "trigger": { "type": "rss_poll", "interval_minutes": 30 },
  "source_ids": ["source-education"],
  "template_version_id": "news-card-v3",
  "format": { "width": 1080, "height": 1080 },
  "daily_item_limit": 5,
  "destination_account_ids": ["biiquiz-facebook", "biiquiz-linkedin"],
  "requires_human_approval": true
}
```

The example identifiers stand in for API-issued IDs. User-supplied HTML or uploaded media remains untrusted until validated and authorized. Add video processing only when an asset, accepted format, and destination capability are known. Keep the image pipeline usable before adding video.

## Scheduling, accounts, and recovery

Validate the account, approval and asset when scheduling and immediately before dispatch. Write deliveries and an outbox row in the same transaction. The worker claims due jobs atomically and uses a stable delivery idempotency key. If the provider times out after accepting a post and cannot deduplicate requests, reconcile using a known provider identifier or route to manual reconciliation before resending. Apply bounded backoff to rate-limit and transient failures, and distinguish those from expired authorization or permanent validation errors. Keep successful Facebook or LinkedIn deliveries independent.

The backend starts Composio's hosted authorization and associates the flow with the correct workspace and initiator. Look up the authoritative connection state server-side and persist the workspace, provider user and account references. Verify account permissions, toolkit version, tool schemas and supported media with the provider before enabling live delivery. Start with mocked publishing to exercise failure and retry paths without sending real posts.

## Use the implementation agents

Project-scoped agents are installed in `.codex/agents/` for Codex and `.claude/agents/` for Claude Code. Their common role descriptions live in [env/agents](env/agents/). Both tools use the same [project checkpoint](project-memory/STATUS.md). The [environment example](env/local.env.example) includes settings for later services. Use the deployment secret store or an ignored local env file for credentials.

| Agent name | Work to assign |
| --- | --- |
| `social_studio_builder` | Own one end-to-end slice, coordinate contracts and verify the result |
| `social_studio_ui` | Build the Figma flows in Next.js and verify workspace-scoped UI states |
| `social_studio_pipeline` | Implement project isolation, intake, generation, templates and rendering |
| `social_studio_publishing` | Implement account authorization, scheduler, delivery and recovery |

In a project Codex chat, ask for a named agent and a specific slice. Example:

> Use social_studio_builder to implement the first slice from IMPLEMENTATION.md. Use the Figma Projects, Sources & papers, Content Studio and Approval Queue screens. Build project membership, one project, PDF and RSS fixture intake, one branded render and review using mocked providers. Run the vertical flow and report what was verified.

Build in four increments.

1. **Foundation and intake**. Next.js and Django, authentication, workspace membership, one seeded project, RSS fixtures and PDF extraction. Verify one project's source cannot be read through another project.
2. **Draft and render**. Generate a fixture caption and summary, preview one HTML template, store the image and request review. Validate missing fields and renderer failure behavior.
3. **Approval to delivery**. Schedule the exact approved revision for two mock accounts. Verify repeated task delivery, approval invalidation, partial provider success, expired accounts and retry.
4. **Operate and expand**. Add hosted account authorization, real provider verification, limits, backups, logs and additional projects. Add OCR, video and engagement analytics only after the core flows are stable.

The first implementation is ready for review when a team member can create a project, add a source, generate and approve a branded draft, then see two mock delivery results. Verify empty and error states as part of the same walkthrough.
