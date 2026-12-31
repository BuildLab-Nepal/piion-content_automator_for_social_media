import { useCallback, useEffect, useState } from "react";
import "./platforms.css";
import { request, workspacePath } from "./api-client";
import Facebook from "./facebook";
import { ProfileConnection } from "./integrations";
import SocialConnections, { Connection } from "./social-connections";
import { Button } from "./views";

const PLATFORMS = [
  { id: "facebook", name: "Facebook", mark: "f" },
  { id: "linkedin", name: "LinkedIn", mark: "in" },
  { id: "instagram", name: "Instagram", mark: "ig" },
  { id: "tiktok", name: "TikTok", mark: "tt" },
];
const OTHER_PLATFORMS = { reddit: "Reddit", threads: "Threads", twitter: "X" };
const STATUS_LABELS = {
  ready: "Ready to post",
  choose_page: "Choose a Page",
  connected: "Connected",
  not_connected: "Not connected",
  setup_needed: "Setup needed",
  unavailable: "Unavailable",
  checking: "Checking…",
};

async function quiet(path, signal) {
  try {
    return await request(path, { signal });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    return null;
  }
}

/** Loads every platform's connection status in one pass, for this page and the Pipeline strip. */
export function usePlatformStatus(workspaceId) {
  const [state, setState] = useState({ loading: true, platforms: [], facebookPages: null });
  const [refresh, setRefresh] = useState(0);
  const reload = useCallback(() => setRefresh((count) => count + 1), []);

  useEffect(() => {
    if (workspaceId == null) return;
    const controller = new AbortController();
    const at = (resource) => workspacePath(workspaceId, resource);
    const publish = (integrations, facebook, pages) => {
      if (controller.signal.aborted) return;
      const profiles = Object.fromEntries((integrations?.platforms || []).map(({ platform, selected }) => [platform, selected]));
      setState({
        loading: false,
        facebookPages: pages,
        platforms: PLATFORMS.map((platform) => {
          if (platform.id === "facebook") return { ...platform, ...facebook };
          if (!integrations) return { ...platform, status: "unavailable", account: null };
          const profile = profiles[platform.id];
          return { ...platform, status: profile ? "connected" : "not_connected", account: profile?.name || null };
        }),
      });
    };
    (async () => {
      // Local status first; the Composio-backed Facebook checks fill in as they return.
      const [integrations, facebookPage] = await Promise.all([
        quiet(at("integrations"), controller.signal),
        quiet(at("facebook"), controller.signal),
      ]);
      const savedPage = facebookPage?.page ? { status: facebookPage.status === "ready" ? "ready" : "connected", account: facebookPage.page.name } : null;
      publish(integrations, savedPage || { status: "checking", account: null }, null);
      if (savedPage) {
        const pages = await quiet(at("facebook/pages"), controller.signal);
        publish(integrations, savedPage, pages);
        return;
      }
      const facebookAccount = await quiet(at("social-connections/facebook"), controller.signal);
      const facebook = facebookStatus(facebookAccount, null);
      publish(integrations, facebook.status === "choose_page" ? { status: "checking", account: null, note: "Loading your Pages…" } : facebook, null);
      if (facebook.status !== "choose_page") return;
      const pages = await quiet(at("facebook/pages"), controller.signal);
      publish(integrations, facebookStatus(facebookAccount, pages), pages);
    })().catch(() => {});
    return () => controller.abort();
  }, [workspaceId, refresh]);

  return { ...state, reload };
}

function facebookStatus(facebookAccount, pages) {
  if (facebookAccount?.status === "active") {
    const postable = (pages?.pages || []).filter((page) => page.can_post);
    const note = pages && !pages.permissions ? "Page posting permission was not granted." : `${postable.length} Page${postable.length === 1 ? "" : "s"} available`;
    return { status: "choose_page", account: null, note };
  }
  if (["key_missing", "config_missing", "select_config"].includes(facebookAccount?.status)) return { status: "setup_needed", account: null };
  if (!facebookAccount) return { status: "unavailable", account: null };
  return { status: "not_connected", account: null };
}

function suggestedPage(postable, selected, projectName) {
  if (selected && postable.some(({ id }) => id === selected)) return selected;
  // Only suggest a Page whose name matches the project; otherwise the owner must choose.
  const project = (projectName || "").trim().toLowerCase();
  const matches = project ? postable.filter(({ name }) => name.toLowerCase().includes(project)) : [];
  return matches.length === 1 ? matches[0].id : "";
}

