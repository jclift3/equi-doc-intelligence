import { type ReactNode, useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { Flag, X } from "lucide-react";
import { api, cls, post, useApi } from "./lib";

export function Page({ title, kicker, sub, actions, children }: { title: string; kicker?: string; sub?: ReactNode; actions?: ReactNode; children: ReactNode }) {
  return (
    <div className="mx-auto max-w-[1320px] px-10 pb-20 pt-8 rise">
      <div className="mb-7 flex items-end justify-between gap-6 border-b border-line pb-6">
        <div className="min-w-0">
          {kicker && !["Portfolio", "Operations", "Engineering"].includes(kicker) && <div className="mb-2 inline-flex items-center gap-1.5 rounded-full border border-line bg-card px-2.5 py-0.5 text-[11.5px] font-medium text-muted"><span className="h-1.5 w-1.5 rounded-full bg-ink-2" />{kicker}</div>}
          <h1 className="text-[36px] font-normal leading-[1.1]">{title}</h1>
          {sub && <p className="mt-2 max-w-[760px] text-[13.5px] leading-relaxed text-muted">{sub}</p>}
        </div>
        {actions && <div className="shrink-0">{actions}</div>}
      </div>
      {children}
    </div>
  );
}

export function Card({ title, right, children, className, pad = true }: { title?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; pad?: boolean }) {
  return (
    <section className={cls("surface overflow-hidden", className)}>
      {(title || right) && (
        <header className="flex items-center justify-between gap-4 border-b border-line px-5 py-3">
          <h3 className="text-[13.5px] font-semibold tracking-[-0.005em] text-ink">{title}</h3>
          <div className="text-[12px] text-muted">{right}</div>
        </header>
      )}
      <div className={pad ? "p-5" : ""}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, note, tone }: { label: string; value: ReactNode; note?: ReactNode; tone?: "up" | "down" | "warn" }) {
  return (
    <div className="min-w-0 bg-card px-5 py-4">
      <div className="flex items-center gap-1.5 text-[12px] font-medium text-muted">
        {tone && <span className={cls("h-1.5 w-1.5 rounded-full", tone === "down" ? "bg-down" : tone === "up" ? "bg-up" : "bg-warn")} />}{label}
      </div>
      <div className="num mt-2 text-[28px] font-semibold leading-none tracking-[-0.025em] text-ink">{value}</div>
      {note && <div className={cls("mt-2 truncate text-[12px]", tone === "down" ? "text-down" : tone === "up" ? "text-up" : tone === "warn" ? "text-warn" : "text-faint")}>{note}</div>}
    </div>
  );
}

/** A row of figures in one panel, divided by hairlines. */
export function Stats({ children, cols = 6 }: { children: ReactNode; cols?: number }) {
  return <div className="surface grid overflow-hidden hairline-grid" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>{children}</div>;
}

const TONES: Record<string, string> = {
  ok: "bg-up-soft text-up ring-up/15", up: "bg-up-soft text-up ring-up/15", error: "bg-down-soft text-down ring-down/15", failed: "bg-down-soft text-down ring-down/15",
  high: "bg-down-soft text-down ring-down/15", warn: "bg-warn-soft text-warn ring-warn/15", medium: "bg-warn-soft text-warn ring-warn/15", recovered: "bg-warn-soft text-warn ring-warn/15",
  retry: "bg-warn-soft text-warn ring-warn/15", llm: "bg-llm-soft text-llm ring-llm/15", gold: "bg-gold-soft text-gold ring-gold/15", info: "bg-[#f0f2ee] text-muted ring-black/5", low: "bg-[#f0f2ee] text-muted ring-black/5",
};
export function Badge({ tone = "info", children }: { tone?: string; children: ReactNode }) {
  return <span className={cls("inline-flex items-center gap-1 whitespace-nowrap rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset", TONES[tone] ?? TONES.info)}>{children}</span>;
}

/** A real, publicly available document (or a fund read from one), as opposed to the synthetic demo. */
export function PublicTag({ title }: { title?: string }) {
  return <span title={title ?? "From a real, publicly available document"} className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-md bg-forest px-1.5 py-0.5 text-[10.5px] font-semibold tracking-[0.02em] text-lime">Real public</span>;
}

export const statusTone = (s: string) =>
  s === "processed" || s === "accepted" ? "ok" : s === "needs_review" ? "warn" : s === "failed" || s === "rejected" ? "error" : "info";

export function Button({ children, onClick, kind = "ghost", disabled, small }: { children: ReactNode; onClick?: () => void; kind?: "primary" | "ghost" | "danger"; disabled?: boolean; small?: boolean }) {
  const k = kind === "primary" ? "border-forest bg-forest text-white shadow-[inset_0_1px_0_rgba(255,255,255,.12)] hover:bg-ink" : kind === "danger" ? "border-line bg-card text-down hover:bg-down-soft" : "border-line bg-card text-ink shadow-[0_1px_1px_rgba(13,58,43,.04)] hover:bg-[#f3f5f1]";
  return (
    <button disabled={disabled} onClick={onClick}
      className={cls("inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border font-medium transition disabled:opacity-40", small ? "px-2.5 py-1 text-[12px]" : "px-3.5 py-2 text-[13px]", k)}>
      {children}
    </button>
  );
}

export function Table({ head, children, dense }: { head: ReactNode[]; children: ReactNode; dense?: boolean }) {
  return (
    <div className="overflow-x-auto">
      <table className={cls("w-full border-collapse text-left", dense ? "text-[12.5px]" : "text-[13px]")}>
        <thead>
          <tr>{head.map((h, i) => <th key={i} className="whitespace-nowrap border-b border-line bg-[#fafbf9] px-4 py-2 text-[11.5px] font-medium text-muted">{h}</th>)}</tr>
        </thead>
        <tbody className="[&_td]:border-b [&_td]:border-line/70 [&_td]:px-4 [&_td]:py-2.5 [&_tr]:transition-colors [&_tr:hover]:bg-[#f9faf8] [&_tr:last-child_td]:border-0">{children}</tbody>
      </table>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="rounded-[14px] border border-dashed border-[#d5d9d2] bg-card/50 px-6 py-12 text-center text-[13px] text-muted">{children}</div>;
}

export function Loading({ error }: { error?: string | null }) {
  return <div className="px-10 py-16 text-[13px] text-muted">{error ? `Could not load: ${error}` : "Loading…"}</div>;
}

/** Twelve tiny bars, green above zero and red below. */
export function Spark({ values, span }: { values: number[]; span: number }) {
  const w = 7, gap = 2, h = 26, mid = h / 2;
  return (
    <svg width={values.length * (w + gap)} height={h} aria-hidden>
      <line x1={0} x2={values.length * (w + gap)} y1={mid} y2={mid} stroke="#e5e7e1" />
      {values.map((v, i) => {
        const len = Math.max(1, (Math.abs(v) / span) * (mid - 1));
        return <rect key={i} x={i * (w + gap)} y={v >= 0 ? mid - len : mid} width={w} height={len} rx={1.5} fill={v >= 0 ? "#157347" : "#c03a2b"} opacity={v === 0 ? 0.25 : 0.9} />;
      })}
    </svg>
  );
}

export const PROBLEMS: Record<string, Record<string, string>> = {
  ReportedValue: {
    wrong_value: "The number is wrong",
    wrong_period: "Right number, wrong month or date",
    wrong_fund: "Belongs to another fund or share class",
    not_in_document: "The document doesn't say this",
    other: "Something else",
  },
  Statement: {
    wrong_answer: "The answer is wrong",
    not_supported: "The passages don't support it",
    wrong_fund: "It is about another fund",
    missed_context: "Misses context elsewhere in the document",
    other: "Something else",
  },
};

/** Flag a value or statement. It is held (out of answers, statistics and alerts) until someone settles the flag. */
export function FlagForm({ type, id, answers, onDone }: { type: "ReportedValue" | "Statement"; id: number; answers?: string[]; onDone: () => void }) {
  const [problem, setProblem] = useState(Object.keys(PROBLEMS[type])[0]);
  const [suggested, setSuggested] = useState("");
  const [note, setNote] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const send = async () => {
    setBusy(true); setErr(null);
    try { await post("/flags", { object_type: type, object_id: id, problem, note: note || null, suggested: suggested || null }); onDone(); }
    catch (e: any) { setErr(String(e.message ?? e)); }
    setBusy(false);
  };
  return (
    <div className="space-y-2.5 rounded-xl border border-tan bg-paper p-4">
      <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Flag an issue</div>
      <select value={problem} onChange={(e) => setProblem(e.target.value)} className="w-full rounded-lg border border-line bg-card px-3 py-2 text-[13px]">
        {Object.entries(PROBLEMS[type]).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
      </select>
      {answers ? (
        <select value={suggested} onChange={(e) => setSuggested(e.target.value)} className="w-full rounded-lg border border-line bg-card px-3 py-2 text-[13px]">
          <option value="">What should the answer be? (optional)</option>
          {answers.map((a) => <option key={a} value={a}>{a.replace(/_/g, " ")}</option>)}
        </select>
      ) : (
        <input value={suggested} onChange={(e) => setSuggested(e.target.value)} placeholder="What should it be? As shown here, e.g. -1.23% (optional)"
          className="w-full rounded-lg border border-line bg-card px-3 py-2 font-mono text-[13px]" />
      )}
      <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="What did you see? (optional)"
        className="w-full rounded-lg border border-line bg-card px-3 py-2 text-[13px]" />
      {err && <div className="text-[12px] text-down">{err}</div>}
      <div className="flex items-center justify-between gap-3">
        <div className="text-[11.5px] leading-snug text-muted">It is held out of answers, statistics and alerts until someone settles it.</div>
        <Button kind="primary" small disabled={busy} onClick={send}><Flag size={13} /> Flag it</Button>
      </div>
    </div>
  );
}

/** The proof for one value: quote, the source page with the quote highlighted, and every check it went through. */
export function Evidence({ id, onClose }: { id: number | null; onClose: () => void }) {
  const { data: f, reload } = useApi<any>(id ? `/facts/${id}` : null);
  const [flagging, setFlagging] = useState(false);
  useEffect(() => setFlagging(false), [id]);
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [onClose]);
  if (!id) return null;
  // Rendered into <body>: inside a page, an animated ancestor would become the panel's containing block and the
  // panel would scroll away with the page (blank white panel after scrolling).
  return createPortal(
    <div className="fixed inset-0 z-50 flex justify-end bg-forest/20 backdrop-blur-[1px]" onClick={onClose}>
      <aside className="slide h-full w-[560px] overflow-y-auto border-l border-line bg-card shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-card px-6 py-4">
          <div className="text-[12px] font-semibold text-ink">Evidence <span className="font-mono text-faint">F{id}</span></div>
          <button onClick={onClose} className="rounded-md p-1 text-muted hover:bg-paper"><X size={18} /></button>
        </div>
        {!f ? <Loading /> : (
          <div className="space-y-5 p-6">
            <div>
              <div className="text-[13px] text-muted">{f.fund}{f.share_class ? ` · ${f.share_class}` : ""} · {f.metric_label} · {f.period}</div>
              <div className="num mt-1.5 text-[36px] font-semibold leading-none tracking-[-0.03em] text-ink">{f.display}</div>
              <div className="mt-2 flex flex-wrap items-center gap-2 text-[12px] text-muted">
                <Badge tone={statusTone(f.status)}>{f.status.replace("_", " ")}</Badge>
                {f.estimate && <Badge tone="warn">estimate</Badge>}
                {f.reviewed && <Badge tone="gold">reviewed by a person</Badge>}
                {f.open_flag && <Badge tone="warn">flagged</Badge>}
                <span>printed as <span className="font-mono text-ink">{f.printed}</span></span>
              </div>
            </div>
            <div>
              <div className="mb-1.5 text-[12px] font-medium text-muted">Verbatim quote · {f.document}, {f.document.endsWith(".csv") ? "row" : "page"} {f.page}</div>
              <blockquote className="rounded-xl border-l-[3px] border-tan bg-paper px-4 py-3 font-mono text-[12.5px] leading-relaxed">{f.quote}</blockquote>
            </div>
            {f.has_page_image && (
              <div>
                <div className="mb-1.5 text-[12px] font-medium text-muted">On the page</div>
                <img src={`/api/facts/${id}/page.png`} className="w-full rounded-xl border border-line" alt="Source page with the quote highlighted" />
              </div>
            )}
            <div>
              <div className="mb-1.5 text-[12px] font-medium text-muted">Checks run in code</div>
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
            {f.open_flag ? (
              <div className="rounded-xl border border-tan bg-paper px-4 py-3 text-[12.5px] text-muted">
                Flagged by a person and held until settled. <a href="#/feedback" onClick={onClose} className="font-medium text-ink underline">Trace and settle it in Feedback</a>
              </div>
            ) : f.status === "accepted" && (flagging
              ? <FlagForm type="ReportedValue" id={id} onDone={() => { setFlagging(false); reload(); }} />
              : <button onClick={() => setFlagging(true)} className="flex items-center gap-1.5 text-[12.5px] text-muted underline hover:text-ink"><Flag size={13} /> Something wrong with this value? Flag it</button>)}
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
