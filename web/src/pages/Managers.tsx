import { Fragment, useState } from "react";
import { cls, post, useApi } from "../lib";
import { Badge, Button, Card, Empty, Loading, Page, Stat } from "../ui";

const say = (a: string) => a.replace(/_/g, " ");
const short = (fund: string) => fund.replace(/\s+(Fund|Partners|LP|L\.P\.|Ltd)\.?$/i, "");

type Pick = { fund: string; label: string; question: string; items: any[] };

export default function Managers() {
  const { data: d, error, reload } = useApi<any>("/signals");
  const [pick, setPick] = useState<Pick | null>(null);
  const [readout, setReadout] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  if (!d) return <Loading error={error} />;
  const funds: any[] = d.funds;
  const alertOn = (q: any, a: string) => q.alert_on.includes(a);
  const matter = d.themes.filter((t: any) => d.questions.find((q: any) => q.key === t.key)?.alert_on.includes(t.answer));
  const quoteOf = (id: number) => funds.flatMap((f) => Object.values(f.answers).flat() as any[]).find((x) => x.id === id);

  const decide = async (id: number, action: string) => { await post(`/signals/${id}`, { action }); reload(); };
  const write = async () => {
    setBusy(true);
    try { setReadout(await post("/signals/readout")); } catch (e: any) { setReadout({ error: String(e.message ?? e) }); }
    setBusy(false);
  };

  return (
    <Page kicker="Portfolio" title="What managers are saying"
      sub="Every letter and commentary is asked the same 16 questions. An answer only counts with the line it rests on, and only after a second, separate check of that line. Click any answer to read it."
      actions={funds.length > 0 && <Button onClick={write} disabled={busy}>{busy ? "Writing…" : "Write a readout"}</Button>}>
      {funds.length === 0 && d.held.length === 0 ? (
        <Empty>No letters have been read yet. Load the sample documents from Connect, or drop a manager letter into the Drive folder.</Empty>
      ) : (
        <div className="space-y-6">
          <div className="grid grid-cols-3 gap-4">
            <Stat label="Checked answers" value={d.counts.accepted} note={`from ${d.counts.documents_read} documents`} />
            <Stat label="Managers" value={funds.length} note="latest letter from each" />
            <Stat label="Waiting for a person" value={d.counts.held} note={d.counts.held ? "an answer the checks doubted" : "nothing held"} tone={d.counts.held ? "warn" : undefined} />
          </div>

          {readout && (
            <Card title="Readout" right="Written only from the checked answers below. A sentence that cites none is dropped.">
              {readout.error ? <p className="text-[13px] text-down">{readout.error}</p> : (
                <ul className="space-y-2.5 text-[14px] leading-relaxed">
                  {readout.sentences.map((s: any, i: number) => (
                    <li key={i}>{s.text.replace(/\s*\[?S\d+(?:,\s*S\d+)*\]?/g, "").trim()}{" "}
                      {s.signal_ids?.map((id: number) => {
                        const x = quoteOf(id);
                        return <span key={id} title={x?.quote ?? ""} className="mx-0.5 cursor-help rounded bg-paper px-1.5 py-px text-[11px] text-muted">{x?.document ?? `S${id}`}</span>;
                      })}
                    </li>
                  ))}
                  {readout.sentences.length === 0 && <li className="text-muted">Nothing to report.</li>}
                </ul>
              )}
            </Card>
          )}

          {matter.length > 0 && (
            <Card title="Worth a second look" right="Counted from each manager's latest letter">
              <div className="grid grid-cols-2 gap-x-10 gap-y-3">
                {matter.map((t: any) => (
                  <div key={t.key + t.answer} className="flex items-baseline gap-3">
                    <span className="num w-7 shrink-0 text-right font-display text-[26px] font-light leading-none">{t.funds.length}</span>
                    <div>
                      <div className="text-[13.5px] font-semibold">{t.label}{t.answer !== "yes" ? `: ${say(t.answer)}` : ""}</div>
                      <div className="text-[12.5px] text-muted">{t.funds.map(short).join(", ")}</div>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card pad={false} title="Every manager, the same questions" right="Blank means the letter did not say">
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-[12.5px]">
                <thead>
                  <tr>
                    <th className="w-[210px] border-b border-line px-5 py-3" />
                    {funds.map((f) => (
                      <th key={f.fund} className="border-b border-line px-2 py-3 align-bottom text-[11.5px] font-semibold leading-tight">
                        {short(f.fund)}<div className="num mt-0.5 font-normal text-faint">{f.period.slice(0, 7)}</div>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(d.groups as Record<string, string>).map(([g, glabel]) => (
                    <Fragment key={g}>
                      <tr><td colSpan={funds.length + 1} className="bg-paper/60 px-5 py-1.5 text-[10.5px] font-semibold uppercase tracking-[0.1em] text-muted">{glabel}</td></tr>
                      {d.questions.filter((q: any) => q.group === g).map((q: any) => (
                        <tr key={q.key} className="border-b border-line/60 last:border-0">
                          <td className="px-5 py-2.5 font-medium" title={q.question}>{q.label}</td>
                          {funds.map((f) => {
                            const items: any[] = f.answers[q.key] ?? [];
                            const on = pick && pick.fund === f.fund && pick.label === q.label;
                            return (
                              <td key={f.fund} className="px-2 py-2">
                                {items.length === 0 ? <span className="text-faint">·</span> : (
                                  <button onClick={() => setPick({ fund: f.fund, label: q.label, question: q.question, items })}
                                    className={cls("flex flex-wrap gap-1 rounded-md p-0.5 text-left transition hover:bg-paper", on && "bg-paper ring-1 ring-tan")}>
                                    {items.map((x) => (
                                      <span key={x.id} className={cls("whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold",
                                        alertOn(q, x.answer) ? "bg-down-soft text-down" : x.answer === "no" || x.answer === "unchanged" ? "bg-[#eeece6] text-muted" : "bg-up-soft text-up")}>{say(x.answer)}</span>
                                    ))}
                                  </button>
                                )}
                              </td>
                            );
                          })}
                        </tr>
                      ))}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
            {pick && (
              <div className="border-t border-line bg-paper/50 px-5 py-4">
                <div className="mb-2 flex items-baseline justify-between gap-4">
                  <div className="text-[13px]"><span className="font-semibold">{pick.fund}</span> <span className="text-muted">· {pick.question}</span></div>
                  <button className="text-[12px] text-muted hover:text-ink" onClick={() => setPick(null)}>Close</button>
                </div>
                <div className="space-y-2.5">
                  {pick.items.map((x) => (
                    <div key={x.id} className="flex gap-3">
                      <Badge tone="info">{say(x.answer)}</Badge>
                      <div className="min-w-0 flex-1">
                        <blockquote className="rounded-xl border-l-[3px] border-tan bg-card px-4 py-2.5 text-[13.5px] leading-relaxed">“{x.quote}”</blockquote>
                        <div className="mt-1 text-[11.5px] text-muted">{x.document}{x.page ? `, page ${x.page}` : ""}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Card>

          {d.held.length > 0 && (
            <Card pad={false} title="Waiting for a person" right="The checks doubted these, so nothing downstream uses them yet">
              <div className="divide-y divide-line/70">
                {d.held.map((h: any) => (
                  <div key={h.id} className="flex items-start gap-4 px-5 py-4">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2 text-[13px]">
                        <span className="font-semibold">{h.funds.join(", ") || h.document}</span>
                        <span className="text-muted">{h.label}</span>
                        <Badge tone="warn">{say(h.answer)}</Badge>
                      </div>
                      {h.quote && <blockquote className="mt-2 rounded-xl border-l-[3px] border-tan bg-paper px-4 py-2 text-[13px] leading-relaxed">“{h.quote}”</blockquote>}
                      <div className="mt-1.5 text-[12px] text-muted">{h.document}{h.page ? `, page ${h.page}` : ""}</div>
                      {Object.entries(h.failed_checks as Record<string, string>).map(([k, v]) => (
                        <div key={k} className="mt-1 text-[12px] text-warn">{v || k.replace(/_/g, " ")}</div>
                      ))}
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Button small onClick={() => decide(h.id, "accept")}>{h.answer === "not_mentioned" ? "Agree, not mentioned" : "Accept"}</Button>
                      <Button small kind="danger" onClick={() => decide(h.id, "reject")}>Reject</Button>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </div>
      )}
    </Page>
  );
}
