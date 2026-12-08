import { type ReactNode, useEffect } from "react";
import { createPortal } from "react-dom";
import { X } from "lucide-react";
import { api, cls, useApi } from "./lib";

export function Page({ title, kicker, sub, actions, children }: { title: string; kicker?: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-[1280px] px-10 pb-20 pt-9 rise">
      <div className="mb-7 flex items-end justify-between gap-6">
        <div>
          {kicker && <div className="mb-1.5 text-[12px] font-semibold uppercase tracking-[0.06em] text-gold">{kicker}</div>}
          <h1 className="text-[44px] font-light leading-[1.1]">{title}</h1>
          {sub && <p className="mt-2 max-w-3xl text-[14px] leading-relaxed text-muted">{sub}</p>}
        </div>
        {actions}
      </div>
      {children}
    </div>
  );
}

export function Card({ title, right, children, className, pad = true }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={cls("rounded-2xl border border-line bg-card shadow-[0_1px_2px_rgba(40,77,60,0.04)]", className)}>
      {(title || right) && (
        <header className="flex items-center justify-between gap-4 border-b border-line px-5 py-3.5">
          <h3 className="text-[12px] font-semibold uppercase tracking-[0.06em] text-ink">{title}</h3>
          <div className="text-[12px] text-muted">{right}</div>
        </header>
      )}
      <div className={pad ? "p-5" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note?: ReactNode; tone?: "up" | "down" | "warn" }) {
  return (
    <div className="rounded-2xl border border-line bg-card px-5 py-4">
      <div className="text-[11.5px] font-medium uppercase tracking-[0.08em] text-muted">{label}</div>
      <div className="num mt-1.5 font-display text-[34px] font-light leading-none">{value}</div>
      {note && <div className={cls("mt-2 text-[12px]", tone === "down" ? "text-down" : tone === "up" ? "text-up" : tone === "warn" ? "text-warn" : "text-muted")}>{note}</div>}
    </div>
  );
}

const TONES: Record<string, string> = {
  ok: "bg-up-soft text-up", up: "bg-up-soft text-up", error: "bg-down-soft text-down", failed: "bg-down-soft text-down",
  high: "bg-down-soft text-down", warn: "bg-warn-soft text-warn", medium: "bg-warn-soft text-warn", recovered: "bg-warn-soft text-warn",
  retry: "bg-warn-soft text-warn", llm: "bg-llm-soft text-llm", gold: "bg-gold-soft text-gold", info: "bg-[#eeece6] text-muted", low: "bg-[#eeece6] text-muted",
};
export function Badge({ tone = "info", children }: { tone?: string; children: ReactNode }) {
  return <span className={cls("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold", TONES[tone] ?? TONES.info)}>{children}</span>;
}

/** A real, publicly available document (or a fund read from one), as opposed to the synthetic demo. */
export function PublicTag({ title }: { title?: string }) {
  return <span title={title ?? "From a real, publicly available document"} className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-full bg-forest px-2 py-0.5 text-[10.5px] font-semibold uppercase tracking-[0.06em] text-lime">Real public</span>;
}

export const statusTone = (s: string) =>
  s === "processed" || s === "accepted" ? "ok" : s === "needs_review" ? "warn" : s === "failed" || s === "rejected" ? "error" : "info";

export function Button({ children, onClick, kind = "ghost", disabled, small }: { children: ReactNode; onClick?: () => void; kind?: "primary" | "ghost" | "danger"; disabled?: boolean; small?: boolean }) {
  const k = kind === "primary" ? "bg-lime text-forest hover:brightness-95 border-lime uppercase tracking-wide font-semibold" : kind === "danger" ? "border-line text-down hover:bg-down-soft" : "border-line bg-card text-ink hover:bg-[#f1eee6]";
  return (
    <button disabled={disabled} onClick={onClick}
      className={cls("inline-flex items-center gap-1.5 rounded-lg border font-medium transition disabled:opacity-40", small ? "px-2.5 py-1 text-[12px]" : "px-3.5 py-2 text-[13px]", k)}>
      {children}
    </button>
  );
}

