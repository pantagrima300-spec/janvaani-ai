// Token lives in sessionStorage: cleared when the tab closes, but readable by any script on this origin.
// A httpOnly-cookie session would remove that exposure; until then the server ends sessions on logout and password change.
const KEY = "jv_token";

export const getToken = (): string | null => {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
};
export const setToken = (t: string | null) => {
  try { t ? sessionStorage.setItem(KEY, t) : sessionStorage.removeItem(KEY); } catch { /* storage blocked */ }
};

/** Expiry (ms since epoch) read from the JWT payload. Display and timing only: the server validates the token. */
export function tokenExpiry(token: string | null): number | null {
  try {
    const payload = JSON.parse(atob((token ?? "").split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    return typeof payload.exp === "number" ? payload.exp * 1000 : null;
  } catch { return null; }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

/** FastAPI errors are `{detail: string}` or `{detail: [{loc, msg}, ...]}` for validation failures. */
export function errorMessage(body: unknown, fallback: string): string {
  const d = (body as { detail?: unknown } | null)?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) {
    return d.map((e: { loc?: unknown[]; msg?: string }) => `${(e.loc ?? []).filter((x) => x !== "body").join(".")}: ${e.msg}`).join("; ");
  }
  return fallback;
}

interface Opts { method?: string; json?: unknown; form?: FormData; urlencoded?: Record<string, string>; text?: boolean }

export async function api<T>(path: string, o: Opts = {}): Promise<T> {
  const headers: Record<string, string> = {};
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (o.json !== undefined) { headers["Content-Type"] = "application/json"; body = JSON.stringify(o.json); }
  else if (o.form) body = o.form;
  else if (o.urlencoded) { headers["Content-Type"] = "application/x-www-form-urlencoded"; body = new URLSearchParams(o.urlencoded); }

  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { method: o.method ?? "GET", headers, body });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (res.status === 204) return undefined as T;
  if (o.text && res.ok) return (await res.text()) as T;
  let data: unknown = null;
  try { data = await res.json(); } catch { /* non-JSON error body */ }
  if (!res.ok) {
    if (res.status === 401 && token && !path.startsWith("/auth/login") && !path.startsWith("/auth/logout")) {
      setToken(null);
      if (typeof window !== "undefined") window.dispatchEvent(new Event("jv-unauth"));
    }
    throw new ApiError(res.status, errorMessage(data, `Request failed (${res.status})`));
  }
  return data as T;
}

export async function login(email: string, password: string): Promise<void> {
  const r = await api<{ access_token: string }>("/auth/login", { method: "POST", urlencoded: { username: email, password } });
  setToken(r.access_token);
}

/** Ends every session of this user on the server, then forgets the token. The local token is cleared even if the call fails. */
export async function logoutRequest(): Promise<void> {
  try { await api("/auth/logout", { method: "POST" }); } catch { /* already expired or offline */ }
  setToken(null);
}

/** Authenticated file download (the token is in a header, so a plain <a href> would be rejected). */
export async function downloadFile(path: string, fallbackName: string): Promise<void> {
  const token = getToken();
  let res: Response;
  try {
    res = await fetch(`/api/v1${path}`, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let body: unknown = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    throw new ApiError(res.status, errorMessage(body, `Download failed (${res.status})`));
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  URL.revokeObjectURL(url);
}
