import { useEffect, useRef, useState } from "react";
import LinkedIn from "./linkedin";
import { request, workspacePath } from "./api-client";
import { formatLabel, RenderPreview } from "./template-preview";
import { Button, DateTime, DeliveryResult, DeliveryStatus, destinations, destinationNames, Empty, Heading, PublishingMode, retryDelivery, safeWebURL, sourceName, Status } from "./views";

export const stages = [
  ["needs_brief", "Needs brief"],
  ["brief_ready", "Brief ready"],
  ["draft", "Draft"],
  ["in_review", "In review"],
  ["approved", "Approved"],
  ["scheduled", "Scheduled"],
];
const stageIds = new Set(stages.map(([id]) => id));
const captionLimits = { facebook: 3000, linkedin: 3000, instagram: 2200, tiktok: 2200, x: 280 };
const platformNames = { facebook: "Facebook", linkedin: "LinkedIn", instagram: "Instagram", tiktok: "TikTok", x: "X" };
const layoutNames = { "news-card": "News & updates", "tip-card": "Educational tips", "insight-card": "Statistics & insights" };
const editable = new Set(["draft", "changes_requested"]);

function normalStage(value) {
  return value === "changes_requested" ? "draft" : value;
}

export function stageOf(item, draft) {
  if (draft) return normalStage(draft.status);
  if (stageIds.has(normalStage(item.stage))) return normalStage(item.stage);
  return item.brief ? "brief_ready" : "needs_brief";
}

function PlatformStrip({ platforms, error, canPublish, navigate }) {
  if (error) {
    return (
      <section className="platform-strip" aria-label="Publishing platforms">
        <p className="hint">Platform status is not available yet. {canPublish && <a href="#platforms" onClick={(event) => { event.preventDefault(); navigate("platforms"); }}>Open Platforms</a>}</p>
      </section>
    );
  }
  if (!platforms) return <p className="hint" role="status">Checking platforms…</p>;
  return (
    <section className="platform-strip" aria-label="Publishing platforms">
      {platforms.map((platform) => (
        <div key={platform.id} className="strip-card" data-connected={platform.connected ? "true" : platform.status === "choose_page" ? "partial" : "false"}>
          <span className="strip-icon" aria-hidden="true">{(platform.name || platform.id).slice(0, 1)}</span>
          <div>
            <strong>{platform.name || platformNames[platform.id] || platform.id}</strong>
            {!platform.connected && platform.status === "choose_page"
              ? <small className="platform-attention">Connected · {canPublish ? <a href="#platforms" onClick={(event) => { event.preventDefault(); navigate("platforms"); }}>choose a Page</a> : "Page not chosen"}</small>
              : platform.connected
              ? <small><span className="dot" aria-hidden="true" />Connected{platform.account ? ` · ${platform.account}` : ""}</small>
              : canPublish
                ? <small><a href="#platforms" onClick={(event) => { event.preventDefault(); navigate("platforms"); }}>Connect</a></small>
                : <small>Not connected</small>}
          </div>
        </div>
      ))}
    </section>
  );
}

function Step({ number, title, state, children }) {
  return (
    <li className="step" data-state={state}>
      <span className="step-number" aria-hidden="true">{number}</span>
      <section className="step-body" aria-label={`Step ${number}: ${title}`}>
        <h3 className="step-title">{title}</h3>
        {children}
      </section>
    </li>
  );
}

function CopyCommand({ command }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="command">
      <code>{command}</code>
      <Button muted type="button" onClick={() => {
        navigator.clipboard?.writeText(command).then(() => setCopied(true), () => setCopied(false));
      }}>{copied ? "Copied" : "Copy"}</Button>
      <span className="sr-only" role="status">{copied ? "Command copied" : ""}</span>
    </div>
  );
}

function lines(value) {
  return String(value || "").split("\n").map((entry) => entry.trim()).filter(Boolean);
}

function tags(value) {
  return String(value || "").split(/[\s,]+/).map((entry) => entry.trim()).filter(Boolean)
    .map((entry) => entry.startsWith("#") ? entry : `#${entry}`);
}

