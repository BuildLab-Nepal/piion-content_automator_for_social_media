import { useEffect, useMemo, useRef, useState } from "react";
import { request, requestHtml, workspacePath } from "./api-client";
import { ColorInput, fontOptions, LogoField } from "./brand";
import { ImagePicker, useAssets } from "./media-library";
import { apiPath, formatLabel, formats as formatSizes, RenderPreview, ScaledFrame } from "./template-preview";
import { Button, Status } from "./views";

const FORMAT_KEY = "settings.format";
// Draft versions accept only these formats (see TemplateVersion.Format).
const versionFormats = new Set(["square", "portrait", "landscape"]);
const groups = [
  ["settings.", "Layout"],
  ["brand.", "Brand overrides"],
  ["content.", "Preview text"],
];

const brandAliases = { logo_url: "primary_logo_url", font: "font_key" };

export function isCustomized(entry) {
  return Boolean(entry?.customization && Object.keys(entry.customization).length);
}

function useDebounced(value, delay) {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return current;
}

function label(property) {
  if (property.label) return property.label;
  const name = property.key.split(".").pop().replaceAll("_", " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}

function optionsOf(property) {
  const list = property.options ?? property.choices ?? [];
  return list.map((option) => typeof option === "object"
    ? [String(option.value ?? option.key), option.label ?? String(option.value ?? option.key)]
    : [String(option), String(option).replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase())]);
}

function saveable(overrides) {
  return Object.fromEntries(Object.entries(overrides).filter(([key, value]) => !key.startsWith("content.") && value !== null));
}

function stable(value) {
  return JSON.stringify(Object.keys(value).sort().map((key) => [key, value[key]]));
}

function Control({ property, value, overridden, onChange, onClear, disabled, entry }) {
  const id = "prop-" + property.key.replaceAll(".", "-");
  const text = label(property);
  const clear = overridden && property.key.startsWith("brand.") && !disabled
    ? <button type="button" className="link-button" onClick={onClear}>Use project value</button>
    : null;

  if (property.key === FORMAT_KEY || property.type === "format") {
    const options = (property.options?.length ? optionsOf(property) : entry.formats.map((format) => [format, formatSizes[format]?.label || format]));
    return <Segmented id={id} label={text} value={value} options={options} onChange={onChange} disabled={disabled} />;
  }
  switch (property.type) {
    case "boolean":
      return (
        <label className="switch" htmlFor={id}>
          <span>{text}</span>
          <input id={id} type="checkbox" role="switch" checked={Boolean(value)} disabled={disabled} onChange={(event) => onChange(event.target.checked)} />
        </label>
      );
    case "color":
      return <div className="control-row"><ColorInput id={id} label={text} value={value || ""} disabled={disabled} onChange={onChange} />{clear}</div>;
    case "font": {
      const names = Object.fromEntries(fontOptions);
      const options = property.options?.length ? optionsOf(property).map(([option, name]) => [option, names[option] || name]) : fontOptions;
      return <div className="control-row"><label htmlFor={id}>{text}</label><select id={id} value={value || ""} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
        {options.map(([option, name]) => <option key={option} value={option}>{name}</option>)}
      </select>{clear}</div>;
    }
    case "enum":
    case "select": {
      const options = optionsOf(property);
      if (options.length <= 4) return <Segmented id={id} label={text} value={value} options={options} onChange={onChange} disabled={disabled} />;
      return <div className="control-row"><label htmlFor={id}>{text}</label><select id={id} value={value ?? ""} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
        {options.map(([option, name]) => <option key={option} value={option}>{name}</option>)}
      </select>{clear}</div>;
    }
    case "textarea":
      return <div className="control-row"><label htmlFor={id}>{text}</label><textarea id={id} rows={3} value={value ?? ""} maxLength={property.max_length || 600} disabled={disabled} onChange={(event) => onChange(event.target.value)} />{clear}</div>;
    default:
      return <div className="control-row"><label htmlFor={id}>{text}</label><input id={id} value={value ?? ""} maxLength={property.max_length || 200} disabled={disabled} onChange={(event) => onChange(event.target.value)} />{clear}</div>;
  }
}

function Segmented({ id, label: text, value, options, onChange, disabled }) {
  return (
    <fieldset className="choice-group" disabled={disabled}>
      <legend>{text}</legend>
      <div className="segmented">
        {options.map(([option, name]) => (
          <label key={option} className={String(value) === option ? "selected" : undefined}>
            <input type="radio" name={id} value={option} checked={String(value) === option} onChange={() => onChange(option)} />
            {name}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function EditorPreview({ workspaceId, entry, overrides, format, refresh }) {
  const [html, setHtml] = useState(undefined);
  const [fallback, setFallback] = useState(false);
  const [error, setError] = useState("");
  const [rendering, setRendering] = useState(false);
  // Half-typed values (an incomplete hex color, an empty name) would fail validation; preview without them.
  const usable = Object.fromEntries(Object.entries(overrides).filter(([key, value]) => {
    if (value === null) return true; // null drops a saved value from the preview
    const property = entry.editable_properties?.find((item) => item.key === key);
    if (property?.type === "color") return /^#[0-9a-fA-F]{6}$/.test(value || "");
    if (key === "brand.name") return Boolean(String(value || "").trim());
    return value !== undefined;
  }));
  // Serialized so the request only repeats when the content actually changes.
  const body = useDebounced(JSON.stringify({ overrides: usable, format }), 300);

  useEffect(() => {
    if (fallback) return undefined;
    const controller = new AbortController();
    setRendering(true);
    requestHtml(workspacePath(workspaceId, `templates/catalog/${entry.key}/preview`), { method: "POST", body: JSON.parse(body), signal: controller.signal })
      .then((text) => { setHtml(text); setError(""); })
      .catch((reason) => {
        if (reason.name === "AbortError") return;
        if (reason.status === 404 || reason.status === 405) setFallback(true);
        else setError(reason.message);
      })
      .finally(() => { if (!controller.signal.aborted) setRendering(false); });
    return () => controller.abort();
  }, [workspaceId, entry.key, body, fallback, refresh]);

  const size = formatSizes[format] ?? formatSizes.square;
  return (
    <div className="form-stack">
      <div className="editor-frame" style={{ "--frame-ratio": size.width / size.height }}>
        {fallback ? (
          <ScaledFrame src={entry.preview_url + "?format=" + encodeURIComponent(format)} format={format} title={entry.name + " saved preview"} />
        ) : html !== undefined ? (
          <ScaledFrame srcDoc={html} format={format} title={entry.name + " live preview"} />
        ) : <div className="scaled-frame frame-loading" style={{ aspectRatio: size.width + " / " + size.height }} />}
      </div>
      <p className="hint" aria-live="polite">
        {formatLabel(format)}{rendering ? " · Updating…" : ""}{fallback ? " · Live preview unavailable; showing the saved design." : ""}
      </p>
      {error && <p className="field-error" role="alert">Preview failed. {error}</p>}
    </div>
  );
}

export function TemplateEditor({ workspaceId, entry, brand, template, canEdit, pending, onSaved, onSetDefault, onBrandChange }) {
  const allProperties = useMemo(() => entry.editable_properties ?? [], [entry]);
  const imageProperties = allProperties.filter(({ type }) => type === "image");
  const properties = useMemo(() => allProperties.filter(({ type }) => type !== "image"), [allProperties]);
  const library = useAssets(workspaceId);
  const [logoBusy, setLogoBusy] = useState(false);
  const [brandRefresh, setBrandRefresh] = useState(0);
  const hasFormatProperty = properties.some(({ key }) => key === FORMAT_KEY);
  const [saved, setSaved] = useState(() => entry.customization ?? {});
  const [overrides, setOverrides] = useState(() => entry.customization ?? {});
  const [localFormat, setLocalFormat] = useState(entry.default_format || entry.formats?.[0] || "square");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmReset, setConfirmReset] = useState(false);
  const dirty = stable(saveable(overrides)) !== stable(saved);

  const brandValue = (key) => {
    const field = key.slice("brand.".length);
    return brand?.[brandAliases[field] ?? field] ?? undefined;
  };
  const baseValue = (property) => {
    if (property.key.startsWith("brand.")) {
      const value = brandValue(property.key);
      if (value !== undefined && value !== null && value !== "") return value;
    }
    return property.default ?? (property.type === "boolean" ? false : "");
  };
  const valueOf = (property) => Object.hasOwn(overrides, property.key) ? overrides[property.key] : baseValue(property);
  // The preview layers unsaved values over the saved customization; null drops a saved value
  // the user has just cleared.
  const previewOverrides = Object.fromEntries(Object.entries(overrides).filter(([, value]) => value !== null));
  for (const key of Object.keys(saved)) {
    if (!Object.hasOwn(previewOverrides, key)) previewOverrides[key] = null;
  }
  const format = hasFormatProperty ? String(valueOf(properties.find(({ key }) => key === FORMAT_KEY)) || localFormat) : localFormat;

  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  function change(key, value) {
    setNotice("");
    setConfirmReset(false);
    setOverrides((current) => ({ ...current, [key]: value }));
  }
  function clear(key) {
    setOverrides((current) => {
      const next = { ...current };
      delete next[key];
      return next;
    });
  }

  async function run(action) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (reason) {
      setError(reason.message);
    } finally {
      setBusy(false);
    }
  }
  const path = workspacePath(workspaceId, `templates/catalog/${entry.key}/customization`);
  const save = () => run(async () => {
    const result = await request(path, { method: "PUT", body: { overrides: saveable(overrides) } });
    const stored = result?.overrides ?? saveable(overrides);
    setSaved(stored);
    setOverrides((current) => ({ ...stored, ...Object.fromEntries(Object.entries(current).filter(([key]) => key.startsWith("content."))) }));
    onSaved(entry.key, stored);
    setNotice("Customization saved for this project.");
  });
  const reset = () => run(async () => {
    try {
      await request(path, { method: "DELETE" });
    } catch (reason) {
      if (reason.status !== 404) throw reason;
    }
    setSaved({});
    setOverrides({});
    setConfirmReset(false);
    onSaved(entry.key, null);
    setNotice("Reset to the project brand defaults.");
  });

  async function logoRequest(slot, method, file) {
    setLogoBusy(true);
    try {
      let body;
      if (file) {
        body = new FormData();
        body.append("file", file);
      }
      const result = await request(workspacePath(workspaceId, "brand/logos/" + slot), { method, body });
      onBrandChange?.(result);
      setBrandRefresh((value) => value + 1);
      setNotice(file ? "Logo saved to the project brand. Every layout uses it." : "Logo removed from the project brand.");
      return "";
    } catch (reason) {
      return reason.message.replace(/^file: /, "");
    } finally {
      setLogoBusy(false);
    }
  }

  const disabled = !canEdit || busy;
  const grouped = groups.map(([prefix, title]) => [title, properties.filter(({ key }) => key.startsWith(prefix))]);
  const other = properties.filter(({ key }) => !groups.some(([prefix]) => key.startsWith(prefix)));
  if (other.length) grouped.push(["Other", other]);
  const active = template?.versions.find(({ id }) => id === template.active_version_id);
  const defaultFormat = versionFormats.has(format) ? format : entry.formats.find((value) => versionFormats.has(value));
  const primary = valueOf({ key: "brand.primary_color" });

  return (
    <div className="editor-grid">
      <section className="card card-pad form-stack editor-controls" aria-label="Customization controls">
        <div className="draft-title editor-title">
          <h2>{entry.name}</h2>
          {isCustomized({ customization: saved }) && <span className="badge">Customized</span>}
          {active && <Status value="active" />}
        </div>
        <p className="hint">{entry.category}{entry.description ? " · " + entry.description : ""}</p>
        {!canEdit && <p className="hint">Only editors and owners can customize templates.</p>}
        {!hasFormatProperty && entry.formats?.length > 1 && (
          <Segmented id="preview-format" label="Format" value={localFormat}
            options={entry.formats.map((value) => [value, formatSizes[value]?.label || value])} onChange={setLocalFormat} />
        )}
        <fieldset className="control-group" disabled={!canEdit}>
          <legend>Logo &amp; images</legend>
          <p className="hint">Logos belong to the project brand and are saved as soon as you upload them.</p>
          <LogoField label="Primary logo" slot="primary" url={brand?.primary_logo_url} version={brand?.updated_at} canEdit={canEdit} busy={logoBusy}
            onUpload={(slot, file) => logoRequest(slot, "POST", file)} onRemove={(slot) => logoRequest(slot, "DELETE")} />
          <LogoField label="Secondary logo" slot="secondary" url={brand?.secondary_logo_url} version={brand?.updated_at} canEdit={canEdit} busy={logoBusy}
            onUpload={(slot, file) => logoRequest(slot, "POST", file)} onRemove={(slot) => logoRequest(slot, "DELETE")} />
          {imageProperties.map((property) => (
            <ImagePicker key={property.key} id={"prop-" + property.key.replaceAll(".", "-")} label={label(property)}
              value={Object.hasOwn(overrides, property.key) ? overrides[property.key] : null} library={library} disabled={disabled}
              onChange={(value) => change(property.key, value)} />
          ))}
          {!imageProperties.length && <p className="hint">This layout has no photo area; it shows only the logos.</p>}
        </fieldset>
        {!properties.length && <p className="hint">This layout has no editable properties yet. It uses the project brand.</p>}
        {grouped.map(([title, list]) => list.length > 0 && (
          <fieldset className="control-group" key={title} disabled={disabled}>
            <legend>{title}</legend>
            {title === "Preview text" && <p className="hint">Only changes this preview. Drafts fill these from their brief.</p>}
            {list.map((property) => (
              <Control key={property.key} entry={entry} property={property} value={valueOf(property)} disabled={disabled}
                overridden={Object.hasOwn(overrides, property.key)}
                onChange={(value) => change(property.key, value)} onClear={() => clear(property.key)} />
            ))}
          </fieldset>
        ))}
        {error && <p className="message message-error" role="alert">{error}</p>}
        {notice && <p className="message message-success" role="status">{notice}</p>}
        <p className="hint unsaved" aria-live="polite" data-dirty={dirty || undefined}>{dirty ? "Unsaved changes" : "No unsaved changes"}</p>
        {canEdit && (
          <div className="actions editor-actions">
            <Button type="button" disabled={busy || !dirty} onClick={save}>Save customization</Button>
            {confirmReset
              ? <>
                <Button muted type="button" disabled={busy} onClick={reset}>Confirm reset</Button>
                <Button muted type="button" onClick={() => setConfirmReset(false)}>Cancel</Button>
              </>
              : <Button muted type="button" disabled={busy || (!dirty && !isCustomized({ customization: saved }))} onClick={() => setConfirmReset(true)}>Reset to project defaults</Button>}
          </div>
        )}
        {confirmReset && <p className="hint" role="status">This removes the saved customization for this layout in this project only.</p>}
        {canEdit && defaultFormat && (
          <div className="form-stack default-layout">
            <p className="hint">Drafts whose brief has no layout use the project default layout.</p>
            <div className="actions">
              <Button muted type="button" disabled={pending || busy || dirty} title={dirty ? "Save your changes first" : undefined}
                onClick={() => onSetDefault({ key: entry.key, format: defaultFormat, primary_color: /^#[0-9a-fA-F]{6}$/.test(primary || "") ? primary : undefined })}>
                {active ? "Refresh project default" : "Set as project default"}
              </Button>
            </div>
          </div>
        )}
      </section>
      <section className="card card-pad editor-preview" aria-label="Live preview">
        <h2 className="sr-only">Preview</h2>
        <EditorPreview workspaceId={workspaceId} entry={entry} overrides={previewOverrides} format={format} refresh={brandRefresh} />
      </section>
    </div>
  );
}

// Gallery previews are rendered on the server for each card; load only visible cards, a few at a time.
const queue = { active: 0, waiting: [] };
function limited(task) {
  return new Promise((resolve, reject) => {
    const start = () => {
      queue.active += 1;
      task().then(resolve, reject).finally(() => {
        queue.active -= 1;
        queue.waiting.shift()?.();
      });
    };
    if (queue.active < 4) start();
    else queue.waiting.push(start);
  });
}

function GalleryPreview({ entry, format }) {
  const box = useRef(null);
  const [visible, setVisible] = useState(false);
  const [state, setState] = useState({});

  useEffect(() => {
    const element = box.current;
    if (!element || visible) return undefined;
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((item) => item.isIntersecting)) setVisible(true);
    }, { rootMargin: "300px" });
    observer.observe(element);
    return () => observer.disconnect();
  }, [visible]);

  useEffect(() => {
    if (!visible) return undefined;
    let cancelled = false;
    const path = apiPath(entry.preview_url);
    const load = (attempt) => limited(() => cancelled ? Promise.resolve(null) : requestHtml(path.replace(/^\/api/, "") + "?format=" + encodeURIComponent(format)))
      .then((html) => { if (!cancelled && html !== null) setState({ html }); })
      .catch(() => {
        if (cancelled) return;
        if (attempt < 2) setTimeout(() => load(attempt + 1), 800 * (attempt + 1));
        else setState({ failed: true });
      });
    if (path) load(0);
    else setState({ failed: true });
    return () => { cancelled = true; };
  }, [visible, entry.preview_url, format]);

  const size = formatSizes[format] ?? formatSizes.square;
  return (
    <div ref={box} className="gallery-preview">
      {state.html !== undefined
        ? <ScaledFrame srcDoc={state.html} format={format} title={entry.name + " preview"} />
        : <div className="scaled-frame frame-loading" style={{ aspectRatio: size.width + " / " + size.height }}>
          {state.failed && <span className="frame-note">Preview unavailable</span>}
        </div>}
    </div>
  );
}

export function TemplateCard({ entry, html, template, canEdit, onOpen }) {
  const active = template?.versions.find(({ id }) => id === template.active_version_id);
  const formats = entry.formats?.length ? entry.formats : ["square"];
  const format = entry.default_format || entry.preview_format || formats[0];
  return (
    <article className="card layout-card" aria-label={entry.name}>
      <button type="button" className="layout-preview layout-open" onClick={onOpen} aria-label={(canEdit ? "Customize " : "View ") + entry.name}>
        {html
          ? <GalleryPreview entry={entry} format={format} />
          : <RenderPreview preview={{ image_url: entry.preview_url }} title={entry.name + " preview"} className="post-preview layout-image" loading="lazy" />}
      </button>
      <div className="layout-body">
        <div className="draft-title">
          <h3>{entry.name}</h3>
          {isCustomized(entry) && <span className="badge">Customized</span>}
          {active && <Status value="active" />}
        </div>
        {entry.description && <p className="hint">{entry.description}</p>}
        <p className="hint">{formats.map((value) => formatSizes[value]?.label || value).join(" · ")}</p>
        <div className="actions"><Button type="button" muted={!canEdit} onClick={onOpen}>{canEdit ? "Customize" : "View"}</Button></div>
      </div>
    </article>
  );
}
