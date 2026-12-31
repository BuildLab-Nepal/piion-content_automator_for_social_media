import { useEffect, useMemo, useRef, useState } from "react";
import { request, requestHtml, workspacePath } from "./api-client";
import { ImageLibrary } from "./media-library";
import { apiPath, ScaledFrame } from "./template-preview";
import { Button, Empty } from "./views";

export const fontOptions = [
  ["inter", "Inter"],
  ["system", "System sans"],
  ["serif", "Serif"],
  ["rounded", "Rounded"],
  ["mono", "Monospace"],
  ["devanagari", "Devanagari (Nepali)"],
];
const colorFields = [
  ["primary_color", "Primary"],
  ["secondary_color", "Secondary"],
  ["background_color", "Background"],
  ["text_color", "Text"],
];
const contactFields = [
  ["website", "Website", "url", "https://example.com", 200],
  ["phone", "Phone", "tel", "", 32],
  ["email", "Email", "email", "", 254],
  ["address", "Address", "text", "", 200],
];
const handleFields = [
  ["facebook", "Facebook"],
  ["instagram", "Instagram"],
  ["linkedin", "LinkedIn"],
  ["x", "X"],
  ["tiktok", "TikTok"],
  ["youtube", "YouTube"],
];
const logoTypes = ["image/png", "image/jpeg", "image/webp"];
const hexColor = /^#[0-9a-fA-F]{6}$/;
const previewKey = "news-card";

function editableBrand(brand) {
  const values = {
    name: brand?.name ?? "",
    tagline: brand?.tagline ?? "",
    font_key: brand?.font_key || "inter",
    social_handles: Object.fromEntries(handleFields.map(([id]) => [id, brand?.social_handles?.[id] ?? ""])),
  };
  for (const [id] of colorFields) values[id] = brand?.[id] || "";
  for (const [id] of contactFields) values[id] = brand?.[id] ?? "";
  return values;
}

function useDebounced(value, delay) {
  const [current, setCurrent] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setCurrent(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return current;
}

export function ColorInput({ id, label, value, onChange, disabled, placeholder }) {
  const valid = hexColor.test(value);
  return (
    <div className="color-field">
      <label htmlFor={id}>{label}</label>
      <div className="color-input">
        <input type="color" aria-label={label + " picker"} value={valid ? value.toLowerCase() : "#000000"} disabled={disabled} onChange={(event) => onChange(event.target.value)} />
        <input id={id} value={value} disabled={disabled} maxLength={7} spellCheck={false} placeholder={placeholder || "#RRGGBB"}
          aria-invalid={value && !valid ? true : undefined}
          onChange={(event) => onChange(event.target.value.trim())} />
      </div>
    </div>
  );
}

export function LogoField({ label, slot, url, version, canEdit, busy, onUpload, onRemove }) {
  const [error, setError] = useState("");
  const input = useRef(null);
  const src = apiPath(url);
  const inputId = "logo-" + slot;
  return (
    <div className="logo-field">
      <div className="logo-preview">
        {src ? <img src={src + (src.includes("?") ? "&" : "?") + "v=" + encodeURIComponent(version || "")} alt={label} /> : <span>No logo</span>}
      </div>
      <div className="form-stack">
        <strong>{label}</strong>
        {canEdit && (
          <>
            <Button muted type="button" disabled={busy} aria-describedby={inputId + "-hint"} onClick={() => input.current?.click()}>{src ? "Replace " : "Upload "}<span className="sr-only">{label.toLowerCase()}</span></Button>
            <input ref={input} hidden id={inputId} type="file" accept={logoTypes.join(",")} disabled={busy} aria-describedby={inputId + "-hint"}
              onChange={async (event) => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (!file) return;
                if (!logoTypes.includes(file.type)) return setError("Use a PNG, JPEG or WebP image.");
                setError("");
                const message = await onUpload(slot, file);
                if (message) setError(message);
              }} />
            {src && <Button muted type="button" disabled={busy} onClick={async () => {
              const message = await onRemove(slot);
              setError(message || "");
            }}>Remove</Button>}
          </>
        )}
        <p className="hint" id={inputId + "-hint"}>PNG, JPEG or WebP, up to 2000 × 2000 pixels.</p>
        {error && <p className="field-error" role="alert">{error}</p>}
      </div>
    </div>
  );
}

