import { useState } from "react";
import { ChevronDown } from "lucide-react";
import { cls, useApi } from "../lib";
import { Badge, Card, Empty, Evidence, Loading, Page, Table } from "../ui";

export default function Alerts() {
  const { data: d, error } = useApi<any>("/alerts");
  const [rule, setRule] = useState("");
  const [openIdx, setOpenIdx] = useState<number | null>(0);
  const [fact, setFact] = useState<number | null>(null);
  if (!d) return <Loading error={error} />;
  const t = d.thresholds;
  const shown = d.alerts.filter((a: any) => !rule || a.rule === rule);
  return (
    <Page kicker="Portfolio" title="Alerts"
      sub={`Fixed rules run on accepted data: a return more than ${t.outlier_z} standard deviations from the fund's own history, an estimate revised by ${t.revision_bp} bp or more, assets down ${Math.round(t.aum_drop * 100)}% or more in a month, returns ${t.stale_months}+ months behind, a term that changed between documents, or a reported figure the returns don't support. A manager's own statement (a team change, a gate, cutting risk) is listed with the line it comes from. No model decides what is an alert.`}>
      <div className="mb-5 flex flex-wrap gap-2">
        {[["", `All (${d.alerts.length})`], ...Object.entries(d.rules).map(([k, v]) => [k, `${v} (${d.alerts.filter((a: any) => a.rule === k).length})`])].map(([k, label]) => (
          <button key={k} onClick={() => setRule(k as string)}
            className={cls("rounded-full border px-3 py-1.5 text-[12.5px] transition", rule === k ? "border-ink bg-ink text-white" : "border-line bg-card text-muted hover:text-ink")}>{label as string}</button>
        ))}
      </div>
      {shown.length === 0 ? <Empty>No rule fired on the accepted data.</Empty> : (
        <div className="space-y-3">
          {shown.map((a: any, i: number) => (
            <Card key={i} pad={false}>
              <button className="flex w-full items-start gap-4 px-5 py-4 text-left" onClick={() => setOpenIdx(openIdx === i ? null : i)}>
                <span className={cls("mt-1.5 h-2.5 w-2.5 shrink-0 rounded-full", a.severity === "high" ? "bg-down" : a.severity === "medium" ? "bg-warn" : "bg-tan")} />
                <div className="flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={a.severity}>{a.title}</Badge>
                    <span className="text-[13.5px] font-semibold">{a.fund}{a.share_class ? ` (${a.share_class})` : ""}</span>
                    <span className="num text-[12px] text-muted">{a.period.slice(0, 7)}</span>
                  </div>
                  <p className="mt-1.5 text-[13.5px] leading-relaxed">{a.message}</p>
                  {a.detail?.quote && <blockquote className="mt-2 rounded-xl border-l-[3px] border-tan bg-paper px-4 py-2 text-[13px] leading-relaxed">“{a.detail.quote}”{a.detail.page ? <span className="ml-2 text-[11.5px] text-muted">page {a.detail.page}</span> : null}</blockquote>}
                </div>
                {a.evidence.length > 0 && <ChevronDown size={16} className={cls("mt-1 text-muted transition", openIdx === i && "rotate-180")} />}
              </button>
              {openIdx === i && a.evidence.length > 0 && (
                <div className="border-t border-line bg-paper/40">
                  <Table dense head={["Value", "Metric", "Period", "Document", "Page", "Quote"]}>
                    {a.evidence.map((e: any) => (
                      <tr key={e.id} className="cursor-pointer hover:bg-card" onClick={() => setFact(e.id)}>
                        <td className="num font-medium">{e.display}{e.estimate ? " (est.)" : ""}</td>
                        <td>{e.metric}</td><td className="num">{e.period}</td><td className="text-muted">{e.document}</td><td className="num text-muted">{e.page}</td>
                        <td className="max-w-[380px] truncate font-mono text-[11.5px] text-muted">{e.quote}</td>
                      </tr>
                    ))}
                  </Table>
                </div>
              )}
            </Card>
          ))}
        </div>
      )}
      <Evidence id={fact} onClose={() => setFact(null)} />
    </Page>
  );
}
