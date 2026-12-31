import { useEffect, useState } from "react";
import { Button, Empty, Heading, Status } from "./views";

import { request, workspacePath } from "./api-client";
import { isCustomized, TemplateCard, TemplateEditor } from "./template-editor";
import { formatLabel, RenderPreview } from "./template-preview";

function TemplateCreate({ catalog, onAction, pending, onCreated }) {
  if (!catalog.length) return <Empty>No template layouts are available.</Empty>;
  return (
    <form className="card card-pad form-stack" onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = Object.fromEntries(new FormData(form));
      if (!fields.name.trim()) delete fields.name;
      const template = await onAction("templates", fields, "Template created.");
      if (template) {
        form.reset();
        if (template.id) onCreated(template.id);
      }
    }}>
      <h2>Add project template</h2>
      <label>Layout <select name="catalog_key" required>
        {catalog.map((entry) => <option key={entry.key} value={entry.key}>{entry.name}</option>)}
      </select></label>
      <label>Template name <input name="name" maxLength={120} placeholder="Use the layout name" /></label>
      <div className="actions"><Button type="submit" disabled={pending}>Add template</Button></div>
    </form>
  );
}

function VersionCreate({ template, catalogEntry, onAction, pending, onCreated }) {
  const validFormats = catalogEntry?.formats ?? [];
  if (!validFormats.length) return null;
  return (
    <form className="card card-pad form-stack" onSubmit={async (event) => {
      event.preventDefault();
      const form = event.currentTarget;
      const fields = Object.fromEntries(new FormData(form));
      const version = await onAction("templates/" + template.id + "/versions", fields, "Template version created.");
      if (version) {
        form.reset();
        if (version.id) onCreated(version.id);
      }
    }}>
      <h2>New version</h2>
      <label>Output format <select name="format" required>
        {validFormats.map((value) => <option key={value} value={value}>{formatLabel(value)}</option>)}
      </select></label>
      <label>Primary color <input name="primary_color" type="color" defaultValue="#282efe" required /></label>
      <div className="actions"><Button type="submit" disabled={pending}>Create version</Button></div>
    </form>
  );
}

