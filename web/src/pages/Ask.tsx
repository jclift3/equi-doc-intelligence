import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ArrowUp, BookOpen, Check, FileText, RotateCcw, ShieldCheck, Sparkles, TrendingUp, Wrench } from "lucide-react";
import { api, post, usd } from "../lib";
import { AnswerChart } from "../charts";
import { MatchTag, snippetHtml } from "../search";
import { useSearchParams } from "react-router-dom";
import { Badge, Evidence, Table } from "../ui";

/** What each tool is doing, in words, while the answer is being built. */
const STEP: Record<string, string> = {
  list_funds: "Listing the funds on file", get_values: "Reading stored values", rank_funds: "Ranking funds",
  compound_return: "Compounding monthly returns", search_documents: "Searching document text", fund_scorecard: "Computing a risk scorecard",
  compare_funds: "Comparing funds over a common window", correlation: "Computing correlations", data_coverage: "Checking data coverage",
  reported_vs_computed: "Checking reported figures against the returns", fund_terms: "Reading fund terms", alerts: "Checking monitoring alerts",
  query_data: "Querying the extracted data", chart: "Building a chart", manager_statements: "Reading what managers said",
};

type Turn = { q: string; steps: string[]; a?: any; error?: string; followups?: string[] };

/** [F12] becomes a chip that opens the evidence; a list or range becomes one quiet "n values" chip. */
function withCitations(text: string) {
  text = text.replace(/\[(S\d+(?:,\s*S\d+)*)\]/g, (_m, inner: string) => inner.split(",").map((s) => `[quote](#said-${s.trim().slice(1)})`).join(" "));
  return text.replace(/\[(F\d+(?:\s*[-–]\s*F?\d+)?(?:,\s*F\d+(?:\s*[-–]\s*F?\d+)?)*|D\d+)\]/g, (_m, inner: string) => {
    if (/^F\d+$/.test(inner)) return `[${inner}](#fact-${inner.slice(1)})`;
    if (/^D\d+$/.test(inner)) return `[doc](#cite)`;
    let n = 0;
    for (const part of inner.split(",")) {
      const m = part.match(/F(\d+)(?:\s*[-–]\s*F?(\d+))?/);
      if (m) n += m[2] ? Number(m[2]) - Number(m[1]) + 1 : 1;
    }
    return `[${n} values](#cite)`;
  });
}

async function streamAsk(question: string, history: { question: string; answer: string }[], onStep: (s: string) => void) {
  const r = await fetch("/api/ask/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, history }) });
  if (!r.ok || !r.body) throw new Error(`${r.status}`);
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const line = buf.slice(0, i).replace(/^data: /, "");
      buf = buf.slice(i + 2);
      if (!line.trim()) continue;
      const e = JSON.parse(line);
      if (e.type === "tool") onStep(STEP[e.tool] ?? e.tool);
      if (e.type === "verify") onStep("Re-checking numbers no tool returned");
      if (e.type === "answer") return e.answer;
      if (e.type === "error") throw new Error(e.error);
    }
  }
  throw new Error("The answer stream ended early");
}

