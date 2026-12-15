import { Fragment, useState } from "react";
import { cls, post, useApi } from "../lib";
import { Badge, Button, Card, Empty, FlagForm, Loading, Page, Stat, Stats } from "../ui";
import { AlertTriangle, Quote } from "lucide-react";

const say = (a: string) => a.replace(/_/g, " ");
const short = (fund: string) => fund.replace(/\s+(Fund|Partners|LP|L\.P\.|Ltd)\.?$/i, "");

type Pick = { fund: string; label: string; question: string; answers?: string[]; items: any[] };

export default function Managers() {
  const { data: d, error, reload } = useApi<any>("/signals");
  const [pick, setPick] = useState<Pick | null>(null);
  const [readout, setReadout] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  const [flagging, setFlagging] = useState<number | null>(null);
  const [edits, setEdits] = useState<Record<number, string>>({});
  if (!d) return <Loading error={error} />;
  const funds: any[] = d.funds;
  const alertOn = (q: any, a: string) => q.alert_on.includes(a);
  const matter = d.themes.filter((t: any) => d.questions.find((q: any) => q.key === t.key)?.alert_on.includes(t.answer));
  const people = funds.flatMap((f) => ["key_person_event", "team_change"].flatMap((k) =>
    (f.answers[k] ?? []).filter((x: any) => x.answer === "yes").slice(0, 1).map((x: any) => ({ ...x, fund: f.fund, key: k, label: d.questions.find((q: any) => q.key === k)?.label ?? k }))))
    .filter((x: any, i: number, all: any[]) => all.findIndex((y) => y.quote === x.quote) === i).slice(0, 6);
  const quoteOf = (id: number) => funds.flatMap((f) => Object.values(f.answers).flat() as any[]).find((x) => x.id === id);

  const decide = async (h: any, action: string) => {
    const picked = edits[h.id];
    await post(`/signals/${h.id}`, { action, ...(action === "accept" && picked && picked !== h.answer ? { text: picked } : {}) });
    reload();
  };
  const write = async () => {
    setBusy(true);
    try { setReadout(await post("/signals/readout")); } catch (e: any) { setReadout({ error: String(e.message ?? e) }); }
    setBusy(false);
  };

  return (
    <Page kicker="Portfolio" title="What managers are saying"
      sub="Every letter and commentary is asked the same set of questions, so each manager gets the same profile of traits. An answer only counts with the lines it rests on, and only after those lines are checked separately. Click any answer to read them."
      actions={funds.length > 0 && <Button onClick={write} disabled={busy}>{busy ? "Writing…" : "Write a readout"}</Button>}>
      {funds.length === 0 && d.held.length === 0 ? (
        <Empty>No letters have been read yet. Load the sample documents from Connect, or drop a manager letter into the Drive folder.</Empty>
      ) : (
        <div className="space-y-6">
          <Stats cols={3}>
            <Stat label="Checked answers" value={d.counts.accepted} note={`from ${d.counts.documents_read} documents`} />
            <Stat label="Settled on second review" value={d.counts.second_review} note="held by a check, then resolved with the whole document" />
            <Stat label="Waiting for a person" value={d.counts.held} note={d.counts.held ? "an answer the checks doubted" : "nothing held"} tone={d.counts.held ? "warn" : undefined} />
          </Stats>

          {people.length > 0 && (
            <section className="overflow-hidden rounded-[14px] border border-down/20 bg-gradient-to-r from-down-soft to-card">
              <div className="flex items-center gap-2 px-5 py-3">
                <AlertTriangle size={15} className="text-down" />
                <h3 className="text-[13.5px] font-semibold text-down">Key-person and team changes</h3>
                <span className="text-[12px] text-muted">· from each manager's latest letter, in their words</span>
              </div>
              <div className="grid grid-cols-2 bg-card/80 [&>*]:border-t [&>*]:border-down/10 [&>*:nth-child(odd)]:border-r">
                {people.map((x: any) => (
                  <button key={x.id} onClick={() => setPick({ fund: x.fund, label: x.label, question: d.questions.find((q: any) => q.key === x.key)?.question ?? x.label, items: [x] })} className="px-5 py-3.5 text-left transition hover:bg-card">
                    <div className="flex items-center gap-2 text-[12.5px]"><span className="font-semibold text-ink">{short(x.fund)}</span><span className="text-muted">· {x.label}</span></div>
                    <div className="mt-1.5 line-clamp-2 border-l-2 border-down/30 pl-2.5 text-[12.5px] italic leading-relaxed text-body">“{x.quote}”</div>
                    <div className="mt-1.5 inline-flex items-center gap-1 font-mono text-[10.5px] text-ink-2"><Quote size={10} /> {x.document}{x.page ? ` · p. ${x.page}` : ""}</div>
                  </button>
                ))}
              </div>
            </section>
          )}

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
                    <span className="num w-7 shrink-0 text-right text-[22px] font-semibold tracking-[-0.02em] leading-none text-ink">{t.funds.length}</span>
                    <div>
                      <div className="text-[13.5px] font-semibold">{t.label}{t.answer !== "yes" ? `: ${say(t.answer)}` : ""}</div>
                      <div className="text-[12.5px] text-muted">{t.funds.map(short).join(", ")}</div>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          <Card pad={false} title="Manager profiles: the same traits for everyone" right="Blank means the letter did not say">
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
                      <tr><td colSpan={funds.length + 1} className="bg-[#fafbf9] px-5 py-1.5 text-[12px] font-medium text-muted">{glabel}</td></tr>
                      {d.questions.filter((q: any) => q.group === g).map((q: any) => (
                        <tr key={q.key} className="border-b border-line/60 last:border-0">
                          <td className="px-5 py-2.5 font-medium" title={q.question}>{q.label}</td>
                          {funds.map((f) => {
                            const items: any[] = f.answers[q.key] ?? [];
                            const on = pick && pick.fund === f.fund && pick.label === q.label;
                            return (
                              <td key={f.fund} className="px-2 py-2">
                                {items.length === 0 ? <span className="text-faint">·</span> : (
                                  <button onClick={() => { setFlagging(null); setPick({ fund: f.fund, label: q.label, question: q.question, answers: q.answers, items }); }}
                                    className={cls("flex flex-wrap gap-1 rounded-md p-0.5 text-left transition hover:bg-paper", on && "bg-paper ring-1 ring-tan")}>
                                    {items.map((x) => (
                                      <span key={x.id} className={cls("whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold",
                                        alertOn(q, x.answer) ? "bg-down-soft text-down" : x.answer === "no" || x.answer === "unchanged" ? "bg-[#f0f2ee] text-muted" : "bg-up-soft text-up")}>{say(x.answer)}{x.passages?.length > 1 ? <span className="ml-1 font-normal opacity-70">×{x.passages.length}</span> : null}</span>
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
                      <div className="min-w-0 flex-1 space-y-1.5">
                        {(x.passages?.length ? x.passages : [{ quote: x.quote, page: x.page }]).map((e: any, i: number) => (
                          <blockquote key={i} className="rounded-xl border-l-[3px] border-tan bg-card px-4 py-2.5 text-[13.5px] leading-relaxed">“{e.quote}”{e.page ? <span className="ml-2 text-[11.5px] text-muted">page {e.page}</span> : null}</blockquote>
                        ))}
                        <div className="text-[11.5px] text-muted">{x.document} · {x.passages?.length > 1 ? `${x.passages.length} passages, each checked` : "1 passage, checked"}
                          {x.settled_by === "second_review" && <span className="ml-2 rounded bg-gold-soft px-1.5 py-px font-medium text-gold" title={x.second_review ?? ""}>settled on second review</span>}
                          {x.settled_by === "person" && <span className="ml-2 rounded bg-gold-soft px-1.5 py-px font-medium text-gold">accepted by a person</span>}
                          {flagging !== x.id && <button onClick={() => setFlagging(x.id)} className="ml-3 underline hover:text-ink">Flag an issue</button>}
                        </div>
                        {flagging === x.id && <FlagForm type="Statement" id={x.id} answers={pick.answers} onDone={() => { setFlagging(null); setPick(null); reload(); }} />}
                        {x.related?.length > 0 && (
                          <details className="text-[12.5px] text-muted">
                            <summary className="cursor-pointer hover:text-ink">{x.related.length} more mention{x.related.length > 1 ? "s" : ""} found by keyword (not counted as support)</summary>
                            <ul className="mt-1 space-y-1 pl-4">{x.related.map((e: any, i: number) => <li key={i} className="list-disc">{e.quote}</li>)}</ul>
                          </details>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </Card>

          {d.lessons?.some((l: any) => l.status === "proposed") && (
            <Card pad={false} title="Rules proposed by the second reviewer" right="Nothing changes until you approve one. Approved rules are given to the first reader.">
              <div className="divide-y divide-line/70">
                {d.lessons.filter((l: any) => l.status === "proposed").map((l: any) => (
                  <div key={l.id} className="flex items-start gap-4 px-5 py-3.5">
                    <div className="min-w-0 flex-1">
                      <div className="text-[13.5px] leading-relaxed">{l.text}</div>
                      <div className="mt-1 text-[11.5px] text-muted">{d.questions.find((q: any) => q.key === l.key)?.label ?? l.key} · learned from {l.document}</div>
                    </div>
                    <div className="flex shrink-0 gap-2">
                      <Button small onClick={async () => { await post(`/lessons/${l.id}`, { action: "accept" }); reload(); }}>Approve</Button>
                      <Button small kind="danger" onClick={async () => { await post(`/lessons/${l.id}`, { action: "reject" }); reload(); }}>Reject</Button>
                    </div>
                  </div>
                ))}
              </div>
            </Card>
          )}

          {d.held.length > 0 && (
            <Card pad={false} title="Waiting for a person" right="The checks held these and a second review could not settle them">
              <div className="divide-y divide-line/70">
                {d.held.map((h: any) => {
                  const q = d.questions.find((x: any) => x.key === h.key);
                  const allowed: string[] = q ? [...q.answers, "not_mentioned"] : [h.answer];
                  const cur = edits[h.id] ?? h.answer;
                  return (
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
                      <div className="flex shrink-0 items-center gap-2">
                        <select value={cur} onChange={(e) => setEdits({ ...edits, [h.id]: e.target.value })}
                          className="rounded-lg border border-line bg-card px-2.5 py-1.5 text-[12.5px]" title="Accept as read or choose a corrected answer">
                          {allowed.map((a) => <option key={a} value={a}>{say(a)}</option>)}
                        </select>
                        <Button small kind="primary" onClick={() => decide(h, "accept")}>
                          {cur !== h.answer ? "Save correction" : cur === "not_mentioned" ? "Confirm not mentioned" : "Accept"}
                        </Button>
                        <Button small kind="danger" onClick={() => decide(h, "reject")}>Reject</Button>
                      </div>
                    </div>
                  );
                })}
              </div>
            </Card>
          )}
        </div>
      )}
    </Page>
  );
}