function TemplateRegistry({ registry, pending, onAction, canEdit }) {
  const [templateId, setTemplateId] = useState(null);
  const [versionId, setVersionId] = useState(null);
  const { catalog, templates } = registry;
  const template = templates.find((entry) => entry.id === templateId) ?? templates[0];
  const version = template?.versions.find(({ id }) => id === versionId)
    ?? template?.versions.find(({ id }) => id === template.active_version_id)
    ?? template?.versions[0];
  const isActive = version?.id === template?.active_version_id;
  const canActivate = canEdit && !isActive && version?.status === "validated";
  const canValidate = canEdit && !isActive && ["draft", "failed", "validation_failed"].includes(version?.status);

  return (
    <>
      {canEdit && <div className="detail-grid">
        <TemplateCreate catalog={catalog} pending={pending} onAction={onAction} onCreated={(id) => { setVersionId(null); setTemplateId(id); }} />
        {template && (
          <VersionCreate
            key={template.id}
            template={template}
            catalogEntry={catalog.find((entry) => entry.key === template.key)}
            pending={pending}
            onAction={onAction}
            onCreated={setVersionId}
          />
        )}
      </div>}
      {template ? (
        <section className="card card-pad template-registry">
          <h2>Template registry</h2>
          <label className="search-field">Project template <select value={template.id} disabled={pending} onChange={(event) => {
            setTemplateId(Number(event.target.value));
            setVersionId(null);
          }}>
            {templates.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
          </select></label>
          {version ? (
            <div className="detail-grid">
              <div className="form-stack">
                <label className="search-field">Version <select value={version.id} disabled={pending} onChange={(event) => setVersionId(Number(event.target.value))}>
                  {template.versions.map((entry) => (
                    <option key={entry.id} value={entry.id}>
                      {["Version " + entry.number, formatLabel(entry.format), entry.id === template.active_version_id ? "Active" : null].filter(Boolean).join(" · ")}
                    </option>
                  ))}
                </select></label>
                <dl className="draft-fields">
                  <div><dt>Output</dt><dd>{formatLabel(version.format)}</dd></div>
                  <div><dt>Primary color</dt><dd>{version.primary_color}</dd></div>
                  <div><dt>State</dt><dd><Status value={isActive ? "active" : version.status} /></dd></div>
                </dl>
                <div className="actions">
                  {canValidate && <Button type="button" disabled={pending} onClick={() => onAction("template-versions/" + version.id + "/validate", undefined, "Template version validated.")}>Validate version</Button>}
                  {canActivate && <Button type="button" disabled={pending} onClick={() => onAction("template-versions/" + version.id + "/activate", undefined, "Template version activated.")}>Activate version</Button>}
                </div>
              </div>
              <div className="template-render">
                <h3>Sample render</h3>
                <RenderPreview key={version.id + "-" + version.status} preview={version} title={template.name + " sample render"} />
              </div>
            </div>
          ) : <Empty>No versions have been created for this template.</Empty>}
        </section>
      ) : <Empty>No templates have been added to this project.</Empty>}
    </>
  );
}

export function Templates({ workspaceId, registry, templateKey, error, pending, onAction, retry, canEdit, navigate }) {
  const [catalog, setCatalog] = useState(undefined);
  const [catalogError, setCatalogError] = useState("");
  const [brand, setBrand] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "templates/catalog"), { signal: controller.signal })
      .then((list) => { setCatalog({ entries: list, html: true }); setCatalogError(""); })
      .catch((reason) => {
        if (reason.name === "AbortError") return;
        // Older API: fall back to the registry catalog and its static sample images.
        if (reason.status === 404) setCatalog({ entries: null, html: false });
        else setCatalogError("Could not load templates. " + reason.message);
      });
    request(workspacePath(workspaceId, "brand"), { signal: controller.signal })
      .then(setBrand)
      .catch(() => {});
    return () => controller.abort();
  }, [workspaceId, attempt]);

  const heading = <Heading title="Templates" description="Every layout uses this project's brand. Customize a layout to change its logo, colors, contact details and format." />;
  const failure = error || catalogError;
  if (failure) {
    return (
      <>
        {heading}
        <p className="message message-error" role="alert">{failure}</p>
        <div className="actions"><Button type="button" onClick={() => { setCatalogError(""); setCatalog(undefined); setAttempt((value) => value + 1); retry(); }}>Retry</Button></div>
      </>
    );
  }
  if (!registry || catalog === undefined) return <>{heading}<p role="status">Loading templates…</p></>;
  const entries = catalog.entries ?? registry.catalog.map((entry) => ({ ...entry, default_format: entry.preview_format, editable_properties: [], customization: null }));
  const projectTemplates = new Map(registry.templates.map((entry) => [entry.key, entry]));
  const open = (key) => navigate("templates/" + key);
  const onSaved = (key, customization) => setCatalog((current) => current.entries
    ? { ...current, entries: current.entries.map((entry) => entry.key === key ? { ...entry, customization } : entry) }
    : current);

  if (templateKey) {
    const entry = entries.find(({ key }) => key === templateKey);
    if (!entry) {
      return <>{heading}<Empty>This layout is not in the catalog.</Empty><div className="actions"><Button muted type="button" onClick={() => navigate("templates")}>Back to templates</Button></div></>;
    }
    return (
      <>
        <Heading title={"Customize " + entry.name} description="Changes apply to this project only. Shared template files are never edited.">
          <Button muted type="button" onClick={() => navigate("templates")}>Back to templates</Button>
        </Heading>
        {!catalog.html && <p className="message message-error" role="alert">Template customization is not available on this server yet.</p>}
        <TemplateEditor key={workspaceId + "-" + entry.key} workspaceId={workspaceId} entry={entry} brand={brand} template={projectTemplates.get(entry.key)}
          canEdit={canEdit && catalog.html} pending={pending} onSaved={onSaved} onBrandChange={setBrand}
          onSetDefault={(body) => onAction("templates/quick-setup", body, entry.name + " is now the project default layout.")} />
      </>
    );
  }

  const categories = [...new Set(entries.map((entry) => entry.category))];
  const query = search.trim().toLowerCase();
  const available = entries.filter((entry) =>
    (!category || entry.category === category)
    && (!query || [entry.name, entry.category, entry.description, entry.key].join(" ").toLowerCase().includes(query)),
  );
  const customized = entries.filter(isCustomized).length;
  return (
    <>
      {heading}
      <div className="layout-controls">
        <label className="search-field">Search templates <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
        <label>Category <select aria-label="Filter by category" value={category} onChange={(event) => setCategory(event.target.value)}>
          <option value="">All categories ({entries.length})</option>
          {categories.map((name) => <option key={name} value={name}>{name}</option>)}
        </select></label>
      </div>
      <p className="hint" role="status">{available.length} of {entries.length} layouts{customized ? " · " + customized + " customized" : ""}</p>
      {!available.length && <Empty>No layouts match these filters.</Empty>}
      {categories.map((name) => {
        const list = available.filter((entry) => entry.category === name);
        if (!list.length) return null;
        return <section className="form-stack" key={name}>
          <h2>{name}</h2>
          <div className="layout-gallery">
            {list.map((entry) => (
              <TemplateCard key={entry.key} entry={entry} html={catalog.html} template={projectTemplates.get(entry.key)} canEdit={canEdit} onOpen={() => open(entry.key)} />
            ))}
          </div>
        </section>;
      })}
      <details className="disclosure advanced">
        <summary>Advanced: versions and validation</summary>
        <TemplateRegistry registry={registry} pending={pending} onAction={onAction} canEdit={canEdit} />
      </details>
    </>
  );
}

