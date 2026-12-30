export type ApiResult<T = any> = { ok: boolean; data?: T; error?: string; detail?: any };

const USER_KEY = 'k35_user';
const WORKSPACE_KEY = 'k35_workspace';
const PROJECT_KEY = 'k35_project';

export function getSession() {
  return {
    user: localStorage.getItem(USER_KEY) || '',
    workspace: localStorage.getItem(WORKSPACE_KEY) || '',
    project: localStorage.getItem(PROJECT_KEY) || '',
  };
}
export function setSession(next: { user?: string; workspace?: string; project?: string }) {
  const cur = getSession();
  if (next.user !== undefined) localStorage.setItem(USER_KEY, next.user);
  if (next.workspace !== undefined) localStorage.setItem(WORKSPACE_KEY, next.workspace);
  if (next.project !== undefined) localStorage.setItem(PROJECT_KEY, next.project);
  return { ...cur, ...next };
}

// Keep the UI free of mojibake and decorative symbol glyphs.
const PLAIN: Array<[RegExp, string]> = [
  [/\u00e2\u2020\u2019/g, ' to '],
  [/\u00e2\u20ac\u201c/g, ' to '],
  [/\u00e2\u20ac\u201d/g, ' - '],
  [/\u00e2\u2030\u00a5/g, 'at least '],
  [/\u00c2\u00b7/g, ' - '],
  [/\u2265/g, 'at least '],
  [/\u2264/g, 'at most '],
  [/\u2260/g, 'not equal to '],
  [/\u2192/g, ' to '],
  [/\u2190/g, ' from '],
  [/\u2191/g, ''],
  [/\u2193/g, ''],
  [/\u2013/g, ' to '],
  [/\u2014/g, ' - '],
  [/\u00b7/g, ' - '],
  [/\u2022/g, '-'],
  [/\u2026/g, '...'],
  [/\u2713/g, 'PASS'],
  [/\u2715/g, ''],
  [/\u25cc/g, ''],
  [/[\u2190-\u21ff\u2200-\u22ff\u25a0-\u25ff\u2700-\u27bf]/g, ''],
];

export function plainText(value: string): string {
  let s = value;
  for (const [re, rep] of PLAIN) s = s.replace(re, rep);
  return s;
}

function sanitize<T>(value: T): T {
  if (typeof value === 'string') return plainText(value) as unknown as T;
  if (Array.isArray(value)) return value.map(sanitize) as unknown as T;
  if (value && typeof value === 'object') {
    const out: Record<string, any> = {};
    for (const [k, v] of Object.entries(value)) out[k] = sanitize(v);
    return out as T;
  }
  return value;
}

async function request<T = any>(path: string, init: RequestInit = {}): Promise<T> {
  const s = getSession();
  const headers: Record<string, string> = { 'Content-Type': 'application/json', ...(init.headers as any || {}) };
  if (s.user) headers['X-K35-User'] = s.user;
  if (s.workspace) headers['X-K35-Workspace'] = s.workspace;
  if (s.project) headers['X-K35-Project'] = s.project;
  const res = await fetch(path, { ...init, headers });
  const text = await res.text();
  let body: any = null;
  try { body = text ? JSON.parse(text) : null; } catch { body = { ok: false, detail: text }; }
  body = sanitize(body);
  if (!res.ok) {
    const msg = typeof body?.detail === 'string' ? body.detail
      : body?.detail?.message || body?.error || `Request failed (${res.status})`;
    const err: any = new Error(msg);
    err.status = res.status;
    err.body = body;
    throw err;
  }
  return body as T;
}

export const api = {
  get: <T = any>(p: string) => request<T>(p),
  post: <T = any>(p: string, body?: any) => request<T>(p, { method: 'POST', body: JSON.stringify(body ?? {}) }),
  put: <T = any>(p: string, body?: any) => request<T>(p, { method: 'PUT', body: JSON.stringify(body ?? {}) }),
  del: <T = any>(p: string) => request<T>(p, { method: 'DELETE' }),
};

export function fmtDate(s?: string | null) {
  if (!s) return '-';
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleString();
}
export function fmtShort(s?: string | null) {
  if (!s) return '-';
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return s;
  return d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' ' + d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}
export function fmtMoney(n?: number | null) {
  return `$${Number(n || 0).toFixed(4)}`;
}
export function fmtMs(ms?: number | null) {
  const v = Number(ms || 0);
  if (v < 1000) return `${v} ms`;
  return `${(v / 1000).toFixed(1)} s`;
}
export function statusTone(status: string) {
  const s = (status || '').toLowerCase();
  if (['completed', 'approved', 'success', 'online', 'healthy', 'pass', 'active'].includes(s)) return 'good';
  if (['running', 'queued', 'in_progress'].includes(s)) return 'live';
  if (['waiting_approval', 'paused', 'pending', 'warning', 'unchecked', 'draft', 'needs_review'].includes(s)) return 'warn';
  if (['failed', 'cancelled', 'rejected', 'error', 'blocked', 'escalated', 'offline', 'rolled_back'].includes(s)) return 'bad';
  return 'muted';
}
export function relative(s?: string | null) {
  if (!s) return '';
  const d = new Date(s).getTime();
  if (Number.isNaN(d)) return '';
  const sec = Math.round((Date.now() - d) / 1000);
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.round(sec/60)}m ago`;
  if (sec < 86400) return `${Math.round(sec/3600)}h ago`;
  return `${Math.round(sec/86400)}d ago`;
}
