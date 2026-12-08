import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ExternalLink, RotateCw, Search } from "lucide-react";
import { api, cls, post, secs, useApi, usd, when } from "../lib";
import { MatchTag, snippetHtml } from "../search";
import { Badge, Button, Card, Empty, Evidence, Loading, Page, PublicTag, pollJob, statusTone, Table } from "../ui";

function Detail({ id, onChange }: { id: number; onChange: () => void }) {
  const { data: d, reload } = useApi<any>(`/documents/${id}`);
  const [busy, setBusy] = useState(false);
  const [fact, setFact] = useState<number | null>(null);
  if (!d) return <Loading />;
  const rerun = async () => {
    setBusy(true);
    await post(`/documents/${id}/reprocess`);
    pollJob(`reprocess:${id}`, () => { setBusy(false); reload(); onChange(); });
  };
  return (
    <div className="space-y-5">
      <div className="flex items-start justify-between gap-4">
        <div>
          <div className="text-[15px] font-semibold">{d.name}</div>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-[12px] text-muted">
            <Badge tone={statusTone(d.status)}>{d.status.replace("_", " ")}</Badge>
            <span>{(d.doc_type ?? "").replace(/_/g, " ")}</span><span>{d.pages} pages</span><span>{d.text_layer ? "text layer" : "scan, no text layer"}</span>
            {d.attempts > 1 && <Badge tone="warn">{d.attempts} attempts</Badge>}
          </div>
          {d.public && (
            <div className="mt-2 flex flex-wrap items-center gap-2 text-[12.5px]">
              <PublicTag />
              <span className="text-muted">{[d.public.kind, d.public.manager, d.public.publisher && `published by ${d.public.publisher}`].filter(Boolean).join(" · ")}</span>
              <a href={d.public.url} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 font-medium underline decoration-line underline-offset-2 hover:text-ink">Original <ExternalLink size={12} /></a>
            </div>
          )}
          {d.error && <div className="mt-2 rounded-lg bg-warn-soft px-3 py-2 text-[12.5px] text-warn">{d.error}</div>}
        </div>
        <Button onClick={rerun} disabled={busy}><RotateCw size={14} className={busy ? "animate-spin" : ""} /> Re-run extraction</Button>
      </div>
      <div>
        <div className="mb-1.5 text-[12px] font-medium text-muted">Model calls</div>
        <div className="rounded-xl border border-line">
          <Table dense head={["Step", "Model", "Prompt", "Tokens in / out", "Cost", "Latency", ""]}>
            {d.calls.map((c: any, i: number) => (
              <tr key={i}><td className="font-mono">{c.step}</td><td className="font-mono text-muted">{c.model}</td><td className="font-mono text-muted">{c.prompt}</td>
                <td className="num">{c.input_tokens?.toLocaleString()} / {c.output_tokens?.toLocaleString()}</td><td className="num">{usd(c.cost_usd, 4)}</td><td className="num">{secs(c.latency_ms)}</td>
                <td className="text-down">{c.error}</td></tr>
            ))}
          </Table>
        </div>
      </div>
      <div>
        <div className="mb-1.5 text-[12px] font-medium text-muted">{d.values.length} extracted values</div>
        <div className="max-h-80 overflow-y-auto rounded-xl border border-line">
          <Table dense head={["Fund", "Metric", "Period", "Value", "Printed", "Status", "Page"]}>
            {d.values.map((v: any) => (
              <tr key={v.id} className="cursor-pointer hover:bg-paper/70" onClick={() => setFact(v.id)}>
                <td>{v.fund}{v.share_class ? ` (${v.share_class})` : ""}</td><td>{v.metric}</td><td className="num">{v.period}</td><td className="num font-medium">{v.display}</td>
                <td className="font-mono text-muted">{v.printed}</td>
                <td><Badge tone={statusTone(v.status)}>{v.status.replace("_", " ")}</Badge>{v.failed.length > 0 && <span className="ml-1.5 font-mono text-[11px] text-down">{v.failed.join(", ")}</span>}</td>
                <td className="num text-muted">{v.page}</td></tr>
            ))}
          </Table>
        </div>
      </div>
      <details>
        <summary className="cursor-pointer text-[12.5px] font-medium text-muted hover:text-ink">Parsed text (what the model saw, and what quotes are checked against)</summary>
        <pre className="mt-2 max-h-96 overflow-auto whitespace-pre-wrap rounded-xl border border-line bg-paper/50 p-4 font-mono text-[11.5px] leading-relaxed">{d.text || "(no text layer)"}</pre>
      </details>
      <Evidence id={fact} onClose={() => setFact(null)} />
    </div>
  );
}

