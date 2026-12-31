import { useEffect, useState } from "react";
import { request, workspacePath } from "./api-client";
import { Button } from "./views";

export default function LinkedIn({ workspaceId, draft, setup = false }) {
  const [connection, setConnection] = useState(null);
  const [authorization, setAuthorization] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [retried, setRetried] = useState(0);
  const [target, setTarget] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "linkedin"), { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setConnection(data);
      })
      .catch((error) => {
        if (error.name !== "AbortError") setError(error.message);
      });
    return () => controller.abort();
  }, [workspaceId, retried]);

  async function act(path, body) {
    setBusy(true);
    setError("");
    try {
      const result = await request(workspacePath(workspaceId, path), { method: "POST", body });
      if (result.authorization_url) setAuthorization(result.authorization_url);
      setRetried((count) => count + 1);
    } catch (error) {
      setError(error.message);
    } finally {
      setBusy(false);
    }
  }

  const attempted = connection?.publications.find((result) => result.draft_id === draft?.id);
  const destinations = connection?.destinations || [];
  const destination = destinations.find((entry) => entry.destination === target) || destinations[0];
  const canSend = draft?.status === "approved" && draft.image_url && draft.destinations?.includes("linkedin") && !attempted;
  if (setup && !connection?.author && !error) return null;
  return (
    <section className="card card-pad form-stack">
      <h2>{setup ? "Previously configured LinkedIn author" : "Publish to LinkedIn"}</h2>
      {error && <p className="message message-error" role="alert">{error}</p>}
      {!connection && !error && <p role="status">Checking connection…</p>}
      {setup && connection && !connection.configured && <p>Check the project key and the configured LinkedIn auth config.</p>}
      {setup && connection?.configured && <p>Connection status {connection.status.replaceAll("_", " ")}.</p>}
      {setup && connection?.author && <p><strong>{connection.author}</strong></p>}
      {authorization && (
        <a href={authorization} target="_blank" rel="noopener noreferrer">Continue to Composio to authorize LinkedIn</a>
      )}
      {attempted && <p role="status">Live send: {attempted.status.replaceAll("_", " ")}. If the outcome is unconfirmed, check LinkedIn before taking further action.</p>}
      {!setup && canSend && destinations.length > 1 && (
        <label>LinkedIn destination
          <select value={destination.destination} onChange={(event) => setTarget(event.target.value)}>
            {destinations.map((entry) => <option key={entry.destination} value={entry.destination}>{entry.label}</option>)}
          </select>
        </label>
      )}
      {!setup && canSend && destinations.length === 1 && <p>Destination <strong>{destination.label}</strong></p>}
      <div className="actions">
        {setup && connection?.configured && connection.status !== "active" && !authorization && (
          <Button disabled={busy} onClick={() => act("linkedin/connect")}>Create authorization link</Button>
        )}
        {setup && <Button muted disabled={busy} onClick={() => { setError(""); setRetried((count) => count + 1); }}>Refresh connection</Button>}
        {!setup && connection && !destination && <a href="#linkedin">Choose a LinkedIn account in Platforms</a>}
        {!setup && destination && canSend && (
          <Button disabled={busy} onClick={() => {
            if (window.confirm("Publish revision " + draft.revision + " now to " + destination.label + "? This will create a real LinkedIn post.")) {
              act("drafts/" + draft.id + "/publish-linkedin", {
                revision: draft.revision,
                author: destination.author,
                destination: destination.destination,
                selection_version: destination.selection_version,
              });
            }
          }}>Publish approved PNG now</Button>
        )}
      </div>
    </section>
  );
}