export default function Ask() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [fact, setFact] = useState<number | null>(null);
  const [starters, setStarters] = useState<string[]>([]);
  const end = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);

  const [params, setParams] = useSearchParams();
  useEffect(() => { api("/ask/suggestions").then((d) => setStarters(d.questions)).catch(() => {}); }, []);
  useEffect(() => {
    const q = params.get("q");
    if (q) { setParams({}, { replace: true }); send(q); }
  }, [params]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [turns]);

  const patch = (i: number, p: Partial<Turn>) => setTurns((t) => t.map((x, j) => (j === i ? { ...x, ...p } : x)));

  const send = async (q: string) => {
    q = q.trim();
    if (!q || busy) return;
    const history = turns.filter((t) => t.a).map((t) => ({ question: t.q, answer: t.a.text }));
    const i = turns.length;
    setBusy(true);
    setText("");
    setTurns((t) => [...t, { q, steps: [] }]);
    try {
      const a = await streamAsk(q, history, (s) => setTurns((t) => t.map((x, j) => (j === i ? { ...x, steps: [...x.steps, s] } : x))));
      patch(i, { a });
      // Follow-ups come after the answer so they never slow it down.
      post("/ask/followups", { question: q, answer: a.text, tools: a.trace_for_followups ?? [], history: history.map((h) => h.question) })
        .then((f) => patch(i, { followups: f.questions })).catch(() => {});
    } catch (e: any) {
      patch(i, { error: String(e.message ?? e) });
    }
    setBusy(false);
    input.current?.focus();
  };

  const last = turns.length - 1;
  const lastA = [...turns].reverse().find((t) => t.a)?.a;
  return (
    <div className="flex h-full">
    <div className="flex h-full min-w-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto max-w-[880px] px-10 pb-10 pt-10">
          <div className="mb-8 flex items-end justify-between">
            <div>
              <h1 className="text-[36px] font-normal leading-[1.1]">Ask</h1>
            </div>
            {turns.length > 0 && <button onClick={() => { setTurns([]); input.current?.focus(); }} disabled={busy}
              className="flex items-center gap-1.5 rounded-full border border-line bg-card px-3 py-1.5 text-[12.5px] text-muted hover:text-ink"><RotateCcw size={13} /> New chat</button>}
          </div>

          {turns.length === 0 && (
            <div className="rise">
              <p className="max-w-[640px] text-[14px] leading-relaxed text-muted">
                Ask anything about the ingested documents: rankings, averages by strategy, trends, fees, red flags, what a manager said.
                The model only chooses typed queries; the numbers and charts are computed in code, and every number is checked against the data before you see it.
              </p>
              <div className="mt-6 text-[11.5px] font-medium text-faint">Try</div>
              <div className="mt-2.5 grid grid-cols-2 gap-2.5">
                {starters.map((q) => (
                  <button key={q} onClick={() => send(q)}
                    className="group flex items-start gap-2.5 rounded-xl border border-line bg-card px-4 py-3 text-left text-[13.5px] text-body shadow-[0_1px_1px_rgba(13,58,43,.03)] transition hover:border-[#9fc2b1] hover:shadow-[0_4px_14px_-6px_rgba(13,58,43,.18)]">
                    <Sparkles size={14} className="mt-0.5 shrink-0 text-ink-2" /><span className="group-hover:text-ink">{q}</span>
                  </button>
                ))}
              </div>
            </div>
          )}

          <div className="space-y-9">
            {turns.map((t, i) => (
              <div key={i} className="rise">
                <div className="flex justify-end">
                  <div className="max-w-[80%] rounded-2xl rounded-br-md bg-forest px-4 py-2.5 text-[14px] leading-relaxed text-white shadow-[0_4px_14px_-6px_rgba(6,25,15,.5)]">{t.q}</div>
                </div>

                {!t.a && !t.error && (
                  <div className="mt-4 space-y-1.5 pl-1">
                    {[...t.steps, null].map((s, j) => (
                      <div key={j} className="flex items-center gap-2 text-[12.5px] text-muted">
                        {s === null ? <><span className="h-2 w-2 animate-pulse rounded-full bg-warn" /> {t.steps.length ? "Thinking…" : "Reading the question…"}</>
                          : <><Wrench size={12} className="text-llm" /> {s}</>}
                      </div>
                    ))}
                  </div>
                )}
                {t.error && <div className="mt-4 rounded-xl border border-down/30 bg-down-soft px-4 py-3 text-[13px] text-down">{t.error}</div>}

                {t.a && (
                  <div className="mt-4">
                    <div className="prose-answer text-[14.5px] text-body">
                      <ReactMarkdown remarkPlugins={[remarkGfm]} urlTransform={(u) => u}
                        components={{
                          a: ({ href, children }) => href?.startsWith("#fact-")
                            ? <button onClick={() => setFact(Number(href.slice(6)))} className="mx-0.5 rounded bg-[#edf4ef] px-1 py-px align-[1px] font-mono text-[10.5px] font-semibold text-ink-2 ring-1 ring-ink-2/15 hover:bg-ink-2 hover:text-white">{children}</button>
                            : href?.startsWith("#said-") ? <span title={t.a.statements?.find((s: any) => s.id === Number(href.slice(6)))?.quote ?? ""} className="mx-0.5 cursor-help rounded bg-gold-soft px-1 py-px align-[1px] text-[10.5px] font-medium text-gold">{children}</span>
                            : href === "#cite" ? <span title="Listed under Show sources" className="mx-0.5 rounded bg-paper px-1 py-px align-[1px] text-[10.5px] text-faint">{children}</span>
                              : <a href={href} target="_blank" rel="noreferrer" className="underline">{children}</a>,
                        }}>{withCitations(t.a.text)}</ReactMarkdown>
                    </div>

                    {t.a.statements?.length > 0 && (
                      <div className="mt-4 space-y-2">
                        <div className="text-[12px] font-medium text-muted">In the managers' words</div>
                        {t.a.statements.slice(0, 8).map((s: any) => (
                          <div key={s.id} className="rounded-xl border-l-[3px] border-tan bg-paper px-4 py-2.5">
                            <div className="text-[13.5px] leading-relaxed">“{s.quote}”</div>
                            <div className="mt-1 text-[11.5px] text-muted">{s.funds.join(", ")} · {s.label}: {String(s.answer).replace(/_/g, " ")} · {s.document}{s.page ? `, page ${s.page}` : ""}</div>
                          </div>
                        ))}
                      </div>
                    )}

                    {t.a.charts?.length > 0 && <div className="mt-4 space-y-4">{t.a.charts.map((c: any, j: number) => <AnswerChart key={j} c={c} />)}</div>}

                    {t.a.documents?.length > 0 && (
                      <div className="mt-4 grid gap-2">
                        {t.a.documents.slice(0, 3).map((d: any, j: number) => (
                          <div key={j} className="rounded-xl border border-line bg-card px-3.5 py-2.5 text-[12.5px]">
                            <div className="flex items-center gap-1.5 font-medium text-ink"><FileText size={12} /> {d.document}{d.page ? <span className="text-faint">· p. {d.page}</span> : null} <MatchTag by={d.matched_by} /></div>
                            <div className="mt-1 leading-relaxed text-muted" dangerouslySetInnerHTML={{ __html: snippetHtml(d.snippet) }} />
                          </div>
                        ))}
                      </div>
                    )}

                    <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-3 text-[12px] text-muted">
                      {t.a.unverified?.length > 0 ? (
                        <span className="text-down">No tool returned {t.a.unverified.join(", ")}. Check against the sources before using.</span>
                      ) : t.a.numbers_checked > 0 ? (
                        <span className="flex items-center gap-1.5"><ShieldCheck size={13} className="text-up" />
                          {t.a.numbers_checked === 1 ? "The number" : `All ${t.a.numbers_checked} numbers`} matched the data{t.a.corrected ? " (after one correction)" : ""}</span>
                      ) : null}
                      <span>{t.a.sources.length} sources</span>
                      <span className="flex flex-wrap gap-1">{t.a.tools.map((x: any, j: number) => <span key={j} className="inline-flex items-center gap-1 rounded-md border border-line bg-card px-1.5 py-0.5 font-mono text-[10.5px] text-body"><Check size={10} className="text-up" />{x.tool}</span>)}</span>
                      <span className="ml-auto num">{usd(t.a.cost_usd, 4)}</span>
                    </div>
                    <Details a={t.a} onFact={setFact} />

                    {i === last && (t.followups?.length ?? 0) > 0 && !busy && (
                      <div className="mt-5 flex flex-wrap gap-2">
                        {t.followups!.map((f) => (
                          <button key={f} onClick={() => send(f)}
                            className="rise flex items-center gap-1.5 rounded-full border border-line bg-card px-3.5 py-1.5 text-[12.5px] text-ink transition hover:border-[#9fc2b1] hover:bg-[#edf4ef]">
                            {/chart|plot|trend/i.test(f) ? <TrendingUp size={12} /> : <Sparkles size={12} />} {f}
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
          <div ref={end} />
        </div>
      </div>

      <div className="border-t border-line bg-paper/90 backdrop-blur">
        <div className="mx-auto max-w-[880px] px-10 py-4">
          <div className="flex items-end gap-2 rounded-2xl border border-line bg-card p-2 shadow-[0_1px_2px_rgba(21,94,69,0.04)] focus-within:border-[#9fc2b1] focus-within:shadow-[0_0_0_3px_rgba(21,94,69,.10)]">
            <textarea ref={input} rows={1} value={text} onChange={(e) => setText(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }}
              placeholder={turns.length ? "Ask a follow-up" : "Ask about the ingested documents"}
              className="max-h-40 flex-1 resize-none bg-transparent px-3 py-2.5 text-[15px] outline-none placeholder:text-faint" />
            <button onClick={() => send(text)} disabled={busy || !text.trim()} className="rounded-xl bg-forest p-2.5 text-lime transition hover:bg-ink disabled:opacity-25"><ArrowUp size={18} /></button>
          </div>
        </div>
      </div>
    </div>
      {lastA && <SourcesRail a={lastA} onFact={setFact} />}
      <Evidence id={fact} onClose={() => setFact(null)} />
    </div>
  );
}

/** Everything the latest answer rests on, beside it: the values with their document and page, and the managers' lines. */
function SourcesRail({ a, onFact }: { a: any; onFact: (id: number) => void }) {
  const n = a.sources.length + (a.statements?.length ?? 0);
  return (
    <aside className="slide hidden w-[340px] shrink-0 overflow-y-auto border-l border-line bg-sidebar xl:block">
      <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-sidebar/95 px-5 py-3.5 backdrop-blur">
        <span className="inline-flex items-center gap-2 text-[13.5px] font-semibold text-ink"><BookOpen size={15} className="text-ink-2" /> Sources</span>
        <span className="rounded-md bg-card px-1.5 py-0.5 text-[11px] text-muted ring-1 ring-line">{n} cited</span>
      </div>
      <div className="space-y-2.5 p-4">
        {n === 0 && <div className="px-1 py-6 text-center text-[12.5px] text-muted">This answer cites no stored value.</div>}
        {a.sources.slice(0, 40).map((s: any) => (
          <button key={s.id} onClick={() => onFact(s.id)} className="block w-full rounded-xl border border-line bg-card p-3 text-left transition hover:border-[#9fc2b1] hover:shadow-[0_2px_10px_rgba(13,58,43,.06)]">
            <div className="flex items-center gap-2">
              <span className="rounded bg-[#edf4ef] px-1.5 py-px font-mono text-[10.5px] font-semibold text-ink-2">F{s.id}</span>
              <span className="truncate text-[12px] font-medium text-ink">{s.document}</span>
              <span className="ml-auto shrink-0 font-mono text-[10.5px] text-faint">p. {s.page}</span>
            </div>
            <div className="mt-2 flex items-baseline justify-between gap-3 border-l-2 border-ink-2/30 pl-2.5">
              <span className="min-w-0 truncate text-[12px] text-muted">{s.fund} · {s.metric} · {s.period}</span>
              <span className="num shrink-0 text-[13px] font-semibold text-ink">{s.display}</span>
            </div>
          </button>
        ))}
        {(a.statements ?? []).slice(0, 12).map((s: any) => (
          <div key={`s${s.id}`} className="rounded-xl border border-line bg-card p-3">
            <div className="flex items-center gap-2">
              <span className="rounded bg-gold-soft px-1.5 py-px font-mono text-[10.5px] font-semibold text-gold">S{s.id}</span>
              <span className="truncate text-[12px] font-medium text-ink">{s.document}</span>
              {s.page ? <span className="ml-auto shrink-0 font-mono text-[10.5px] text-faint">p. {s.page}</span> : null}
            </div>
            <div className="mt-2 border-l-2 border-gold/40 pl-2.5 text-[12.5px] italic leading-relaxed text-body">“{s.quote}”</div>
          </div>
        ))}
      </div>
    </aside>
  );
}


function Details({ a, onFact }: { a: any; onFact: (id: number) => void }) {
  return (
    <div className="mt-2 flex gap-4">
      {a.sources.length > 0 && (
        <details className="min-w-0 flex-1">
          <summary className="cursor-pointer text-[12px] font-medium text-muted hover:text-ink">Show sources</summary>
          <div className="mt-2 max-h-72 overflow-y-auto rounded-xl border border-line bg-card">
            <Table dense head={["Id", "Fund", "Metric", "Period", "Value", "Document", "Page"]}>
              {a.sources.map((s: any) => (
                <tr key={s.id} className="cursor-pointer hover:bg-paper/70" onClick={() => onFact(s.id)}>
                  <td className="num text-faint">F{s.id}</td><td>{s.fund}</td><td>{s.metric}</td><td className="num">{s.period}</td>
                  <td className="num font-medium">{s.display}</td><td className="text-muted">{s.document}</td><td className="num text-muted">{s.page}</td>
                </tr>
              ))}
            </Table>
          </div>
        </details>
      )}
      <details className="min-w-0 flex-1">
        <summary className="cursor-pointer text-[12px] font-medium text-muted hover:text-ink">Show tool calls</summary>
        <div className="mt-2 space-y-2">
          {a.tools.map((x: any, j: number) => (
            <div key={j} className="rounded-xl border border-line bg-paper/50 p-3 font-mono text-[11.5px] leading-relaxed">
              <div className="text-llm">{x.tool}({JSON.stringify(x.input)})</div>
              <div className="mt-1 max-h-28 overflow-y-auto break-all text-muted">{x.output}</div>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}