// The brief may pick any catalog layout; drafts render it with the project's brand and saved customization.
function layoutGroups(catalog) {
  if (!catalog?.length) return [["", Object.entries(layoutNames)]];
  const groups = new Map();
  for (const entry of catalog) {
    const name = entry.category || "Layouts";
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push([entry.key, entry.name]);
  }
  return [...groups];
}

function layoutName(catalog, key) {
  return catalog?.find((entry) => entry.key === key)?.name || layoutNames[key] || key;
}

function BriefForm({ brief, catalog, pending, onSave, onCancel }) {
  return (
    <form className="form-stack" onSubmit={async (event) => {
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      const platformCaptions = Object.fromEntries(Object.keys(platformNames)
        .map((id) => [id, String(fields[`caption_${id}`] || "").trim()])
        .filter(([, value]) => value));
      const body = {
        angle: fields.angle,
        key_points: lines(fields.key_points).slice(0, 6),
        headline: fields.headline,
        summary: fields.summary,
        caption: fields.caption,
        platform_captions: platformCaptions,
        hashtags: tags(fields.hashtags),
        template_key: fields.template_key,
        prepared_by: brief?.prepared_by || "editor",
      };
      if (await onSave(body)) onCancel();
    }}>
      <label>Angle <input name="angle" required maxLength={300} defaultValue={brief?.angle} placeholder="Why this matters to your audience" /></label>
      <label>Key points <textarea name="key_points" required rows={3} defaultValue={(brief?.key_points || []).join("\n")} placeholder="One point per line" aria-describedby="key-points-hint" /></label>
      <p className="hint" id="key-points-hint">One to six points, one per line.</p>
      <label>Headline <input name="headline" required maxLength={130} defaultValue={brief?.headline} /></label>
      <label>Summary <textarea name="summary" required rows={2} maxLength={600} defaultValue={brief?.summary} /></label>
      <label>Caption <textarea name="caption" required rows={4} maxLength={3000} defaultValue={brief?.caption} /></label>
      <details className="disclosure">
        <summary>Platform-specific captions (optional)</summary>
        <div className="form-stack">
          {Object.entries(platformNames).map(([id, name]) => (
            <label key={id}>{name} caption <textarea name={`caption_${id}`} rows={2} maxLength={captionLimits[id]} defaultValue={brief?.platform_captions?.[id] || ""} placeholder="Uses the main caption when empty" /></label>
          ))}
        </div>
      </details>
      <label>Hashtags <input name="hashtags" defaultValue={(brief?.hashtags || []).join(" ")} placeholder="#education #exams" aria-describedby="hashtags-hint" /></label>
      <p className="hint" id="hashtags-hint">Up to ten, separated by spaces.</p>
      <label>Layout <select name="template_key" defaultValue={brief?.template_key || ""}>
        <option value="">Project default</option>
        {layoutGroups(catalog).map(([group, options]) => {
          const list = options.map(([key, name]) => <option key={key} value={key}>{name}</option>);
          return group ? <optgroup key={group} label={group}>{list}</optgroup> : list;
        })}
      </select></label>
      <div className="actions">
        <Button muted type="button" onClick={onCancel}>Cancel</Button>
        <Button type="submit" disabled={pending}>Save brief</Button>
      </div>
    </form>
  );
}

