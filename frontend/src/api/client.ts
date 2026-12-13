// API client: bearer auth, transparent refresh-token rotation, uniform error type.

export interface User {
  id: number;
  username: string;
  display_name: string;
  role: "admin" | "trader" | "viewer";
  is_active: boolean;
  preferences: Record<string, unknown>;
}

interface TokenResponse {
  access_token: string;
  refresh_token: string;
  user: User;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
  }
}

const REFRESH_KEY = "utp.refresh";
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<(u: User | null) => void>();

export function onAuthChange(fn: (u: User | null) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function setSession(t: TokenResponse | null) {
  accessToken = t?.access_token ?? null;
  if (t) localStorage.setItem(REFRESH_KEY, t.refresh_token);
  else localStorage.removeItem(REFRESH_KEY);
  listeners.forEach((fn) => fn(t?.user ?? null));
}

export function getAccessToken(): string | null {
  return accessToken;
}

async function parse(res: Response): Promise<unknown> {
  const text = await res.text();
  const body = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const e = body?.error ?? {};
    throw new ApiError(res.status, e.code ?? "http_error", e.message ?? res.statusText, e.details);
  }
  return body;
}

async function tryRefresh(): Promise<boolean> {
  const rt = localStorage.getItem(REFRESH_KEY);
  if (!rt) return false;
  if (!refreshing) {
    refreshing = fetch("/api/v1/auth/refresh", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    })
      .then(async (r) => {
        if (!r.ok) {
          setSession(null);
          return false;
        }
        setSession((await r.json()) as TokenResponse);
        return true;
      })
      .catch(() => false)
      .finally(() => {
        refreshing = null;
      });
  }
  return refreshing;
}

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const doFetch = () => {
    const headers = new Headers(init.headers);
    if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
    let body = init.body;
    if (init.json !== undefined) {
      headers.set("Content-Type", "application/json");
      body = JSON.stringify(init.json);
    }
    return fetch(`/api/v1${path}`, { ...init, headers, body });
  };
  let res = await doFetch();
  if (res.status === 401 && (await tryRefresh())) res = await doFetch();
  return (await parse(res)) as T;
}

export const auth = {
  async status(): Promise<{ setup_required: boolean }> {
    return (await parse(await fetch("/api/v1/auth/status"))) as { setup_required: boolean };
  },
  async login(username: string, password: string): Promise<User> {
    const r = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    const t = (await parse(r)) as TokenResponse;
    setSession(t);
    return t.user;
  },
  async setup(username: string, password: string, display_name: string): Promise<User> {
    const r = await fetch("/api/v1/auth/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password, display_name }),
    });
    const t = (await parse(r)) as TokenResponse;
    setSession(t);
    return t.user;
  },
  async resume(): Promise<User | null> {
    if (!(await tryRefresh())) return null;
    return api<User>("/auth/me");
  },
  async logout(): Promise<void> {
    const rt = localStorage.getItem(REFRESH_KEY);
    if (rt) {
      await fetch("/api/v1/auth/logout", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: rt }),
      }).catch(() => undefined);
    }
    setSession(null);
  },
};
