import { useCallback, useEffect, useRef, useState } from "react";
import { request, workspacePath } from "./api-client";
import { apiPath } from "./template-preview";
import { Button } from "./views";

const imageTypes = ["image/png", "image/jpeg", "image/webp"];
const imageLimit = 1024 * 1024;

function checkFile(file) {
  if (!imageTypes.includes(file.type)) return "Use a PNG, JPEG or WebP image.";
  if (file.size > imageLimit) return "The image must be 1 MB or smaller.";
  return "";
}

// The project's permanent image library (photos and graphics layouts can show).
export function useAssets(workspaceId) {
  const [assets, setAssets] = useState(undefined);
  const [error, setError] = useState("");
  const path = workspacePath(workspaceId, "brand/assets");

  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal })
      .then((result) => { setAssets(result.assets ?? []); setError(""); })
      .catch((reason) => {
        if (reason.name === "AbortError") return;
        setAssets([]);
        setError(reason.status === 404 ? "The image library is not available on this server yet." : "Could not load images. " + reason.message);
      });
    return () => controller.abort();
  }, [path]);

  const upload = useCallback(async (file) => {
    const message = checkFile(file);
    if (message) throw new Error(message);
    const body = new FormData();
    body.append("file", file);
    body.append("name", file.name);
    const asset = await request(path, { method: "POST", body });
    setAssets((current) => [asset, ...(current ?? [])]);
    return asset;
  }, [path]);

  const remove = useCallback(async (id) => {
    await request(path + id + "/", { method: "DELETE" });
    setAssets((current) => (current ?? []).filter((asset) => asset.id !== id));
  }, [path]);

  return { assets, error, upload, remove };
}

function UploadButton({ label, disabled, onFile }) {
  const input = useRef(null);
  return (
    <>
      <Button muted type="button" disabled={disabled} onClick={() => input.current?.click()}>{label}</Button>
      <input ref={input} hidden type="file" accept={imageTypes.join(",")} disabled={disabled}
        onChange={(event) => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) onFile(file);
        }} />
    </>
  );
}

function Thumb({ asset }) {
  const src = apiPath(asset.url);
  return src ? <img src={src} alt={asset.name} loading="lazy" /> : <span>{asset.name}</span>;
}

// Choose one library image for a layout slot, or upload a new one (kept in the library).
export function ImagePicker({ id, label, value, library, disabled, onChange }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const assets = library.assets ?? [];
  const selected = assets.find((asset) => asset.id === value);

  async function add(file) {
    setBusy(true);
    setError("");
    try {
      const asset = await library.upload(file);
      onChange(asset.id);
    } catch (reason) {
      setError(reason.message.replace(/^file: /, ""));
    } finally {
      setBusy(false);
    }
  }

  return (
    <fieldset className="image-picker" disabled={disabled || busy} aria-describedby={id + "-hint"}>
      <legend>{label}</legend>
      <div className="image-options" role="radiogroup" aria-label={label}>
        <label className={"image-option" + (value == null ? " selected" : "")}>
          <input type="radio" name={id} checked={value == null} onChange={() => onChange(null)} />
          <span className="image-thumb image-default">Layout image</span>
        </label>
        {assets.map((asset) => (
          <label key={asset.id} className={"image-option" + (asset.id === value ? " selected" : "")} title={asset.name}>
            <input type="radio" name={id} checked={asset.id === value} onChange={() => onChange(asset.id)} />
            <span className="image-thumb"><Thumb asset={asset} /></span>
          </label>
        ))}
      </div>
      {value != null && !selected && library.assets !== undefined && <p className="hint">The chosen image was deleted; the layout image is used.</p>}
      <div className="actions">
        <UploadButton label={busy ? "Uploading…" : "Upload image"} disabled={disabled || busy} onFile={add} />
      </div>
      <p className="hint" id={id + "-hint"}>Uploads are kept in this project's image library. PNG, JPEG or WebP, up to 1 MB.</p>
      {(error || library.error) && <p className="field-error" role="alert">{error || library.error}</p>}
    </fieldset>
  );
}

// Manage the library on the Brand page.
export function ImageLibrary({ workspaceId, canEdit }) {
  const library = useAssets(workspaceId);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirm, setConfirm] = useState(null);

  async function act(task) {
    setBusy(true);
    setError("");
    try {
      await task();
    } catch (reason) {
      setError(reason.message.replace(/^file: /, ""));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card card-pad form-stack">
      <h2>Image library</h2>
      <p className="hint">Photos and graphics for this project. Choose them in a layout's editor; they stay here until you delete them.</p>
      {library.assets === undefined ? <p role="status">Loading images…</p> : library.assets.length === 0
        ? <p className="hint">No images yet.</p>
        : (
          <ul className="library-grid">
            {library.assets.map((asset) => (
              <li key={asset.id} className="library-item">
                <span className="image-thumb"><Thumb asset={asset} /></span>
                <span className="library-name" title={asset.name}>{asset.name}</span>
                <small className="hint">{asset.width} × {asset.height}</small>
                {canEdit && (confirm === asset.id
                  ? <span className="actions">
                    <Button muted type="button" disabled={busy} onClick={() => act(async () => { await library.remove(asset.id); setConfirm(null); })}>Delete</Button>
                    <Button muted type="button" onClick={() => setConfirm(null)}>Keep</Button>
                  </span>
                  : <button type="button" className="link-button" onClick={() => setConfirm(asset.id)}>Delete…</button>)}
              </li>
            ))}
          </ul>
        )}
      {confirm !== null && <p className="hint" role="status">Layouts using this image switch back to their own image. Drafts already rendered keep it.</p>}
      {canEdit && <div className="actions"><UploadButton label={busy ? "Uploading…" : "Upload image"} disabled={busy} onFile={(file) => act(() => library.upload(file))} /></div>}
      <p className="hint">PNG, JPEG or WebP, up to 1 MB and 4000 × 4000 pixels.</p>
      {(error || library.error) && <p className="field-error" role="alert">{error || library.error}</p>}
    </section>
  );
}
