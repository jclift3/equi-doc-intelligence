import { type ReactNode, Suspense, lazy, useEffect, useMemo, useRef, useState } from "react";
import { FileText } from "lucide-react";
import { useDocView } from "../docview";
import { cls, post, useApi } from "../lib";
import { Badge, Button, Card, Empty, Loading, Page } from "../ui";

type Ref = { type: string; id: number; title: string; state?: string };

// The 3D view pulls in a graphics library; load it only when the page is opened.
const Graph3D = lazy(() => import("./OntologyGraph3D"));
import OntologyFlow from "./OntologyFlow";

const show = (v: any) => (v == null || v === "" ? "" : typeof v === "object" ? JSON.stringify(v) : String(v));
const human = (s: string) => s.replace(/_/g, " ");
const cut = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1).trimEnd() + "…" : s);
const fmt = (n: number) => n.toLocaleString("en-US");

/* One colour per kind of thing, quiet enough to sit on paper. Colour by state (departed, held) is drawn as a ring. */
const TYPE_COLOR: Record<string, string> = {
  Manager: "#155e45", Fund: "#0b2b20", Person: "#8a5a2b", PersonMention: "#b98a4e", Document: "#7d8781",
  ReportedValue: "#2f6f9f", Statement: "#9a6a12", Flag: "#c03a2b", Rule: "#5b5fa8", Trait: "#9ba39e",
};
const STATE_COLOR: Record<string, string> = {
  departed: "#c03a2b", open: "#c03a2b", held: "#a85d0c", proposed: "#a85d0c", rejected: "#9ba39e",
  joined: "#3756d4", promoted: "#3756d4", key_person: "#9a6a12",
};
const TYPE_LABEL: Record<string, string> = { ReportedValue: "Reported value", PersonMention: "Person mention" };
const label = (t: string) => TYPE_LABEL[t] ?? t;

/* ------------------------------------------------------------------ the model, as a map */

const W = 156, H = 56;
const POS: Record<string, [number, number]> = {
  Manager: [92, 70], Fund: [420, 70], Person: [776, 70],
  Trait: [92, 254], Statement: [318, 254], ReportedValue: [548, 254], PersonMention: [776, 254],
  Rule: [92, 438], Flag: [380, 438], Document: [652, 438],
};
/* Links that are not stored rows but are part of the model: a statement answers a trait; a rule guides the reader on one. */
const IMPLIED = [
  { from: "Statement", to: "Trait", name: "answers", about: "Each statement answers one trait question, from that question's fixed list of answers." },
  { from: "Rule", to: "Trait", name: "guides", about: "An approved rule is given to the first reader the next time it answers that trait." },
];

type Edge = { a: string; b: string; name: string; back?: string; about: string; implied?: boolean; labelAt?: number };
/* Where along a crowded line its label sits, so labels that share a row do not collide. */
const LABEL_AT: Record<string, number> = { "ReportedValue>Flag": 0.62, "Statement>Flag": 0.5, "Statement>Document": 0.3, "ReportedValue>Document": 0.35, "PersonMention>Document": 0.45 };

function edgesOf(links: any[]): Edge[] {
  const out: Edge[] = [];
  for (const l of links) {
    const twin = out.find((e) => (e.a === l.to && e.b === l.from) || (e.a === l.from && e.b === l.to));
    if (twin) { if (twin.a === l.to && !twin.back) twin.back = l.name; continue; }
    out.push({ a: l.from, b: l.to, name: l.name, about: l.about });
  }
  out.forEach((e) => { e.labelAt = LABEL_AT[`${e.a}>${e.b}`] ?? LABEL_AT[`${e.b}>${e.a}`]; });
  return [...out, ...IMPLIED.map((l) => ({ a: l.from, b: l.to, name: l.name, about: l.about, implied: true }))];
}

/** Where a line from the centre of box a towards b leaves the box, so arrows meet edges and not centres. */
function exit([x, y]: [number, number], [tx, ty]: [number, number], pad = 6): [number, number] {
  const dx = tx - x, dy = ty - y;
  const s = Math.min((W / 2 + pad) / Math.abs(dx || 1e-9), (H / 2 + pad) / Math.abs(dy || 1e-9));
  return [x + dx * s, y + dy * s];
}

