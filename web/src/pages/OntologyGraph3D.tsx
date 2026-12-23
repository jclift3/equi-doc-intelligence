import { useEffect, useMemo, useRef, useState } from "react";
import ForceGraph3D from "3d-force-graph";
import SpriteText from "three-spritetext";
import { useDocView } from "../docview";
import { cls } from "../lib";

type N = { id: string; type: string; obj: number; title: string; state: string; size: number; quote?: string; page?: number; x?: number; y?: number; z?: number };
type L = { source: any; target: any; name: string };
export type Ref = { type: string; id: number; title: string };

const COLOR: Record<string, string> = {
  Manager: "#155e45", Fund: "#0b2b20", Person: "#8a5a2b", PersonMention: "#b98a4e", Document: "#9aa39d",
  ReportedValue: "#2f6f9f", Statement: "#c79a3a", Trait: "#5b5fa8",
};
const NAME: Record<string, string> = { ReportedValue: "Reported values", PersonMention: "Person mentions", Statement: "Statements", Trait: "Traits",
  Manager: "Managers", Fund: "Funds", Person: "People", Document: "Documents" };
const RADIUS: Record<string, number> = { Manager: 5, Fund: 7, Person: 5, PersonMention: 4, Document: 3, ReportedValue: 4, Statement: 1.4, Trait: 6.5 };
const LABELLED = new Set(["Fund", "Trait", "Person"]);

const id = (x: any) => (typeof x === "object" ? x.id : x);

/** A question, answered by walking links: the nodes and links it touches, in the order the walk visits them. */
type Walk = { key: string; q: string; how: string; run: (g: { nodes: N[]; links: L[] }) => { nodes: Set<string>; links: Set<L>; answer: N[] } };

function neighbours(links: L[]) {
  const m = new Map<string, { n: string; l: L }[]>();
  for (const l of links) {
    const a = id(l.source), b = id(l.target);
    (m.get(a) ?? m.set(a, []).get(a)!).push({ n: b, l });
    (m.get(b) ?? m.set(b, []).get(b)!).push({ n: a, l });
  }
  return m;
}

/** From each seed, step through the given types in order, keeping what each step reaches. */
function walk(g: { nodes: N[]; links: L[] }, seeds: N[], steps: string[]) {
  const by = new Map(g.nodes.map((n) => [n.id, n]));
  const adj = neighbours(g.links);
  const nodes = new Set(seeds.map((s) => s.id)), links = new Set<L>();
  let front = seeds.map((s) => s.id);
  for (const t of steps) {
    const next: string[] = [];
    for (const f of front) for (const { n, l } of adj.get(f) ?? []) if (by.get(n)?.type === t) { nodes.add(n); links.add(l); next.push(n); }
    front = [...new Set(next)];
  }
  return { nodes, links, answer: front.map((x) => by.get(x)!).filter(Boolean) };
}

const WALKS: Walk[] = [
  { key: "left", q: "Which funds depend on someone who just left?", how: "Person → mention marked departed → the fund it is about",
    run: (g) => { const seeds = g.nodes.filter((n) => n.type === "PersonMention" && n.state === "departed");
      const r = walk(g, seeds, ["Fund"]); const p = walk(g, seeds, ["Person"]); const d = walk(g, seeds, ["Document"]);
      [p, d].forEach((x) => { x.nodes.forEach((n) => r.nodes.add(n)); x.links.forEach((l) => r.links.add(l)); }); return r; } },
  { key: "risk", q: "Who said they cut risk?", how: "Trait “Cut risk” → statements answering yes → their letters → the values those letters report → funds",
    run: (g) => walk(g, g.nodes.filter((n) => n.id === "Trait:risk_reduced"), ["Statement", "Document", "ReportedValue", "Fund"]) },
  { key: "cautious", q: "Who is cautious about the outlook?", how: "Trait “Outlook” → statements answering cautious → letters → values → funds",
    run: (g) => { const t = g.nodes.find((n) => n.id === "Trait:outlook_tone");
      const r = walk(g, t ? [t] : [], ["Statement"]);
      const keep = [...r.nodes].filter((x) => x === t?.id || g.nodes.find((n) => n.id === x)?.title.includes("cautious"));
      return walk(g, g.nodes.filter((n) => keep.includes(n.id)), ["Statement", "Document", "ReportedValue", "Fund"]); } },
  { key: "gate", q: "Which funds have gated or suspended redemptions?", how: "Trait “Gate / suspension” → statements answering yes → letters → values → funds",
    run: (g) => walk(g, g.nodes.filter((n) => n.id === "Trait:liquidity_restriction"), ["Statement", "Document", "ReportedValue", "Fund"]) },
];

