import { useEffect, useState } from "react";
import { request, workspacePath } from "./api-client";
import Facebook from "./facebook";
import LinkedIn from "./linkedin";
import SocialConnections, { Connection } from "./social-connections";
import { Button } from "./views";

const names = { linkedin: "LinkedIn", instagram: "Instagram", tiktok: "TikTok" };
const otherPlatforms = { reddit: "Reddit", threads: "Threads", twitter: "X" };
const statusMessages = {
  key_missing: "Configure the Composio project API key on the server, then refresh.",
  config_missing: "Enable one custom TikTok OAuth configuration in Composio, then refresh.",
  not_connected: "No profile is assigned to this project.",
  active: "This profile is assigned and connected.",
  disconnected: "The assigned profile is disconnected. Authorize the account again.",
  expired: "Authorization expired. Authorize the account again.",
  failed: "Authorization failed. Check permissions and try again.",
  revoked: "Authorization was revoked. Authorize the account again.",
  inactive: "This connection is inactive. Authorize the account again.",
};

export function ProfileConnection({ workspaceId, platform, savedSelection, onSelection }) {
  const [result, setResult] = useState(null);
  const [authorization, setAuthorization] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const path = workspacePath(workspaceId, `integrations/${platform}`);
  const name = names[platform];

  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal }).then((data) => {
      if (controller.signal.aborted) return;
      setResult(data);
      setError("");
      if (data.candidate || ["expired", "failed", "disconnected", "revoked", "inactive"].includes(data.authorization_status)) {
        setAuthorization("");
      }
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [path, refresh]);

  useEffect(() => {
    if (!authorization || busy) return;
    const recheck = () => {
      if (document.visibilityState === "visible") setRefresh((count) => count + 1);
    };
    window.addEventListener("focus", recheck);
    document.addEventListener("visibilitychange", recheck);
    return () => {
      window.removeEventListener("focus", recheck);
      document.removeEventListener("visibilitychange", recheck);
    };
  }, [authorization, busy]);

  async function act(method, body) {
    setBusy(true);
    setError("");
    try {
      const data = await request(path, { method, body });
      if (method === "POST") {
        setAuthorization(data.authorization_url);
        setResult((previous) => ({ ...previous, candidate: null, authorization_status: "initiated" }));
      } else {
        setAuthorization("");
        setResult(data || { status: "not_connected", selected: null, candidate: null });
        onSelection(platform, data?.selected || null);
        setRefresh((count) => count + 1);
      }
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  const checking = !result && !error;
  const { candidate, status, authorization_status: authorizationStatus } = result || {};
  const selected = result ? result.selected : savedSelection;
  const canConnect = (result || error) && !["key_missing", "config_missing"].includes(status);
  return (
    <div className="form-stack">
      {checking && <p role="status">Checking {name}…</p>}
      {error && <p className="message message-error" role="alert">{error}</p>}
      {selected && <p><strong>{selected.name}</strong></p>}
      {status && <p role="status">{statusMessages[status] || "Check the authorization again."}</p>}
      {platform === "instagram" && <p className="hint">Use an Instagram Business or Creator account.</p>}
      {authorization && (
        <a href={authorization} target="_blank" rel="noopener noreferrer">Authorize {name} in Composio (opens in a new tab)</a>
      )}
      {["initiated", "initializing"].includes(authorizationStatus) && (
        <p className="hint">Finish authorization in Composio, then return here to verify the profile.</p>
      )}
      {!candidate && statusMessages[authorizationStatus] && authorizationStatus !== "active" && (
        <p>{statusMessages[authorizationStatus]}</p>
      )}
      {candidate && <p>Verified profile <strong>{candidate.name}</strong></p>}
      <div className="actions">
        {candidate && (
          <Button type="button" disabled={busy} onClick={() => act("PATCH", { attempt: candidate.attempt, profile: candidate.id })}>
            Use this profile
          </Button>
        )}
        {canConnect && (
          <Button muted={Boolean(candidate || selected)} type="button" disabled={busy} onClick={() => act("POST")}>
            {selected || candidate ? "Authorize another profile" : authorization ? "Create a new authorization link" : `Connect ${name}`}
          </Button>
        )}
        <Button muted type="button" disabled={checking || busy} onClick={() => setRefresh((count) => count + 1)}>Refresh connection</Button>
        {selected && (
          <Button muted type="button" disabled={busy} onClick={() => act("DELETE")}>Remove from project</Button>
        )}
      </div>
      {platform === "linkedin" && <LinkedIn workspaceId={workspaceId} setup />}
    </div>
  );
}

export default function Integrations({ workspaceId, initialPlatform = "" }) {
  const [open, setOpen] = useState(initialPlatform);
  const [selected, setSelected] = useState({});
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "integrations"), { signal: controller.signal }).then(({ platforms, facebook }) => {
      if (controller.signal.aborted) return;
      setError("");
      setSelected({ ...Object.fromEntries(platforms.map(({ platform, selected }) => [platform, selected])), facebook });
    }).catch((failure) => {
      if (!controller.signal.aborted) setError(failure.message);
    });
    return () => controller.abort();
  }, [workspaceId, retry, open]);

  const cards = { facebook: "Facebook", ...names, other: "More platforms" };
  return (
    <div className="form-stack">
      {error && <p role="alert">{error} <Button muted type="button" onClick={() => setRetry((count) => count + 1)}>Retry</Button></p>}
      {Object.entries(cards).map(([platform, title]) => (
        <section key={platform} className="card card-pad form-stack">
          <div className="draft-title">
            <div>
              <h2>{title}</h2>
              {selected[platform] && <p>{selected[platform].name}</p>}
            </div>
            <Button muted type="button" aria-expanded={open === platform} onClick={() => setOpen(open === platform ? "" : platform)}>
              {open === platform ? `Close ${title}` : `Manage ${title}`}
            </Button>
          </div>
          {open === platform && (
            platform === "facebook" ? (
              <>
                <Connection workspaceId={workspaceId} toolkit="facebook" />
                <Facebook workspaceId={workspaceId} />
              </>
            ) : platform === "other" ? (
              <SocialConnections workspaceId={workspaceId} options={otherPlatforms} />
            ) : (
              <ProfileConnection
                workspaceId={workspaceId}
                platform={platform}
                savedSelection={selected[platform]}
                onSelection={(id, profile) => setSelected((previous) => ({ ...previous, [id]: profile }))}
              />
            )
          )}
        </section>
      ))}
    </div>
  );
}
