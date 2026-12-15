import { useEffect, useState } from "react";
import { ArrowRight, Check, X } from "lucide-react";
import { cls, post, useApi, when } from "../lib";
import { Badge, Button, Card, Empty, Loading, Page, Stat } from "../ui";

const LOOP = [
  ["Flag", "A person flags a value or statement. It is held at once."],
  ["Trace", "Code gathers the line, the checks, the run and every item with the same pattern."],
  ["Correct", "A person corrects, removes or keeps it. Each change is a logged action."],
  ["Learn", "The decision becomes an eval case. A repeatable cause proposes a rule."],
  ["Approve", "A rule changes nothing until a person approves it."],
];

const OUTCOMES: [string, string][] = [["corrected", "Correct it"], ["removed", "Remove it"], ["correct_as_is", "It was right"]];

function Loop() {
  return (
    <div className="mb-7 grid grid-cols-5 gap-2">
      {LOOP.map(([t, d], i) => (
        <div key={t} className="relative rounded-xl border border-line bg-card px-4 py-3">
          <div className="text-[11px] font-semibold uppercase tracking-[0.12em] text-gold">{i + 1} · {t}</div>
          <div className="mt-1 text-[12.5px] leading-snug text-muted">{d}</div>
          {i < LOOP.length - 1 && <ArrowRight size={14} className="absolute -right-[13px] top-1/2 z-10 -translate-y-1/2 rounded-full bg-paper text-faint" />}
        </div>
      ))}
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{children}</div>;
}

function OpenFlag({ f, causes, learnable, onDone }: { f: any; causes: Record<string, string>; learnable: Record<string, string>; onDone: () => void }) {
  const t = f.trace;
  const it = t.item;
  const [outcome, setOutcome] = useState("corrected");
  const [corrected, setCorrected] = useState(f.suggested ?? "");
  const [cause, setCause] = useState(t.guess.cause);
  const [rule, setRule] = useState("");
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (outcome === "correct_as_is") setCause("not_an_error"); else if (cause === "not_an_error") setCause(t.guess.cause); }, [outcome]);
  const target = learnable[cause];
  const settle = async () => {
    setErr(null);
    try {
      await post(`/flags/${f.id}/settle`, { outcome, cause, corrected: outcome === "corrected" ? corrected : null, rule: target ? rule || null : null });
      onDone();
    } catch (e: any) { setErr(String(e.message ?? e)); }
  };
  return (
    <Card pad={false}>
      <div className="grid grid-cols-12">
        <div className="col-span-4 space-y-4 border-r border-line p-5">
          <div>
            <div className="text-[12.5px] text-muted">{it.fund}{it.share_class ? ` · ${it.share_class}` : ""} · {it.label}{it.period ? ` · ${it.period}` : ""}</div>
            <div className="num mt-1 font-display text-[30px] font-light leading-none">{f.before}</div>
            <div className="mt-2 flex flex-wrap gap-1.5"><Badge tone="warn">{f.problem_label}</Badge>
              {f.suggested && <Badge tone="info">should be {f.suggested.replace(/_/g, " ")}</Badge>}</div>
            {f.note && <div className="mt-2 text-[13px] italic leading-relaxed">“{f.note}”</div>}
            <div className="mt-1 text-[11.5px] text-faint">Flagged {when(f.created_at)}</div>
          </div>
          <div>
            <Label>The line{it.passages.length > 1 ? "s" : ""} it rests on · {it.document}</Label>
            {it.passages.map((p: any, i: number) => (
              <blockquote key={i} className="mb-1.5 rounded-xl border-l-[3px] border-tan bg-paper px-3.5 py-2 font-mono text-[12px] leading-relaxed">{p.quote}{p.page ? <span className="ml-2 font-sans text-[11px] text-muted">p.{p.page}</span> : null}</blockquote>
            ))}
          </div>
        </div>

        <div className="col-span-4 space-y-4 border-r border-line p-5">
          <div>
            <Label>First guess at the cause (code)</Label>
            <div className="rounded-xl bg-gold-soft px-3.5 py-2.5 text-[13px] leading-relaxed"><span className="font-semibold">{t.guess.cause.replace(/_/g, " ")}.</span> {t.guess.why}</div>
          </div>
          <div>
            <Label>Checks it went through</Label>
            <div className="space-y-1">
              {it.checks.map((c: any) => (
                <div key={c.check} className="flex items-start gap-2 text-[12px]"><span className={cls("mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full", c.ok ? "bg-up" : "bg-down")} />
                  <span><span className="font-mono">{c.check}</span>{!c.ok && c.detail ? <span className="text-muted"> · {c.detail}</span> : null}</span></div>
              ))}
            </div>
          </div>
          <div>
            <Label>Where it came from</Label>
            {t.run ? (
              <div className="text-[12.5px] leading-relaxed text-muted">
                Step <span className="font-mono text-ink">{t.run.step}</span> · prompt <span className="font-mono text-ink">{t.run.prompt_version}</span>
                {t.run.trace_id && <> · run <a className="font-mono text-ink underline" href={`#/runs?trace=${t.run.trace_id}`}>{t.run.trace_id}</a></>}
                {t.calls.length > 0 && <div className="mt-1">{t.calls.length} stored model call{t.calls.length > 1 ? "s" : ""}, each replayable: <span className="font-mono text-ink">python -m docintel.replay {t.calls[t.calls.length - 1].id}</span></div>}
              </div>
            ) : <div className="text-[12.5px] text-muted">No run recorded for this document.</div>}
          </div>
          <div>
            <Label>Same pattern elsewhere</Label>
            <div className="text-[12.5px] leading-relaxed"><span className="num font-semibold">{t.same_pattern.count}</span> <span className="text-muted">{t.same_pattern.about}. If the cause is systematic, these are where to look next.</span></div>
            {t.same_pattern.examples.length > 0 && (
              <ul className="mt-1.5 space-y-0.5 text-[11.5px] text-muted">
                {t.same_pattern.examples.slice(0, 4).map((x: any) => <li key={x.id}>{x.fund} · {x.period} · <span className="font-mono text-ink">{x.shown.replace(/_/g, " ")}</span></li>)}
              </ul>
            )}
          </div>
        </div>

        <div className="col-span-4 flex flex-col gap-3 p-5">
          <Label>Settle it</Label>
          <div className="flex gap-1.5">
            {OUTCOMES.map(([k, v]) => (
              <button key={k} onClick={() => setOutcome(k)} className={cls("flex-1 rounded-lg border px-2 py-1.5 text-[12.5px]", outcome === k ? "border-forest bg-forest text-white" : "border-line bg-card text-muted hover:text-ink")}>{v}</button>
            ))}
          </div>
          {outcome === "corrected" && (it.allowed ? (
            <select value={corrected} onChange={(e) => setCorrected(e.target.value)} className="rounded-lg border border-line px-3 py-2 text-[13px]">
              <option value="">The right answer…</option>
              {it.allowed.filter((a: string) => a !== f.before).map((a: string) => <option key={a} value={a}>{a.replace(/_/g, " ")}</option>)}
            </select>
          ) : (
            <input value={corrected} onChange={(e) => setCorrected(e.target.value)} placeholder={it.kind === "return" || it.kind === "rate" ? "The right value, in percent: -1.23" : "The right value, as shown"}
              className="num rounded-lg border border-line px-3 py-2 font-mono text-[13px]" />
          ))}
          {outcome !== "correct_as_is" && (
            <select value={cause} onChange={(e) => setCause(e.target.value)} className="rounded-lg border border-line px-3 py-2 text-[13px]">
              {Object.entries(causes).filter(([k]) => k !== "not_an_error").map(([k, v]) => <option key={k} value={k}>{k.replace(/_/g, " ")}: {v}</option>)}
            </select>
          )}
          {target && outcome !== "correct_as_is" && (
            <div>
              <div className="mb-1 text-[12px] text-muted">{target === "guide"
                ? `Could it happen again? Write a note for the reader's guide (${t.rule_key.replace("metric:", "")}). It is proposed, not applied.`
                : "Could it happen again? Describe the check to add in code. It becomes an engineering task with this flag as its test case."}</div>
              <textarea value={rule} onChange={(e) => setRule(e.target.value)} rows={3} placeholder="Optional. General, with no fund or person names."
                className="w-full rounded-lg border border-line px-3 py-2 text-[13px]" />
              {t.rules.length > 0 && <div className="mt-1 text-[11.5px] text-muted">{t.rules.length} rule{t.rules.length > 1 ? "s" : ""} already on file for this: {t.rules.map((r: any) => r.status).join(", ")}.</div>}
            </div>
          )}
          {err && <div className="text-[12px] text-down">{err}</div>}
          <div className="mt-auto"><Button kind="primary" onClick={settle}><Check size={14} /> Settle</Button></div>
        </div>
      </div>
    </Card>
  );
}

