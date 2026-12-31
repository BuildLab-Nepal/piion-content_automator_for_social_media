import { useEffect, useRef, useState } from "react";

export const formats = {
  square: { label: "Square", width: 1080, height: 1080 },
  portrait: { label: "Portrait", width: 1080, height: 1350 },
  landscape: { label: "Landscape", width: 1200, height: 627 },
  story: { label: "Story", width: 1080, height: 1920 },
};

export function formatLabel(format) {
  const details = formats[format];
  return details ? details.label + " · " + details.width + " × " + details.height : format || "—";
}

export function apiPath(value) {
  if (typeof value !== "string" || !value.startsWith("/api/")) return null;
  const origin = "https://social-studio.invalid";
  try {
    const url = new URL(value, origin);
    return url.origin === origin && url.pathname.startsWith("/api/") ? url.pathname + url.search : null;
  } catch {
    return null;
  }
}

function revisionPreviewPath(value, revision) {
  const path = apiPath(value);
  return path && revision ? path + (path.includes("?") ? "&" : "?") + "revision=" + encodeURIComponent(revision) : path;
}

export function RenderPreview({ preview, title, className = "post-preview", loading }) {
  const image = apiPath(preview.image_url);
  const frame = revisionPreviewPath(preview.preview_url, preview.revision);
  const format = formats[preview.format];
  const style = format ? { aspectRatio: format.width + " / " + format.height } : undefined;

  if (image) return <img className={className} style={style} src={image} alt={title} loading={loading} />;
  if (frame) return <iframe sandbox="" className={className} style={style} title={title} src={frame} loading={loading} />;
  return <p className="empty">Preview is available after validation.</p>;
}


export function formatSize(format) {
  return formats[format] ?? formats.square;
}

// Shows a full-size rendered card (1080 px wide etc.) scaled down to its container. The frame is
// always sandboxed with no permissions, so template HTML can never run scripts or navigate.
export function ScaledFrame({ src, srcDoc, format, title, loading, className = "" }) {
  const box = useRef(null);
  const [scale, setScale] = useState(0);
  const size = formatSize(format);
  const path = src ? apiPath(src) : null;

  useEffect(() => {
    const element = box.current;
    if (!element) return undefined;
    const update = () => setScale(element.clientWidth / size.width);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, [size.width]);

  return (
    <div ref={box} className={"scaled-frame " + className} style={{ aspectRatio: size.width + " / " + size.height }}>
      {(path || srcDoc !== undefined) && scale > 0 && (
        <iframe
          sandbox=""
          title={title}
          loading={loading}
          tabIndex={-1}
          src={srcDoc === undefined ? path : undefined}
          srcDoc={srcDoc}
          width={size.width}
          height={size.height}
          style={{ transform: "scale(" + scale + ")" }}
        />
      )}
    </div>
  );
}
