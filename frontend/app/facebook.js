import { useEffect, useState } from "react";
import { request, workspacePath } from "./api-client";
import { Button, Status } from "./views";

const descriptions = {
  not_configured: "Choose the Facebook Page this project posts to.",
  not_connected: "The Facebook account for this Page is no longer connected. Reconnect it in Integrations.",
  pending: "Finish the Facebook authorization in Composio, then check the connection again.",
  expired: "Reconnect Facebook in Integrations, then check the connection again.",
  page_unavailable: "Confirm that the connected account can create content for the assigned Page, or choose another Page.",
  ready: "Facebook verified that the connected account can create content for this Page.",
};

function PagePicker({ workspaceId, onSaved, onCancel }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [choice, setChoice] = useState("");
  const [saving, setSaving] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const path = workspacePath(workspaceId, "facebook/pages");

  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setResult(data);
        const postable = data.pages.filter((page) => page.can_post);
        setChoice(postable.some((page) => page.id === data.selected) ? data.selected : postable[0]?.id || "");
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [path, refresh]);

  async function save(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await request(path, { method: "POST", body: { page_id: choice } });
      onSaved();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setSaving(false);
    }
  }

  const loading = !result && !error;
  const postable = result?.pages.filter((page) => page.can_post) || [];
  const readOnly = result?.pages.filter((page) => !page.can_post) || [];
  return (
    <form className="form-stack" onSubmit={save}>
      <h3>Choose a Page</h3>
      {loading && <p role="status">Loading your Facebook Pages…</p>}
      {error && <p className="message message-error" role="alert">{error}</p>}
      {result?.status === "not_configured" && <p>Add <code>COMPOSIO_API_KEY</code> and <code>COMPOSIO_FACEBOOK_AUTH_CONFIG_ID</code> to <code>env/local.env</code>, then try again.</p>}
      {result?.status === "not_connected" && <p>Connect Facebook for this project first. <a href="#platforms">Open Platforms</a></p>}
      {result?.status === "connected" && !result.permissions && <p>Facebook did not grant permission to publish Page posts. Reconnect in <a href="#platforms">Platforms</a> and allow Page posting.</p>}
      {result?.status === "connected" && result.permissions && (
        postable.length ? (
          <label>Facebook Page
            <select value={choice} onChange={(event) => setChoice(event.target.value)}>
              {postable.map((page) => <option key={page.id} value={page.id}>{page.name}</option>)}
            </select>
          </label>
        ) : <p>The connected account cannot create content on any Page. Ask a Page admin for content access, then reload.</p>
      )}
      {readOnly.length > 0 && <p className="hint">Not available for posting: {readOnly.map((page) => page.name).join(", ")}</p>}
      <div className="actions">
        {result?.status === "connected" && result.permissions && postable.length > 0 && (
          <Button type="submit" disabled={saving || !choice}>{saving ? "Saving…" : "Use this Page"}</Button>
        )}
        <Button muted type="button" disabled={loading || saving} onClick={() => {
          setResult(null);
          setError("");
          setRefresh((count) => count + 1);
        }}>Reload Pages</Button>
        {onCancel && <Button muted type="button" disabled={saving} onClick={onCancel}>Cancel</Button>}
      </div>
    </form>
  );
}

export default function Facebook({ workspaceId }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [choosing, setChoosing] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "facebook"), { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setResult(data);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [workspaceId, refresh]);

  function check() {
    setResult(null);
    setError("");
    setRefresh((count) => count + 1);
  }

  const checking = result === null && !error;
  const showPicker = choosing || result?.status === "not_configured";
  return (
    <section className="card card-pad form-stack">
      <h2>Assigned Facebook Page</h2>
      {checking && <p role="status">Checking connection…</p>}
      {error && <p className="message message-error" role="alert">{error}</p>}
      {result && (
        <>
          <div className="draft-title">
            <strong>{result.page?.name || "Page verification"}</strong>
            <Status value={result.status} />
          </div>
          <p>{descriptions[result.status] || "Check the connection again."}</p>
        </>
      )}
      {result && showPicker && (
        <PagePicker
          workspaceId={workspaceId}
          onSaved={() => { setChoosing(false); check(); }}
          onCancel={result.status === "not_configured" ? null : () => setChoosing(false)}
        />
      )}
      {!showPicker && (
        <div className="actions">
          <Button muted type="button" disabled={checking} onClick={check}>Check connection</Button>
          {result && <Button muted type="button" onClick={() => setChoosing(true)}>Change Page</Button>}
        </div>
      )}
      <p className="hint">Scheduled Facebook deliveries use mock publishing.</p>
    </section>
  );
}
