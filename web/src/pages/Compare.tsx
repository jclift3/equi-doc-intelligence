import { Fragment, useState } from "react";
import { CartesianGrid, LabelList, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import { cls, useApi } from "../lib";
import { Badge, Card, Empty, Loading, Page, Table } from "../ui";

const short = (n: string) => n.split(" ").slice(0, 2).join(" ");
const TERMS: [string, string][] = [["strategy", "Strategy"], ["base_currency", "Ccy"], ["management_fee_rate", "Mgmt fee"], ["performance_fee_rate", "Perf fee"],
  ["hurdle_rate", "Hurdle"], ["high_water_mark", "HWM"], ["redemption_frequency", "Dealing"], ["redemption_notice_days", "Notice"], ["lockup_months", "Lock-up"], ["min_investment", "Minimum"]];

export default function Compare() {
  const [picked, setPicked] = useState<string[]>([]);
  const [term, setTerm] = useState<number | null>(null);
  const { data: d, error } = useApi<any>(`/compare?funds=${encodeURIComponent(picked.join("|"))}`);
  if (!d) return <Loading error={error} />;
  if (d.empty) return <Page kicker="Portfolio" title="Compare funds"><Empty>No monthly returns yet.</Empty></Page>;
  const sc = d.scorecard;
  const rows: any[] = sc.funds ?? [];
  const names = [...new Set<string>(d.correlation.flatMap((p: any) => [p.fund_a, p.fund_b]))].sort();
  const corr = new Map<string, number>(d.correlation.flatMap((p: any) => [[`${p.fund_a}|${p.fund_b}`, p.correlation], [`${p.fund_b}|${p.fund_a}`, p.correlation]]));
  const pts = rows.map((r) => ({ x: +(r.annualized_volatility * 100).toFixed(2), y: +(r.annualized_return * 100).toFixed(2), name: short(r.fund) }));
  const axis = { fontSize: 11, fill: "#6a6a66" };
  const p2 = (v: number | null) => (v == null ? "" : (v * 100).toFixed(2));
  return (
    <Page kicker="Portfolio" title="Compare funds"
      sub="Every statistic is computed in code from accepted monthly returns, over one window that every fund covers, so the comparison is like for like. No statistic on this page comes from a model.">
      <div className="mb-5 flex flex-wrap gap-2">
        {d.all_funds.map((f: string) => {
          const on = picked.includes(f);
          return <button key={f} onClick={() => setPicked(on ? picked.filter((x) => x !== f) : [...picked, f])}
            className={cls("rounded-full border px-3 py-1.5 text-[12.5px] transition", on ? "border-ink bg-ink text-white" : "border-line bg-card text-muted hover:text-ink")}>{f}</button>;
        })}
        {picked.length > 0 && <button onClick={() => setPicked([])} className="px-2 text-[12.5px] text-muted underline">All funds</button>}
      </div>
      {sc.error ? <Empty>{sc.error}</Empty> : (
        <div>
          <Card title={`Scorecard · ${sc.window[0]} to ${sc.window[1]}`} right={`${sc.months} months, the same for every fund`} pad={false}>
            <Table dense head={["Fund", "Ann. return", "Volatility", "Sharpe", "Sortino", "Max drawdown", "Worst month", "Up months"]}>
              {rows.map((r) => (
                <tr key={r.fund}>
                  <td className="whitespace-nowrap font-medium">{r.fund}</td>
                  <td className={cls("num font-medium", r.annualized_return >= 0 ? "text-up" : "text-down")}>{p2(r.annualized_return)}%</td>
                  <td className="num">{p2(r.annualized_volatility)}%</td><td className="num font-medium">{r.sharpe_ratio?.toFixed(2)}</td><td className="num">{r.sortino_ratio?.toFixed(2)}</td>
                  <td className="num text-down">{p2(r.max_drawdown)}%</td><td className="num text-down">{p2(r.worst_month)}%</td><td className="num">{(r.pct_positive_months * 100).toFixed(0)}%</td>
                </tr>
              ))}
            </Table>
            {sc.excluded?.length > 0 && <p className="border-t border-line px-5 py-3 text-[12px] text-muted">Not compared: {sc.excluded.map((e: any) => `${e.fund} (${e.reason})`).join("; ")}</p>}
          </Card>
        </div>
      )}

      <div className="mt-5 grid grid-cols-2 gap-5">
        {!sc.error && <Card title="Return vs. volatility" right="Annualized, %">
            <ResponsiveContainer width="100%" height={300}>
              <ScatterChart margin={{ top: 10, right: 70, left: -14, bottom: 4 }}>
                <CartesianGrid stroke="#eeeae0" />
                <XAxis type="number" dataKey="x" tick={axis} tickLine={false} axisLine={{ stroke: "#e4e0d5" }} domain={[0, "auto"]} unit="%" />
                <YAxis type="number" dataKey="y" tick={axis} tickLine={false} axisLine={false} unit="%" />
                <ReferenceLine y={0} stroke="#c9b69a" />
                <Tooltip cursor={false} contentStyle={{ borderRadius: 12, border: "1px solid #e4e0d5", fontSize: 12 }} />
                <Scatter data={pts} fill="#194e3b" isAnimationActive={false}><LabelList dataKey="name" position="right" style={{ fontSize: 11, fill: "#194e3b" }} /></Scatter>
              </ScatterChart>
            </ResponsiveContainer>
          </Card>}
        <Card title="Correlation of monthly returns" right="Over the months each pair shares (at least 6)">
          <div className="overflow-x-auto">
            <table className="border-separate border-spacing-[3px] text-[12px]">
              <thead><tr><th />{names.map((n) => <th key={n} className="max-w-[70px] px-1 pb-1 text-[10.5px] font-medium leading-tight text-muted">{short(n)}</th>)}</tr></thead>
              <tbody>{names.map((a) => (
                <tr key={a}><td className="whitespace-nowrap pr-3 text-[12.5px]">{short(a)}</td>
                  {names.map((b) => {
                    const v = a === b ? null : corr.get(`${a}|${b}`);
                    const x = v ?? 0;
                    return <td key={b} className="num h-9 w-[62px] rounded-md text-center"
                      style={v == null ? { background: "#f5f4ef" } : { background: x >= 0 ? `rgba(40,77,60,${0.08 + x * 0.8})` : `rgba(216,171,66,${0.12 - x * 0.8})`, color: Math.abs(x) > 0.5 ? "#fff" : "#194e3b" }}>{v == null ? "" : v.toFixed(2)}</td>;
                  })}</tr>))}</tbody>
            </table>
          </div>
          <p className="mt-3 text-[12px] text-muted">Low or negative means the funds diversify each other.</p>
        </Card>
      </div>
      <div className="mt-5">
        <Card title="Reported vs. computed" right="A manager's own figures, recomputed from the returns on file" pad={false}>
          {d.reported.length === 0 ? <div className="p-5 text-[13px] text-muted">No manager-reported risk figures to check.</div> : (
            <Table dense head={["Fund", "Figure", "Manager says", "Our data says", "Months", ""]}>
              {d.reported.map((c: any, i: number) => (
                <tr key={i}><td className="font-medium">{short(c.fund)}</td><td>{c.metric_label}</td><td className="num">{c.reported_display}</td><td className="num">{c.computed_display}</td>
                  <td className="num text-muted">{c.months_used}</td><td>{c.consistent ? <Badge tone="ok">consistent</Badge> : <Badge tone="error">does not match</Badge>}</td></tr>
              ))}
            </Table>
          )}
          <p className="border-t border-line px-5 py-3 text-[12px] leading-relaxed text-muted">A gap usually means the manager's figure covers a longer history than we hold, which is worth asking for.</p>
        </Card>
      </div>

      <Card className="mt-5" title="Terms" right="As each fund's documents state them. A blank is a term no document states, not a zero. Click a row for the quotes." pad={false}>
        <Table dense head={["Fund", ...TERMS.map((t) => t[1]), "Max wait"]}>
          {d.terms.map((e: any, i: number) => (
            <Fragment key={i}>
              <tr onClick={() => setTerm(term === i ? null : i)} className="cursor-pointer hover:bg-paper/70">
                <td className="whitespace-nowrap font-medium">{e.fund}{e.share_class ? ` (${e.share_class})` : ""}</td>
                {TERMS.map(([m]) => { const t = e.terms[m]; return <td key={m} className="num whitespace-nowrap">{t ? `${m === "min_investment" && t.currency ? t.currency + " " : ""}${t.display}` : ""}</td>; })}
                <td className="num">{e.liquidity?.max_days_from_request_to_dealing_date != null ? `${e.liquidity.max_days_from_request_to_dealing_date} d` : ""}</td>
              </tr>
              {term === i && (
                <tr key={`q${i}`}><td colSpan={TERMS.length + 2} className="bg-paper/50">
                  <div className="grid grid-cols-2 gap-3 py-2">
                    {Object.entries<any>(e.terms).map(([m, t]) => (
                      <div key={m}><div className="text-[12px]"><span className="font-semibold">{d.term_labels[m]}</span>: {t.display} · <span className="text-muted">{t.document}, page {t.page}</span>{t.changed_over_time && <Badge tone="warn">changed over time</Badge>}</div>
                        <div className="mt-1 rounded-lg border-l-[3px] border-tan bg-paper px-3 py-1.5 font-mono text-[11.5px]">{t.quote}</div></div>
                    ))}
                  </div></td></tr>
              )}
            </Fragment>
          ))}
        </Table>
      </Card>

      <Card className="mt-5" title="Data coverage" pad={false}>
        <Table dense head={["Fund", "Months of returns", "From", "To", "Gaps", "Months stale", "Awaiting review", "Conflicting periods", "Documents"]}>
          {d.coverage.map((c: any) => { const m = c.monthly_returns; return (
            <tr key={c.fund}><td className="font-medium">{c.fund}</td><td className="num">{m?.months ?? 0}</td><td className="num">{m?.first}</td><td className="num">{m?.last}</td>
              <td className="text-warn">{m?.gaps?.join(", ")}</td><td className={cls("num", m?.months_behind_latest_in_database > 0 && "font-semibold text-warn")}>{m?.months_behind_latest_in_database}</td>
              <td className="num">{c.values_awaiting_review}</td><td className="num">{c.periods_with_conflicting_sources}</td><td className="num">{Array.isArray(c.documents) ? c.documents.length : c.documents}</td></tr>); })}
        </Table>
      </Card>
    </Page>
  );
}