function filterYes(g: { nodes: N[]; links: L[] }, r: ReturnType<Walk["run"]>, key: string) {
  // For yes/no traits, keep only the statements that answered yes, and what they lead to.
  if (key !== "risk" && key !== "gate") return r;
  const trait = key === "risk" ? "Trait:risk_reduced" : "Trait:liquidity_restriction";
  const yes = g.nodes.filter((n) => n.type === "Statement" && /: yes\b/.test(n.title) && r.nodes.has(n.id));
  const t = g.nodes.find((n) => n.id === trait)!;
  const out = walk(g, yes, ["Document", "ReportedValue", "Fund"]);
  out.nodes.add(t.id);
  g.links.forEach((l) => { if (id(l.target) === t.id && out.nodes.has(id(l.source))) out.links.add(l); });
  return out;
}

export default function Graph3D({ open }: { open: (r: Ref) => void }) {
  const { openDoc } = useDocView();
  const el = useRef<HTMLDivElement>(null);
  const fg = useRef<any>(null);
  const spin = useRef(true);
  const labelSize = useRef(9);
  const [tick, setTick] = useState(0);
  const [data, setData] = useState<{ nodes: N[]; links: L[] } | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const [active, setActive] = useState<string | null>(null);
  const [hover, setHover] = useState<N | null>(null);
  const [result, setResult] = useState<{ nodes: Set<string>; links: Set<L>; answer: N[] } | null>(null);

  useEffect(() => { fetch("/api/ontology/graph").then((r) => r.json()).then(setData); }, []);

  const shown = useMemo(() => {
    if (!data) return null;
    const nodes = data.nodes.filter((n) => !hidden.has(n.type));
    const ok = new Set(nodes.map((n) => n.id));
    return { nodes, links: data.links.filter((l) => ok.has(id(l.source)) && ok.has(id(l.target))) };
  }, [data, hidden]);

  // Build the scene once; feed it data as filters change.
  useEffect(() => {
    if (!el.current || fg.current) return;
    const g = (new (ForceGraph3D as any)(el.current, { controlType: "orbit" }) as any)
      .backgroundColor("#f7f8f5")
      .showNavInfo(false)
      .width(el.current.clientWidth).height(600)
      .nodeLabel((n: N) => `<div style="font:12px Inter, sans-serif;background:#fff;color:#0d3a2b;padding:4px 8px;border:1px solid #e5e7e1;border-radius:8px">${NAME[n.type]?.replace(/s$/, "") ?? n.type} · ${n.title}</div>`)
      .linkOpacity(0.22)
      .linkWidth(0)
      .enableNodeDrag(false)
      .cooldownTicks(160)
      .d3VelocityDecay(0.35);
    g.d3Force("charge").strength(-34);
    g.d3Force("link").distance((l: L) => (l.name === "answers" ? 46 : l.name === "said in" ? 22 : 30));
    fg.current = g;
    const resize = () => el.current && g.width(el.current.clientWidth);
    window.addEventListener("resize", resize);
    // Once the layout settles, frame it and turn slowly until someone touches it or walks a question.
    let a = 0, r = 0, y = 0, framed = false;
    const stop = () => { spin.current = false; };
    el.current.addEventListener("pointerdown", stop);
    el.current.addEventListener("wheel", stop);
    g.onEngineStop(() => {
      if (framed) return;
      framed = true;
      g.zoomToFit(700, -40);
      setTimeout(() => { const c = g.cameraPosition(); r = Math.hypot(c.x, c.z) * 0.72; y = c.y + 40; a = Math.atan2(c.x, c.z); }, 750);
    });
    const tick = setInterval(() => {
      if (!spin.current || !r) return;
      a += 0.003;
      g.cameraPosition({ x: r * Math.sin(a), z: r * Math.cos(a), y });
    }, 30);
    return () => { clearInterval(tick); window.removeEventListener("resize", resize); g._destructor?.(); fg.current = null; };
  }, []);

  useEffect(() => {
    const g = fg.current;
    if (!g || !shown) return;
    g.graphData(shown);
  }, [shown]);

  /** Open the letter a point belongs to, at its line. A letter reached by a walk opens at the line the walk went through. */
  const read = (n: N) => {
    if (!data) return;
    const by = new Map(data.nodes.map((x) => [x.id, x]));
    const saidIn = data.links.filter((l) => l.name === "said in");
    if (n.type === "Document") {
      const via = saidIn.map((l) => by.get(id(l.source))!).find((s, i) => id(saidIn[i].target) === n.id && result?.nodes.has(s.id));
      return openDoc({ doc: n.obj, key: via?.id, follow: open });
    }
    const l = saidIn.find((x) => id(x.source) === n.id);
    const doc = l && by.get(id(l.target));
    if (doc) openDoc({ doc: doc.obj, key: n.id, follow: open });
  };

  // Styling depends on the question being walked and on hover.
  useEffect(() => {
    const g = fg.current;
    if (!g) return;
    const lit = result?.nodes;
    const near = new Set<string>();
    if (hover && shown) shown.links.forEach((l) => { const a = id(l.source), b = id(l.target); if (a === hover.id) near.add(b); if (b === hover.id) near.add(a); });
    const on = (n: N) => (lit ? lit.has(n.id) : hover ? n.id === hover.id || near.has(n.id) : true);
    g.nodeVal((n: N) => RADIUS[n.type] ** 2 * (n.type === "ReportedValue" ? Math.min(2.2, 0.6 + Math.sqrt(n.size) / 8) : 1) * (n.state === "departed" ? 2.4 : 1))
      .nodeRelSize(1.2)
      .nodeResolution(14)
      .nodeColor((n: N) => (on(n) ? (n.state === "departed" ? "#c03a2b" : COLOR[n.type]) : "#dfe3dc"))
      .nodeOpacity(0.95)
      .nodeThreeObjectExtend(true)
      .nodeThreeObject((n: N) => {
        if (!LABELLED.has(n.type) && !(lit && lit.has(n.id) && n.type === "Manager")) return null;
        if (lit && !lit.has(n.id)) return null;
        const s = new SpriteText(n.type === "ReportedValue" ? "" : n.title.length > 34 ? n.title.slice(0, 33) + "…" : n.title);
        s.color = on(n) ? (n.state === "departed" ? "#c03a2b" : "#0d3a2b") : "#c6ccc4";
        s.fontFace = "Inter Variable, Inter, sans-serif";
        s.textHeight = lit ? labelSize.current : n.type === "Fund" ? 6 : 5;
        s.fontWeight = n.type === "Fund" ? "600" : "400";
        s.backgroundColor = on(n) ? "rgba(255,255,255,0.78)" : false as any;
        s.padding = 1.2;
        s.borderRadius = 2;
        (s as any).position.y = RADIUS[n.type] * 1.6 + 4;
        return s;
      })
      .linkColor((l: L) => (result ? (result.links.has(l) ? "#0d3a2b" : "#e6e9e3") : hover && (id(l.source) === hover.id || id(l.target) === hover.id) ? "#0d3a2b" : "#b9c0b8"))
      .linkWidth((l: L) => (result?.links.has(l) ? 2 : 0))
      .linkDirectionalParticles((l: L) => (result?.links.has(l) ? 3 : 0))
      .linkDirectionalParticleWidth(2.2)
      .linkDirectionalParticleSpeed(0.008)
      .linkDirectionalParticleColor(() => "#7ccf3a")
      .onNodeHover((n: N | null) => { if (el.current) el.current.style.cursor = n ? "pointer" : "grab"; setHover(n); })
      .onNodeClick((n: N) => {
        const dist = 90, r = 1 + dist / Math.hypot(n.x ?? 1, n.y ?? 1, n.z ?? 1);
        g.cameraPosition({ x: (n.x ?? 0) * r, y: (n.y ?? 0) * r, z: (n.z ?? 0) * r }, n, 900);
        if (n.type === "Trait") return;
        if (n.type === "Document" || n.type === "Statement" || n.type === "PersonMention") return read(n);
        const type = n.type === "ReportedValue" ? "Fund" : n.type;
        open({ type, id: n.obj, title: n.title });
      });
  }, [result, hover, shown, open, tick]);

  /** Bring the walked nodes into view: look at their centre from outside the cloud, far enough to hold them all. */
  const frame = (ids: Set<string>) => {
    const g = fg.current;
    if (!g || !shown) return;
    const pts = shown.nodes.filter((n) => ids.has(n.id) && n.x != null);
    if (!pts.length) return;
    const c = pts.reduce((a, n) => ({ x: a.x + n.x! / pts.length, y: a.y + n.y! / pts.length, z: a.z + n.z! / pts.length }), { x: 0, y: 0, z: 0 });
    const rad = Math.max(70, ...pts.map((n) => Math.hypot(n.x! - c.x, n.y! - c.y, n.z! - c.z)));
    const len = Math.hypot(c.x, c.y, c.z) || 1;
    const dist = rad * 2.1 + 60;
    labelSize.current = Math.min(16, Math.max(5, rad * 0.07));
    setTick((t) => t + 1);
    g.cameraPosition({ x: c.x + (c.x / len) * dist, y: c.y + (c.y / len) * dist, z: c.z + (c.z / len) * dist }, c, 1400);
  };

  const ask = (w: Walk) => {
    if (!data) return;
    if (active === w.key) { setActive(null); setResult(null); fg.current?.zoomToFit(900, 40); return; }
    setHidden(new Set());
    spin.current = false;
    const r = filterYes(data, w.run(data), w.key);
    setActive(w.key);
    setResult(r);
    setTimeout(() => frame(r.nodes), 60);
  };

  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    data?.nodes.forEach((n) => (c[n.type] = (c[n.type] ?? 0) + 1));
    return c;
  }, [data]);
  const w = WALKS.find((x) => x.key === active);
  const funds = result?.answer.filter((n) => n.type === "Fund") ?? [];
  // The lines the walk rests on: each lit statement or mention, with its letter.
  const proof = useMemo(() => {
    if (!data || !result) return [];
    const by = new Map(data.nodes.map((n) => [n.id, n]));
    return data.nodes.filter((n) => result.nodes.has(n.id) && (n.type === "Statement" || n.type === "PersonMention") && n.quote).map((n) => {
      const l = data.links.find((x) => id(x.source) === n.id && x.name === "said in");
      return { n, doc: l ? by.get(id(l.target))?.title : "" };
    });
  }, [data, result]);

  return (
    <div className="grid h-[600px] grid-cols-[minmax(0,1fr)_320px]">
      <div className="relative overflow-hidden border-r border-line">
        <div ref={el} className="h-[600px] w-full overflow-hidden" />
        {!data && <div className="absolute inset-0 grid place-items-center text-[13px] text-muted">Drawing the portfolio…</div>}
        <div className="pointer-events-none absolute left-4 top-3 text-[11.5px] text-muted">Drag to turn · scroll to zoom · click a letter or statement to read it, anything else to follow it below</div>
        <div className="absolute bottom-3 left-4 flex flex-wrap gap-1.5">
          {Object.keys(COLOR).filter((t) => counts[t]).map((t) => (
            <button key={t} onClick={() => setHidden((h) => { const x = new Set(h); x.has(t) ? x.delete(t) : x.add(t); return x; })}
              className={cls("flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11.5px] backdrop-blur", hidden.has(t) ? "border-line bg-white/60 text-faint line-through" : "border-line bg-white/85 text-body")}>
              <span className="h-2 w-2 rounded-full" style={{ background: COLOR[t] }} />{NAME[t]} <span className="num text-faint">{counts[t]}</span>
            </button>
          ))}
        </div>
      </div>
      <div className="overflow-y-auto p-5">
        <div className="text-[11px] font-medium uppercase tracking-[0.1em] text-faint">Walk a question</div>
        <p className="mt-1 text-[12.5px] leading-relaxed text-muted">Each question is answered by following links. Pick one to see the path light up and the answer it reaches.</p>
        <div className="mt-3 space-y-1.5">
          {WALKS.map((x) => (
            <button key={x.key} onClick={() => ask(x)}
              className={cls("block w-full rounded-lg border px-3 py-2 text-left text-[13px] transition-colors", active === x.key ? "border-ink bg-ink text-white" : "border-line bg-white hover:border-ink-2")}>
              {x.q}
            </button>
          ))}
        </div>
        {w && result && (
          <div className="mt-4 rise">
            <div className="text-[11px] font-medium uppercase tracking-[0.08em] text-faint">The path</div>
            <div className="mt-1 text-[12.5px] leading-relaxed text-body">{w.how}</div>
            <div className="mt-3 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">Reaches {funds.length} fund{funds.length === 1 ? "" : "s"}</div>
            <div className="mt-1 space-y-1">
              {funds.map((f) => (
                <button key={f.id} onClick={() => open({ type: "Fund", id: f.obj, title: f.title })} className="block text-left text-[13px] font-medium text-ink hover:underline">{f.title}</button>
              ))}
              {!funds.length && <div className="text-[12.5px] text-muted">None in these documents.</div>}
            </div>
            {proof.length > 0 && (
              <>
                <div className="mt-4 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">The lines it rests on</div>
                <div className="mt-1 space-y-2">
                  {proof.slice(0, 6).map(({ n, doc }) => (
                    <button key={n.id} onClick={() => read(n)} title="Read it in the document" className="group block w-full border-l-2 border-tan pl-2.5 text-left hover:border-ink-2">
                      <div className="text-[12.5px] italic leading-snug text-body">“{n.quote}”</div>
                      <div className="mt-0.5 text-[11px] text-faint group-hover:text-ink-2 group-hover:underline">{doc}{n.page ? `, p. ${n.page}` : ""} →</div>
                    </button>
                  ))}
                </div>
              </>
            )}
            <div className="mt-3 text-[11.5px] text-faint">Click a line to read it in its letter, or a fund to follow it below.</div>
          </div>
        )}
        {!w && hover && <div className="mt-4 text-[12.5px] text-muted">{NAME[hover.type]?.replace(/s$/, "")} · <span className="text-ink">{hover.title}</span></div>}
      </div>
    </div>
  );
}