export function Table({ head, children, dense }: { head: ReactNode[]; children: ReactNode; dense?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className={cls("w-full border-collapse text-left", dense ? "text-[12.5px]" : "text-[13px]")}>
        <thead>
          <tr>{head.map((h, i) => <th key={i} className="whitespace-nowrap border-b border-line px-4 py-2.5 text-[11px] font-semibold uppercase tracking-[0.07em] text-muted">{h}</th>)}</tr>
        </thead>
        <tbody className="[&_td]:border-b [&_td]:border-line/70 [&_td]:px-4 [&_td]:py-2.5 [&_tr:last-child_td]:border-0">{children}</tbody>
      </table>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-2xl border border-dashed border-line px-6 py-12 text-center text-[13px] text-muted">{children}</div>;
}

export function Loading({ error }: { error?: string | null }) {
  return <div className="px-10 py-16 text-[13px] text-muted">{error ? `Could not load: ${error}` : "Loading…"}</div>;
}

/** Twelve tiny bars, green above zero and red below. */
export function Spark({ values, span }: { values: number[]; span: number }) {
  const w = 7, gap = 2, h = 26, mid = h / 2;
  return (
    <svg width={values.length * (w + gap)} height={h} aria-hidden>
      <line x1={0} x2={values.length * (w + gap)} y1={mid} y2={mid} stroke="#e4e0d5" />
      {values.map((v, i) => {
        const len = Math.max(1, (Math.abs(v) / span) * (mid - 1));
        return <rect key={i} x={i * (w + gap)} y={v >= 0 ? mid - len : mid} width={w} height={len} rx={1.5} fill={v >= 0 ? "#2f7d5b" : "#b93a32"} opacity={v === 0 ? 0.25 : 0.9} />;
      })}
    </svg>
  );
}

/** The proof for one value: quote, the source page with the quote highlighted, and every check it went through. */
export function Evidence({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data: f } = useApi<any>(id ? `/facts/${id}` : null);
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  if (!id) return null;
  // Rendered into <body>: inside a page, an animated ancestor would become the panel's containing block and the
  // panel would scroll away with the page (blank white panel after scrolling).
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end bg-ink/25" onClick={onClose}>
      <aside className="slide h-full w-[560px] overflow-y-auto border-l border-line bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-card px-6 py-4">
          <div className="text-[11px] font-semibold uppercase tracking-[0.14em] text-gold">Evidence · F{id}</div>
          <button onClick={onClose} className="rounded-md p-1 text-muted hover:bg-paper"><X size={18} /></button>
        </div>
        {!f ? <Loading /> : (
          <div className="space-y-5 p-6">
            <div>
              <div className="text-[13px] text-muted">{f.fund}{f.share_class ? ` · ${f.share_class}` : ""} · {f.metric_label} · {f.period}</div>
              <div className="num mt-1 font-display text-[40px] font-light leading-none">{f.display}</div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px] text-muted">
                <Badge tone={statusTone(f.status)}>{f.status.replace("_", " ")}</Badge>
                {f.estimate && <Badge tone="warn">estimate</Badge>}
                {f.reviewed && <Badge tone="gold">reviewed by a person</Badge>}
                <span>printed as <span className="font-mono text-ink">{f.printed}</span></span>
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Verbatim quote · {f.document}, {f.document.endsWith(".csv") ? "row" : "page"} {f.page}</div>
              <blockquote className="rounded-xl border-l-[3px] border-tan bg-paper px-4 py-3 font-mono text-[12.5px] leading-relaxed">{f.quote}</blockquote>
            </div>
            {f.has_page_image && (
              <div>
                <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">On the page</div>
                <img src={`/api/facts/${id}/page.png`} className="w-full rounded-xl border border-line" alt="Source page with the quote highlighted" />
              </div>
            )}
            <div>
              <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Checks run in code</div>
              <div className="divide-y divide-line/70 rounded-xl border border-line">
                {f.checks.length === 0 && <div className="px-4 py-3 text-[12.5px] text-muted">No checks recorded.</div>}
                {f.checks.map((c: any) => (
                  <div key={c.check} className="flex items-start gap-3 px-4 py-2.5">
                    <span className={cls("mt-1 h-2 w-2 shrink-0 rounded-full", c.ok ? "bg-up" : "bg-down")} />
                    <div><div className="font-mono text-[12px]">{c.check}</div>{c.detail && <div className="text-[12px] text-muted">{c.detail}</div>}</div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </aside>
    </div>,
    document.body,
  );
}

export async function pollJob(name: string, onDone: (j: any) => void) {
  for (;;) {
    await new Promise((r) => setTimeout(r, 1200));
    const j = await api(`/jobs/${encodeURIComponent(name)}`);
    if (j.state !== "running") return onDone(j);
  }
}
