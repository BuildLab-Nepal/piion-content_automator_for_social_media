function csrfHeaders(method) {
  const headers = {};
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = document.cookie.split("; ").find((cookie) => cookie.startsWith("csrftoken="));
    if (csrf) headers["X-CSRFToken"] = csrf.slice("csrftoken=".length);
  }
  return headers;
}

export class RequestError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function errorEntries(data, prefix = "") {
  return Object.entries(data).flatMap(([key, value]) => {
    const name = key === "detail" || key === "non_field_errors" ? prefix : (prefix ? `${prefix} ${key}` : key);
    if (value && typeof value === "object" && !Array.isArray(value)) return errorEntries(value, key === "overrides" ? "" : name);
    if (!Array.isArray(value) && typeof value !== "string") return [];
    const message = Array.isArray(value) ? value.filter((part) => typeof part === "string").join(" ") : value;
    return [name ? `${name}: ${message}` : message];
  });
}

function errorMessage(data, status) {
  const fields = data && typeof data === "object" && !Array.isArray(data) && errorEntries(data);
  return fields?.length ? fields.join(" ") : `Request failed (${status}).`;
}

export async function request(path, { method = "GET", body, signal } = {}) {
  const headers = csrfHeaders(method);
  const multipart = body instanceof FormData;
  if (body !== undefined && !multipart) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, {
    method,
    cache: "no-store",
    signal,
    headers,
    body: multipart ? body : JSON.stringify(body),
  });

  const data = await response.json().catch(() => null);
  if (!response.ok) throw new RequestError(errorMessage(data, response.status), response.status);
  return data;
}

// Rendered template HTML. The caller shows it only inside a sandbox="" iframe.
export async function requestHtml(path, { method = "GET", body, signal } = {}) {
  const headers = { Accept: "text/html", ...csrfHeaders(method) };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}`, {
    method,
    cache: "no-store",
    signal,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new RequestError(errorMessage(data, response.status), response.status);
  }
  return response.text();
}

export function workspacePath(id, resource) {
  return `/workspaces/${encodeURIComponent(id)}/${resource}/`;
}