function BrandPreview({ workspaceId, values, version }) {
  const [entry, setEntry] = useState(undefined);
  const [html, setHtml] = useState(undefined);
  const [error, setError] = useState("");
  const debounced = useDebounced(values, 300);

  useEffect(() => {
    const controller = new AbortController();
    request(workspacePath(workspaceId, "templates/catalog"), { signal: controller.signal })
      .then((list) => setEntry(list.find(({ key }) => key === previewKey) ?? list[0] ?? null))
      .catch((reason) => { if (reason.name !== "AbortError") setEntry(null); });
    return () => controller.abort();
  }, [workspaceId]);

  const overrides = useMemo(() => {
    if (!entry) return {};
    const result = {};
    for (const property of entry.editable_properties ?? []) {
      if (!property.key.startsWith("brand.")) continue;
      const field = property.key.slice("brand.".length);
      const value = debounced[field];
      if (typeof value !== "string" || !value) continue;
      if (property.type === "color" && !hexColor.test(value)) continue;
      result[property.key] = value;
    }
    return result;
  }, [entry, debounced]);

  useEffect(() => {
    if (!entry) return undefined;
    const controller = new AbortController();
    requestHtml(workspacePath(workspaceId, `templates/catalog/${entry.key}/preview`), {
      method: "POST", body: { overrides, format: entry.default_format || "square" }, signal: controller.signal,
    })
      .then((text) => { setHtml(text); setError(""); })
      .catch((reason) => { if (reason.name !== "AbortError") setError(reason.message); });
    return () => controller.abort();
  }, [workspaceId, entry, overrides, version]);

  if (entry === undefined) return <p role="status">Loading preview…</p>;
  if (entry === null) return <Empty>Template previews are not available on this server yet.</Empty>;
  return (
    <div className="form-stack">
      {html !== undefined
        ? <ScaledFrame srcDoc={html} format={entry.default_format} title={entry.name + " preview with this brand"} />
        : !error && <p role="status">Rendering preview…</p>}
      {error && <p className="field-error" role="alert">Preview unavailable. {error}</p>}
      <p className="hint">{entry.name} · unsaved changes show here before you save.</p>
    </div>
  );
}

