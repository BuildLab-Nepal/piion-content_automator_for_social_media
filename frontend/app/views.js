import { useEffect, useState } from "react";
import { request, workspacePath } from "./api-client";

export const destinations = [
  ["facebook", "Facebook"],
  ["linkedin", "LinkedIn"],
];

export function Status({ value }) {
  return <span className="status" data-status={value}>{String(value || "unknown").replaceAll("_", " ")}</span>;
}

export function Empty({ children }) {
  return <p className="empty">{children}</p>;
}

export function Heading({ title, description, children }) {
  return (
    <header className="page-heading">
      <div><h1>{title}</h1><p>{description}</p></div>
      {children}
    </header>
  );
}

export function Button({ children, muted = false, ...props }) {
  return <button className={muted ? "button button-muted" : "button"} {...props}>{children}</button>;
}

function Table({ headers, children, className }) {
  return (
    <div className={className ? `table-wrap ${className}` : "table-wrap"} tabIndex={0} aria-label={headers.join(", ")}>
      <table>
        <thead><tr>{headers.map((header) => <th key={header} scope="col">{header}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

export function DateTime({ value, timezone }) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return (
    <time dateTime={value}>
      {new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: timezone || "UTC",
      }).format(date)}
    </time>
  );
}

export function Projects({ workspaces, workspaceId, onCreate, onSwitch, pending }) {
  const [showForm, setShowForm] = useState(workspaces.length === 0);
  function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = Object.fromEntries(new FormData(form));
    onCreate(fields).then((created) => {
      if (created) {
        form.reset();
        setShowForm(false);
      }
    });
  }

  return (
    <>
      <Heading title="Projects" description="Manage content workspaces for each brand or project.">
        {!showForm && <Button type="button" onClick={() => setShowForm(true)}>Add project</Button>}
      </Heading>
      {showForm && (
        <form className="card card-pad form-stack" onSubmit={submit}>
          <h2>New project</h2>
          <label>Project name <input autoFocus required name="name" maxLength={120} placeholder="biiQuiz Education" /></label>
          <label>Workspace slug <input required name="slug" maxLength={100} pattern="[a-z0-9]+(-[a-z0-9]+)*" placeholder="biiquiz-education" /></label>
          <label>Default time zone <input required name="timezone" defaultValue="Asia/Kathmandu" /></label>
          <div className="actions">
            {workspaces.length > 0 && <Button muted type="button" onClick={() => setShowForm(false)}>Cancel</Button>}
            <Button type="submit" disabled={pending}>Create project</Button>
          </div>
        </form>
      )}
      {workspaces.length > 0 && (
        <Table headers={["Project", "Workspace slug", "Time zone", "Action"]}>
          {workspaces.map((workspace) => (
            <tr key={workspace.id}>
              <th scope="row">{workspace.name}</th><td>{workspace.slug}</td><td>{workspace.timezone}</td>
              <td>{workspace.id === workspaceId ? <Status value="current" /> : <Button muted type="button" disabled={pending} onClick={() => onSwitch(workspace.id)}>Open project</Button>}</td>
            </tr>
          ))}
        </Table>
      )}
    </>
  );
}

