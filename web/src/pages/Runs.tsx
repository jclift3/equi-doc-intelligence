import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Play } from "lucide-react";
import { api, cls, post, secs, useApi, usd, when } from "../lib";
import { Badge, Button, Card, Empty, Loading, Page, Stat, Stats, Table } from "../ui";

const DOT: Record<string, string> = { ok: "bg-up", error: "bg-down", retry: "bg-warn", info: "bg-faint" };

function CallRow({ c }: { c: any }) {
  const [open, setOpen] = useState(false);
  const [full, setFull] = useState<any>(null);
  const [replaying, setReplaying] = useState(false);
  const [result, setResult] = useState<any>(null);
  const [err, setErr] = useState<string | null>(null);

  const toggle = async () => {
    const next = !open;
    setOpen(next);
    if (next && !full) {
      try { setFull(await api(`/calls/${c.id}`)); } catch (e: any) { setErr(String(e.message ?? e)); }
    }
  };
  const runReplay = async () => {
    setReplaying(true); setErr(null);
    try { setResult(await post(`/calls/${c.id}/replay`, {})); }
    catch (e: any) { setErr(String(e.message ?? e)); }
    setReplaying(false);
  };

  return (
    <div className="py-2.5 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-2 text-[12px]">
        <button onClick={toggle} className="font-mono font-medium text-ink underline decoration-line underline-offset-2 hover:text-forest">
          #{c.id} · {c.step ?? c.kind}
        </button>
        <Badge tone={c.status === "ok" ? "ok" : c.status === "retry" ? "warn" : "error"}>{c.status}</Badge>
        <span className="font-mono text-[11.5px] text-muted">{c.tier ?? "model"}</span>
        {c.latency_ms != null && <span className="num text-muted">{secs(c.latency_ms)}</span>}
        {c.cost_usd != null && <span className="num text-muted">{usd(c.cost_usd, 4)}</span>}
        <div className="ml-auto">
          <Button small onClick={runReplay} disabled={replaying}>
            <Play size={11} /> {replaying ? "Replaying…" : "Replay"}
          </Button>
        </div>
      </div>
      {err && <div className="mt-1.5 text-[11.5px] text-down">{err}</div>}
      {result && (
        <div className="mt-2 rounded-lg border border-line bg-paper/70 px-3 py-2 text-[12px]">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={result.same_output ? "ok" : "warn"}>{result.same_output ? "identical output" : `${result.differences.length} diff${result.differences.length === 1 ? "" : "s"}`}</Badge>
            <span className="num text-muted">{secs(result.now.latency_ms)} · {usd(result.now.cost_usd, 4)}</span>
            <span className="font-mono text-[11px] text-faint">trace {result.trace_id}</span>
          </div>
          {!result.same_output && result.differences?.length > 0 && (
            <ul className="mt-1.5 max-h-32 overflow-y-auto space-y-0.5 font-mono text-[11px] text-muted">
              {result.differences.slice(0, 8).map((d: string, i: number) => <li key={i}>{d}</li>)}
            </ul>
          )}
        </div>
      )}
      {open && full && (
        <div className="mt-2 space-y-1.5">
          <details className="rounded-lg border border-line bg-paper/50 px-3 py-1.5 text-[11.5px]">
            <summary className="cursor-pointer font-medium text-muted hover:text-ink">Stored request ({(c.input_tokens ?? 0).toLocaleString()} tokens in)</summary>
            <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-body">{JSON.stringify(full.request?.system ? { system: String(full.request.system).slice(0, 800) + "…", kind: full.kind } : full.request, null, 2)}</pre>
          </details>
          {full.response && (
            <details className="rounded-lg border border-line bg-paper/50 px-3 py-1.5 text-[11.5px]">
              <summary className="cursor-pointer font-medium text-muted hover:text-ink">Stored response ({(c.output_tokens ?? 0).toLocaleString()} tokens out)</summary>
              <pre className="mt-1.5 max-h-48 overflow-auto whitespace-pre-wrap font-mono text-[11px] text-body">{JSON.stringify(full.response, null, 2)}</pre>
            </details>
          )}
        </div>
      )}
    </div>
  );
}

function Trace({ id }: { id: string }) {
  const { data: ev } = useApi<any[]>(`/runs/${id}`);
  const { data: calls } = useApi<any[]>(`/runs/${id}/calls`);
  if (!ev) return <Loading />;
  return (
    <div className="space-y-5">
      <ol className="relative ml-2 border-l border-line">
        {ev.map((e) => {
          const d = { ...e.detail };
          const child = e.step.startsWith("llm.") || e.step.startsWith("tool.");
          const model = d.model; delete d.model;
          const usage = d.cost_usd != null ? `${(d.input_tokens ?? 0).toLocaleString()} in · ${(d.output_tokens ?? 0).toLocaleString()} out · ${usd(d.cost_usd, 4)}` : null;
          ["cost_usd", "input_tokens", "output_tokens"].forEach((k) => delete d[k]);
          const text = d.text; delete d.text;
          const rest = Object.entries(d).filter(([, v]) => v !== null && v !== "");
          return (
            <li key={e.seq} className={cls("relative pb-4 last:pb-0", child ? "pl-12" : "pl-6")}>
              <span className={cls("absolute top-1.5 h-2.5 w-2.5 rounded-full ring-4 ring-card", DOT[e.status], child ? "left-[19px]" : "-left-[5.5px]")} />
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span className={cls("font-mono text-[12.5px]", child ? "text-llm" : "font-semibold")}>{e.step}</span>
                {e.status !== "ok" && e.status !== "info" && <Badge tone={e.status}>{e.status}</Badge>}
                {e.duration_ms != null && <span className="num text-[12px] text-muted">{secs(e.duration_ms)}</span>}
                {model && <span className="font-mono text-[11.5px] text-muted">{model}</span>}
                {usage && <span className="num text-[11.5px] text-muted">{usage}</span>}
              </div>
              {rest.length > 0 && (
                <div className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[12px] text-muted">
                  {rest.map(([k, v]) => <span key={k} className={k === "error" || k === "because" ? "text-down" : ""}><span className="text-faint">{k.replace(/_/g, " ")}</span> {typeof v === "object" ? JSON.stringify(v) : String(v)}</span>)}
                </div>
              )}
              {text && <div className="mt-1 line-clamp-3 text-[12px] italic text-muted">{text}</div>}
            </li>
          );
        })}
      </ol>
      {calls && calls.length > 0 && (
        <div className="border-t border-line pt-4">
          <div className="mb-2 text-[11.5px] font-semibold uppercase tracking-[0.06em] text-muted">
            Recorded model calls ({calls.length}) · inspect or replay
          </div>
          <div className="divide-y divide-line/70">
            {calls.map((c) => <CallRow key={c.id} c={c} />)}
          </div>
        </div>
      )}
    </div>
  );
}

