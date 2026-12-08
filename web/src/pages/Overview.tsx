import { Link } from "react-router-dom";
import { ArrowRight, Quote, ShieldCheck } from "lucide-react";
import { cls, pct, useApi, usd, when } from "../lib";
import { Badge, Card, Loading, Page, PublicTag, Spark, statusTone, Table } from "../ui";

export default function Overview() {
  const { data: d, error } = useApi<any>("/overview", 10000);
  if (!d) return <Loading error={error} />;
  const c = d.counts;
  const now = d.funds.filter((f: any) => f.months_behind === 0);
  const behind = d.funds.filter((f: any) => f.months_behind > 0);
  const span = Math.max(1, ...d.funds.flatMap((f: any) => f.last_12.map(Math.abs)));
  const top = Math.max(0.5, ...now.map((f: any) => Math.abs(f.return_pct)));
  const best = now.length ? now.reduce((x: any, y: any) => (y.return_pct > x.return_pct ? y : x)) : null;
  const worst = now.length ? now.reduce((x: any, y: any) => (y.return_pct < x.return_pct ? y : x)) : null;
  const held = c.accepted + c.review;
  const covered = held ? c.accepted / held : 1;
  const lead = d.alerts.find((a: any) => a.detail?.quote || a.evidence?.[0]?.quote);
  const leadQ = lead && (lead.detail?.quote ? { q: lead.detail.quote, doc: lead.detail.document, page: lead.detail.page } : { q: lead.evidence[0].quote, doc: lead.evidence[0].document, page: lead.evidence[0].page });
  return (
    <Page title="Overview" sub="Manager documents dropped into the watched Drive folder are read, checked and filed here. Every figure on this page is computed in code from accepted values and traces back to a sentence in a source document.">
      <section className="relative overflow-hidden rounded-[18px] bg-forest text-white shadow-[0_10px_30px_-12px_rgba(6,25,15,.45)]">
        <div aria-hidden className="pointer-events-none absolute -right-24 -top-24 h-72 w-72 rounded-full bg-lime/10 blur-3xl" />
        <div className="relative grid grid-cols-[1fr_340px] gap-10 px-8 pb-6 pt-7">
          <div>
            <div className="flex items-center gap-2.5">
              <span className="rounded-md bg-lime px-2 py-0.5 text-[11px] font-semibold tracking-[0.04em] text-forest">Monthly briefing</span>
              <span className="text-[12px] text-white/55">{c.documents} documents read · {c.funds} funds</span>
            </div>
            <div className="mt-3 font-display text-[40px] font-normal leading-[1.05] !text-white">{d.latest_month ?? "No data yet"}</div>
            {best && (
              <p className="mt-3 max-w-[620px] text-[15px] leading-relaxed text-white/80">
                {now.length} of {d.funds.length} funds have reported a return for the month. Best: <Link to={`/data?fund=${encodeURIComponent(best.fund)}`} className="font-medium text-white underline decoration-white/30 underline-offset-2 hover:decoration-lime">{best.fund}</Link> <span className="num font-semibold text-lime">{pct(best.return_pct)}</span>
                {worst && worst !== best && <>. Weakest: <Link to={`/data?fund=${encodeURIComponent(worst.fund)}`} className="font-medium text-white underline decoration-white/30 underline-offset-2 hover:decoration-lime">{worst.fund}</Link> <span className={cls("num font-semibold", worst.return_pct >= 0 ? "text-lime" : "text-[#ff9b8f]")}>{pct(worst.return_pct)}</span></>}.
              </p>
            )}
          </div>
          <div className="self-start rounded-xl border border-white/10 bg-white/[0.04] p-4">
            <div className="flex items-center justify-between text-[12px]">
              <span className="inline-flex items-center gap-1.5 font-medium text-white/85"><ShieldCheck size={14} className="text-lime" /> Proof coverage</span>
              <span className="num font-semibold text-white">{(covered * 100).toFixed(1)}%</span>
            </div>
            <div className="mt-2.5 h-1.5 overflow-hidden rounded-full bg-white/10"><div className="h-full rounded-full bg-lime" style={{ width: `${covered * 100}%` }} /></div>
            <div className="mt-2.5 text-[12px] leading-relaxed text-white/60">
              <span className="num text-white/90">{c.accepted.toLocaleString()}</span> values accepted with their quote and page. <span className="num text-white/90">{c.review}</span> waiting for a person{c.review > 0 && <> · <Link to="/review" className="text-lime hover:underline">Review →</Link></>}
            </div>
          </div>
        </div>
        <div className="relative grid grid-cols-6 border-t border-white/10 [&>*+*]:border-l [&>*+*]:border-white/10">
          {[
            ["Funds", c.funds, null],
            ["Documents", c.documents, null],
            ["Accepted values", c.accepted.toLocaleString(), null],
            ["Needs review", c.review, c.review ? <Link to="/review" className="text-lime hover:underline">Open the queue</Link> : "Queue is empty"],
            ["Open alerts", d.alert_count, d.high_alerts ? <span className="text-[#ff9b8f]">{d.high_alerts} high severity</span> : "None severe"],
            ["Model spend", usd(c.cost_usd), d.runs.runs ? `${d.runs.runs} runs traced` : null],
          ].map(([k, v, n]: any) => (
            <div key={k} className="px-6 py-4">
              <div className="text-[11.5px] text-white/50">{k}</div>
              <div className="num mt-1 text-[24px] font-semibold tracking-[-0.02em] text-white">{v}</div>
              {n && <div className="mt-0.5 truncate text-[11.5px] text-white/45">{n}</div>}
            </div>
          ))}
        </div>
        {leadQ && (
          <Link to="/alerts" className="relative flex items-center gap-3 border-t border-white/10 bg-black/15 px-8 py-3 text-[12.5px] transition hover:bg-black/25">
            <span className="inline-flex shrink-0 items-center gap-1 rounded bg-white/10 px-1.5 py-0.5 text-[10.5px] font-semibold tracking-[0.04em] text-lime"><Quote size={11} /> PROOF</span>
            <span className="truncate italic text-white/80">“{leadQ.q}”</span>
            <span className="ml-auto shrink-0 font-mono text-[11px] text-white/45">{leadQ.doc}{leadQ.page ? ` · p. ${leadQ.page}` : ""}</span>
          </Link>
        )}
      </section>

      {c.documents === 0 ? (
        <div className="mt-6 rounded-2xl bg-forest px-10 py-10 text-white rise">
          <div className="text-[12px] font-medium text-lime/80">Get started</div>
          <div className="mt-2 max-w-2xl font-display text-[32px] font-normal leading-tight !text-white">Point it at the Drive folder where your manager documents land.</div>
          <p className="mt-3 max-w-2xl text-[14px] leading-relaxed text-white/70">Sign in with Google (read-only), pick the folder, and every file in it, and in the folders inside it, is read and checked. New files are picked up within seconds. Or drop files onto this page.</p>
          <Link to="/connect" className="mt-6 inline-flex items-center gap-2 rounded-lg bg-lime px-4 py-2.5 text-[13px] font-semibold text-forest hover:brightness-95">Connect a folder</Link>
        </div>
      ) : (
        <>
          <div className="mt-6 grid grid-cols-5 gap-5">
            <Card className="col-span-3" title={`Movers · ${d.latest_month ?? ""}`} right="Monthly return, net">
              <div className="space-y-2">
                {now.map((f: any) => (
                  <div key={f.fund} className="grid grid-cols-[300px_1fr_64px] items-center gap-3">
                    <div className="truncate text-[13px]" title={f.fund}>{f.fund}</div>
                    <div className="relative h-5">
                      <div className="absolute inset-y-0 left-1/2 w-px bg-line" />
                      <div className={cls("absolute inset-y-0.5 rounded-sm", f.return_pct >= 0 ? "bg-up" : "bg-down")}
                        style={f.return_pct >= 0 ? { left: "50%", width: `${(f.return_pct / top) * 50}%` } : { right: "50%", width: `${(-f.return_pct / top) * 50}%` }} />
                    </div>
                    <div className={cls("num text-right text-[13px] font-medium", f.return_pct >= 0 ? "text-up" : "text-down")}>{pct(f.return_pct)}</div>
                  </div>
                ))}
              </div>
              {behind.length > 0 && <p className="mt-4 text-[12px] text-muted">No return for this month yet: {behind.map((f: any) => `${f.fund} (latest ${f.latest_month})`).join(", ")}</p>}
            </Card>
            <Card className="col-span-2" title="Needs attention" right={<Link to="/alerts" className="inline-flex items-center gap-1 hover:text-ink">All {d.alert_count} alerts <ArrowRight size={13} /></Link>} pad={false}>
              {d.alerts.length === 0 && <div className="p-5 text-[13px] text-muted">No rule fired on the accepted data.</div>}
              <div className="divide-y divide-line/70">
                {d.alerts.slice(0, 3).map((a: any, i: number) => {
                  const q = a.detail?.quote ? { q: a.detail.quote, doc: a.detail.document, page: a.detail.page } : a.evidence?.[0] ? { q: a.evidence[0].quote, doc: a.evidence[0].document, page: a.evidence[0].page } : null;
                  return (
                    <Link to="/alerts" key={i} className="block px-5 py-4 transition hover:bg-[#f9faf8]">
                      <div className="flex items-center gap-2">
                        <span className={cls("h-2 w-2 shrink-0 rounded-full", a.severity === "high" ? "bg-down" : a.severity === "medium" ? "bg-warn" : "bg-faint")} />
                        <span className={cls("text-[12.5px] font-semibold", a.severity === "high" ? "text-down" : "text-ink")}>{a.title}</span>
                        <span className="truncate text-[12.5px] text-muted">· {a.fund}</span>
                      </div>
                      <p className="mt-1 line-clamp-2 pl-4 text-[12.5px] leading-relaxed text-body">{a.message}</p>
                      {q && (
                        <div className="ml-4 mt-2 rounded-lg border-l-2 border-ink-2/40 bg-[#f6f7f4] px-3 py-2">
                          <div className="line-clamp-2 text-[12px] italic leading-relaxed text-muted">“{q.q}”</div>
                          <div className="mt-1 inline-flex items-center gap-1 font-mono text-[10.5px] text-ink-2"><Quote size={10} /> {q.doc}{q.page ? ` · p. ${q.page}` : ""}</div>
                        </div>
                      )}
                    </Link>
                  );
                })}
              </div>
            </Card>
          </div>

          <Card className="mt-5" title="Funds at a glance" right="YTD is blank unless every month from January is on file" pad={false}>
            <Table head={["Fund", "Strategy", "Latest", "Return", "YTD", "Last 12 months", "Fund AUM"]}>
              {d.funds.map((f: any) => (
                <tr key={f.fund} className="hover:bg-[#f9faf8]">
                  <td className="font-medium"><span className="inline-flex items-center gap-2">{f.fund}{f.public && <PublicTag />}</span></td>
                  <td className="capitalize text-muted">{f.strategy}</td>
                  <td className="num text-muted">{f.latest_month}</td>
                  <td className={cls("num font-medium", f.return_pct >= 0 ? "text-up" : "text-down")}>{pct(f.return_pct)}</td>
                  <td className={cls("num", f.ytd_pct.startsWith("-") ? "text-down" : "text-up")}>{f.ytd_pct && `${f.ytd_pct}%`}</td>
                  <td><Spark values={f.last_12} span={span} /></td>
                  <td className="num">{f.aum}</td>
                </tr>
              ))}
            </Table>
          </Card>

          <Card className="mt-5" title="Latest documents" right={<Link to="/documents" className="inline-flex items-center gap-1 hover:text-ink">All documents <ArrowRight size={13} /></Link>} pad={false}>
            <Table head={["Document", "Type", "Status", "Values", "Cost", "Ingested"]}>
              {d.documents.map((x: any) => (
                <tr key={x.id}>
                  <td className="font-medium"><span className="inline-flex items-center gap-2">{x.name}{x.public && <PublicTag title={x.public.url} />}</span></td>
                  <td className="text-muted">{(x.doc_type ?? "").replace(/_/g, " ")}</td>
                  <td><Badge tone={statusTone(x.status)}>{x.status.replace("_", " ")}</Badge></td>
                  <td className="num">{x.values}</td>
                  <td className="num text-muted">{usd(x.cost_usd, 3)}</td>
                  <td className="text-muted">{when(x.ingested_at)}</td>
                </tr>
              ))}
            </Table>
          </Card>
        </>
      )}
    </Page>
  );
}
