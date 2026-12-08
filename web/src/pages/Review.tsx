import { useState } from "react";
import { Check, X } from "lucide-react";
import { post, useApi } from "../lib";
import { Button, Card, Empty, Evidence, Loading, Page } from "../ui";

export default function Review() {
  const { data: d, error, reload } = useApi<any>("/review");
  const [edits, setEdits] = useState<Record<number, string>>({});
  const [fact, setFact] = useState<number | null>(null);
  const [keep, setKeep] = useState("");
  const [drop, setDrop] = useState("");
  const [refused, setRefused] = useState<Record<number | string, string>>({});
  if (!d) return <Loading error={error} />;
  const decide = async (f: any, action: string) => {
    const e = edits[f.id];
    // A correction is sent as typed ("1.5%"); the server reads it in the units shown and refuses anything implausible.
    try {
      await post(`/review/${f.id}`, { action, ...(f.allowed ? { text: e ?? f.text } : e != null ? { entered: e } : {}) });
      setRefused({ ...refused, [f.id]: "" });
      reload();
    } catch (err: any) {
      setRefused({ ...refused, [f.id]: err.message });
    }
  };
  return (
    <Page kicker="Operations" title="Review queue" sub="Values that failed a deterministic check. Nothing here is used in answers, statistics or alerts until a person accepts it.">
      {d.items.length === 0 ? <Empty>Nothing to review. Every value on file passed its checks or was confirmed by a second document.</Empty> : (
        <div className="space-y-4">
          {d.items.map((f: any) => (
            <Card key={f.id} pad={false}>
              <div className="grid grid-cols-5 gap-0">
                <div className="col-span-3 border-r border-line p-5">
                  <div className="text-[12.5px] text-muted">{f.fund}{f.share_class ? ` · ${f.share_class}` : ""} · {f.metric_label} · {f.period}</div>
                  <div className="num mt-1 font-display text-[30px] font-light leading-none">{f.display}</div>
                  <blockquote className="mt-3 rounded-xl border-l-[3px] border-tan bg-paper px-4 py-2.5 font-mono text-[12.5px] leading-relaxed">{f.quote}</blockquote>
                  <button className="mt-2 text-[12px] text-muted underline hover:text-ink" onClick={() => setFact(f.id)}>{f.document}, page {f.page} · see it on the page</button>
                </div>
                <div className="col-span-2 flex flex-col justify-between gap-4 p-5">
                  <div className="space-y-2">
                    <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">Why it was held</div>
                    {f.failed.map((c: any) => (
                      <div key={c.check} className="flex items-start gap-2.5"><span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-down" />
                        <div><div className="font-mono text-[12px]">{c.check}</div><div className="text-[12px] text-muted">{c.detail}</div></div></div>
                    ))}
                  </div>
                  <div className="flex items-center gap-2">
                    {f.allowed ? (
                      <select value={edits[f.id] ?? f.text ?? f.allowed[0]} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} className="flex-1 rounded-lg border border-line px-2 py-2 text-[13px]">
                        {f.allowed.map((a: string) => <option key={a}>{a}</option>)}
                      </select>
                    ) : (
                      <input value={edits[f.id] ?? f.display} onChange={(e) => setEdits({ ...edits, [f.id]: e.target.value })} title="Type it as shown, e.g. 1.5% or -0.85%"
                        className="num w-0 flex-1 rounded-lg border border-line px-3 py-2 font-mono text-[13px]" />
                    )}
                    <Button kind="primary" onClick={() => decide(f, "accept")}><Check size={14} /> Accept</Button>
                    <Button kind="danger" onClick={() => decide(f, "reject")}><X size={14} /> Reject</Button>
                  </div>
                  {refused[f.id] && <div className="text-[12px] text-down">{refused[f.id]}</div>}
                </div>
              </div>
            </Card>
          ))}
        </div>
      )}
      {d.funds.length >= 2 && (
        <Card className="mt-8" title="Merge funds" right="If the same fund arrived under two names. The alias is remembered.">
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