export function RevisionHistory({ draft, load }) {
  const [attempt, setAttempt] = useState(0);
  const [result, setResult] = useState(null);
  const [activeId, setActiveId] = useState(null);

  useEffect(() => {
    const controller = new AbortController();
    load(draft.id, controller.signal)
      .then((revisions) => { if (!controller.signal.aborted) setResult({ revisions }); })
      .catch((error) => { if (!controller.signal.aborted) setResult({ error: error.message }); });
    return () => controller.abort();
  }, [attempt, draft.id, load]);

  const revisions = result?.revisions ?? [];
  const revision = revisions.find((entry) => (entry.id ?? entry.number) === activeId) ?? revisions[0];

  return (
    <section className="card card-pad revision-history">
      <h2>Revision history</h2>
      {!result && <p role="status">Loading revisions…</p>}
      {result?.error && <div className="form-stack"><p className="message message-error" role="alert">{result.error}</p><div className="actions"><Button muted type="button" onClick={() => { setResult(null); setAttempt((value) => value + 1); }}>Retry</Button></div></div>}
      {result && !result.error && !revision && <Empty>No previous revisions have been recorded.</Empty>}
      {revision && (
        <div className="detail-grid">
          <div className="form-stack">
            <label className="search-field">Revision snapshot <select value={revision.id ?? revision.number} onChange={(event) => setActiveId(Number(event.target.value))}>
              {revisions.map((entry) => <option key={entry.id ?? entry.number} value={entry.id ?? entry.number}>Revision {entry.number ?? entry.revision}</option>)}
            </select></label>
            <dl className="draft-fields">
              <div><dt>Title</dt><dd>{revision.title}</dd></div>
              <div><dt>Caption</dt><dd>{revision.caption || "—"}</dd></div>
              {revision.summary && <div><dt>Summary</dt><dd>{revision.summary}</dd></div>}
              {revision.template_name && <div><dt>Template</dt><dd>{revision.template_name}</dd></div>}
              {revision.review_decision && (
                <div>
                  <dt>Review decision</dt>
                  <dd><Status value={revision.review_decision.outcome} /></dd>
                  {revision.review_decision.note && <dd>{revision.review_decision.note}</dd>}
                </div>
              )}
            </dl>
          </div>
          {(revision.preview_url || revision.image_url) && <RenderPreview preview={revision} title={"Revision " + (revision.number ?? revision.revision) + " preview"} />}
        </div>
      )}
    </section>
  );
}