export default function Feedback() {
  const { data: d, error, reload } = useApi<any>("/flags");
  if (!d) return <Loading error={error} />;
  const open = d.flags.filter((f: any) => f.status === "open");
  const settled = d.flags.filter((f: any) => f.status === "settled");
  const sm = d.summary;
  const decideRule = async (id: number, action: string) => { await post(`/lessons/${id}`, { action }); reload(); };
  return (
    <Page kicker="Operations" title="Feedback"
      sub="When someone sees a wrong number or statement, they flag it where they see it. Each flag is traced to its cause, corrected through a logged action and kept as a test case. If the cause could repeat, it proposes a rule for a person to approve.">
      <Loop />
      <div className="mb-7 grid grid-cols-4 gap-4">
        <Stat label="Open flags" value={sm.open} tone={sm.open ? "warn" : undefined} note="held out of answers until settled" />
        <Stat label="Settled" value={sm.settled} note={`${sm.by_cause.not_an_error} of them right as stored`} />
        <Stat label="Caused by reading" value={sm.by_cause.reading} note={`${sm.by_cause.checks} needed a check, ${sm.by_cause.source} the document itself`} />
        <Stat label="Rules proposed" value={sm.rules_proposed} note="each needs a person's approval" />
      </div>

      {open.length === 0 ? <Empty>No open flags. Flag a value from its evidence panel, or a statement from Manager letters.</Empty> : (
        <div className="space-y-4">{open.map((f: any) => <OpenFlag key={f.id} f={f} causes={d.causes} learnable={d.learnable} onDone={reload} />)}</div>
      )}

      {settled.length > 0 && (
        <Card className="mt-8" pad={false} title="Settled" right="Every row is also an eval case">
          <div className="divide-y divide-line/70">
            {settled.map((f: any) => (
              <div key={f.id} className="flex items-start gap-4 px-5 py-3.5">
                <div className="min-w-0 flex-1">
                  <div className="text-[13px]"><span className="font-semibold">{f.trace.item?.fund}</span> <span className="text-muted">· {f.trace.item?.label}{f.trace.item?.period ? ` · ${f.trace.item.period}` : ""}</span></div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-2 text-[12.5px]">
                    <span className="num font-mono">{f.before}</span>
                    {f.outcome === "corrected" && <><ArrowRight size={12} className="text-faint" /><span className="num font-mono font-semibold">{f.after}</span></>}
                    <Badge tone={f.outcome === "correct_as_is" ? "info" : f.outcome === "removed" ? "error" : "up"}>{f.outcome.replace(/_/g, " ")}</Badge>
                    <span className="text-muted">cause: {f.cause.replace(/_/g, " ")} · eval case #{f.eval_case_id} · {when(f.settled_at)}</span>
                  </div>
                  {f.rule && (
                    <div className="mt-2 rounded-lg bg-paper px-3 py-2 text-[12.5px] leading-relaxed">
                      <span className="mr-2 text-[10.5px] font-semibold uppercase tracking-[0.08em] text-gold">{f.rule.target === "check" ? "Check to add" : "Guide note"} · {f.rule.status}</span>{f.rule.text}
                    </div>
                  )}
                </div>
                {f.rule?.status === "proposed" && (
                  <div className="flex shrink-0 gap-2">
                    <Button small onClick={() => decideRule(f.rule.id, "accept")}><Check size={13} /> Approve</Button>
                    <Button small kind="danger" onClick={() => decideRule(f.rule.id, "reject")}><X size={13} /> Reject</Button>
                  </div>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </Page>
  );
}