function BriefStep({ item, workspace, catalog, canEdit, pending, onSaveBrief }) {
  const [editing, setEditing] = useState(false);
  const brief = item.brief;
  if (editing) return <BriefForm brief={brief} catalog={catalog} pending={pending} onSave={onSaveBrief} onCancel={() => setEditing(false)} />;
  if (!brief) {
    return (
      <div className="form-stack">
        <p>No brief yet. Claude Code prepares the angle, headline and captions for waiting items. Run this in Claude Code from the project folder:</p>
        <CopyCommand command={`/prepare-context ${workspace?.slug || ""} ${item.id}`.replace(/\s+/g, " ").trim()} />
        {canEdit && <div className="actions"><Button muted type="button" onClick={() => setEditing(true)}>Write brief manually</Button></div>}
      </div>
    );
  }
  return (
    <div className="form-stack">
      <dl className="draft-fields">
        <div><dt>Angle</dt><dd>{brief.angle || "—"}</dd></div>
        {brief.key_points?.length > 0 && <div><dt>Key points</dt><dd><ul className="plain-list">{brief.key_points.map((point) => <li key={point}>{point}</li>)}</ul></dd></div>}
        <div><dt>Headline</dt><dd>{brief.headline || "—"}</dd></div>
        <div><dt>Summary</dt><dd>{brief.summary || "—"}</dd></div>
        <div><dt>Caption</dt><dd>{brief.caption || "—"}</dd></div>
        {Object.entries(brief.platform_captions || {}).filter(([, value]) => value).map(([id, value]) => (
          <div key={id}><dt>{platformNames[id] || id} caption</dt><dd>{value}</dd></div>
        ))}
        {brief.hashtags?.length > 0 && <div><dt>Hashtags</dt><dd>{brief.hashtags.join(" ")}</dd></div>}
        <div><dt>Layout</dt><dd>{brief.template_key ? layoutName(catalog, brief.template_key) : "Project default"}</dd></div>
      </dl>
      <p className="hint">Prepared by {brief.prepared_by || "editor"}{brief.updated_at ? <> · <DateTime value={brief.updated_at} timezone={workspace?.timezone} /></> : null}</p>
      {canEdit && <div className="actions"><Button muted type="button" onClick={() => setEditing(true)}>Edit brief</Button></div>}
    </div>
  );
}

function activeVersions(registry) {
  return (registry?.templates ?? []).flatMap((template) => {
    const version = template.versions.find(({ id }) => id === template.active_version_id);
    return version ? [{ ...version, name: template.name }] : [];
  });
}

function DraftForm({ draft, registry, pending, onSave, setDirty, dirty }) {
  const versions = activeVersions(registry);
  const known = versions.some(({ id }) => id === draft.template_version_id);
  return (
    <form className="form-stack" onChange={() => setDirty(true)} onSubmit={async (event) => {
      event.preventDefault();
      const fields = Object.fromEntries(new FormData(event.currentTarget));
      const versionId = Number(fields.template_version_id);
      if (versionId && versionId !== draft.template_version_id) fields.template_version_id = versionId;
      else delete fields.template_version_id;
      if (await onSave(fields)) setDirty(false);
    }}>
      {versions.length > 0 && (
        <label>Template <select name="template_version_id" defaultValue={draft.template_version_id ?? ""}>
          {!draft.template_version_id && <option value="">Project default</option>}
          {draft.template_version_id && !known && <option value={draft.template_version_id}>Current template</option>}
          {versions.map((version) => <option key={version.id} value={version.id}>{version.name} · {formatLabel(version.format)}</option>)}
        </select></label>
      )}
      <details className="disclosure">
        <summary>Edit post text</summary>
        <div className="form-stack">
          <label>Title <input name="title" defaultValue={draft.title} required maxLength={200} /></label>
          <label>Summary <textarea name="summary" defaultValue={draft.summary} rows={3} required maxLength={1200} /></label>
          <label>Caption <textarea name="caption" defaultValue={draft.caption} required rows={5} maxLength={3000} /></label>
        </div>
      </details>
      <div className="actions"><Button muted type="submit" disabled={pending || !dirty}>Save changes</Button></div>
    </form>
  );
}

function DraftImage({ draft, refreshPreview, pending }) {
  const rendering = draft.render_status === "pending";
  const [polls, setPolls] = useState(0);
  useEffect(() => {
    if (!rendering || polls >= 24) return undefined;
    const timer = window.setTimeout(() => { setPolls((count) => count + 1); refreshPreview(); }, 5000);
    return () => window.clearTimeout(timer);
  }, [rendering, polls, refreshPreview]);
  return (
    <div className="design-preview">
      {rendering && (
        <div className="actions render-pending">
          <p role="status"><span className="spinner" aria-hidden="true" />Rendering the PNG…</p>
          <Button muted type="button" onClick={refreshPreview} disabled={pending}>Check again</Button>
        </div>
      )}
      {draft.image_url || draft.preview_url
        ? <RenderPreview key={draft.revision} preview={draft} title={"Rendered post for " + draft.title} />
        : <div className="preview-placeholder"><span>Draft preview</span><strong>{draft.title}</strong></div>}
    </div>
  );
}