export default function Documents() {
  const { data: docs, error, reload } = useApi<any[]>("/documents", 10000);
  const [params] = useSearchParams();
  const [sel, setSel] = useState<number | null>(params.get("doc") ? Number(params.get("doc")) : null);
  const [q, setQ] = useState(params.get("q") ?? "");
  const [hits, setHits] = useState<any[] | null>(null);
  const [only, setOnly] = useState<"all" | "public" | "demo">(params.get("only") === "public" ? "public" : "all");
  useEffect(() => {
    if (!q.trim()) { setHits(null); return; }
    const t = setTimeout(() => api(`/search?q=${encodeURIComponent(q)}&limit=20`).then((r) => setHits(r.documents)).catch(() => setHits([])), 200);
    return () => clearTimeout(t);
  }, [q]);
  if (!docs) return <Loading error={error} />;
  const byId = new Map(docs.map((x) => [x.id, x]));
  const nPublic = docs.filter((x) => x.public).length;
  const shown = docs.filter((x) => only === "all" || (only === "public") === !!x.public);
  const active = sel ?? (hits?.[0]?.document_id ?? shown[0]?.id);
  return (
    <Page kicker="Operations" title="Documents" sub="Every file the system has seen, what it was classified as, what each model call cost, and the values it produced.">
      {docs.length === 0 ? <Empty>No documents yet.</Empty> : (
        <div className="grid grid-cols-5 gap-5">
          <Card className="col-span-2" pad={false} title={hits ? `${hits.length} matching documents` : `${shown.length} documents`}
            right={nPublic > 0 && !hits ? (
              <div className="flex gap-1 text-[11.5px]">
                {([["all", "All"], ["public", `Real public (${nPublic})`], ["demo", "Demo"]] as const).map(([k, label]) => (
                  <button key={k} onClick={() => { setOnly(k); setSel(null); }} className={cls("rounded-full px-2.5 py-0.5", only === k ? "bg-forest text-lime" : "text-muted hover:text-ink")}>{label}</button>
                ))}
              </div>) : undefined}>
            <div className="border-b border-line px-4 py-3">
              <div className="flex items-center gap-2 rounded-lg border border-line bg-paper/60 px-3 py-2 focus-within:border-ink/40">
                <Search size={14} className="text-faint" />
                <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search every document by words or meaning"
                  className="flex-1 bg-transparent text-[13px] outline-none placeholder:text-faint" />
              </div>
            </div>
            <div className="max-h-[700px] divide-y divide-line/70 overflow-y-auto">
              {hits ? hits.map((h) => (
                <button key={h.document_id} onClick={() => setSel(h.document_id)} className={cls("block w-full px-5 py-3 text-left", h.document_id === active ? "bg-[#edf4ef] shadow-[inset_3px_0_0_#155e45]" : "hover:bg-[#f8f9f7]")}>
                  <div className="flex items-baseline gap-2"><span className="truncate text-[13px] font-medium">{h.document}</span>{byId.get(h.document_id)?.public && <PublicTag />}{h.page && <span className="shrink-0 text-[11px] text-faint">p. {h.page}</span>}<MatchTag by={h.matched_by} /></div>
                  <div className="mt-1 line-clamp-3 text-[12px] leading-relaxed text-muted" dangerouslySetInnerHTML={{ __html: snippetHtml(h.snippet) }} />
                  {byId.get(h.document_id) && <div className="mt-1 text-[11px] text-faint">{byId.get(h.document_id).values} values</div>}
                </button>
              )) : shown.map((x) => (
                <button key={x.id} onClick={() => setSel(x.id)} className={cls("block w-full px-5 py-3 text-left", x.id === active ? "bg-[#edf4ef] shadow-[inset_3px_0_0_#155e45]" : "hover:bg-[#f8f9f7]")}>
                  <div className="flex items-center gap-2"><span className="truncate text-[13px] font-medium">{x.public?.fund ?? x.name}</span>{x.public && <PublicTag title={x.public.url} />}</div>
                  {x.public && <div className="mt-0.5 truncate text-[11.5px] text-faint">{x.public.kind} · {x.name}</div>}
                  <div className="mt-1 flex items-center gap-2 text-[11.5px] text-muted">
                    <Badge tone={statusTone(x.status)}>{x.status.replace("_", " ")}</Badge><span>{x.values} values</span><span>{usd(x.cost_usd, 3)}</span><span className="ml-auto">{when(x.ingested_at)}</span>
                  </div>
                </button>
              ))}
              {hits && hits.length === 0 && <div className="px-5 py-6 text-[13px] text-muted">No document mentions that.</div>}
            </div>
          </Card>
          <Card className="col-span-3">{active && <Detail key={active} id={active} onChange={reload} />}</Card>
        </div>
      )}
    </Page>
  );
}