export default function Brand({ workspaceId, canEdit }) {
  const [brand, setBrand] = useState(undefined);
  const [values, setValues] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const path = workspacePath(workspaceId, "brand");

  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal })
      .then((result) => { setBrand(result); setValues(editableBrand(result)); setLoadError(""); })
      .catch((error) => {
        if (error.name === "AbortError") return;
        setBrand(null);
        setLoadError(error.status === 404 ? "Brand settings are not available on this server yet." : "Could not load brand settings. " + error.message);
      });
    return () => controller.abort();
  }, [path, attempt]);

  const dirty = brand && values && JSON.stringify(values) !== JSON.stringify(editableBrand(brand));

  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (event) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (brand === undefined) return <p role="status">Loading brand…</p>;
  if (brand === null) {
    return (
      <div className="form-stack">
        <p className="message message-error" role="alert">{loadError}</p>
        <div className="actions"><Button type="button" onClick={() => { setBrand(undefined); setAttempt((value) => value + 1); }}>Retry</Button></div>
      </div>
    );
  }

  const set = (field, value) => { setNotice(""); setValues((current) => ({ ...current, [field]: value })); };
  const setHandle = (field, value) => { setNotice(""); setValues((current) => ({ ...current, social_handles: { ...current.social_handles, [field]: value } })); };
  const badColor = colorFields.find(([id]) => values[id] && !hexColor.test(values[id]));

  async function withBusy(action) {
    setBusy(true);
    try {
      return await action();
    } finally {
      setBusy(false);
    }
  }

  async function save(event) {
    event.preventDefault();
    if (badColor) return setSaveError(badColor[1] + " color must be a hex value like #4F46E5.");
    await withBusy(async () => {
      try {
        const result = await request(path, { method: "PUT", body: values });
        setBrand(result);
        setValues(editableBrand(result));
        setSaveError("");
        setNotice("Brand saved. Template previews and new drafts use it.");
      } catch (error) {
        setSaveError(error.message);
      }
    });
  }

  async function logoRequest(slot, method, file) {
    return withBusy(async () => {
      try {
        let body;
        if (file) {
          body = new FormData();
          body.append("file", file);
        }
        const result = await request(workspacePath(workspaceId, "brand/logos/" + slot), { method, body });
        const next = result && "primary_logo_url" in result ? result : await request(path);
        // Keep unsaved text edits; only the logo fields come from the server.
        setBrand((current) => ({ ...current, primary_logo_url: next.primary_logo_url, secondary_logo_url: next.secondary_logo_url, updated_at: next.updated_at }));
        setNotice(file ? "Logo uploaded." : "Logo removed.");
        return "";
      } catch (error) {
        return error.message.replace(/^file: /, "");
      }
    });
  }

  return (
    <form className="brand-layout" onSubmit={save} noValidate>
      <fieldset className="brand-fields" disabled={!canEdit || busy}>
        <legend className="sr-only">Brand settings</legend>
        {!canEdit && <p className="hint">Only editors and owners can change the brand.</p>}
        <section className="card card-pad form-stack">
          <h2>Identity</h2>
          <label>Brand name <input value={values.name} maxLength={120} required onChange={(event) => set("name", event.target.value)} /></label>
          <label>Tagline <input value={values.tagline} maxLength={120} onChange={(event) => set("tagline", event.target.value)} /></label>
          <label>Default font <select value={values.font_key} onChange={(event) => set("font_key", event.target.value)}>
            {fontOptions.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select></label>
        </section>
        <section className="card card-pad form-stack">
          <h2>Logos</h2>
          <LogoField label="Primary logo" slot="primary" url={brand.primary_logo_url} version={brand.updated_at} canEdit={canEdit} busy={busy}
            onUpload={(slot, file) => logoRequest(slot, "POST", file)} onRemove={(slot) => logoRequest(slot, "DELETE")} />
          <LogoField label="Secondary logo" slot="secondary" url={brand.secondary_logo_url} version={brand.updated_at} canEdit={canEdit} busy={busy}
            onUpload={(slot, file) => logoRequest(slot, "POST", file)} onRemove={(slot) => logoRequest(slot, "DELETE")} />
        </section>
        <ImageLibrary workspaceId={workspaceId} canEdit={canEdit} />
        <section className="card card-pad form-stack">
          <h2>Colors</h2>
          <div className="color-grid">
            {colorFields.map(([id, label]) => <ColorInput key={id} id={"brand-" + id} label={label} value={values[id]} onChange={(value) => set(id, value)} />)}
          </div>
        </section>
        <section className="card card-pad form-stack">
          <h2>Contact details</h2>
          <p className="hint">Empty fields are left out of templates.</p>
          <div className="field-grid">
            {contactFields.map(([id, label, type, placeholder, limit]) => (
              <label key={id}>{label} <input type={type} value={values[id]} maxLength={limit} placeholder={placeholder} onChange={(event) => set(id, event.target.value)} /></label>
            ))}
          </div>
        </section>
        <section className="card card-pad form-stack">
          <h2>Social handles</h2>
          <div className="field-grid">
            {handleFields.map(([id, label]) => (
              <label key={id}>{label} <input value={values.social_handles[id]} maxLength={61} placeholder="@handle" onChange={(event) => setHandle(id, event.target.value)} /></label>
            ))}
          </div>
        </section>
      </fieldset>
      <aside className="brand-side">
        <section className="card card-pad form-stack">
          <h2>Preview</h2>
          <BrandPreview workspaceId={workspaceId} values={values} version={brand.updated_at} />
        </section>
        {canEdit && (
          <div className="card card-pad form-stack save-bar">
            {saveError && <p className="message message-error" role="alert">{saveError}</p>}
            {notice && <p className="message message-success" role="status">{notice}</p>}
            <p className="hint" aria-live="polite">{dirty ? "Unsaved changes" : "All changes saved"}</p>
            <div className="actions">
              <Button muted type="button" disabled={!dirty || busy} onClick={() => { setValues(editableBrand(brand)); setSaveError(""); }}>Discard</Button>
              <Button type="submit" disabled={!dirty || busy}>Save brand</Button>
            </div>
          </div>
        )}
      </aside>
    </form>
  );
}
