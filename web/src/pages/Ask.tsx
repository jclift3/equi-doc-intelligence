import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowUp, ShieldCheck, Wrench } from "lucide-react";
import { post, usd } from "../lib";
import { Badge, Evidence, Page, Table } from "../ui";

const EXAMPLES = [
  "Is there anything across the funds I should look at this month?",
  "Which fund has the best Sharpe ratio over the months all funds share?",
  "Is Cobalt's reported drawdown consistent with its monthly returns?",
  "Which funds have a lock-up, and how long until we could get money out of each?",
];

type Turn = { q: string; a?: any; error?: string };

export default function Ask() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [fact, setFact] = useState<number | null>(null);
  const send = async (q: string) => {
    if (!q.trim() || busy) return;
    setBusy(true);
    setText("");
    setTurns((t) => [{ q }, ...t]);
    try {
      const a = await post("/ask", { question: q });
      setTurns((t) => t.map((x, i) => (i === 0 ? { ...x, a } : x)));
    } catch (e: any) {
      setTurns((t) => t.map((x, i) => (i === 0 ? { ...x, error: String(e.message ?? e) } : x)));
    }
    setBusy(false);
  };
  return (
    <Page kicker="Portfolio" title="Ask" sub="The model picks from typed query tools; the tools compute in code over accepted values. Every number in an answer cites the data point it came from, and each answer shows the tools it called.">
      <div className="rounded-2xl border border-line bg-card p-2 shadow-[0_1px_2px_rgba(40,77,60,0.04)]">
        <div className="flex items-center gap-2">
          <input value={text} onChange={(e) => setText(e.target.value)} onKeyDown={(e) => e.key === "Enter" && send(text)}
            placeholder="Ask about the ingested documents" className="flex-1 bg-transparent px-4 py-3 text-[15px] outline-none placeholder:text-faint" />
          <button onClick={() => send(text)} disabled={busy || !text.trim()} className="mr-1 rounded-xl bg-lime p-2.5 text-forest disabled:opacity-30"><ArrowUp size={18} /></button>
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        {EXAMPLES.map((q) => <button key={q} onClick={() => send(q)} className="rounded-full border border-line bg-card px-3 py-1.5 text-[12.5px] text-muted transition hover:border-ink hover:text-ink">{q}</button>)}
      </div>
      <div className="mt-8 space-y-8">
        {turns.map((t, i) => (
          <div key={turns.length - i} className="rise">
            <div className="font-display text-[22px] font-light leading-snug">{t.q}</div>
            {!t.a && !t.error && <div className="mt-3 flex items-center gap-2 text-[13px] text-muted"><span className="h-2 w-2 animate-pulse rounded-full bg-[#e0a920]" /> Querying the data…</div>}
            {t.error && <div className="mt-3 rounded-xl border border-down/30 bg-down-soft px-4 py-3 text-[13px] text-down">{t.error}</div>}
            {t.a && (
              <div className="mt-3 rounded-2xl border border-line bg-card p-6">
                <div className="prose-answer text-[14px]"><ReactMarkdown remarkPlugins={[remarkGfm]}>{t.a.text}</ReactMarkdown></div>
                {t.a.unverified?.length > 0 ? (
                  <div className="mt-3 rounded-xl border border-down/30 bg-down-soft px-3.5 py-2 text-[12.5px] text-down">
                    No tool returned {t.a.unverified.join(", ")}. Check {t.a.unverified.length === 1 ? "this number" : "these numbers"} against the sources before using them.
                  </div>
                ) : t.a.numbers_checked > 0 && (
                  <div className="mt-3 flex items-center gap-1.5 text-[12px] text-muted">
                    <ShieldCheck size={13} className="text-up" /> {t.a.numbers_checked === 1 ? "The number" : `All ${t.a.numbers_checked} numbers`} in this answer matched a tool result
                    {t.a.corrected ? ", after the first draft was sent back" : ""}.
                  </div>
                )}
                <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-4">
                  {t.a.tools.map((x: any, j: number) => <Badge key={j} tone="llm"><Wrench size={11} /> {x.tool}</Badge>)}
                  <span className="ml-auto num text-[12px] text-muted">{t.a.sources.length} sources · {usd(t.a.cost_usd, 4)}</span>
                </div>
                {t.a.sources.length > 0 && (
                  <details className="mt-3">
                    <summary className="cursor-pointer text-[12.5px] font-medium text-muted hover:text-ink">Sources</summary>
                    <div className="mt-2 max-h-72 overflow-y-auto rounded-xl border border-line">
                      <Table dense head={["Id", "Fund", "Metric", "Period", "Value", "Document", "Page"]}>
                        {t.a.sources.map((s: any) => (
                          <tr key={s.id} className="cursor-pointer hover:bg-paper/70" onClick={() => setFact(s.id)}>
                            <td className="num text-faint">F{s.id}</td><td>{s.fund}</td><td>{s.metric}</td><td className="num">{s.period}</td>
                            <td className="num font-medium">{s.display}</td><td className="text-muted">{s.document}</td><td className="num text-muted">{s.page}</td>
                          </tr>
                        ))}
                      </Table>
                    </div>
                  </details>
                )}
                <details className="mt-2">
                  <summary className="cursor-pointer text-[12.5px] font-medium text-muted hover:text-ink">Tool calls</summary>
                  <div className="mt-2 space-y-2">
                    {t.a.tools.map((x: any, j: number) => (
                      <div key={j} className="rounded-xl border border-line bg-paper/50 p-3 font-mono text-[11.5px] leading-relaxed">
                        <div className="text-llm">{x.tool}({JSON.stringify(x.input)})</div>
                        <div className="mt-1 max-h-28 overflow-y-auto break-all text-muted">{x.output}</div>
                      </div>
                    ))}
                  </div>
                </details>
              </div>
            )}
          </div>
        ))}
      </div>
      <Evidence id={fact} onClose={() => setFact(null)} />
    </Page>
  );
}
