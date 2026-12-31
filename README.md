# Social Studio

Social Studio is a project-scoped workflow for turning RSS articles and source papers into reviewed social posts. The first development iteration follows one path from intake to separate mock Facebook and LinkedIn deliveries.

## Run locally

Install Python 3.12 or later and Node.js 22 or later. From the project root, install the dependencies on first setup.

```sh
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
```

**Terminal 1 · Django API**

From the project root, prepare the local SQLite database and start Django.

```sh
export SOCIAL_STUDIO_DEMO=1
export SOCIAL_STUDIO_DB="$PWD/backend/local.sqlite3"
backend/.venv/bin/python backend/manage.py migrate --noinput
backend/.venv/bin/python backend/manage.py seed_demo
backend/.venv/bin/python backend/manage.py runserver 127.0.0.1:8000
```

If you already have a demo database at `output/demo/demo.sqlite3` and want its workspaces, make a working copy before running `migrate`. Replace the `SOCIAL_STUDIO_DB` export above with these commands, then run `migrate` and `runserver`. The copy already contains the demo data. Keep the printed path and use it as `SOCIAL_STUDIO_DB` on later runs to keep your changes.

```sh
demo_run_dir=$(mktemp -d "$PWD/output/demo/local-run.XXXXXX")
sqlite3 -readonly "$PWD/output/demo/demo.sqlite3" ".backup '$demo_run_dir/demo.sqlite3'"
export SOCIAL_STUDIO_DB="$demo_run_dir/demo.sqlite3"
printf '%s\n' "$SOCIAL_STUDIO_DB"
```

**Terminal 2 · Next.js frontend**

From the project root, start Next.js on port 3000 with the local Django API as its proxy target.

```sh
SOCIAL_STUDIO_API_ORIGIN=http://127.0.0.1:8000 npm --prefix frontend run dev -- --port 3000
```