function PagePicker({ workspaceId, projectName, pages, selected, onSaved }) {
  const postable = (pages?.pages || []).filter((page) => page.can_post);
  const [choice, setChoice] = useState(() => suggestedPage(postable, selected, projectName));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  if (!pages?.permissions) {
    return <p className="hint">Facebook did not grant Page posting permission. Open details and reconnect, allowing Page posting.</p>;
  }
  if (!postable.length) return <p className="hint">This account cannot create posts on any Page.</p>;

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await request(workspacePath(workspaceId, "facebook/pages"), { method: "POST", body: { page_id: choice } });
      onSaved();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="platform-pages" onSubmit={save}>
      <fieldset>
        <legend>Post from this Page</legend>
        {postable.map((page) => (
          <label key={page.id} className="platform-page-option">
            <input type="radio" name="facebook-page" value={page.id} checked={choice === page.id} onChange={() => setChoice(page.id)} />
            <span>{page.name}</span>
          </label>
        ))}
      </fieldset>
      {error && <p className="message message-error" role="alert">{error}</p>}
      <Button type="submit" disabled={saving || !choice}>{saving ? "Saving…" : choice ? "Use this Page" : "Choose a Page above"}</Button>
    </form>
  );
}

function PlatformCard({ platform, workspaceId, projectName, pages, open, onToggle, onChanged, children }) {
  const { status, account, note } = platform;
  const changingPage = platform.id === "facebook" && open === "pick";
  return (
    <article className="platform-card" data-platform={platform.id} data-status={status}>
      <header className="platform-card-head">
        <span className="platform-mark" aria-hidden="true">{platform.mark}</span>
        <div className="platform-card-title">
          <h2>{platform.name}</h2>
          <span className="platform-status" data-status={status}>{STATUS_LABELS[status]}</span>
        </div>
      </header>

      <div className="platform-card-body">
        {account ? (
          <p className="platform-account"><span>{platform.id === "facebook" ? "Posting to" : "Account"}</span><strong>{account}</strong></p>
        ) : status === "choose_page" ? (
          <p className="platform-account"><span>Account connected</span><strong>{note}</strong></p>
        ) : status === "checking" ? (
          <p className="hint" role="status">{note || "Checking the connection in Composio…"}</p>
        ) : status === "setup_needed" ? (
          <p className="hint">Add the Composio key and auth config in <code>env/local.env</code>.</p>
        ) : status === "unavailable" ? (
          <p className="hint">Status could not be loaded. Refresh to try again.</p>
        ) : (
          <p className="hint">No account connected to this project yet.</p>
        )}

        {platform.id === "facebook" && (status === "choose_page" || changingPage) && (
          <PagePicker workspaceId={workspaceId} projectName={projectName} pages={pages} selected={pages?.selected} onSaved={onChanged} />
        )}
      </div>

      <footer className="platform-card-actions">
        {platform.id === "facebook" && account && !changingPage && pages?.pages?.length > 0 && (
          <Button muted type="button" onClick={() => onToggle("pick")}>Change Page</Button>
        )}
        {changingPage && <Button muted type="button" onClick={() => onToggle("")}>Cancel</Button>}
        <Button muted={status !== "not_connected"} type="button" aria-expanded={open === "details"} onClick={() => onToggle(open === "details" ? "" : "details")}>
          {open === "details" ? "Hide details" : status === "not_connected" ? `Connect ${platform.name}` : "Details"}
        </Button>
      </footer>

      {open === "details" && <div className="platform-details">{children}</div>}
    </article>
  );
}

export default function Platforms({ workspaceId, projectName = "" }) {
  const { loading, platforms, facebookPages, reload } = usePlatformStatus(workspaceId);
  const [open, setOpen] = useState({});
  const toggle = (id) => (value) => setOpen((current) => ({ ...current, [id]: value }));
  const changed = (id) => () => {
    setOpen((current) => ({ ...current, [id]: "" }));
    reload();
  };
  const readyCount = platforms.filter(({ status }) => status === "ready" || status === "connected").length;

  return (
    <div className="platforms">
      <div className="platforms-summary">
        <p role="status">{loading ? "Checking connections…" : `${readyCount} of ${platforms.length} platforms ready to post`}</p>
        <Button muted type="button" disabled={loading} onClick={reload}>Refresh</Button>
      </div>

      {loading ? (
        <div className="platform-grid" aria-hidden="true">
          {PLATFORMS.map(({ id }) => <div key={id} className="platform-card platform-card-loading" />)}
        </div>
      ) : (
        <div className="platform-grid">
          {platforms.map((platform) => (
            <PlatformCard
              key={platform.id}
              platform={platform}
              workspaceId={workspaceId}
              projectName={projectName}
              pages={platform.id === "facebook" ? facebookPages : null}
              open={open[platform.id] || ""}
              onToggle={toggle(platform.id)}
              onChanged={changed(platform.id)}
            >
              {platform.id === "facebook" ? (
                <>
                  <Connection workspaceId={workspaceId} toolkit="facebook" />
                  <Facebook workspaceId={workspaceId} />
                </>
              ) : (
                <ProfileConnection workspaceId={workspaceId} platform={platform.id} savedSelection={null} onSelection={reload} />
              )}
            </PlatformCard>
          ))}
        </div>
      )}

      <details className="card card-pad platforms-more">
        <summary>More platforms <span className="hint">{Object.values(OTHER_PLATFORMS).join(", ")}</span></summary>
        <SocialConnections workspaceId={workspaceId} options={OTHER_PLATFORMS} />
      </details>
    </div>
  );
}