function PostMock({ platform, draft, caption, hashtags }) {
  return (
    <article className="post-mock" aria-label={`${platformNames[platform] || platform} post preview`}>
      <header className="post-mock-head"><span className="strip-icon" aria-hidden="true">{(platformNames[platform] || platform).slice(0, 1)}</span><strong>{platformNames[platform] || platform}</strong></header>
      <div className="post-mock-body">
        <div className="post-mock-image">
          {draft.image_url || draft.preview_url
            ? <RenderPreview key={draft.revision} preview={draft} title={`${platformNames[platform] || platform} image for ${draft.title}`} />
            : <div className="preview-placeholder"><strong>{draft.title}</strong></div>}
        </div>
        <div className="post-mock-caption">
          <p>{caption || "—"}</p>
          {hashtags?.length > 0 && !hashtags.every((tag) => caption?.includes(tag)) && <p className="post-mock-tags">{hashtags.join(" ")}</p>}
        </div>
      </div>
    </article>
  );
}

function readiness(platforms) {
  return Object.fromEntries((platforms || []).map((entry) => [entry.id, entry]));
}

function ReviewStep({ draft, brief, platforms, live, canEdit, canReview, pending, dirty, onAction }) {
  const previewIds = [...new Set(["facebook", "linkedin", ...Object.keys(brief?.platform_captions || {}).filter((id) => brief.platform_captions[id])])];
  const [platform, setPlatform] = useState(previewIds[0]);
  const [chosen, setChosen] = useState(draft.destinations?.length ? draft.destinations : destinations.map(([id]) => id));
  const platformRows = readiness(platforms);
  const caption = brief?.platform_captions?.[platform] || (["facebook", "linkedin"].includes(platform) ? draft.caption : brief?.caption || draft.caption);
  const canSubmit = canEdit && editable.has(draft.status);
  return (
    <div className="form-stack">
      <div className="segmented" role="group" aria-label="Preview platform">
        {previewIds.map((id) => <button key={id} type="button" aria-pressed={platform === id} onClick={() => setPlatform(id)}>{platformNames[id] || id}</button>)}
      </div>
      <PostMock platform={platform} draft={draft} caption={caption} hashtags={brief?.hashtags} />
      {draft.review_note && <p className="message review-note"><strong>Review feedback</strong> {draft.review_note}</p>}
      {canSubmit ? (
        <form className="form-stack" onSubmit={(event) => {
          event.preventDefault();
          onAction(draft.id, "submit", { destinations: chosen });
        }}>
          <fieldset className="checks">
            <legend>Send to</legend>
            {destinations.map(([id, name]) => {
              const row = platformRows[id];
              const notReady = row && row.ready === false;
              // In live mode an unready platform cannot be chosen; it can still be unticked.
              const blocked = live && notReady && !chosen.includes(id);
              return (
                <label key={id} className={blocked ? "check-blocked" : undefined}>
                  <input type="checkbox" checked={chosen.includes(id)} disabled={blocked} onChange={(event) => setChosen((current) => event.target.checked ? [...current, id] : current.filter((value) => value !== id))} /> {name}
                  {notReady && <small className="destination-hint"> · {live ? row.ready_reason : `${row.ready_reason} Simulated only.`}</small>}
                </label>
              );
            })}
          </fieldset>
          {dirty && <p className="hint">Save your design changes before submitting.</p>}
          {draft.render_status === "pending" && <p className="hint">Wait for the PNG render before submitting.</p>}
          <div className="actions"><Button type="submit" disabled={pending || dirty || !chosen.length || draft.render_status === "pending"}>Submit for approval</Button></div>
        </form>
      ) : <p className="hint">Destinations: {destinationNames(draft.destinations)}</p>}
      {draft.status === "in_review" && (canReview ? (
        <div className="form-stack review-actions">
          <div className="actions"><Button type="button" disabled={pending} onClick={() => onAction(draft.id, "approve", { revision: draft.revision })}>Approve revision {draft.revision}</Button></div>
          <form className="form-stack" onSubmit={(event) => {
            event.preventDefault();
            onAction(draft.id, "request-changes", { revision: draft.revision, reason: new FormData(event.currentTarget).get("reason") });
          }}>
            <label>Request changes <textarea required rows={2} name="reason" placeholder="Explain what needs to change" /></label>
            <div className="actions"><Button muted type="submit" disabled={pending}>Request changes</Button></div>
          </form>
        </div>
      ) : <p className="hint">Waiting for a reviewer to approve revision {draft.revision}.</p>)}
    </div>
  );
}

