import { Bar, BarChart, CartesianGrid, Cell, LabelList, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";

/** Inline charts for Ask answers. The server builds every number; this only draws them. */
export const PALETTE = ["#155e45", "#c28a1e", "#3756d4", "#c03a2b", "#6f9a3a", "#8a6bb8", "#c9b69a", "#2a8d8f", "#d97757", "#5b6770"];
const axis = { fontSize: 11, fill: "#6a6a66" };
const tip = { borderRadius: 12, border: "1px solid #e4e0d5", fontSize: 12, boxShadow: "0 4px 16px rgba(15,35,25,.08)" };
/** "Larkspur Relative Value Fund II" -> "Larkspur Relative Value II"; long names keep their first two words and any numeral. */
export function short(n: string) {
  const w = n.replace(/\b(Fund|Program|Portfolio)\b/g, "").replace(/\s+/g, " ").trim().split(" ");
  const s = w.join(" ");
  if (s.length <= 24) return s;
  const tail = /^(I|II|III|IV|V|[A-Z])$/.test(w[w.length - 1]) ? ` ${w[w.length - 1]}` : "";
  return w.slice(0, 2).join(" ") + tail;
}
const pretty = (s: string) => short(s.replace(/_/g, " "));

/** Bar value labels: right of a positive bar, left of a negative one. */
function BarLabel({ x, y, width, height, value, payload }: any) {
  const neg = (payload?.value ?? 0) < 0;
  const left = Math.min(x, x + width), right = Math.max(x, x + width);
  return <text x={neg ? left - 6 : right + 6} y={y + height / 2} dy={4} textAnchor={neg ? "end" : "start"} fontSize={11} fill="#404040">{value}</text>;
}

/** Round axis ticks that include zero, e.g. -0.4, 0, 0.4, 0.8. */
function niceTicks(lo: number, hi: number) {
  const span = Math.max(hi - lo, 1e-9), raw = span / 4, mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw) ?? 10 * mag;
  const out: number[] = [];
  for (let v = Math.floor(lo / step) * step; v <= hi + step * 0.999; v += step) out.push(+v.toFixed(6));
  return out;
}

export function AnswerChart({ c }: { c: any }) {
  const vals: number[] = c.type === "bar" ? c.bars.map((b: any) => b.value) : [];
  const ticks = vals.length ? niceTicks(Math.min(0, ...vals) * (Math.min(...vals) < 0 ? 1.35 : 1), Math.max(0, ...vals) * 1.1) : undefined;
  const unit = c.unit ?? "";
  const fmt = (v: number) => (v == null ? "" : `${v.toFixed(unit === "%" ? 2 : Math.abs(v) >= 100 ? 1 : 2)}${unit}`);
  return (
    <figure className="rise rounded-2xl border border-line bg-paper/40 p-4">
      <figcaption className="mb-2 flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-semibold text-ink">{c.title}</span>
        {c.note && <span className="text-[11px] text-faint">{c.note}</span>}
      </figcaption>
      <ResponsiveContainer width="100%" height={c.type === "bar" ? Math.max(180, 34 * (c.bars?.length ?? 1) + 40) : 280}>
        {c.type === "line" ? (
          <LineChart data={c.points} margin={{ top: 8, right: 16, left: -6, bottom: 0 }}>
            <CartesianGrid stroke="#eeeae0" vertical={false} />
            <XAxis dataKey="x" tick={axis} tickLine={false} axisLine={{ stroke: "#e4e0d5" }} minTickGap={24} />
            <YAxis tick={axis} tickLine={false} axisLine={false} tickFormatter={(v) => `${v}${unit}`} domain={["auto", "auto"]} width={56} />
            {unit === "%" && <ReferenceLine y={0} stroke="#c9b69a" />}
            {!unit && c.note?.includes("100") && <ReferenceLine y={100} stroke="#c9b69a" strokeDasharray="3 3" />}
            <Tooltip contentStyle={tip} formatter={(v: any) => fmt(Number(v))} />
            {c.series.length > 1 && <Legend iconType="plainline" wrapperStyle={{ fontSize: 11.5, paddingTop: 6 }} formatter={(v) => short(v)} />}
            {c.series.map((s: string, i: number) => (
              <Line key={s} dataKey={s} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={c.points.length < 16 ? { r: 2.5 } : false}
                connectNulls={false} isAnimationActive animationDuration={600} />
            ))}
          </LineChart>
        ) : c.type === "bar" ? (
          <BarChart data={c.bars} layout="vertical" margin={{ top: 0, right: 64, left: 8, bottom: 0 }}>
            <CartesianGrid stroke="#eeeae0" horizontal={false} />
            <XAxis type="number" tick={axis} tickLine={false} axisLine={false} tickFormatter={(v) => `${+Number(v).toFixed(2)}${unit}`}
              ticks={ticks} domain={ticks ? [ticks[0], ticks[ticks.length - 1]] : undefined} />
            <YAxis type="category" dataKey="label" tick={{ ...axis, fill: "#194e3b" }} tickLine={false} axisLine={false} width={170} tickFormatter={pretty} />
            <ReferenceLine x={0} stroke="#c9b69a" />
            <Tooltip cursor={{ fill: "rgba(223,249,186,.35)" }} contentStyle={tip} formatter={(_v: any, _n: any, p: any) => p.payload.display ?? fmt(p.payload.value)} />
            <Bar dataKey="value" radius={[0, 6, 6, 0]} barSize={18} isAnimationActive animationDuration={500}>
              {c.bars.map((b: any, i: number) => <Cell key={i} fill={b.value < 0 ? "#b93a32" : "#194e3b"} />)}
              <LabelList dataKey="display" content={(p: any) => <BarLabel {...p} payload={c.bars[p.index]} />} />
            </Bar>
          </BarChart>
        ) : (
          <ScatterChart margin={{ top: 10, right: 80, left: -6, bottom: 4 }}>
            <CartesianGrid stroke="#eeeae0" />
            <XAxis type="number" dataKey="x" name={c.x_label} tick={axis} tickLine={false} axisLine={{ stroke: "#e4e0d5" }} unit="%" domain={[0, "auto"]} />
            <YAxis type="number" dataKey="y" name={c.y_label} tick={axis} tickLine={false} axisLine={false} unit="%" />
            <ReferenceLine y={0} stroke="#c9b69a" />
            <Tooltip cursor={false} contentStyle={tip} formatter={(v: any) => `${v}%`} />
            <Scatter data={c.points} fill="#194e3b" isAnimationActive={false}>
              <LabelList dataKey="label" position="right" style={{ fontSize: 11, fill: "#194e3b" }} formatter={(v: any) => short(String(v))} />
            </Scatter>
          </ScatterChart>
        )}
      </ResponsiveContainer>
      {c.type === "scatter" && <div className="mt-1 text-center text-[11px] text-faint">{c.x_label} (x) vs {c.y_label} (y)</div>}
    </figure>
  );
}
