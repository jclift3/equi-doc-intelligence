import { useMemo, useState } from "react";
import { Download } from "lucide-react";
import { cls, heat, month, useApi } from "../lib";
import { Badge, Button, Card, Empty, Evidence, Loading, Page, statusTone, Table } from "../ui";

export default function Data() {
  const [metric, setMetric] = useState("monthly_return");
  const [review, setReview] = useState(false);
  const [open, setOpen] = useState<number | null>(null);
  const [fund, setFund] = useState("");
  const { data: d, error } = useApi<any>(`/facts?metric=${metric}&include_review=${review}`);
  const rows: any[] = d?.rows ?? [];
  const grid = useMemo(() => {
    if (metric !== "monthly_return") return null;
    const months = [...new Set(rows.map((r) => month(r.period)))].sort().slice(-12);
    const labels = [...new Set(rows.map((r) => r.fund + (r.share_class ? ` (${r.share_class})` : "")))].sort();
    const cell = new Map(rows.map((r) => [`${r.fund + (r.share_class ? ` (${r.share_class})` : "")}|${month(r.period)}`, r]));
    return { months, labels, cell };
  }, [rows, metric]);
  if (!d) return <Loading error={error} />;
  const funds = [...new Set(rows.map((r) => r.fund))].sort();
  const shown = rows.filter((r) => !fund || r.fund === fund);
  const csv = () => {
    const head = ["id", "fund", "share_class", "period", "value", "text", "estimate", "status", "document", "page"];
    const body = shown.map((r) => head.map((h) => JSON.stringify(r[h] ?? "")).join(","));
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([[head.join(","), ...body].join("\n")], { type: "text/csv" }));
    a.download = `${metric}.csv`;
    a.click();
  };
  return (
    <Page kicker="Portfolio" title="Extracted data" sub="Every value was proposed by a model with a verbatim quote, then checked in code against the document. Click any value to see its proof."
      actions={<Button onClick={csv}><Download size={14} /> CSV</Button>}>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <select value={metric} onChange={(e) => setMetric(e.target.value)} className="rounded-lg border border-line bg-card px-3 py-2 text-[13px]">
          {(d.metrics.length ? d.metrics : [{ key: metric, label: metric }]).map((m: any) => <option key={m.key} value={m.key}>{m.label}</option>)}
        </select>
        <select value={fund} onChange={(e) => setFund(e.target.value)} className="rounded-lg border border-line bg-card px-3 py-2 text-[13px]">
          <option value="">All funds</option>
          {funds.map((f) => <option key={f}>{f}</option>)}
        </select>
        <label className="flex items-center gap-2 text-[13px] text-muted"><input type="checkbox" checked={review} onChange={(e) => setReview(e.target.checked)} /> Include values awaiting review</label>
      </div>
      {rows.length === 0 ? <Empty>No data for this metric yet.</Empty> : (
        <>
          {grid && (
            <Card className="mb-5" title="Monthly returns, last 12 months (%)" right="Click a cell for its source" pad={false}>
              <div className="overflow-x-auto p-4">
                <table className="w-full border-separate border-spacing-[3px] text-[12.5px]">
                  <thead><tr><th />{grid.months.map((m) => <th key={m} className="num px-1 pb-1 text-[11px] font-medium text-muted">{m.slice(2)}</th>)}</tr></thead>
                  <tbody>
                    {grid.labels.filter((l) => !fund || l.startsWith(fund)).map((l) => (
                      <tr key={l}>
                        <td className="whitespace-nowrap pr-4 text-[13px]">{l}</td>
                        {grid.months.map((m) => {
                          const r = grid.cell.get(`${l}|${m}`);
                          return (
                            <td key={m} onClick={() => r && setOpen(r.id)} style={heat(r ? r.value * 100 : null)}
                              className={cls("num h-8 min-w-[52px] rounded-md text-center", r ? "cursor-pointer transition hover:ring-2 hover:ring-ink/40" : "bg-paper", r?.estimate && "italic")}>
                              {r ? (r.value * 100).toFixed(2) : ""}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
          <Card title={`${shown.length} data points`} pad={false}>
            <div className="max-h-[560px] overflow-y-auto">
              <Table dense head={["Id", "Fund", "Class", "Period", "Value", "", "Document", "Page"]}>
                {shown.map((r) => (
                  <tr key={r.id} onClick={() => setOpen(r.id)} className="cursor-pointer hover:bg-paper/70">
                    <td className="num text-faint">F{r.id}</td>
                    <td className="font-medium">{r.fund}</td>
                    <td className="text-muted">{r.share_class}</td>
                    <td className="num">{r.period}</td>
                    <td className="num font-medium">{r.display}</td>
                    <td className="space-x-1">
                      {r.estimate && <Badge tone="warn">estimate</Badge>}
                      {r.conflict && <Badge tone="error">sources disagree</Badge>}
                      {r.status !== "accepted" && <Badge tone={statusTone(r.status)}>{r.status.replace("_", " ")}</Badge>}
                    </td>
                    <td className="text-muted">{r.document}</td>
                    <td className="num text-muted">{r.page}</td>
                  </tr>
                ))}
              </Table>
            </div>
          </Card>
        </>
      )}
      <Evidence id={open} onClose={() => setOpen(null)} />
    </Page>
  );
}
