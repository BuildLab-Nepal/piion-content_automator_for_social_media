import { useEffect, useState } from "react";
import { request, workspacePath } from "./api-client";
import { Button } from "./views";

const platforms = {
  facebook: "Facebook",
  instagram: "Instagram",
  reddit: "Reddit",
  threads: "Threads",
  tiktok: "TikTok",
  twitter: "X",
};
const customOAuth = new Set(["threads", "tiktok", "twitter"]);

export function Connection({ workspaceId, toolkit }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [authorization, setAuthorization] = useState(null);
  const path = workspacePath(workspaceId, `social-connections/${toolkit}`);
  const name = platforms[toolkit];

  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal })
      .then((data) => {
        if (controller.signal.aborted) return;
        setResult(data);
        if (data.status === "active") setAuthorization(null);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [path, refresh]);

  async function connect() {
    setBusy(true);
    setError("");
    setAuthorization(null);
    try {
      const data = await request(path, { method: "POST" });
      if (data.authorization_url) setAuthorization(data.authorization_url);
      else setResult(data);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  const status = result?.status;
  const checking = !result && !error;
  return (
    <>
      {checking && <p role="status">Checking {name} connection…</p>}
      {error && <p className="message message-error" role="alert">{error}</p>}
      {status === "key_missing" && <p>Add the Composio project API key to <code>env/local.env</code> as <code>COMPOSIO_API_KEY</code>, then check again.</p>}
      {status === "config_missing" && <p>Create or enable an auth config for {name} in Composio. {customOAuth.has(toolkit) && "Use your own OAuth app credentials."}</p>}
      {status === "select_config" && <p>Multiple auth configs are available. Set <code>{result.config_name}</code> to the intended auth config ID and check again.</p>}
      {status === "active" && <p role="status">{name} is connected for this project.</p>}
      {status === "not_connected" && !authorization && <p>{name} needs authorization for this project.</p>}
      {toolkit === "instagram" && <p className="hint">Use an Instagram Business or Creator account.</p>}
      {authorization && (
        <>
          <a href={authorization} target="_blank" rel="noopener noreferrer">Authorize {name} in Composio (opens in a new tab)</a>
          <p className="hint">Complete authorization, then return here and check the connection.</p>
        </>
      )}
      <div className="actions">
        {status === "not_connected" && (
          <Button type="button" disabled={busy} onClick={connect}>
            {authorization ? "Create a new authorization link" : `Connect ${name}`}
          </Button>
        )}
        <Button muted type="button" disabled={busy || checking} onClick={() => {
          setResult(null);
          setError("");
          setRefresh((count) => count + 1);
        }}>Check connection</Button>
      </div>
    </>
  );
}

export default function SocialConnections({ workspaceId, options = platforms }) {
  const [toolkit, setToolkit] = useState(() => Object.keys(options)[0]);
  return (
    <section className="card card-pad form-stack">
      <label>Platform
        <select value={toolkit} onChange={(event) => setToolkit(event.target.value)}>
          {Object.entries(options).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <Connection key={toolkit} workspaceId={workspaceId} toolkit={toolkit} />
      {toolkit === "facebook" && <a href="#facebook">Choose and verify the Facebook Page</a>}
    </section>
  );
}
