import { useEffect, useMemo, useState } from "react";
import { Pause, Play } from "lucide-react";
import { useDocView } from "../docview";
import { api, cls } from "../lib";

type Ref = { type: string; id: number; title: string; state?: string };

const STEP_MS = 2600;
const STAGES = [
  { k: "doc", n: "1", t: "A letter arrives", s: "One version of one file, kept with its pages" },
  { k: "read", n: "2", t: "Read and checked", s: "Each item rests on a quoted line that the checks find on its page" },
  { k: "link", n: "3", t: "Linked to what it is about", s: "The person, the fund, the firm that runs it" },
  { k: "traits", n: "4", t: "Answers the set of questions", s: "The same traits for every manager, letter by letter" },
  { k: "decide", n: "5", t: "A person decides", s: "Alerts raise it; only logged actions change it" },
];

const human = (s: string) => s.replace(/_/g, " ");
const EVENT_TONE: Record<string, string> = { departed: "bg-down-soft text-down", promoted: "bg-llm-soft text-llm", joined: "bg-llm-soft text-llm", none: "bg-gold-soft text-gold" };

/** One letter's journey through the ontology, played step by step, on real objects. */
export default function OntologyFlow({ people, traits, open }: { people: any[]; traits: any[]; open: (r: Ref) => void }) {
  const { openRef } = useDocView();
  const examples = useMemo(() => people.filter((p) => p.fund_id), [people]);
  const [ex, setEx] = useState(0);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(true);
  const [d, setD] = useState<any>(null);
  const p = examples[ex];

  useEffect(() => {
    if (!p) return;
    let live = true;
    setD(null);
    (async () => {
      const m = await api<any>(`/objects/PersonMention/${p.mention_id}`);
      const docRef = m.links["said in"]?.[0];
      const [doc, fund] = await Promise.all([api<any>(`/objects/Document/${docRef.id}`), api<any>(`/objects/Fund/${p.fund_id}`)]);
      if (live) setD({ m, doc, fund, docRef });
    })().catch(() => {});
    return () => { live = false; };
  }, [p?.mention_id]);

  useEffect(() => {
    if (!playing || !d) return;
    const t = setInterval(() => setStep((s) => (s + 1) % (STAGES.length + 1)), STEP_MS);
    return () => clearInterval(t);
  }, [playing, d]);

  const alertOn = useMemo(() => Object.fromEntries(traits.map((t) => [t.label, t.raises_alert_on as string[]])), [traits]);
  const answers = (d?.doc.links.statements ?? []).map((r: Ref) => {
    const m = r.title.match(/^(.*?): (.*?)(?: \((.*)\))?$/);
    const label = m?.[1] ?? r.title, ans = m?.[2] ?? "";
    return { r, label, ans, alert: (alertOn[label] ?? []).includes(ans), held: r.state === "held" };
  }).filter((a: any) => a.ans !== "not_mentioned" || a.held);
  const alerts = answers.filter((a: any) => a.alert);
  const manager = d?.fund.links["run by"]?.[0];
  const checks = d ? Object.entries(d.m.properties.checks ?? {}) : [];
  const on = (i: number) => step > i; // stage i is revealed once the play head has passed it
  const now = (i: number) => step === i + 1;

  if (!examples.length) return null;
  return (
    <div>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-3">
        <span className="text-[12px] text-muted">Follow</span>
        {examples.map((x, i) => (
          <button key={x.mention_id} onClick={() => { setEx(i); setStep(0); setPlaying(true); }}
            className={cls("rounded-full border px-2.5 py-1 text-[12px]", i === ex ? "border-ink bg-ink text-white" : "border-line bg-white text-body hover:border-ink-2")}>
            {x.person} · {x.event !== "none" ? x.event : human(x.relation)}
          </button>
        ))}
        <div className="ml-auto flex items-center gap-2">
          <div className="flex gap-1">
            {STAGES.map((s, i) => (
              <button key={s.k} onClick={() => { setStep(i + 1); setPlaying(false); }} title={s.t}
                className={cls("h-1.5 w-6 rounded-full transition-colors", on(i) ? "bg-ink-2" : "bg-line")} />
            ))}
          </div>
          <button onClick={() => { if (!playing && step >= STAGES.length) setStep(0); setPlaying(!playing); }}
            className="grid h-7 w-7 place-items-center rounded-full border border-line bg-white text-ink hover:border-ink-2" aria-label={playing ? "Pause" : "Play"}>
            {playing ? <Pause size={13} /> : <Play size={13} />}
          </button>
        </div>
      </div>

      <div className="relative grid grid-cols-5 gap-0 bg-paper/50 px-3 py-5">
        {/* the line the letter travels along, with a pulse at the play head */}
        <div className="pointer-events-none absolute left-[10%] right-[10%] top-[44px] h-px bg-line" />
        <div className="pointer-events-none absolute left-[10%] top-[43px] h-[3px] rounded-full bg-ink-2 transition-all duration-700 ease-out"
          style={{ width: `${Math.max(0, Math.min(step - 1, 4)) * 20}%` }} />
        {STAGES.map((s, i) => (
          <div key={s.k} className="relative flex flex-col items-center px-2">
            <div className={cls("z-10 grid h-8 w-8 place-items-center rounded-full border text-[12.5px] font-semibold transition-all duration-500",
              now(i) ? "scale-110 border-ink bg-ink text-white shadow-[0_0_0_6px_rgba(212,247,161,.6)]" : on(i) ? "border-ink-2 bg-white text-ink" : "border-line bg-white text-faint")}>{s.n}</div>
            <div className={cls("mt-2 text-center text-[13px] font-semibold transition-colors", on(i) ? "text-ink" : "text-faint")}>{s.t}</div>
            <div className="mt-0.5 min-h-[30px] text-center text-[11.5px] leading-snug text-muted">{s.s}</div>
            <div className={cls("mt-3 w-full transition-all duration-500", on(i) ? "translate-y-0 opacity-100" : "translate-y-2 opacity-25")}>
              {d && stage(s.k)}
            </div>
          </div>
        ))}
      </div>
    </div>
  );

  function stage(k: string) {
    const box = "rounded-xl border border-line bg-white p-3 text-[12.5px] shadow-[0_1px_2px_rgba(13,58,43,.05)]";
    if (k === "doc") return (
      <button onClick={() => openRef({ type: "PersonMention", id: p.mention_id }, open)} title="Read the letter at this line" className={cls(box, "block w-full text-left hover:border-ink-2")}>
        <div className="truncate font-medium text-ink">{d.doc.title}</div>
        <div className="text-[11.5px] text-muted">{human(d.doc.properties.doc_type ?? "")} · {d.doc.properties.as_of_date?.slice(0, 7)} · {d.doc.properties.page_count} p.</div>
        {/* a page, with the line that matters marked */}
        <div className="mt-2.5 space-y-1.5 rounded-md border border-line/80 bg-paper/60 p-2.5">
          {[90, 76, 84].map((w, i) => <div key={i} className="h-1.5 rounded-full bg-line" style={{ width: `${w}%` }} />)}
          <div className={cls("rounded-sm px-1 py-0.5 text-[10.5px] italic leading-snug transition-colors duration-700", step >= 2 ? "bg-lime/70 text-ink" : "bg-transparent text-muted")}>
            {d.m.properties.quote}
          </div>
          {[82, 64].map((w, i) => <div key={i} className="h-1.5 rounded-full bg-line" style={{ width: `${w}%` }} />)}
        </div>
      </button>
    );
    if (k === "read") return (
      <div className={box}>
        <div className="flex flex-wrap gap-1 text-[11px]">
          <span className="rounded-md bg-paper px-1.5 py-0.5">{d.doc.links.statements?.length ?? 0} statements</span>
          <span className="rounded-md bg-paper px-1.5 py-0.5">{d.doc.links.values?.length ?? 0} value{(d.doc.links.values?.length ?? 0) === 1 ? "" : "s"}</span>
          <span className="rounded-md bg-paper px-1.5 py-0.5">a person mention</span>
        </div>
        <blockquote className="mt-2 border-l-2 border-tan pl-2 text-[12px] italic leading-snug text-body">“{d.m.properties.quote}”</blockquote>
        <div className="mt-2 space-y-0.5">
          {checks.map(([c, v]: any) => (
            <div key={c} className={cls("flex items-center gap-1.5 text-[11.5px]", v?.ok ? "text-up" : "text-down")}>
              <span>{v?.ok ? "✓" : "✕"}</span>{human(c)}
            </div>
          ))}
        </div>
      </div>
    );
    if (k === "link") return (
      <div className={cls(box, "space-y-1.5")}>
        <button onClick={() => open({ type: "Person", id: d.m.links.person[0].id, title: p.person })} className="flex w-full items-center gap-2 text-left">
          <span className="h-2.5 w-2.5 rounded-full bg-[#8a5a2b]" /><b className="text-ink">{p.person}</b>
          <span className={cls("ml-auto rounded px-1.5 py-0.5 text-[10.5px] font-medium", EVENT_TONE[p.event] ?? EVENT_TONE.none)}>{p.event !== "none" ? p.event : "key person"}</span>
        </button>
        <div className="pl-[18px] text-[11px] text-muted">{p.role} · {human(p.relation)} of</div>
        <button onClick={() => open({ type: "Fund", id: p.fund_id, title: p.fund })} className="flex w-full items-center gap-2 text-left">
          <span className="h-2.5 w-2.5 rounded-full bg-forest" /><span className="font-medium text-ink">{p.fund}</span>
        </button>
        {manager && <><div className="pl-[18px] text-[11px] text-muted">run by</div>
          <button onClick={() => open(manager)} className="flex w-full items-center gap-2 text-left">
            <span className="h-2.5 w-2.5 rounded-full bg-[#155e45]" /><span className="text-ink">{manager.title}</span>
          </button></>}
      </div>
    );
    if (k === "traits") return (
      <div className={box}>
        <div className="flex flex-wrap gap-1">
          {answers.slice(0, 9).map((a: any) => (
            <button key={a.r.id} onClick={() => open(a.r)} title={a.r.title}
              className={cls("rounded-md border px-1.5 py-0.5 text-left text-[11px]", a.held ? "border-warn/40 bg-warn-soft text-warn" : a.alert ? "border-down/25 bg-down-soft text-down" : "border-line bg-paper text-body")}>
              {a.label}: <b className="font-medium">{human(a.ans)}</b>
            </button>
          ))}
        </div>
        <div className="mt-2 text-[11px] text-muted">Red answers raise an alert; amber is held for a person.</div>
      </div>
    );
    return (
      <div className={box}>
        {alerts.length ? alerts.slice(0, 3).map((a: any) => (
          <div key={a.r.id} className="mb-1.5 flex items-start gap-1.5 text-[12px]"><span className="mt-1 h-2 w-2 shrink-0 rounded-full bg-down" /><span><b className="text-ink">{a.label}</b> at {p.fund}</span></div>
        )) : <div className="text-[12px] text-muted">No alert from this letter.</div>}
        <div className="mt-2 flex flex-wrap gap-1">
          {["accept", "correct", "reject", "flag"].map((x) => <span key={x} className="rounded-md border border-line px-1.5 py-0.5 text-[11px] text-warn">{x}</span>)}
        </div>
        <div className="mt-2 text-[11px] leading-snug text-muted">Each action is declared, offered only when it applies, and logged with who, when, before and after.</div>
      </div>
    );
  }
}