Open [Social Studio locally](http://127.0.0.1:3000). The demo uses a local identity, SQLite, offline fixtures and mock publishing. Open the **biiQuiz** workspace to try the seeded feed, or upload a text-based PDF to exercise extraction and page references.

With both terminals running, verify the frontend and the proxied API from a third terminal. The first command prints `200` and the second returns the workspace list as JSON. Press `Ctrl+C` in each server terminal when you finish.

```sh
curl -fsS -o /dev/null -w '%{http_code}\n' http://127.0.0.1:3000/
curl -fsS http://127.0.0.1:3000/api/workspaces/
```

## Workspace access

With demo authentication disabled, users sign in through **Account** using a Django session. Serve the studio and its `/api/` routes on the same HTTPS origin. Set `DJANGO_SECRET_KEY` and `SOCIAL_STUDIO_ALLOWED_HOSTS` for that environment, and apply migrations before serving traffic. Django must see the HTTPS request scheme and the public Host. If the API proxy rewrites the Host, set `SOCIAL_STUDIO_CSRF_TRUSTED_ORIGINS` to the public app origin, including `https://`.

Use an existing Django account or provision one in `backend/.venv/bin/python backend/manage.py shell`. The password prompt keeps the value out of shell history.

```python
from getpass import getpass
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password

account = get_user_model()(username=input("Username: "))
password = getpass()
validate_password(password, account)
account.set_password(password)
account.save(force_insert=True)
```

Grant or revoke a role from the terminal using the same backend settings.

```sh
backend/.venv/bin/python backend/manage.py workspace_member PROJECT_SLUG USERNAME editor
backend/.venv/bin/python backend/manage.py workspace_member PROJECT_SLUG USERNAME reviewer
backend/.venv/bin/python backend/manage.py workspace_member PROJECT_SLUG USERNAME revoke
```

| Role | Workspace access |
| --- | --- |
| Owner | Edit content, decide reviews, schedule approved revisions, and manage publishing integrations |
| Editor | Manage sources and templates, edit drafts, and submit revisions for approval |
| Reviewer | Read workspace content, approve a submitted revision, or request changes on that revision |

Existing project creators keep their owner role. Membership changes take effect on the next request.

## Find the HTML

The HTML lives in [design-templates](design-templates/).

- [News & updates](design-templates/news-card.html) and [sample values](design-templates/news-card.fixture.json)
- [Educational tips](design-templates/tip-card.html)
- [Statistics & insights](design-templates/insight-card.html)

Open **Templates** to browse the 77-layout [editorial collection](design-templates/social-studio-kit/README.md) by category or format. Every layout has a rendered sample. Choose a layout, project accent color, and supported format, then select **Use this layout**. Each saved version retains its original HTML. The collection also ships an [offline gallery](design-templates/social-studio-kit/gallery.html) and [editorial reference report](design-templates/social-studio-kit/RESEARCH.md).

For real PNG previews in the local demo, install the optional renderer, then start Django with rendering enabled. The example uses installed Chrome.

```sh
backend/.venv/bin/python -m pip install -r backend/requirements-render.txt
SOCIAL_STUDIO_DEMO=1 SOCIAL_STUDIO_RENDER_PNG=1 SOCIAL_STUDIO_CHROMIUM_CHANNEL=chrome \
  backend/.venv/bin/python backend/manage.py runserver 127.0.0.1:8000
```

To use Playwright-managed Chromium, run `backend/.venv/bin/python -m playwright install chromium` and omit the channel variable.

To render draft previews out of the web request, also set `SOCIAL_STUDIO_BACKGROUND_RENDER=1` for the Django server and run the command below against the same database. Use a single scheduler instance to run the command periodically. The worker retries each selected revision up to three times per pass and reports failures for a later pass. Use the last snapshot ID with `--after-id` to continue past the current batch. In **Content Studio**, use **Check for PNG** after the worker runs. Submission waits for the current draft's PNG while background rendering is enabled. Template validation still renders synchronously.

```sh
SOCIAL_STUDIO_DEMO=1 SOCIAL_STUDIO_RENDER_PNG=1 SOCIAL_STUDIO_BACKGROUND_RENDER=1 \
  SOCIAL_STUDIO_CHROMIUM_CHANNEL=chrome backend/.venv/bin/python backend/manage.py render_drafts --limit 10
```

## Try live RSS

In **Sources & papers**, add the RSS feed `https://www.nasa.gov/news-release/feed/`, or choose your project's own RSS or Atom feed. Set `SOCIAL_STUDIO_RSS_ALLOWED_HOSTS` in the backend process environment to a comma-separated list of approved site hostnames, for example `blog.example.com,news.example.org`. Use each site's final public HTTPS feed URL on port 443. Feed requests require an exact host match and do not follow redirects. Imported items keep same-site article links for attribution.

Use **Refresh feed** to collect new articles manually. To refresh on a timer, schedule the following command with your local or deployment job runner and give it the same database and feed settings as the API.

```sh
SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py refresh_feeds
```

Use `--workspace <slug>` to refresh one project's sources. The command reports individual failures after continuing through the selected batch. It processes up to 50 sources per run and reports the cursor to pass to `--after-id` for a larger batch. In **Content Inbox**, open an article and generate a draft using the project's active HTML template.

## Connect social accounts

Install the Composio SDK in the backend environment.

```sh
backend/.venv/bin/python -m pip install -r backend/requirements-composio.txt
```

Set `COMPOSIO_API_KEY` once for the deployment. The local demo reads it from the ignored `env/local.env` file. Set it in the backend process environment for other deployments. Use the key from your existing Composio Platform project.

Open **Integrations** in Social Studio as the project owner. Select a platform, open its Composio authorization link, and finish signing in. Return to Integrations, refresh the connection if needed, and confirm the displayed profile. The selection belongs to the active Social Studio project. **Remove from project** clears the selection and keeps the authorization available for reuse.

| Platform | One-time provider setup |
| --- | --- |
| LinkedIn | Managed OAuth supports the personal profile. Social Studio verifies its identity without a manually entered author URN. |
| Instagram | Managed OAuth requires a Business or Creator account. |
| TikTok | Set up a custom TikTok OAuth app in Composio with `user.info.basic`. If multiple custom configs are enabled, set `COMPOSIO_TIKTOK_AUTH_CONFIG_ID` to the one to use. |
| Facebook | Set `COMPOSIO_FACEBOOK_AUTH_CONFIG_ID` to the config with `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts`. From Integrations, authorize Facebook and choose one Page from the Pages the account can post to. |

See the [Composio hosted authorization guide](https://docs.composio.dev/docs/authentication/manually-authenticating) and [TikTok toolkit setup](https://docs.composio.dev/toolkits/tiktok).

The server uses a consistent Composio identity per workspace. For a deployment whose SQLite path might change, choose a unique `SOCIAL_STUDIO_COMPOSIO_NAMESPACE` before connecting accounts and keep it stable along with the Django secret. A copied demo database opened at a different path receives its own identities when the namespace is omitted.

### Publish on LinkedIn

Choose the verified personal profile or an existing configured LinkedIn author in the approved draft’s publishing view. Older deployments can continue to configure an author with these settings.

| Variable | Value |
| --- | --- |
| `COMPOSIO_LINKEDIN_AUTH_CONFIG_ID` | The LinkedIn Auth Config ID from the Composio project |
| `SOCIAL_STUDIO_LINKEDIN_AUTHOR` | The existing person or organization URN the connected account is authorized to post as |
| `COMPOSIO_LINKEDIN_TOOLKIT_VERSION` | The pinned version, currently `20261210_00` |

To reauthorize an existing configured author, open **Integrations → LinkedIn → Previously configured LinkedIn author**. [Composio LinkedIn setup guide](https://docs.composio.dev/toolkits/linkedin)

Submit a rendered draft to **Approval Queue** and approve its exact revision. On the next screen, **Publish approved PNG now** sends that revision and caption to the displayed LinkedIn author after explicit confirmation. **Schedule mock deliveries** exercises the separate mock queue. If a live send has an unconfirmed outcome, inspect LinkedIn before sending another draft. Live publishing here is immediate and LinkedIn-only.

### Existing Facebook bindings

Deployments that already use `SOCIAL_STUDIO_FACEBOOK_BINDINGS` can keep their environment-based Page assignments. An environment binding takes precedence over a Page selected in Integrations.

| Variable | Value |
| --- | --- |
| `COMPOSIO_API_KEY` | Composio project API key |
| `COMPOSIO_FACEBOOK_AUTH_CONFIG_ID` | Facebook OAuth configuration ID |
| `COMPOSIO_FACEBOOK_TOOLKIT_VERSION` | Optional toolkit version. Defaults to `20261211_01` |
| `SOCIAL_STUDIO_FACEBOOK_BINDINGS` | JSON object keyed by the numeric workspace ID in `/api/workspaces/`. Each entry has `user_id`, `account_id`, and `page_id` strings |

Example `SOCIAL_STUDIO_FACEBOOK_BINDINGS` with placeholder values:

```json
{
  "1": {"user_id": "studio-project-one", "account_id": "ca_example_one", "page_id": "100000000001"},
  "2": {"user_id": "studio-project-two", "account_id": "ca_example_two", "page_id": "100000000002"}
}
```

Open **Integrations → Facebook** as each workspace owner to verify its assigned Page. Facebook and LinkedIn deliveries are simulated unless live publishing is on (see [Publishing worker](#publishing-worker)). Instagram and TikTok support account management in this release.

## Publishing worker

Scheduled posts are sent by a separate worker. Without it, deliveries stay **Scheduled** after their time. Start it in a **third terminal** from the project root:

```sh
SOCIAL_STUDIO_DEMO=1 SOCIAL_STUDIO_DB="$PWD/backend/local.sqlite3" backend/.venv/bin/python backend/manage.py publish_due --loop
```

It checks every 60 seconds (`--interval 30` to change, `--once` for a single pass) and prints one line per pass, for example `[2026-12-17 17:30:07Z] simulated: 2 mock published`. Press `Ctrl+C` to stop it.

**Live or simulated.** `SOCIAL_STUDIO_LIVE_PUBLISH` in `env/local.env` controls the mode. Only the exact value `1` sends real posts; anything else, or a missing line, simulates them (`Mock published`). The worker and the API re-read the file on every pass and request, so changing `0` ↔ `1` takes effect without a restart. An exported shell variable of the same name overrides the file. Publishing shows a banner with the current mode.

When live publishing is on:

- Facebook posts the approved revision's PNG and caption to the project's chosen Page with Composio's `FACEBOOK_CREATE_PHOTO_POST` (toolkit version pinned by `COMPOSIO_FACEBOOK_TOOLKIT_VERSION`, default `20261211_01`). The connection, Page and `pages_manage_posts` permission are re-verified just before each send.
- LinkedIn uses the same code path as **Publish now**, so the project needs a connected LinkedIn profile or the configured author.
- Scheduling rejects a destination that is not ready (no chosen Facebook Page, no LinkedIn connection) with a 400 that names it. In simulated mode, scheduling still works and each row carries a `warning`.
- Every due delivery is checked again: draft still scheduled, same approved revision, destination still selected, approval recorded and PNG present. Otherwise the delivery is **Failed** with the reason.

**Outcomes and retry.**

| Status | Meaning | What to do |
| --- | --- | --- |
| Published | The provider accepted the post. **View post** links to it when an ID was returned. | Nothing. |
| Failed | Nothing was sent (invalid schedule, missing image, connection not active, provider rejected the request). | Fix the cause, then **Retry**. It is queued again immediately. |
| Uncertain | The request may have reached the provider, for example after a timeout. It is **never retried automatically**. | Check the Page or profile first. **Retry anyway** asks you to confirm, because a retry can post twice. |
| Sending | A worker has claimed it. A row still sending after 15 minutes becomes Uncertain. | Wait. |

Each delivery is claimed atomically, so two workers never send it twice. If the connection check itself is unavailable, nothing is sent and the worker tries again on the next pass, up to 3 attempts. Stored errors use fixed wording and never include provider replies or tokens. `dispatch_mock` still records simulated results and never contacts a provider.

## Verify an iteration

Use a disposable development database before running the smoke check. It creates a workspace and two mock jobs.

```sh
python3 scripts/smoke_test.py
```

Use `--templates` to include template activation and revision history. Use `--png` to also require a valid PNG from a renderer-enabled server.

To demonstrate mock delivery without waiting for the scheduled time, run the following command against the same local demo database and refresh Publishing:

```sh
SOCIAL_STUDIO_DEMO=1 backend/.venv/bin/python backend/manage.py dispatch_mock --include-future
```

[Technical implementation handoff](IMPLEMENTATION.md) covers the target architecture, HTML templates, project management, and integrations. [Project checkpoint](project-memory/STATUS.md) records verified behavior and the next unfinished slice. Codex and Claude Code share the same checkpoint and iteration instructions through [AGENTS.md](AGENTS.md) and [CLAUDE.md](CLAUDE.md).

## Claude briefs

Claude Code (and Codex) can prepare a content brief for each source item waiting in a project's pipeline. In Claude Code, from the repo root, run:

```text
/prepare-context            # project biiquiz, up to 5 waiting items
/prepare-context biiquiz 12 # one item by id
/prepare-context biiquiz all apply  # every waiting item, and create drafts
```

The skill in `.agents/skills/prepare-context/` reads the queue with `manage.py brief_queue`, fetches each article to ground the brief, and saves it with `manage.py save_brief` against the local demo database. It never schedules or publishes. Review the briefs, attach the template and approve them on the Pipeline page (http://127.0.0.1:3000/#pipeline).
