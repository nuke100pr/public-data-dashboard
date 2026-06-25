// Typed API client. Access token in memory only; refresh token is an httpOnly cookie (never readable by JS).

export interface Meta {
  source?: string;
  dataset?: string;
  dataset_url?: string;
  licence?: string;
  licence_url?: string;
  dataset_version_id?: number;
  last_reported_date?: string | null;
  last_ingested_at?: string | null;
  is_stale?: boolean;
  price_unit?: string;
  limitations?: string;
  notice?: string;
  [k: string]: unknown;
}
export interface Envelope<T> { data: T; meta: Meta }

export interface Commodity { commodity_id: number; name: string; category?: string | null; market_count?: number;
  last_reported_date?: string | null; matched_alias?: string | null; first_reported_date?: string | null }
export interface State { state_id: number; name: string; markets_reporting: number }
export interface District { district_id: number; name: string; state_id: number; markets_reporting: number }
export interface Market { market_id: number; name: string; district: string; district_id: number; state: string;
  state_id: number; last_reported_date: string | null }
export interface Point { period: string; min_price: number | null; max_price: number | null;
  modal_price: number | null; reporting_days: number }
export interface Series { market_id: number; market: string; district: string; state: string; points: Point[] }
export interface CompareRow { market_id: number; market: string; district: string; state: string;
  last_reported_date: string; last_min_price: number | null; last_max_price: number | null;
  last_modal_price: number | null; period_avg_modal: number | null; period_min: number | null;
  period_max: number | null; period_std_modal: number | null; reporting_days: number;
  diff_vs_first_selected: number | null }
export interface LatestRow { market_id: number; market: string; district: string; state: string;
  last_reported_date: string; min_price: number | null; max_price: number | null; modal_price: number | null }
export interface RegionRow { region_id: number; region: string; mean_of_market_means: number | null;
  median: number | null; p25: number | null; p75: number | null; market_count: number; market_reporting_days: number }
export interface Stats { n: number; first_date?: string; last_date?: string; mean?: number | null; median?: number | null;
  min?: number | null; max?: number | null; std?: number | null; cv?: number | null;
  pct_change_first_to_last_week?: number | null; volatility_log_change_std?: number | null;
  moving_average_7d?: { date: string; value: number | null }[]; moving_average_30d?: { date: string; value: number | null }[];
  explanation: string[] | string }
export interface User { user_id: number; email: string; display_name: string | null; role: "user" | "admin" }

let accessToken: string | null = null;
let currentUser: User | null = null;
const listeners = new Set<(u: User | null) => void>();

export const auth = {
  get user() { return currentUser; },
  subscribe(fn: (u: User | null) => void) { listeners.add(fn); return () => { listeners.delete(fn); }; },
  set(token: string | null, user: User | null) {
    accessToken = token; currentUser = user; listeners.forEach((l) => l(user));
  },
};

export class ApiError extends Error {
  constructor(public status: number, message: string, public body?: unknown) { super(message); }
}

async function refresh(): Promise<boolean> {
  const r = await fetch("/api/v1/auth/refresh", { method: "POST", credentials: "include" });
  if (!r.ok) { auth.set(null, null); return false; }
  const b = await r.json();
  auth.set(b.access_token, b.user);
  return true;
}

export async function request<T>(path: string, init: RequestInit & { params?: Record<string, unknown> } = {},
                                 retry = true): Promise<T> {
  const url = new URL(`/api/v1${path}`, window.location.origin);
  Object.entries(init.params ?? {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") url.searchParams.set(k, Array.isArray(v) ? v.join(",") : String(v));
  });
  const headers: Record<string, string> = { ...(init.body ? { "Content-Type": "application/json" } : {}) };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const r = await fetch(url, { ...init, headers, credentials: "include" });
  if (r.status === 401 && retry && accessToken) {
    if (await refresh()) return request<T>(path, init, false);
  }
  if (r.status === 204) return undefined as T;
  const body = r.headers.get("content-type")?.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    const detail = typeof body === "object" && body && "detail" in body ? (body as { detail: unknown }).detail : body;
    throw new ApiError(r.status, typeof detail === "string" ? detail : `Request failed (${r.status})`, body);
  }
  return body as T;
}

export const api = {
  get: <T,>(path: string, params?: Record<string, unknown>) => request<T>(path, { params }),
  post: <T,>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) }),
  put: <T,>(path: string, body: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  patch: <T,>(path: string, body: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  del: (path: string) => request<void>(path, { method: "DELETE" }),
  async login(email: string, password: string, register = false) {
    const b = await request<{ access_token: string; user: User }>(`/auth/${register ? "register" : "login"}`,
      { method: "POST", body: JSON.stringify({ email, password }) });
    auth.set(b.access_token, b.user);
    return b.user;
  },
  async logout() { await request("/auth/logout", { method: "POST" }); auth.set(null, null); },
  restore: refresh,
};

export const fmtPrice = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `₹${Math.round(v).toLocaleString("en-IN")}`;
export const fmtDate = (s: string | null | undefined) =>
  s ? new Date(s.length === 10 ? `${s}T00:00:00` : s).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";