export default function Runs() {
  const { data: d, error } = useApi<any>("/runs", 8000);
  const [params] = useSearchParams();
  const [sel, setSel] = useState<string | null>(params.get("trace"));
  const [kind, setKind] = useState("");
  if (!d) return <Loading error={error} />;
  const s = d.summary;
  const rows = d.runs.filter((r: any) => !kind || r.kind === kind || r.outcome === kind);
  const active = sel ?? rows.find((r: any) => r.outcome !== "ok")?.trace_id ?? rows[0]?.trace_id;
  const run = d.runs.find((r: any) => r.trace_id === active);
  return (
    <Page kicker="Engineering" title="Runs"
      sub="Every document processed and every question asked leaves a trace: each step, each model call and retry, what the checks decided, and what it cost. A run that fails keeps its trace, because traces are written apart from the data the run rolls back.">
      {d.runs.length === 0 ? <Empty>No runs traced yet. Process a document or ask a question.</Empty> : (
        <>
          <Stats cols={6}>
            <Stat label="Runs" value={s.runs} />
            <Stat label="Clean" value={s.ok} />
            <Stat label="Recovered" value={s.recovered} note="Retry, fallback or tool error, handled" tone={s.recovered ? "warn" : undefined} />
            <Stat label="Failed" value={s.failed} tone={s.failed ? "down" : undefined} note={s.failed ? "Trace kept, data rolled back" : undefined} />
            <Stat label="Latency p50 / p95" value={<span className="text-[18px] leading-[30px]">{secs(s.p50_ms)} / {secs(s.p95_ms)}</span>} />
            <Stat label="Model spend" value={usd(s.cost_usd)} note={`${s.llm_calls} calls · ${s.retries} retries`} />
          </Stats>
          {d.errors.length > 0 && (
            <Card className="mt-5" title="Where things went wrong" right="Across all runs, most frequent first" pad={false}>
              <Table dense head={["Step", "Kind", "Count", "Example"]}>
                {d.errors.map((e: any, i: number) => (
                  <tr key={i}><td className="font-mono">{e.step}</td><td><Badge tone={e.status}>{e.status}</Badge></td><td className="num">{e.count}</td><td className="text-muted">{e.example}</td></tr>
                ))}
              </Table>
            </Card>
          )}
          <div className="mt-5 grid grid-cols-1 gap-5 xl:grid-cols-5">
            <Card className="xl:col-span-3" title="Runs" pad={false}
              right={<span className="flex gap-1">{[["", "All"], ["ingest", "Documents"], ["ask", "Questions"], ["recovered", "Recovered"], ["failed", "Failed"]].map(([k, l]) => (
                <button key={k} onClick={() => setKind(k)} className={cls("rounded-full px-2.5 py-0.5", kind === k ? "bg-ink text-white" : "hover:text-ink")}>{l}</button>))}</span>}>
              <div className="max-h-[640px] overflow-y-auto">
                <Table dense head={["", "Run", "When", "Time", "Calls", "Retries", "Cost"]}>
                  {rows.map((r: any) => (
                    <tr key={r.trace_id} onClick={() => setSel(r.trace_id)} className={cls("cursor-pointer", r.trace_id === active ? "bg-[#edf4ef] shadow-[inset_3px_0_0_#155e45]" : "hover:bg-[#f8f9f7]")}>
                      <td><Badge tone={r.outcome}>{r.outcome}</Badge></td>
                      <td className="max-w-[300px]"><div className="truncate font-medium" title={r.label}>{r.label}</div>
                        {r.error && <div className="truncate text-[11.5px] text-down" title={r.error}>{r.error}</div>}</td>
                      <td className="whitespace-nowrap text-muted">{when(r.at)}</td>
                      <td className="num">{secs(r.duration_ms)}</td><td className="num">{r.llm_calls}</td>
                      <td className={cls("num", r.retries > 0 && "font-semibold text-warn")}>{r.retries}</td><td className="num">{usd(r.cost_usd, 4)}</td>
                    </tr>
                  ))}
                </Table>
              </div>
            </Card>
            <Card className="xl:col-span-2" title={run ? <span className="flex items-center gap-2"><Badge tone={run.outcome}>{run.outcome}</Badge><span className="truncate">{run.kind === "ask" ? "Question" : "Document"}</span></span> : "Trace"}
              right={run && <span className="font-mono">{run.trace_id}</span>}>
              {run && <div className="mb-4 text-[13px] font-medium leading-snug">{run.label}</div>}
              {active && <Trace key={active} id={active} />}
            </Card>
          </div>
        </>
      )}
    </Page>
  );
}
