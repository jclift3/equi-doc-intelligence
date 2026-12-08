import { useCallback, useEffect, useRef, useState } from "react";

export async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, init);
  if (!r.ok) {
    let msg = `${r.status}`;
    try { msg = (await r.json()).detail ?? msg; } catch {}
    if (r.status === 401 && msg === "Sign in first") window.location.href = "/login"; // hosted demo: session ended
    throw new Error(msg);
  }
  return r.json();
}

export const post = <T = any>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body ?? {}) });

/** Fetch on mount, when `path` changes, and optionally every `every` ms. Keeps the last data while reloading. */
export function useApi<T = any>(path: string | null, every?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);
  const load = useCallback(() => {
    if (!path) return;
    api<T>(path).then((d) => { if (alive.current) { setData(d); setError(null); } })
      .catch((e) => alive.current && setError(String(e.message ?? e)))
      .finally(() => alive.current && setLoading(false));
  }, [path]);
  useEffect(() => {
    alive.current = true;
    setLoading(true);
    load();
    const t = every ? setInterval(load, every) : undefined;
    return () => { alive.current = false; if (t) clearInterval(t); };
  }, [load, every]);
  return { data, error, loading, reload: load };
}

export const pct = (v: number | null | undefined, digits = 2, sign = true) =>
  v == null ? "" : `${sign && v > 0 ? "+" : ""}${v.toFixed(digits)}%`;
export const usd = (v: number | null | undefined, digits = 2) => (v == null ? "" : `$${v.toFixed(digits)}`);
export const secs = (ms: number | null | undefined) => (ms == null ? "" : ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);
export const cls = (...xs: (string | false | null | undefined)[]) => xs.filter(Boolean).join(" ");
export const month = (iso: string) => iso?.slice(0, 7);
export const when = (iso: string | null | undefined) => {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

/** Diverging colour for a return in percent: red below zero, green above, stronger with size. */
export function heat(v: number | null | undefined, span = 5): { background?: string; color?: string } {
  if (v == null) return {};
  const x = Math.max(-1, Math.min(1, v / span));
  const a = 0.1 + Math.abs(x) * 0.75;
  return { background: x >= 0 ? `rgba(21,115,71,${a})` : `rgba(192,58,43,${a})`, color: Math.abs(x) > 0.55 ? "#fff" : "#0d3a2b" };
}
