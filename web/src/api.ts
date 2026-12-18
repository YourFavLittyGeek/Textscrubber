// Talks to the local Accio Web server only (same origin). The CSRF token is kept in memory, never in browser
// storage; the session itself is an HttpOnly cookie the page cannot read.

export class ApiError extends Error {
  code: string;
  status: number;
  warning: string;
  constructor(status: number, code: string, message: string, warning = "") {
    super(message);
    this.status = status;
    this.code = code;
    this.warning = warning;
  }
}

let csrf = "";
export function setCsrf(t: string) {
  csrf = t;
}
export function hasCsrf() {
  return csrf !== "";
}

async function handle<T>(r: Response): Promise<T> {
  const ct = r.headers.get("content-type") || "";
  const body = ct.includes("application/json") ? await r.json() : null;
  if (!r.ok) {
    throw new ApiError(r.status, body?.code || "error", body?.message || `Request failed (${r.status}).`, body?.warning || "");
  }
  return body as T;
}

export async function get<T = any>(path: string, params?: Record<string, string | number | boolean | undefined>): Promise<T> {
  const q = params
    ? "?" + Object.entries(params).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`).join("&")
    : "";
  return handle<T>(await fetch(path + q, { credentials: "same-origin", headers: { Accept: "application/json" } }));
}

export async function send<T = any>(method: "POST" | "PUT", path: string, body?: unknown): Promise<T> {
  return handle<T>(
    await fetch(path, {
      method,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, Accept: "application/json" },
      body: JSON.stringify(body ?? {}),
    }),
  );
}
export const post = <T = any>(path: string, body?: unknown) => send<T>("POST", path, body);
export const put = <T = any>(path: string, body?: unknown) => send<T>("PUT", path, body);

export interface UploadInput {
  input_id: string;
  kind: "table" | "folder" | "project";
  label: string;
  files: number;
}
export interface UploadResult {
  upload_id: string;
  bytes: number;
  inputs: UploadInput[];
  skipped?: string[];
}

/** Files from <input type=file multiple> or a folder picker (webkitRelativePath keeps the folder structure). */
export async function upload(files: File[]): Promise<UploadResult> {
  const fd = new FormData();
  for (const f of files) {
    fd.append("files", f, f.name);
    fd.append("paths", (f as any).webkitRelativePath || f.name);
  }
  return handle<UploadResult>(
    await fetch("/api/uploads", { method: "POST", credentials: "same-origin", headers: { "X-CSRF-Token": csrf }, body: fd }),
  );
}

/** Sign in with the one-time token the launcher put in the URL fragment, or resume with the session cookie. */
export async function startSession(hash: string): Promise<any> {
  const m = /launch=([A-Za-z0-9_-]+)/.exec(hash);
  if (m) {
    const r = await fetch("/api/session", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: m[1] }),
    });
    history.replaceState(null, "", location.pathname + "#/projects"); // the token never stays in the address bar
    window.dispatchEvent(new HashChangeEvent("hashchange"));
    const b = await handle<{ csrf: string }>(r);
    setCsrf(b.csrf);
  }
  const st = await get("/api/session/state");
  setCsrf(st.csrf);
  return st;
}
