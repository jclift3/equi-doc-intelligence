import { type ReactNode, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertCircle, Check, Quote, X } from "lucide-react";
import { cls, post, useApi } from "../lib";
import { Button, Card, Empty, Evidence, Loading, Page } from "../ui";

export default function Review() {
  const { data: d, error, reload } = useApi<any>("/review");
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [fact, setFact] = useState<number | null>(null);
  const [keep, setKeep] = useState("");
  const [drop, setDrop] = useState("");
  const [refused, setRefused] = useState<Record<number | string, string>>({});
  const [sel, setSel] = useState(0);
  const [done, setDone] = useState(0);
  const items: any[] = d?.items ?? [];
  const i = Math.min(sel, Math.max(0, items.length - 1));
  const f = items[i];
  const { data: detail } = useApi<any>(f ? `/facts/${f.id}` : null);
  const decide = async (f: any, action: string) => {
    const e = edits[f.id];
    // A correction is sent as typed ("1.5%"); the server reads it in the units shown and refuses anything implausible.
    try {
      await post(`/review/${f.id}`, { action, ...(f.allowed ? { text: e ?? f.text } : e != null ? { entered: e } : {}) });
      setRefused({ ...refused, [f.id]: "" });
      setDone((n) => n + 1);
      reload();
    } catch (err: any) {
      setRefused({ ...refused, [f.id]: err.message });
    }
  };
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement;
      if (fact || e.metaKey || e.ctrlKey || ["INPUT", "SELECT", "TEXTAREA"].includes(t.tagName)) return;
      if (e.key === "j" || e.key === "ArrowDown") { e.preventDefault(); setSel((x) => Math.min(x + 1, items.length - 1)); }
      if (e.key === "k" || e.key === "ArrowUp") { e.preventDefault(); setSel((x) => Math.max(x - 1, 0)); }
      if (e.key === "a" && f) decide(f, "accept");
      if (e.key === "r" && f) decide(f, "reject");
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });
  if (!d) return <Loading error={error} />;
  const total = items.length + done;
  return (
    <Page title="Review queue" sub="Values that failed a deterministic check. Nothing here is used in answers, statistics or alerts until a person accepts it."
      actions={items.length > 0 && (
        <div className="w-[220px] text-right">
          <div className="text-[12px] text-muted"><span className="num font-semibold text-ink">{done}</span> of <span className="num">{total}</span> decided this session</div>
          <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-line"><div className="h-full rounded-full bg-ink-2 transition-all" style={{ width: `${total ? (done / total) * 100 : 0}%` }} /></div>
        </div>
      )}>
      {d.held_statements > 0 && (
        <div className="mb-4 flex items-center justify-between rounded-xl border border-warn/25 bg-warn-soft px-4 py-2.5 text-[13px] text-warn">
          <span><span className="num font-semibold">{d.held_statements}</span> manager statement{d.held_statements === 1 ? "" : "s"} also waiting for a person.</span>
          <Link to="/managers" className="font-medium underline hover:text-ink">Review on Manager letters →</Link>
        </div>
      )}
      {items.length === 0 ? <Empty>Nothing to review. Every value on file passed its checks or was confirmed by a second document.</Empty> : (
        <div className="grid grid-cols-[380px_1fr] items-start gap-5">
          <section className="surface sticky top-4 overflow-hidden">
            <header className="flex items-center justify-between border-b border-line px-4 py-3">
              <h3 className="text-[13.5px] font-semibold text-ink">Held values <span className="num font-normal text-muted">({items.length})</span></h3>
              <span className="text-[11.5px] text-faint">J / K to move</span>
            </header>
            <div className="max-h-[calc(100vh-260px)] overflow-y-auto">
              {items.map((x: any, j: number) => (
                <button key={x.id} onClick={() => setSel(j)}
                  className={cls("block w-full border-b border-line/70 px-4 py-3 text-left transition last:border-0", j === i ? "bg-[#edf4ef] shadow-[inset_3px_0_0_#155e45]" : "hover:bg-[#f8f9f7]")}>
                  <div className="flex items-baseline justify-between gap-3">
                    <span className="truncate text-[13px] font-medium text-ink">{x.fund}</span>
                    <span className="num shrink-0 text-[13px] font-semibold text-ink">{x.display}</span>
                  </div>
                  <div className="mt-1 flex items-center justify-between gap-2">
                    <span className="truncate text-[12px] text-muted">{x.metric_label} · {x.period}</span>
                    <span className="shrink-0 rounded bg-down-soft px-1.5 py-px font-mono text-[10.5px] text-down">{x.failed[0]?.check}</span>
                  </div>
                </button>
              ))}
            </div>
          </section>

          {f && (
            <section key={f.id} className="surface overflow-hidden rise">
              <div className="flex items-start justify-between gap-6 border-b border-line px-6 py-5">
                <div className="min-w-0">
                  <div className="text-[12.5px] text-muted">{f.fund}{f.share_class ? ` · ${f.share_class}` : ""}</div>
                  <div className="mt-0.5 text-[15px] font-semibold text-ink">{f.metric_label} <span className="font-normal text-muted">· {f.period}</span></div>
                </div>
                <div className="num shrink-0 text-[34px] font-semibold leading-none tracking-[-0.03em] text-ink">{f.display}</div>
              </div>
              <div className="space-y-5 px-6 py-5">
                <div>
                  <div className="mb-1.5 flex items-center justify-between">
                    <span className="text-[12px] font-medium text-muted">Verbatim quote</span>
                    <button onClick={() => setFact(f.id)} className="inline-flex items-center gap-1 rounded-md border border-line bg-paper px-2 py-0.5 font-mono text-[11px] text-ink-2 hover:border-[#9fc2b1]"><Quote size={11} /> {f.document} · p. {f.page}</button>
                  </div>
                  <blockquote className="rounded-xl border-l-[3px] border-ink-2/40 bg-[#f6f7f4] px-4 py-3 font-mono text-[12.5px] leading-relaxed text-body">{f.quote}</blockquote>
                </div>
                {detail?.has_page_image && (
                  <div>
                    <div className="mb-1.5 text-[12px] font-medium text-muted">On the page</div>
                    <img src={`/api/facts/${f.id}/page.png`} className="max-h-[360px] w-full rounded-xl border border-line object-cover object-top" alt="Source page with the quote highlighted" />
                  </div>
                )}
                <div className="rounded-xl border border-down/20 bg-down-soft/60 px-4 py-3">
                  <div className="flex items-center gap-1.5 text-[12.5px] font-semibold text-down"><AlertCircle size={14} /> Why it was held</div>
                  {f.failed.map((c: any) => (
                    <div key={c.check} className="mt-1.5 pl-5 text-[12.5px] text-body"><span className="font-mono text-[12px] text-down">{c.check}</span>{c.detail && <> · {c.detail}</>}</div>
                  ))}
                </div>
                {detail?.checks?.length > 0 && (
                  <div>
                    <div className="mb-1.5 text-[12px] font-medium text-muted">Checks run in code</div>
                    <div className="flex flex-wrap gap-1.5">
                      {detail.checks.map((c: any) => (
                        <span key={c.check} title={c.detail ?? ""} className={cls("inline-flex items-center gap-1.5 rounded-md border px-2 py-1 font-mono text-[11px]", c.ok ? "border-line bg-card text-body" : "border-down/25 bg-down-soft text-down")}>
                          <span className={cls("h-1.5 w-1.5 rounded-full", c.ok ? "bg-up" : "bg-down")} />{c.check}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <div className="flex items-center gap-2 border-t border-line bg-[#fafbf9] px-6 py-4">
                <span className="text-[12px] text-muted">Value</span>
                {f.allowed ? (
                  <select value={edits[f.id] ?? f.text ?? f.allowed[0]} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} className="w-[220px] rounded-lg border border-line bg-card px-2 py-2 text-[13px]">
                    {f.allowed.map((a: string) => <option key={a}>{a}</option>)}
                  </select>
                ) : (
                  <input value={edits[f.id] ?? f.display} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} title="Type it as shown, e.g. 1.5% or -0.85%"
                    className="num w-[180px] rounded-lg border border-line bg-card px-3 py-2 font-mono text-[13px]" />
                )}
                <span className="ml-2 text-[11.5px] text-faint"><Kbd>A</Kbd> accept · <Kbd>R</Kbd> reject</span>
                <div className="ml-auto flex gap-2">
                  <Button kind="danger" onClick={() => decide(f, "reject")}><X size={14} /> Reject</Button>
                  <Button kind="primary" onClick={() => decide(f, "accept")}><Check size={14} /> Accept</Button>
                </div>
              </div>
              {refused[f.id] && <div className="border-t border-line px-6 py-2 text-[12px] text-down">{refused[f.id]}</div>}
            </section>
          )}
        </div>
      )}
      {d.funds.length >= 2 && (
        <Card className="mt-6" title="Merge funds" right="If the same fund arrived under two names. The alias is remembered.">
          <div className="flex items-center gap-3">
            <select value={keep} onChange={(e) => setKeep(e.target.value)} className="flex-1 rounded-lg border border-line px-3 py-2 text-[13px]">
              <option value="">Keep…</option>{d.funds.map((f: any) => <option key={f.id} value={f.id}>{f.name} ({f.names} names)</option>)}
            </select>
            <select value={drop} onChange={(e) => setDrop(e.target.value)} className="flex-1 rounded-lg border border-line px-3 py-2 text-[13px]">
              <option value="">Merge into it…</option>{d.funds.filter((f: any) => String(f.id) !== keep).map((f: any) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <Button disabled={!keep || !drop} onClick={async () => {
              try { await post("/funds/merge", { keep: Number(keep), drop: Number(drop) }); setDrop(""); setRefused({ ...refused, merge: "" }); reload(); }
              catch (err: any) { setRefused({ ...refused, merge: err.message }); }
            }}>Merge</Button>
          </div>
          {refused.merge && <div className="mt-2 text-[12px] text-down">{refused.merge}</div>}
        </Card>
      )}
      <Evidence id={fact} onClose={() => setFact(null)} />
    </Page>
  );
}

const Kbd = ({ children }: { children: ReactNode }) => <kbd className="rounded border border-line bg-card px-1 font-sans text-[10.5px] text-muted">{children}</kbd>;