function SchemaMap({ sch, counts, at, setAt }: { sch: any; counts: Record<string, number>; at: string; setAt: (t: string) => void }) {
  const [hover, setHover] = useState<string | null>(null);
  const edges = useMemo(() => edgesOf(sch.links), [sch]);
  const focus = hover ?? at;
  const dimming = hover != null;
  const near = new Set([focus, ...edges.filter((e) => e.a === focus || e.b === focus).flatMap((e) => [e.a, e.b])]);
  const types = Object.keys(POS);
  const objs: Record<string, any> = Object.fromEntries(sch.objects.map((o: any) => [o.name, o]));
  const actions = (t: string) => sch.actions.filter((a: any) => a.on === t).length;
  const fns = (t: string) => sch.functions.filter((f: any) => f.on === t).length;

  return (
    <svg viewBox="0 0 860 494" className="block h-auto w-full select-none" role="img" aria-label="The ontology: object types and the links between them">
      <defs>
        <marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9" fill="none" stroke="context-stroke" strokeWidth="1.6" />
        </marker>
        <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1" fill="#e3e6df" /></pattern>
      </defs>
      <rect width="860" height="494" fill="url(#dots)" />
      {/* bands: the world, what documents say, how it learns */}
      {[["The world", 64], ["What documents say", 254], ["Where it comes from, and how it learns", 444]].map(([t, y]) => (
        <text key={t as string} x={8} y={(y as number) - 44} className="fill-faint text-[10.5px] font-medium uppercase tracking-[0.12em]">{t}</text>
      ))}
      {edges.map((e) => {
        const A = POS[e.a], B = POS[e.b];
        if (!A || !B) return null;
        const [x1, y1] = exit(A, B), [x2, y2] = exit(B, A);
        const on = e.a === focus || e.b === focus;
        const f = e.labelAt ?? 0.5;
        const mx = x1 + (x2 - x1) * f, my = y1 + (y2 - y1) * f;
        return (
          <g key={e.a + e.b + e.name} style={{ opacity: on || !dimming ? 1 : 0.22, transition: "opacity .25s" }}>
            <line x1={x1} y1={y1} x2={x2} y2={y2} stroke={on ? "#0d3a2b" : "#b9c0b8"} strokeWidth={on ? 1.6 : 1.2}
              strokeDasharray={e.implied ? "4 4" : undefined} markerEnd="url(#arr)" markerStart={e.back ? "url(#arr)" : undefined} />
            <text x={mx} y={my + 4} textAnchor="middle" className={cls("text-[11.5px]", on ? "fill-ink font-medium" : "fill-muted")}
              style={{ paintOrder: "stroke", stroke: "#f5f6f3", strokeWidth: 4, strokeLinejoin: "round" }}>
              {e.name}{e.back ? ` · ${e.back}` : ""}
            </text>
          </g>
        );
      })}
      {types.map((t) => {
        const [x, y] = POS[t];
        const o = objs[t];
        const hub = t === "Fund", sel = t === at, ev = o?.interfaces?.includes("Evidenced");
        const dim = dimming && !near.has(t);
        const n = counts[t];
        const verbs = actions(t), calc = fns(t);
        return (
          <g key={t} transform={`translate(${x - W / 2},${y - H / 2})`} className="cursor-pointer" onClick={() => setAt(t)}
            onMouseEnter={() => setHover(t)} onMouseLeave={() => setHover(null)} style={{ opacity: dim ? 0.4 : 1, transition: "opacity .25s" }}>
            <rect width={W} height={H} rx={12} fill={hub ? "#0b2b20" : t === "Trait" ? "#f3f7ee" : "#fff"}
              stroke={sel ? "#0d3a2b" : ev ? "#cdbfa6" : "#dfe3dc"} strokeWidth={sel ? 2 : 1} strokeDasharray={t === "Trait" ? "5 4" : undefined}
              style={{ filter: sel || hover === t ? "drop-shadow(0 4px 10px rgba(13,58,43,.14))" : "drop-shadow(0 1px 2px rgba(13,58,43,.06))", transition: "filter .2s" }} />
            <rect x={0} y={14} width={3} height={H - 28} rx={1.5} fill={TYPE_COLOR[t]} opacity={hub || t === "Trait" ? 0 : 1} />
            <text x={14} y={24} className={cls("text-[15px] font-semibold", hub ? "fill-white" : "fill-ink")}>{label(t)}</text>
            <text x={14} y={42} className={cls("num text-[12px]", hub ? "fill-[#a9c4b6]" : "fill-muted")}>
              {n == null ? "" : `${fmt(n)} ${t === "Trait" ? "questions" : "now"}`}
            </text>
            {(verbs > 0 || calc > 0) && (
              <text x={W - 12} y={42} textAnchor="end" className={cls("text-[11px]", hub ? "fill-[#d4f7a1]" : "fill-warn")}>
                {[verbs ? `${verbs} action${verbs > 1 ? "s" : ""}` : "", calc ? `${calc} fn` : ""].filter(Boolean).join(" · ")}
              </text>
            )}
            {ev && (
              <g transform={`translate(${W - 74},-8)`}>
                <rect width={66} height={16} rx={8} fill="#fbf4e2" stroke="#e7d7ae" />
                <text x={33} y={11.5} textAnchor="middle" className="fill-gold text-[9px] font-semibold tracking-[0.08em]">EVIDENCED</text>
              </g>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Genome({ traits }: { traits: any[] }) {
  const groups = useMemo(() => {
    const g: Record<string, any[]> = {};
    traits.forEach((t) => (g[t.category] ??= []).push(t));
    return Object.entries(g).sort((a, b) => b[1].length - a[1].length);
  }, [traits]);
  return (
    <div className="space-y-3">
      {groups.map(([cat, ts]) => (
        <div key={cat}>
          <div className="mb-1 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">{cat} · {ts.length}</div>
          <div className="flex flex-wrap gap-1">
            {ts.map((t) => (
              <span key={t.key} title={`${t.question}\nAnswers: ${t.answers.join(", ")}`}
                className={cls("rounded-md border px-1.5 py-0.5 text-[11.5px]", t.raises_alert_on.length ? "border-warn/30 bg-warn-soft text-warn" : "border-line bg-paper text-body")}>
                {t.label}
              </span>
            ))}
          </div>
        </div>
      ))}
      <div className="text-[11.5px] text-muted">Amber traits raise an alert on some answers. Hover one for its question and its fixed list of answers. Adding a trait is adding an entry and its labelled answers.</div>
    </div>
  );
}

function TypePanel({ sch, t, counts, explore }: { sch: any; t: string; counts: Record<string, number>; explore: (t: string) => void }) {
  if (t === "Trait") {
    return (
      <div>
        <div className="text-[11px] font-medium uppercase tracking-[0.1em] text-faint">Definition, kept in code</div>
        <h3 className="mt-1 font-display text-[24px] leading-tight">Trait</h3>
        <p className="mt-1.5 text-[13px] leading-relaxed text-muted">One narrow question with a fixed list of answers, asked of every letter. Together they are each manager's profile: the same traits, side by side, over time.</p>
        <div className="mt-4"><Genome traits={sch.traits} /></div>
      </div>
    );
  }
  const o = sch.objects.find((x: any) => x.name === t);
  if (!o) return null;
  const out = sch.links.filter((l: any) => l.from === t);
  const acts = sch.actions.filter((a: any) => a.on === t);
  const fns = sch.functions.filter((f: any) => f.on === t);
  return (
    <div>
      <div className="flex items-center justify-between">
        <div className="text-[11px] font-medium uppercase tracking-[0.1em] text-faint">Object type · {fmt(counts[t] ?? 0)} now</div>
        {(counts[t] ?? 0) > 0 && <button onClick={() => explore(t)} className="text-[12px] font-medium text-ink-2 hover:underline">Open one →</button>}
      </div>
      <h3 className="mt-1 font-display text-[24px] leading-tight">{label(t)}</h3>
      <p className="mt-1.5 text-[13px] leading-relaxed text-muted">{o.about}</p>
      {o.interfaces.length > 0 && (
        <div className="mt-3 space-y-1.5">
          {o.interfaces.map((i: string) => (
            <div key={i} className="rounded-lg border border-[#e7d7ae] bg-gold-soft px-3 py-2 text-[12px] leading-snug text-body">
              <b className="text-gold">{i}.</b> {sch.interfaces[i]}
            </div>
          ))}
        </div>
      )}
      <Section title="Properties">
        <div className="flex flex-wrap gap-1">
          {o.properties.map((p: any) => (
            <span key={p.name} title={p.about} className="rounded-md bg-paper px-1.5 py-0.5 text-[11.5px]">
              {human(p.name)} <span className="font-mono text-[10px] text-faint">{p.type}</span>
            </span>
          ))}
        </div>
      </Section>
      {out.length > 0 && (
        <Section title="Links">
          {out.map((l: any, i: number) => (
            <div key={i} className="flex gap-2 py-0.5 text-[12.5px]">
              <span className="w-24 shrink-0 font-medium text-ink">{l.name}</span>
              <span className="text-muted">{label(l.to)}{l.many ? "s" : ""} · {l.about}</span>
            </div>
          ))}
        </Section>
      )}
      {acts.length > 0 && (
        <Section title="Actions · the only way a person changes it">
          {acts.map((a: any) => (
            <div key={a.name} className="py-0.5 text-[12.5px]"><span className="font-medium text-warn">{human(a.name)}</span> <span className="text-muted">· {a.about}</span></div>
          ))}
        </Section>
      )}
      {fns.length > 0 && (
        <Section title="Functions · computed in code">
          {fns.map((f: any) => (
            <div key={f.name} className="py-0.5 text-[12.5px]"><span className="font-medium text-ink">{human(f.name)}</span> <span className="text-muted">· {f.about}</span></div>
          ))}
        </Section>
      )}
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="mt-4">
      <div className="mb-1.5 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">{title}</div>
      {children}
    </div>
  );
}

/* ------------------------------------------------------------------ key people, as a network */

function KeyPeople({ people, open }: { people: any[]; open: (r: Ref) => void }) {
  const [hi, setHi] = useState<number | null>(null);
  const { openRef } = useDocView();
  const persons = useMemo(() => [...new Map(people.map((p) => [p.person, p])).values()], [people]);
  const funds = useMemo(() => [...new Map(people.map((p) => [p.fund ?? "—", p])).values()], [people]);
  const rowH = 44, top = 30;
  const h = Math.max(persons.length, funds.length) * rowH + top + 10;
  const py = (name: string) => top + persons.findIndex((p) => p.person === name) * rowH + rowH / 2;
  const fy = (name: string | null) => top + funds.findIndex((f) => (f.fund ?? "—") === (name ?? "—")) * rowH + rowH / 2;
  const L = 190, R = 380;
  const tone = (p: any) => STATE_COLOR[p.event !== "none" ? p.event : p.relation] ?? "#9ba39e";
  const what = (p: any) => (p.event !== "none" ? p.event : human(p.relation));

  return (
    <div className="grid grid-cols-[minmax(0,560px)_1fr] items-start">
      <svg viewBox={`0 0 600 ${h}`} className="block h-auto w-full border-r border-line">
        <text x={L - 14} y={16} textAnchor="end" className="fill-faint text-[10.5px] font-medium uppercase tracking-[0.12em]">People</text>
        <text x={R + 14} y={16} className="fill-faint text-[10.5px] font-medium uppercase tracking-[0.12em]">Funds</text>
        {people.map((p, i) => {
          const y1 = py(p.person), y2 = fy(p.fund);
          const on = hi === i, dim = hi != null && !on;
          return (
            <g key={i} onMouseEnter={() => setHi(i)} onMouseLeave={() => setHi(null)} className="cursor-pointer"
              onClick={() => open({ type: "PersonMention", id: p.mention_id, title: `${p.person}: ${human(p.relation)}` })}
              style={{ opacity: dim ? 0.2 : 1, transition: "opacity .2s" }}>
              <path d={`M${L},${y1} C${L + 110},${y1} ${R - 110},${y2} ${R},${y2}`} fill="none" stroke="transparent" strokeWidth={14} />
              <path d={`M${L},${y1} C${L + 110},${y1} ${R - 110},${y2} ${R},${y2}`} fill="none" stroke={tone(p)}
                strokeWidth={p.event === "departed" ? 3 : on ? 2.4 : 1.6} strokeDasharray={p.fund ? undefined : "3 4"} />
              <text x={(L + R) / 2} y={(y1 + y2) / 2 - 6} textAnchor="middle" className="text-[10.5px] font-medium"
                style={{ fill: tone(p), paintOrder: "stroke", stroke: "#fff", strokeWidth: 4, opacity: on || p.event === "departed" ? 1 : 0, transition: "opacity .2s" }}>
                {what(p)}
              </text>
            </g>
          );
        })}
        {persons.map((p) => (
          <g key={p.person} className="cursor-pointer" onClick={() => p.person_id && open({ type: "Person", id: p.person_id, title: p.person })}>
            <circle cx={L} cy={py(p.person)} r={5} fill={TYPE_COLOR.Person} />
            <text x={L - 12} y={py(p.person) - 2} textAnchor="end" className="fill-ink text-[12.5px] font-medium">{p.person}</text>
            <text x={L - 12} y={py(p.person) + 12} textAnchor="end" className="fill-muted text-[10.5px]">{cut(p.role ?? "", 30)}</text>
          </g>
        ))}
        {funds.map((f) => (
          <g key={f.fund ?? "—"} className={f.fund_id ? "cursor-pointer" : ""} onClick={() => f.fund_id && open({ type: "Fund", id: f.fund_id, title: f.fund })}>
            <circle cx={R} cy={fy(f.fund)} r={5} fill={f.fund ? TYPE_COLOR.Fund : "#cdd2cb"} />
            <text x={R + 12} y={fy(f.fund) + 4} className={cls("text-[12.5px]", f.fund ? "fill-ink font-medium" : "fill-faint italic")}>{cut(f.fund ?? "fund not named in the letter", 38)}</text>
          </g>
        ))}
      </svg>
      <div className="max-h-[520px] divide-y divide-line/70 overflow-y-auto">
        {people.map((p, i) => (
          <button key={i} onMouseEnter={() => setHi(i)} onMouseLeave={() => setHi(null)}
            onClick={() => openRef({ type: "PersonMention", id: p.mention_id }, open)} title="Read it in the document"
            className={cls("group block w-full px-5 py-3 text-left transition-colors", hi === i && "bg-paper")}>
            <div className="flex items-center gap-2 text-[12.5px]">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: tone(p) }} />
              <b className="text-ink">{p.person}</b>
              <span className="text-muted">{what(p)}{p.fund ? ` · ${cut(p.fund, 34)}` : ""}</span>
              <span className="num ml-auto text-[11.5px] text-faint">{p.period?.slice(0, 7)}</span>
            </div>
            <div className="mt-1 pl-4 text-[12.5px] italic leading-snug text-body">“{p.quote}”</div>
            <div className="mt-0.5 pl-4 text-[11px] text-faint group-hover:text-ink-2 group-hover:underline">{p.document}{p.page ? `, p. ${p.page}` : ""} →</div>
          </button>
        ))}
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ one object and its neighbours */

const EVIDENCED = new Set(["Statement", "PersonMention", "ReportedValue"]);
const MAX_SHOWN = 7;
const dateOf = (r: Ref) => r.title.match(/\d{4}-\d{2}-\d{2}/)?.[0] ?? "";
/** A title as a person reads it: "monthly_return 2026-10-31: 1.31%" becomes "Monthly return · Oct 2026 · 1.31%". */
function pretty(r: Ref): string {
  const m = r.title.match(/^(\w+) (\d{4})-(\d{2})-\d{2}: (.*)$/);
  if (m) {
    const mon = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][+m[3] - 1];
    const name = human(m[1]);
    return `${name[0].toUpperCase()}${name.slice(1)} · ${mon} ${m[2]} · ${m[4]}`;
  }
  return human(r.title);
}
const EW = 980, EH = 580, CX = EW / 2, CY = EH / 2, RING = 184, COL = 246, GAP = 19;

type Placed = { key: string; ref?: Ref; more?: { link: string; refs: Ref[] }; x: number; y: number; ang: number; link: string; ly?: number };

/** Labels sit in two columns, left and right, nudged apart so none overlap; a leader line joins each to its point. */
function placeLabels(nodes: Placed[]) {
  for (const right of [true, false]) {
    const side = nodes.filter((n) => !n.more && (Math.cos(n.ang) >= -1e-6) === right).sort((a, b) => a.y - b.y);
    let prev = -Infinity;
    for (const n of side) { n.ly = Math.max(n.y, prev + GAP); prev = n.ly; }
    const over = prev - (EH - 16);
    if (over > 0) side.forEach((n) => (n.ly! -= over));
    prev = Infinity;
    for (const n of [...side].reverse()) { n.ly = Math.min(n.ly!, prev - GAP); prev = n.ly; }
  }
}

function layout(o: any): { hubs: { link: string; n: number; x: number; y: number; ang: number }[]; nodes: Placed[] } {
  const groups = Object.entries(o.links as Record<string, Ref[]>).filter(([, v]) => v.length)
    .map(([k, v]) => [k, [...v].sort((a, b) => dateOf(b).localeCompare(dateOf(a)))] as [string, Ref[]]);
  const slots = groups.map(([, v]) => Math.min(v.length, MAX_SHOWN + 1));
  const total = slots.reduce((a, b) => a + b, 0) + groups.length * 1.2;
  let a0 = -Math.PI / 2 - (groups.length === 1 ? (slots[0] - 1) * 0.16 : 0);
  const hubs: any[] = [], nodes: Placed[] = [];
  const step = groups.length === 1 ? 0.32 : (2 * Math.PI) / total;
  groups.forEach(([link, refs], gi) => {
    const n = slots[gi];
    const span = (n - 1) * step;
    const mid = a0 + span / 2;
    hubs.push({ link, n: refs.length, x: CX + Math.cos(mid) * 96, y: CY + Math.sin(mid) * 96, ang: mid });
    const shown = refs.length > MAX_SHOWN + 1 ? refs.slice(0, MAX_SHOWN) : refs;
    shown.forEach((r, i) => {
      const a = a0 + i * step;
      const rad = RING;
      nodes.push({ key: `${r.type}-${r.id}`, ref: r, x: CX + Math.cos(a) * rad, y: CY + Math.sin(a) * rad, ang: a, link });
    });
    if (refs.length > MAX_SHOWN + 1) {
      const a = a0 + MAX_SHOWN * step;
      nodes.push({ key: `more-${link}`, more: { link, refs }, x: CX + Math.cos(a) * RING, y: CY + Math.sin(a) * RING, ang: a, link });
    }
    a0 += span + step * 2.2;
  });
  placeLabels(nodes);
  return { hubs, nodes };
}

/** A group's label sits on its spoke, moved below the centre's title when the two would meet. */
function hubY(h: { ang: number }, title: string) {
  const x = Math.cos(h.ang) * 128, y = Math.sin(h.ang) * 128 + 4;
  const half = Math.min(title.length, 40) * 3.9 + 16;
  return Math.abs(x) < half && y > 18 && y < 66 ? CY + 72 : CY + y;
}

function EgoGraph({ o, go, showMore }: { o: any; go: (r: Ref) => void; showMore: (m: { link: string; refs: Ref[] }) => void }) {
  const { hubs, nodes } = useMemo(() => layout(o), [o]);
  const [hover, setHover] = useState<string | null>(null);
  const hubOf = (link: string) => hubs.find((h) => h.link === link)!;
  return (
    <svg viewBox={`0 0 ${EW} ${EH}`} className="block h-auto w-full select-none">
      <defs><radialGradient id="halo"><stop offset="0" stopColor="#d4f7a1" stopOpacity=".55" /><stop offset="1" stopColor="#d4f7a1" stopOpacity="0" /></radialGradient></defs>
      <circle cx={CX} cy={CY} r={RING} fill="none" stroke="#eef0eb" />
      <circle cx={CX} cy={CY} r={96} fill="none" stroke="#eef0eb" strokeDasharray="2 5" />
      {hubs.map((h) => (
        <line key={"s" + h.link} x1={CX} y1={CY} x2={h.x} y2={h.y} stroke="#cfd5cd" strokeWidth={1.4} className="rise" />
      ))}
      {nodes.map((n) => {
        const h = hubOf(n.link);
        return <line key={"e" + n.key} x1={h.x} y1={h.y} x2={n.x} y2={n.y} stroke={hover === n.key ? "#0d3a2b" : "#e0e4dd"} strokeWidth={1} className="rise" />;
      })}
      {hubs.map((h) => (
        <g key={"h" + h.link} className="rise">
          <circle cx={h.x} cy={h.y} r={3.5} fill="#9ba39e" />
          <text x={CX + Math.cos(h.ang) * 128} y={hubY(h, o.title)} textAnchor="middle" className="fill-muted text-[11px] font-medium"
            style={{ paintOrder: "stroke", stroke: "#fff", strokeWidth: 4 }}>{h.link} · {h.n}</text>
        </g>
      ))}
      <circle cx={CX} cy={CY} r={70} fill="url(#halo)" />
      <g key={o.type + o.id} className="rise">
        <circle cx={CX} cy={CY} r={24} fill={TYPE_COLOR[o.type]} />
        {o.state && <circle cx={CX} cy={CY} r={29} fill="none" stroke={STATE_COLOR[o.state] ?? "#9ba39e"} strokeWidth={2.5} />}
        <rect x={CX - Math.min(o.title.length, 40) * 3.9 - 10} y={CY + 30} width={Math.min(o.title.length, 40) * 7.8 + 20} height={22} rx={11} fill="#fff" stroke="#e5e7e1" />
        <text x={CX} y={CY + 45} textAnchor="middle" className="fill-ink font-display text-[14px]"
          style={{ paintOrder: "stroke", stroke: "#fff", strokeWidth: 5, strokeLinejoin: "round" }}>{cut(o.title, 40)}</text>
      </g>
      {nodes.map((n) => {
        const right = Math.cos(n.ang) >= -1e-6;
        const color = n.ref ? TYPE_COLOR[n.ref.type] : "#fff";
        const st = n.ref?.state;
        return (
          <g key={n.key} transform={`translate(${n.x},${n.y})`} className="rise cursor-pointer"
            onMouseEnter={() => setHover(n.key)} onMouseLeave={() => setHover(null)}
            onClick={() => (n.ref ? go(n.ref) : n.more && showMore(n.more))}>
            <circle r={14} fill="transparent" />
            {n.more ? (
              <>
                <rect x={-24} y={-10} width={48} height={20} rx={10} fill="#fff" stroke="#cfd5cd" />
                <text y={4} textAnchor="middle" className="fill-ink text-[11px] font-medium">+{n.more.refs.length - MAX_SHOWN}</text>
              </>
            ) : (
              <>
                {st && <circle r={10} fill="none" stroke={STATE_COLOR[st] ?? "#9ba39e"} strokeWidth={2} />}
                <circle r={hover === n.key ? 7.5 : 6} fill={color} style={{ transition: "r .15s" }} />
                <polyline points={`${right ? 9 : -9},0 ${right ? COL - (n.x - CX) - 8 : -(COL + (n.x - CX)) + 8},${n.ly! - n.y} ${right ? COL - (n.x - CX) - 2 : -(COL + (n.x - CX)) + 2},${n.ly! - n.y}`}
                  fill="none" stroke={hover === n.key ? "#0d3a2b" : "#dfe3dc"} strokeWidth={1} />
                <text x={right ? COL - (n.x - CX) : -(COL + (n.x - CX))} y={n.ly! - n.y + 4} textAnchor={right ? "start" : "end"}
                  className={cls("text-[12.5px]", hover === n.key ? "fill-ink font-medium" : "fill-body")}
                  style={{ paintOrder: "stroke", stroke: "#fff", strokeWidth: 4, strokeLinejoin: "round" }}>
                  {cut(pretty(n.ref!), hover === n.key ? 40 : 30)}
                </text>
              </>
            )}
          </g>
        );
      })}
    </svg>
  );
}

function Inspector({ o, via, follow, reload, go, more, showMore, clearMore }: { o: any; via?: Ref; follow: (r: Ref) => void; reload: () => void; go: (r: Ref) => void; more: { link: string; refs: Ref[] } | null; showMore: (m: { link: string; refs: Ref[] }) => void; clearMore: () => void }) {
  const { openDoc } = useDocView();
  if (more) {
    return (
      <div>
        <button onClick={clearMore} className="text-[12px] font-medium text-ink-2 hover:underline">← {o.title}</button>
        <h3 className="mt-2 text-[15px] font-semibold text-ink">{more.link} · {more.refs.length}</h3>
        <div className="mt-2 max-h-[440px] overflow-y-auto">
          {more.refs.map((r) => (
            <button key={r.type + r.id} onClick={() => go(r)} className="flex w-full items-center gap-2 border-b border-line/60 py-1.5 text-left text-[12.5px] hover:text-ink">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: TYPE_COLOR[r.type] }} />
              <span className="truncate">{pretty(r)}</span>
              {r.state && <span className="ml-auto shrink-0"><Badge tone={r.state === "departed" || r.state === "open" ? "error" : "warn"}>{human(r.state)}</Badge></span>}
            </button>
          ))}
        </div>
      </div>
    );
  }
  // The document this object is, or was said in. A document reached from one of its lines opens at that line.
  const source: Ref | undefined = o.type === "Document" ? o : (o.links["said in"] ?? o.links["reported in"])?.[0];
  const line = o.type !== "Document" ? o : via && EVIDENCED.has(via.type) ? via : null;
  const read = () => source && openDoc({ doc: source.id, key: line ? `${line.type}:${line.id}` : undefined, follow });
  const act = async (name: string) => { await post(`/objects/${o.type}/${o.id}/actions/${name}`, {}); reload(); };
  const props = Object.entries(o.properties as Record<string, any>).filter(([, v]) => v != null && v !== "");
  const quoteKeys = ["quote", "source_quote", "evidence"];
  const quotes = props.filter(([k]) => quoteKeys.includes(k));
  const rest = props.filter(([k]) => !quoteKeys.includes(k) && k !== "checks");
  const checks = o.properties.checks && typeof o.properties.checks === "object" ? Object.entries(o.properties.checks) : [];
  return (
    <div>
      <div className="flex flex-wrap items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full" style={{ background: TYPE_COLOR[o.type] }} />
        <span className="text-[11px] font-medium uppercase tracking-[0.1em] text-faint">{label(o.type)}</span>
        {o.interfaces.map((i: string) => <Badge key={i} tone="gold">{i}</Badge>)}
        {o.state && <Badge tone={o.state === "departed" || o.state === "open" ? "error" : "warn"}>{human(o.state)}</Badge>}
      </div>
      <h3 className="mt-1.5 font-display text-[22px] leading-snug">{pretty(o)}</h3>
      {quotes.map(([k, v]) => (
        <blockquote key={k} onClick={read} title={source && "Read it in the document"} className={cls("mt-3 border-l-2 border-tan pl-3 text-[13px] italic leading-relaxed text-body", source && "cursor-pointer hover:border-ink-2 hover:text-ink")}>
          {Array.isArray(v) ? v.map((x: any, i: number) => <div key={i} className="mb-1">“{typeof x === "object" ? x.quote ?? show(x) : x}”{x?.page ? <span className="not-italic text-faint"> p. {x.page}</span> : null}</div>) : <>“{cut(show(v), 500)}”</>}
          {o.properties.page && <span className="not-italic text-faint"> p. {o.properties.page}</span>}
        </blockquote>
      ))}
      {source && (
        <div className="mt-3"><Button small kind="primary" onClick={read}><FileText size={13} /> {line ? "Read it in the document" : "Open the document"}</Button></div>
      )}
      <div className="mt-3 text-[12.5px]">
        {rest.map(([k, v]) => (
          <div key={k} className="flex gap-3 border-b border-line/60 py-1">
            <span className="w-28 shrink-0 text-muted">{human(k)}</span>
            <span className="min-w-0 break-words">{cut(show(v), 200)}</span>
          </div>
        ))}
      </div>
      {checks.length > 0 && (
        <Section title="Checks">
          <div className="flex flex-wrap gap-1">
            {checks.slice(0, 14).map(([k, v]: any) => {
              const ok = v === true || v?.ok === true || v === "ok" || v === "pass";
              const bad = v === false || v?.ok === false || v === "fail";
              return <Badge key={k} tone={ok ? "ok" : bad ? "error" : "info"}>{human(k)}</Badge>;
            })}
          </div>
        </Section>
      )}
      {o.functions?.length > 0 && (
        <Section title="Functions · computed in code">
          <div className="flex flex-wrap gap-1">{o.functions.map((f: string) => <span key={f} className="rounded-md bg-paper px-1.5 py-0.5 font-mono text-[11px]">{f}()</span>)}</div>
        </Section>
      )}
      {o.actions.length > 0 && (
        <Section title="Actions available now">
          <div className="flex flex-wrap gap-1.5">
            {o.actions.map((a: string) => <Button key={a} small kind={a.startsWith("reject") ? "ghost" : "primary"} onClick={() => act(a)}>{human(a)}</Button>)}
          </div>
        </Section>
      )}
      {o.history.length > 0 && (
        <Section title="Action log">
          {o.history.map((h: any, i: number) => (
            <div key={i} className="text-[12px] text-muted">{h.at?.slice(0, 16).replace("T", " ")} · {h.actor} · <b className="text-ink">{human(h.action)}</b> · {cut(show(h.before), 40)} → {cut(show(h.after), 40)}</div>
          ))}
        </Section>
      )}
      {Object.entries(o.links as Record<string, Ref[]>).some(([, v]) => v.length) && (
        <Section title="Links">
          {Object.entries(o.links as Record<string, Ref[]>).filter(([, v]) => v.length).map(([k, v]) => (
            <button key={k} onClick={() => (v.length === 1 ? go(v[0]) : showMore({ link: k, refs: v }))}
              className="flex w-full items-center gap-2 border-b border-line/60 py-1.5 text-left text-[12.5px] hover:text-ink">
              <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: TYPE_COLOR[v[0].type] }} />
              <span className="font-medium text-ink">{k}</span>
              <span className="truncate text-muted">{v.length === 1 ? pretty(v[0]) : `${v.length} ${label(v[0].type).toLowerCase()}s`}</span>
              {v.some((r) => r.state) && <span className="ml-auto shrink-0 text-[11px] text-warn">{[...new Set(v.map((r) => r.state).filter(Boolean))].map((x) => human(x!)).join(", ")}</span>}
            </button>
          ))}
        </Section>
      )}
    </div>
  );
}

function Explorer({ start, onTrail }: { start: Ref; onTrail?: () => void }) {
  const [trail, setTrail] = useState<Ref[]>([start]);
  const [more, setMore] = useState<{ link: string; refs: Ref[] } | null>(null);
  useEffect(() => { setTrail([start]); setMore(null); }, [start.type, start.id]);
  const at = trail[trail.length - 1];
  const { data: o, reload } = useApi<any>(`/objects/${at.type}/${at.id}`);
  const go = (r: Ref) => {
    setMore(null);
    const i = trail.findIndex((t) => t.type === r.type && t.id === r.id);
    setTrail(i >= 0 ? trail.slice(0, i + 1) : [...trail, r].slice(-7));
    onTrail?.();
  };
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_380px]">
      <div className="border-r border-line">
        <div className="flex flex-wrap items-center gap-1 border-b border-line px-5 py-2.5 text-[12.5px]">
          <span className="mr-1 text-faint">Path</span>
          {trail.map((r, i) => (
            <span key={i} className="flex items-center gap-1">
              {i > 0 && <span className="text-faint">→</span>}
              <button onClick={() => go(r)} className={cls("flex items-center gap-1.5 rounded-md px-1.5 py-0.5", i === trail.length - 1 ? "bg-paper font-medium text-ink" : "text-muted hover:text-ink")}>
                <span className="h-1.5 w-1.5 rounded-full" style={{ background: TYPE_COLOR[r.type] }} />{cut(pretty(r), 28)}
              </button>
            </span>
          ))}
        </div>
        {o && o.type === at.type && o.id === at.id ? <EgoGraph o={o} go={go} showMore={setMore} /> : <div className="h-[420px]"><Loading /></div>}
        <Legend />
      </div>
      <div className="p-5">{o ? <Inspector o={o} via={trail[trail.length - 2]} follow={go} reload={() => reload()} go={go} more={more} showMore={setMore} clearMore={() => setMore(null)} /> : <Loading />}</div>
    </div>
  );
}

function Legend() {
  const types = ["Manager", "Fund", "Person", "PersonMention", "Document", "ReportedValue", "Statement", "Flag", "Rule"];
  const states: [string, string][] = [["departed", "departed or open flag"], ["held", "held for a person"], ["promoted", "joined or promoted"], ["key_person", "key person"]];
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line px-5 py-2.5 text-[11.5px] text-muted">
      {types.map((t) => <span key={t} className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-full" style={{ background: TYPE_COLOR[t] }} />{label(t)}</span>)}
      <span className="mx-1 h-3 w-px bg-line" />
      {states.map(([s, l]) => <span key={s} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2" style={{ borderColor: STATE_COLOR[s] }} />{l}</span>)}
    </div>
  );
}

/* ------------------------------------------------------------------ the page */

export default function Ontology() {
  const { data: sch, error } = useApi<any>("/ontology");
  const { data: counts } = useApi<Record<string, number>>("/ontology/counts");
  const { data: people } = useApi<any[]>("/ontology/key-people");
  const [type, setType] = useState("Fund");
  const [start, setStart] = useState<Ref | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const { data: list } = useApi<Ref[]>(pick ? `/objects/${pick}` : null);
  const explorerRef = useRef<HTMLDivElement>(null);

  // Start where the links tell a story: the fund with a departed key person, else the first fund.
  const { data: funds } = useApi<Ref[]>("/objects/Fund");
  useEffect(() => {
    if (start || !funds || !people) return;
    const p = people.find((x) => x.event === "departed" && x.fund_id);
    const f = p ? funds.find((x) => x.id === p.fund_id) : funds[0];
    if (f) setStart(f);
  }, [funds, people, start]);
  useEffect(() => { if (pick && list?.length) { setStart(list[0]); setPick(null); } }, [list, pick]);

  const open = (r: Ref) => { setStart({ ...r }); explorerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); };
  if (!sch || !counts) return <Loading error={error} />;

  return (
    <Page kicker="Portfolio" title="Ontology"
      sub="The things an allocator thinks in, the links between them, and the only actions a person may take. Every value, statement and mention of a person carries the line it rests on, so a question can follow links instead of searching text.">
      {people && people.length > 0 && (
        <Card title="From a letter to a decision" className="mb-5" pad={false} right="One real letter, played step by step: click the letter to read it, any other object to follow it below">
          <OntologyFlow people={people} traits={sch.traits} open={open} />
        </Card>
      )}

      <Card title="The model" right={<span>{sch.objects.length} object types · {sch.links.length} links · {sch.actions.length} actions · {sch.functions.length} functions · {sch.traits.length} traits</span>} pad={false}>
        <div className="grid grid-cols-[minmax(0,1fr)_360px]">
          <div className="border-r border-line bg-paper/60 p-4"><SchemaMap sch={sch} counts={counts} at={type} setAt={setType} /></div>
          <div className="max-h-[560px] overflow-y-auto p-5"><TypePanel sch={sch} t={type} counts={counts} explore={(t) => { setPick(t); explorerRef.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }} /></div>
        </div>
      </Card>

      <Card title="The whole portfolio, as one graph" className="mt-5" pad={false}
        right={<span>{"Every manager, fund, person, letter and statement, linked; traits pull together what different managers said"}</span>}>
        <Suspense fallback={<div className="h-[560px]"><Loading /></div>}><Graph3D open={open} /></Suspense>
      </Card>

      <Card title="Which funds depend on a named person, and has anything happened to them?" className="mt-5" pad={false}
        right="Each line is a person mention: checked against its letter, with the quote">
        {!people?.length ? <div className="p-5"><Empty>No named people read yet. Load the demo letters, or reprocess a letter, to fill this.</Empty></div>
          : <KeyPeople people={people} open={open} />}
      </Card>

      <div ref={explorerRef} className="scroll-mt-6">
        <Card title="Follow the links" className="mt-5" pad={false} right="Click a point to step to it; the path keeps where you came from">
          {start ? <Explorer start={start} /> : <div className="p-5"><Empty>Nothing to explore yet.</Empty></div>}
        </Card>
      </div>
    </Page>
  );
}
