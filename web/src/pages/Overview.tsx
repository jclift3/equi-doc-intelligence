import { Link } from "react-router-dom";
import { ArrowRight } from "lucide-react";
import { cls, pct, useApi, usd, when } from "../lib";
import { Badge, Card, Loading, Page, PublicTag, Spark, Stat, statusTone, Table } from "../ui";

export default function Overview() {
  const { data: d, error } = useApi<any>("/overview", 10000);
  if (!d) return <Loading error={error} />;
  const c = d.counts;
  const now = d.funds.filter((f: any) => f.months_behind === 0);
  const behind = d.funds.filter((f: any) => f.months_behind > 0);
  const span = Math.max(1, ...d.funds.flatMap((f: any) => f.last_12.map(Math.abs)));
  const top = Math.max(0.5, ...now.map((f: any) => Math.abs(f.return_pct)));
  return (
    <Page kicker={d.latest_month ?? "No data yet"} title="Overview"
      sub="Manager documents dropped into the watched Drive folder are read, checked and filed here. Every figure on this page is computed in code from accepted values and traces back to a sentence in a source document.">
      <div className="grid grid-cols-6 gap-3">
        <Stat label="Funds" value={c.funds} />
        <Stat label="Documents" value={c.documents} />
        <Stat label="Accepted values" value={c.accepted.toLocaleString()} />
        <Stat label="Needs review" value={c.review} note={c.review ? <Link to="/review" className="underline">Open the queue</Link> : "Queue is empty"} tone={c.review ? "warn" : undefined} />
        <Stat label="Open alerts" value={d.alert_count} note={d.high_alerts ? `${d.high_alerts} high severity` : "None severe"} tone={d.high_alerts ? "down" : undefined} />
        <Stat label="Model spend" value={usd(c.cost_usd)} note={d.runs.runs ? `${d.runs.runs} run${d.runs.runs === 1 ? "" : "s"} traced` : undefined} />
      </div>

      {c.documents === 0 ? (
        <div className="mt-6 rounded-2xl bg-forest px-10 py-10 text-white rise">
          <div className="text-[12px] font-semibold uppercase tracking-[0.08em] text-[#e0a920]">Get started</div>
          <div className="mt-2 max-w-2xl font-display text-[34px] font-light leading-tight !text-white">Point it at the Drive folder where your manager documents land.</div>
          <p className="mt-3 max-w-2xl text-[14px] leading-relaxed text-white/70">Sign in with Google (read-only), pick the folder, and every file in it, and in the folders inside it, is read and checked. New files are picked up within seconds. Or drop files onto this page.</p>
          <Link to="/connect" className="mt-6 inline-flex items-center gap-2 rounded-lg bg-lime px-4 py-2.5 text-[13px] font-semibold uppercase tracking-wide text-forest hover:brightness-95">Connect a folder</Link>
        </div>
      ) : (
        <>
          <div className="mt-5 grid grid-cols-5 gap-5">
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
                {d.alerts.slice(0, 3).map((a: any, i: number) => (
                  <div key={i} className="px-5 py-3.5">
                    <div className="flex items-center gap-2"><Badge tone={a.severity}>{a.title}</Badge><span className="truncate text-[12.5px] font-medium">{a.fund}</span></div>
                    <p className="mt-1.5 text-[12.5px] leading-relaxed text-muted">{a.message}</p>
                  </div>
                ))}
              </div>
            </Card>
          </div>

          <Card className="mt-5" title="Funds at a glance" right="YTD is blank unless every month from January is on file" pad={false}>
            <Table head={["Fund", "Strategy", "Latest", "Return", "YTD", "Last 12 months", "Fund AUM"]}>
              {d.funds.map((f: any) => (
                <tr key={f.fund} className="hover:bg-paper/60">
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