export function Sources({ sources, onCreate, onRefresh, pending, navigate, canEdit }) {
  const [kind, setKind] = useState("rss");
  const [showForm, setShowForm] = useState(sources.length === 0);
  function submit(event) {
    event.preventDefault();
    const form = event.currentTarget;
    const fields = new FormData(form);
    fields.set("kind", kind);
    onCreate(kind === "paper" ? fields : Object.fromEntries(fields)).then((created) => {
      if (created) {
        form.reset();
        setShowForm(false);
      }
    });
  }

  return (
    <>
      <Heading title="Sources & papers" description="Manage recurring RSS feeds and one-off PDF source documents.">
        {canEdit && !showForm && <Button type="button" onClick={() => setShowForm(true)}>Add source</Button>}
      </Heading>
      {canEdit && showForm && (
        <form className="card card-pad form-stack" onSubmit={submit}>
          <h2>Add source</h2>
          <label>Source type <select value={kind} onChange={(event) => setKind(event.target.value)}>
            <option value="rss">RSS feed</option><option value="paper">PDF paper</option>
          </select></label>
          <label>Title <input required name="title" maxLength={200} /></label>
          {kind === "rss"
            ? <label>Feed URL <input required name="url" type="url" placeholder="https://your-site.example/feed/" /></label>
            : <label>PDF file <input required name="file" type="file" accept=".pdf,application/pdf" /></label>}
          {kind === "rss" && <p className="hint">Enter an RSS or Atom feed from an approved website. Use https://example.org/education.xml to try the offline example.</p>}
          <div className="actions">
            {sources.length > 0 && <Button muted type="button" onClick={() => setShowForm(false)}>Cancel</Button>}
            <Button type="submit" disabled={pending}>{kind === "rss" ? "Add feed" : "Upload paper"}</Button>
          </div>
        </form>
      )}
      {sources.length > 0 && (
        <Table headers={["Source", "Type", "Status", "Action"]}>
          {sources.map((source) => {
            const feed = source.kind === "rss" ? safeWebURL(source.url) : null;
            return (
              <tr key={source.id}>
                <th scope="row">{source.title || source.name}
                  {feed && (
                    <small className="row-summary"><a href={feed} rel="noreferrer" target="_blank">{new URL(feed).hostname}</a></small>
                  )}
                </th>
                <td>{source.kind === "paper" ? "PDF paper" : "RSS feed"}</td>
                <td><Status value={source.status} /></td>
                <td>{canEdit && source.kind === "rss" && <Button muted type="button" disabled={pending} onClick={() => onRefresh(source.id)}>Refresh feed</Button>}</td>
              </tr>
            );
          })}
        </Table>
      )}
      {!canEdit && sources.length === 0 && <Empty>No sources have been added to this project.</Empty>}
      <div className="actions"><Button muted type="button" onClick={() => navigate("pipeline")}>Open pipeline</Button></div>
    </>
  );
}

export function sourceName(source) {
  return source && typeof source === "object" ? source.title || source.name || "Source" : source || "—";
}

export function safeWebURL(value) {
  try {
    const parsed = new URL(value);
    return ["http:", "https:"].includes(parsed.protocol) ? parsed.href : null;
  } catch {
    return null;
  }
}

export function destinationNames(values) {
  return (values?.length ? values : destinations.map(([value]) => value))
    .map((value) => destinations.find(([key]) => key === value)?.[1] || value)
    .join(", ");
}

const deliveryLabels = {
  scheduled: "Scheduled", sending: "Sending", published: "Published", failed: "Failed",
  uncertain: "Uncertain", mock_published: "Mock published",
};

export function DeliveryStatus({ value }) {
  return <span className="status" data-status={value}>{deliveryLabels[value] || String(value || "unknown").replaceAll("_", " ")}</span>;
}

export function PublishingMode({ live }) {
  if (live === undefined || live === null) return null;
  return live ? (
    <p className="publish-mode publish-mode-live" role="status"><strong>Live publishing on.</strong> The publishing worker sends due posts to the connected accounts.</p>
  ) : (
    <p className="publish-mode" role="status"><strong>Live publishing is off.</strong> Scheduled posts are simulated and nothing is sent.</p>
  );
}

export function DeliveryResult({ delivery, timezone, canRetry, busy, onRetry }) {
  const link = safeWebURL(delivery.post_url);
  const retryable = canRetry && ["failed", "uncertain"].includes(delivery.status);
  return (
    <div className="delivery-result">
      {delivery.sent_at && <small>Sent <DateTime value={delivery.sent_at} timezone={timezone} /></small>}
      {link && <a href={link} rel="noreferrer" target="_blank">View post</a>}
      {delivery.last_error && <small className="delivery-error">{delivery.last_error}</small>}
      {delivery.attempts > 1 && <small>{delivery.attempts} attempts</small>}
      {retryable && (
        <Button muted type="button" disabled={busy} onClick={() => onRetry(delivery)}>
          {delivery.status === "uncertain" ? "Retry anyway" : "Retry"}
        </Button>
      )}
    </div>
  );
}

export async function retryDelivery(workspaceId, delivery) {
  let body = {};
  if (delivery.status === "uncertain") {
    if (!window.confirm("Check the Page first — retrying may post twice. Retry only if the post is not there.")) return null;
    body = { confirm_not_posted: true };
  }
  return request(workspacePath(workspaceId, `deliveries/${delivery.id}/retry`), { method: "POST", body });
}

export function Publishing({ deliveries, timezone, workspaceId: givenWorkspace }) {
  const [rows, setRows] = useState(deliveries);
  const [summary, setSummary] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState("");
  const workspaceId = givenWorkspace ?? deliveries[0]?.workspace_id ?? null;

  useEffect(() => setRows(deliveries), [deliveries]);

  // The worker changes delivery state in the background; refresh while this page is open.
  useEffect(() => {
    if (!workspaceId) return undefined;
    const controller = new AbortController();
    const load = () => {
      request(workspacePath(workspaceId, "pipeline"), { signal: controller.signal })
        .then((result) => setSummary(result)).catch(() => {});
      request(workspacePath(workspaceId, "deliveries"), { signal: controller.signal })
        .then((result) => Array.isArray(result) && setRows(result)).catch(() => {});
    };
    load();
    const timer = window.setInterval(load, 20000);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [workspaceId]);

  async function retry(delivery) {
    setBusy(delivery.id);
    setError("");
    try {
      const updated = await retryDelivery(workspaceId, delivery);
      if (updated) setRows((current) => current.map((row) => row.id === updated.id ? { ...row, ...updated } : row));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <>
      <Heading title="Publishing" description={`Every scheduled post and what happened to it. Times are shown in ${timezone || "UTC"}.`} />
      <PublishingMode live={summary?.live_publishing} />
      {error && <p className="message message-error" role="alert">{error}</p>}
      {rows.length ? (
        <Table className="delivery-table" headers={["Post", "Destination", "Scheduled time", "Status", "Result"]}>
          {rows.map((delivery) => (
            <tr key={delivery.id || `${delivery.draft_id}-${delivery.destination}`}>
              <th scope="row">{delivery.title || `Draft ${delivery.draft_id}`}</th>
              <td>{destinations.find(([value]) => value === delivery.destination)?.[1] || delivery.destination}</td>
              <td><DateTime value={delivery.scheduled_at} timezone={timezone} /></td>
              <td><DeliveryStatus value={delivery.status} /></td>
              <td><DeliveryResult delivery={delivery} timezone={timezone} canRetry={summary?.can_publish} busy={busy === delivery.id} onRetry={retry} /></td>
            </tr>
          ))}
        </Table>
      ) : <Empty>Scheduled deliveries appear here once an approved post is queued.</Empty>}
    </>
  );
}
