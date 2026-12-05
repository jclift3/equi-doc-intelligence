import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { useApi, usd } from "../lib";
import { Badge, Card, Loading, Page, Stat, Table } from "../ui";

export default function Evals() {
  const { data: d, error } = useApi<any>("/evals");
  if (!d) return <Loading error={error} />;
  if (!d.runs.length) return <Page title="Evals" kicker="Engineering"><div /></Page>;
  const first = d.runs[0], last = d.runs[d.runs.length - 1];
  const series = d.runs.map((r: any) => ({
    run: r.run.replace(/^run-/, "").replace("first-run", "1"), found: +(r.recall * 100).toFixed(2),
    questions: r.questions ? +((r.questions_right / r.questions) * 100).toFixed(1) : null,
    unattended: +((1 - r.review_rate) * 100).toFixed(2), values: r.expected_values, docs: r.documents,
  }));
  const causes: Record<string, number> = {};
  d.improvements.forEach((i: any) => (causes[i.cause] = (causes[i.cause] ?? 0) + 1));
  const inPrompt = (causes["prompt contract"] ?? 0);
  const axis = { fontSize: 11, fill: "#6a6a66" };
  return (
    <Page kicker="Engineering" title="Evals"
      sub="Every eval run is committed as a report and this page is read straight from those reports. The corpus has a known right answer for every value, so each run says what was found, what was wrong, what went to a person and what it cost. When a run exposes a failure, the root cause, the fix and the guard against it are logged.">
      <div className="grid grid-cols-6 gap-3">
        <Stat label="Values found" value={`${last.found}/${last.expected_values}`} />
        <Stat label="Wrong values accepted" value={last.auto_accept_precision === 1 ? 0 : "see run"} note="The number that matters most" />
        <Stat label="Sent to a person" value={`${(last.review_rate * 100).toFixed(1)}%`} note={`${(first.review_rate * 100).toFixed(1)}% in run 1`} tone="up" />
        <Stat label="Questions right" value={`${last.questions_right}/${last.questions}`} />
        <Stat label="Eval set" value={`${last.documents} docs`} note={`+${last.expected_values - first.expected_values} values since run 1`} />
        <Stat label="Cost of a full run" value={usd(last.cost_usd)} />
      </div>
      <div className="mt-5 grid grid-cols-5 gap-5">
        <Card className="col-span-3" title="Run history" right={`Latest: ${last.run} · ${last.date} UTC`}>
          <ResponsiveContainer width="100%" height={290}>
            <LineChart data={series} margin={{ top: 6, right: 12, left: -18, bottom: 0 }}>
              <CartesianGrid stroke="#eeeae0" vertical={false} />
              <XAxis dataKey="run" tick={axis} tickLine={false} axisLine={{ stroke: "#e4e0d5" }} interval={0} angle={-25} textAnchor="end" height={54} />
              <YAxis domain={[75, 100]} tick={axis} tickLine={false} axisLine={false} unit="%" />
              <Tooltip contentStyle={{ borderRadius: 12, border: "1px solid #e4e0d5", fontSize: 12 }} />
              <Legend iconType="plainline" wrapperStyle={{ fontSize: 12 }} />
              <Line name="Values found" dataKey="found" stroke="#284d3c" strokeWidth={2.2} dot={{ r: 3 }} isAnimationActive={false} />
              <Line name="Questions right" dataKey="questions" stroke="#d8ab42" strokeWidth={2.2} dot={{ r: 3 }} isAnimationActive={false} />
              <Line name="Handled without a person" dataKey="unattended" stroke="#2f7d5b" strokeWidth={2.2} dot={{ r: 3 }} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
          <p className="mt-2 text-[12px] leading-relaxed text-muted">Each dip is the eval set getting harder or a change being caught: run 4 added the hard tier, run 9 added fund terms, run 11 added alerts. Each was fixed before the next run.</p>
        </Card>
        <Card className="col-span-2" title="The eval set grew with the system" right="Values with a known answer">
          <ResponsiveContainer width="100%" height={290}>
            <BarChart data={series} margin={{ top: 6, right: 6, left: -18, bottom: 0 }}>
              <CartesianGrid stroke="#eeeae0" vertical={false} />
              <XAxis dataKey="run" tick={axis} tickLine={false} axisLine={{ stroke: "#e4e0d5" }} interval={0} angle={-25} textAnchor="end" height={54} />
              <YAxis tick={axis} tickLine={false} axisLine={false} />
              <Tooltip cursor={{ fill: "#f5f4ef" }} contentStyle={{ borderRadius: 12, border: "1px solid #e4e0d5", fontSize: 12 }} />
              <Bar name="Values" dataKey="values" fill="#315d4a" radius={[4, 4, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
          <p className="mt-2 text-[12px] leading-relaxed text-muted">Harder documents were added as the easy ones were solved: sibling funds, a fiscal-year decoy, scans, a note that instructs its AI reader.</p>
        </Card>
      </div>

      <Card className="mt-5" title="What the evals caught, and what changed" pad={false}
        right={<span className="flex flex-wrap gap-1.5">{Object.entries(causes).sort((a, b) => b[1] - a[1]).map(([k, v]) => <Badge key={k} tone={k === "prompt contract" ? "llm" : "info"}>{k} {v}</Badge>)}</span>}>
        <div className="border-b border-line bg-paper/50 px-5 py-2.5 text-[12.5px] text-muted">
          {d.improvements.length} failures logged. {d.improvements.length - inPrompt} were fixed in code around the model and {inPrompt} in the prompt.
        </div>
        <Table dense head={["Found in", "Root cause", "What went wrong", "Fix", "What guards it now", "Fixed by"]}>
          {d.improvements.map((i: any, k: number) => (
            <tr key={k} className="align-top">
              <td className="whitespace-nowrap font-mono text-[11.5px]">{i.found_in}</td>
              <td><Badge tone={i.cause === "prompt contract" ? "llm" : "info"}>{i.cause}</Badge></td>
              <td className="min-w-[230px] leading-relaxed">{i.symptom}</td>
              <td className="min-w-[230px] leading-relaxed text-muted">{i.fix}</td>
              <td className="min-w-[190px] leading-relaxed text-muted">{i.guard}</td>
              <td className="whitespace-nowrap font-mono text-[11.5px]">{i.fixed_in}</td>
            </tr>
          ))}
        </Table>
      </Card>

      <Card className="mt-5" title="All runs" pad={false}>
        <Table dense head={["Run", "Date (UTC)", "Docs", "Expected", "Found", "Wrong", "Accepted and right", "To a person", "Questions", "Cost"]}>
          {[...d.runs].reverse().map((r: any) => (
            <tr key={r.file}>
              <td className="font-mono text-[12px]">{r.run}</td><td className="num text-muted">{r.date}</td><td className="num">{r.documents}</td>
              <td className="num">{r.expected_values}</td><td className="num font-medium">{r.found}</td>
              <td className={`num ${r.wrong_values ? "font-semibold text-down" : ""}`}>{r.wrong_values}</td>
              <td className="num">{(r.auto_accept_precision * 100).toFixed(1)}%</td><td className="num">{(r.review_rate * 100).toFixed(1)}%</td>
              <td className="num">{r.questions_right}/{r.questions}</td><td className="num">{usd(r.cost_usd)}</td>
            </tr>
          ))}
        </Table>
      </Card>

      {d.open.length > 0 && (
        <Card className="mt-5" title="Still open in the latest run" right="Values sent to a person, with the check that held them" pad={false}>
          <Table dense head={Object.keys(d.open[0])}>
            {d.open.map((o: any, i: number) => <tr key={i}>{Object.values(o).map((v: any, j) => <td key={j}>{v}</td>)}</tr>)}
          </Table>
        </Card>
      )}
      <div className="mt-5 space-y-3">
        {d.writeups.map((w: any) => (
          <details key={w.title} className="rounded-2xl border border-line bg-card">
            <summary className="cursor-pointer px-5 py-3.5 text-[13px] font-semibold">{w.title}</summary>
            <div className="prose-answer border-t border-line px-5 py-4 text-[13px]"><ReactMarkdown remarkPlugins={[remarkGfm]}>{w.body}</ReactMarkdown></div>
          </details>
        ))}
      </div>
    </Page>
  );
}