function PublishStep({ draft, workspace, workspaceId, deliveries, platforms, live, canPublish, pending, onSchedule }) {
  const [updates, setUpdates] = useState({});
  const [retryError, setRetryError] = useState("");
  const [busy, setBusy] = useState(null);
  const own = deliveries.filter(({ draft_id: id }) => id === draft.id).map((delivery) => updates[delivery.id] || delivery);
  const rows = readiness(platforms);
  const unready = (draft.destinations || []).filter((id) => rows[id]?.ready === false);

  async function retry(delivery) {
    setBusy(delivery.id);
    setRetryError("");
    try {
      const updated = await retryDelivery(workspaceId, delivery);
      if (updated) setUpdates((current) => ({ ...current, [updated.id]: { ...delivery, ...updated } }));
    } catch (failure) {
      setRetryError(failure.message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="form-stack">
      <PublishingMode live={live} />
      {draft.status === "approved" && unready.length > 0 && (
        <p className={live ? "message message-error" : "hint"}>
          {unready.map((id) => `${platformNames[id] || id}: ${rows[id].ready_reason}`).join(" ")}
          {live ? " Fix it in Platforms, or request changes and remove that destination, before scheduling." : " These will be simulated."}
        </p>
      )}
      {draft.status === "approved" && (canPublish ? (
        <form className="form-stack" onSubmit={(event) => {
          event.preventDefault();
          const date = new Date(new FormData(event.currentTarget).get("scheduled_at"));
          if (Number.isNaN(date.getTime())) return;
          onSchedule(draft, { scheduled_at: date.toISOString(), destinations: draft.destinations?.length ? draft.destinations : destinations.map(([id]) => id) });
        }}>
          <label>Publish at <input type="datetime-local" name="scheduled_at" required /></label>
          <p className="hint">Approved revision {draft.revision} goes to {destinationNames(draft.destinations)}. Time uses your browser time zone.</p>
          <div className="actions"><Button type="submit" disabled={pending}>Schedule deliveries</Button></div>
        </form>
      ) : <p className="hint">The project owner schedules approved revisions.</p>)}
      {draft.status === "approved" && canPublish && <LinkedIn key={workspaceId + "-" + draft.id + "-" + draft.revision} workspaceId={workspaceId} draft={draft} />}
      {own.length > 0 ? (
        <ul className="delivery-list">
          {own.map((delivery) => (
            <li key={delivery.id}>
              <strong>{platformNames[delivery.destination] || delivery.destination}</strong>
              <span>Revision {delivery.revision} · <DateTime value={delivery.scheduled_at} timezone={workspace?.timezone} /></span>
              <DeliveryStatus value={delivery.status} />
              <DeliveryResult delivery={delivery} timezone={workspace?.timezone} canRetry={canPublish} busy={busy === delivery.id} onRetry={retry} />
            </li>
          ))}
        </ul>
      ) : draft.status !== "approved" && <p className="hint">Deliveries appear here after approval and scheduling.</p>}
      {retryError && <p className="message message-error" role="alert">{retryError}</p>}
    </div>
  );
}

function ItemDetail({ item, draft, props }) {
  const { workspace, workspaceId, registry, platforms, livePublishing, deliveries, canEdit, canReview, canPublish, pending,
    onSaveBrief, onCreateDraft, onApplyBrief, onSaveDraft, onDraftAction, onSchedule, refreshPreview, renderHistory } = props;
  const [dirty, setDirty] = useState(false);
  const [history, setHistory] = useState(false);
  const url = safeWebURL(item.url);
  const stage = stageOf(item, draft);
  const index = stages.findIndex(([id]) => id === stage);
  const done = (step) => index > step ? "done" : index === step ? "current" : "todo";
  return (
    <article className="card item-detail" aria-label={item.title}>
      <header className="item-detail-head">
        <h2>{draft?.title || item.brief?.headline || item.title}</h2>
        {draft ? <Status value={draft.status} /> : <Status value={stage} />}
      </header>
      <ol className="stepper">
        <Step number={1} title="Source" state="done">
          {(draft?.title || item.brief?.headline) && <p><strong>{item.title}</strong></p>}
          <p className="hint">{sourceName(item.source)}{item.page ? ` · Page ${item.page}` : ""}</p>
          {item.summary && <p>{item.summary}</p>}
          {url && <a href={url} rel="noreferrer" target="_blank">Open original <span className="sr-only">(opens in a new tab)</span></a>}
        </Step>
        <Step number={2} title="Brief" state={item.brief ? "done" : "current"}>
          <BriefStep key={item.id + "-" + (item.brief?.updated_at || "none")} item={item} workspace={workspace} catalog={registry?.catalog} canEdit={canEdit} pending={pending} onSaveBrief={(body) => onSaveBrief(item.id, body)} />
        </Step>
        <Step number={3} title="Design" state={draft ? (editable.has(draft.status) ? "current" : "done") : item.brief ? "current" : "todo"}>
          {draft ? (
            <div className="design-grid">
              <DraftImage draft={draft} refreshPreview={refreshPreview} pending={pending} />
              {canEdit && editable.has(draft.status) ? (
                <div className="form-stack">
                  <DraftForm key={draft.id + "-" + draft.revision} draft={draft} registry={registry} pending={pending} onSave={(fields) => onSaveDraft(draft.id, fields)} setDirty={setDirty} dirty={dirty} />
                  {item.brief && <div className="actions"><Button muted type="button" disabled={pending} onClick={() => onApplyBrief(item.id)}>Update draft from brief</Button></div>}
                </div>
              ) : <p className="hint">Revision {draft.revision}{editable.has(draft.status) ? "" : " is locked while it is reviewed or scheduled."}</p>}
            </div>
          ) : canEdit ? (
            <div className="form-stack">
              <p>{item.brief ? "Render the brief into the chosen layout." : "You can create a draft now, but a brief gives better captions."}</p>
              <div className="actions"><Button type="button" disabled={pending} onClick={() => onCreateDraft(item.id)}>Create draft</Button></div>
            </div>
          ) : <p className="hint">An editor creates the draft.</p>}
        </Step>
        <Step number={4} title="Review" state={draft ? done(3) : "todo"}>
          {draft
            ? <ReviewStep key={draft.id + "-" + draft.revision + "-" + draft.status} draft={draft} brief={item.brief} platforms={platforms} live={livePublishing} canEdit={canEdit} canReview={canReview} pending={pending} dirty={dirty} onAction={onDraftAction} />
            : <p className="hint">Preview each platform's post here once the draft exists.</p>}
        </Step>
        <Step number={5} title="Publish" state={draft ? done(4) : "todo"}>
          {draft
            ? <PublishStep draft={draft} workspace={workspace} workspaceId={workspaceId} deliveries={deliveries} platforms={platforms} live={livePublishing} canPublish={canPublish} pending={pending} onSchedule={onSchedule} />
            : <p className="hint">Schedule after approval.</p>}
        </Step>
      </ol>
      {draft && (
        <details className="disclosure history" onToggle={(event) => setHistory(event.currentTarget.open)}>
          <summary>Revision history</summary>
          {history && renderHistory(draft)}
        </details>
      )}
    </article>
  );
}

export default function Pipeline(props) {
  const { workspaceId, items, drafts, refreshKey, canPublish, navigate, initialStage } = props;
  const [summary, setSummary] = useState(null);
  const [stage, setStage] = useState(stageIds.has(initialStage) ? initialStage : null);
  const [itemId, setItemId] = useState(null);
  const detailRef = useRef(null);
  const followed = useRef(null);

  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "pipeline"), { signal: controller.signal })
      .then(async (result) => {
        if (controller.signal.aborted) return;
        setSummary({ result });
        // pipeline/ reports Facebook as connected only after a Page is chosen; flag an
        // authorized account that still needs its Page.
        const facebook = result?.platforms?.find(({ id }) => id === "facebook");
        if (!facebook || facebook.connected) return;
        const account = await request(workspacePath(workspaceId, "social-connections/facebook"), { signal: controller.signal }).catch(() => null);
        if (account?.status === "active" && !controller.signal.aborted) {
          setSummary({ result: { ...result, platforms: result.platforms.map((entry) => entry === facebook ? { ...entry, status: "choose_page" } : entry) } });
        }
      })
      .catch((error) => { if (!controller.signal.aborted) setSummary({ error: error.message }); });
    return () => controller.abort();
  }, [workspaceId, refreshKey]);

  useEffect(() => {
    if (stageIds.has(initialStage)) setStage(initialStage);
  }, [initialStage]);

  const draftById = new Map(drafts.map((draft) => [draft.id, draft]));
  const rows = items.map((item) => {
    const draft = item.draft_id ? draftById.get(item.draft_id) : null;
    return { item, draft, stage: stageOf(item, draft) };
  });
  const computed = Object.fromEntries(stages.map(([id]) => [id, rows.filter((row) => row.stage === id).length]));
  // Counts come from the same item list the tabs show (each item carries the server's
  // stage), so they never disagree while pipeline/ is still reloading.
  const counts = computed;
  const firstStage = stages.find(([id]) => computed[id])?.[0] ?? "needs_brief";
  const activeStage = stage ?? firstStage;
  const shown = rows.filter((row) => row.stage === activeStage);
  const selected = rows.find((row) => row.item.id === itemId) ?? shown[0];

  // Pin the shown item so a reload never swaps it for another one.
  useEffect(() => {
    if (selected && itemId === null) setItemId(selected.item.id);
  }, [selected?.item.id, itemId]); // eslint-disable-line react-hooks/exhaustive-deps

  // Follow the selected item when an action moves it to another stage.
  useEffect(() => {
    if (!selected) return;
    const previous = followed.current;
    if (previous?.id === selected.item.id && previous.stage !== selected.stage) setStage(selected.stage);
    followed.current = { id: selected.item.id, stage: selected.stage };
  }, [selected?.item.id, selected?.stage]); // eslint-disable-line react-hooks/exhaustive-deps

  function choose(id) {
    setItemId(id);
    if (window.matchMedia("(max-width: 900px)").matches) {
      window.requestAnimationFrame(() => detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }));
    }
  }

  return (
    <>
      <Heading title="Pipeline" description="Source → brief → design → review → publish. Everything is checked here before it is sent." />
      <PlatformStrip platforms={summary?.result?.platforms} error={summary?.error} canPublish={canPublish} navigate={navigate} />
      <div className="stage-tabs" role="tablist" aria-label="Pipeline stages">
        {stages.map(([id, name]) => (
          <button key={id} type="button" role="tab" aria-selected={activeStage === id} id={`stage-${id}`} aria-controls="stage-panel"
            onClick={() => { setStage(id); setItemId(null); }}>
            {name} <span className="count">{counts[id] ?? 0}</span>
          </button>
        ))}
      </div>
      <div className="pipeline-grid" id="stage-panel" role="tabpanel" aria-labelledby={`stage-${activeStage}`}>
        <div className="item-list">
          {shown.length ? shown.map(({ item, draft }) => (
            <button key={item.id} type="button" className="item-row" aria-current={selected?.item.id === item.id ? "true" : undefined} onClick={() => choose(item.id)}>
              <strong>{draft?.title || item.brief?.headline || item.title}</strong>
              <small>{sourceName(item.source)}{draft?.status === "changes_requested" ? " · changes requested" : ""}</small>
              {(item.brief?.summary || item.summary) && <span className="item-summary">{item.brief?.summary || item.summary}</span>}
            </button>
          )) : <Empty>{items.length ? "Nothing in this stage." : "Add a feed or upload a paper in Sources to fill the pipeline."}</Empty>}
        </div>
        <div ref={detailRef} className="detail-column">
          {selected && <ItemDetail key={selected.item.id} item={selected.item} draft={selected.draft} props={{ ...props, platforms: summary?.result?.platforms, livePublishing: summary?.result?.live_publishing }} />}
        </div>
      </div>
    </>
  );
}
