import { type ReactNode, createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { useLocation } from "react-router-dom";
import { ChevronLeft, ChevronRight, ExternalLink, FileText, X } from "lucide-react";
import { api, cls, useApi } from "./lib";
import { Badge, Loading, PublicTag } from "./ui";

type Ref = { type: string; id: number; title: string; state?: string };
type Passage = Ref & { key: string; quote: string; page: number | null; row: number | null };
type Mark = { key: string; quote: string; boxes?: number[][]; span?: [number, number] | null };

/** What to open: a document, and optionally the line to land on, named by the object that rests on it or by its words. */
export type DocTarget = { doc: number; key?: string; page?: number | null; quote?: string; follow?: (r: Ref) => void };
type Api = { openDoc: (t: DocTarget) => void; openRef: (r: { type: string; id: number }, follow?: DocTarget["follow"]) => void };

const Ctx = createContext<Api>({ openDoc: () => {}, openRef: () => {} });
export const useDocView = () => useContext(Ctx);

const GROUPS: [string, string][] = [["PersonMention", "People"], ["Statement", "Statements"], ["ReportedValue", "Reported values"]];
const human = (s: string) => s.replace(/_/g, " ");

/** Any page can open a document over itself, at the line in question, and close it to be back where it was. */
export function DocViewProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<DocTarget | null>(null);
  const { pathname } = useLocation();
  useEffect(() => setTarget(null), [pathname]);
  const value = useMemo<Api>(() => ({
    openDoc: setTarget,
    openRef: (r, follow) => {
      if (r.type === "Document") return setTarget({ doc: r.id, follow });
      api<any>(`/objects/${r.type}/${r.id}`).then((o) => {
        const d = (o.links["said in"] ?? o.links["reported in"])?.[0];
        if (d) setTarget({ doc: d.id, key: `${r.type}:${r.id}`, follow });
      }).catch(() => {});
    },
  }), []);
  return (
    <Ctx.Provider value={value}>
      {children}
      {target && <DocView key={`${target.doc}|${target.key ?? ""}|${target.quote ?? ""}`} target={target} onClose={() => setTarget(null)} />}
    </Ctx.Provider>
  );
}

function DocView({ target, onClose }: { target: DocTarget; onClose: () => void }) {
  const { data: d, error } = useApi<any>(`/documents/${target.doc}/view`);
  const passages: Passage[] = d?.passages ?? [];
  const [picked, setPicked] = useState<number | null>(null); // index into passages
  const [turned, setTurned] = useState<number | null>(null); // a page the reader turned to, which leaves the passage behind
  const start = target.key ? passages.findIndex((p) => p.key === target.key) : -1;
  const at = picked ?? (start >= 0 ? start : null);
  const sel = at != null ? passages[at] : null;
  const searching = !!target.quote && picked == null;
  const page = turned ?? (sel ? sel.page : target.page) ?? 1;
  const choose = useCallback((i: number) => { setPicked(i); setTurned(null); }, []);

  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-forest/25 backdrop-blur-[1px]" onClick={onClose}>
      <aside role="dialog" aria-label="Document" className="slide flex h-full w-[min(1120px,94vw)] flex-col border-l border-line bg-card text-body shadow-2xl" onClick={(e) => e.stopPropagation()}>
        <header className="flex shrink-0 items-center gap-4 border-b border-line px-5 py-3">
          <FileText size={17} className="shrink-0 text-ink-2" />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2"><span className="truncate text-[14px] font-semibold text-ink">{d?.name ?? "Opening…"}</span>{d?.public && <PublicTag />}</div>
            {d && <div className="text-[11.5px] text-muted">{[human(d.doc_type ?? ""), d.as_of, d.status === "superseded" && "replaced by a newer version"].filter(Boolean).join(" · ")}</div>}
          </div>
          {d && d.pages > 1 && (
            <div className="flex shrink-0 items-center gap-1 text-[12.5px]">
              <button aria-label="Previous page" disabled={page <= 1} onClick={() => setTurned(page - 1)} className="rounded-md border border-line p-1 hover:bg-paper disabled:opacity-30"><ChevronLeft size={15} /></button>
              <span className="num w-20 text-center text-muted">Page {page} of {d.pages}</span>
              <button aria-label="Next page" disabled={page >= d.pages} onClick={() => setTurned(page + 1)} className="rounded-md border border-line p-1 hover:bg-paper disabled:opacity-30"><ChevronRight size={15} /></button>
            </div>
          )}
          {d?.kind === "pages" && (
            <a href={`/api/documents/${d.id}/original.pdf#page=${page}`} target="_blank" rel="noreferrer" className="inline-flex shrink-0 items-center gap-1 text-[12.5px] font-medium text-ink-2 hover:underline">Original PDF <ExternalLink size={12} /></a>
          )}
          <button aria-label="Close" onClick={onClose} className="shrink-0 rounded-md p-1 text-muted hover:bg-paper"><X size={18} /></button>
        </header>
        {!d ? <Loading error={error} /> : (
          <div className="grid min-h-0 flex-1 grid-cols-[310px_minmax(0,1fr)]">
            <PassageList passages={passages} at={at} choose={choose} follow={target.follow && ((r) => { onClose(); target.follow!(r); })} />
            <PageView key={page} doc={d} page={page} passages={passages} active={searching ? "search" : sel?.key} activeQuote={searching ? target.quote : sel?.quote}
              quote={target.quote && page === (target.page ?? 1) ? target.quote : undefined} choose={choose} />
          </div>
        )}
      </aside>
    </div>
  );
}

function PassageList({ passages, at, choose, follow }: { passages: Passage[]; at: number | null; choose: (i: number) => void; follow?: (r: Ref) => void }) {
  const on = useRef<HTMLDivElement>(null);
  useEffect(() => { on.current?.scrollIntoView({ block: "nearest" }); }, [at]);
  return (
    <div className="overflow-y-auto border-r border-line bg-paper/50 pb-6">
      <div className="px-4 pb-1 pt-4 text-[12px] leading-snug text-muted">{passages.length ? "What was read from this document. Click one to see its line on the page." : "Nothing in the ontology rests on this document."}</div>
      {GROUPS.map(([type, title]) => {
        const rows = passages.map((p, i) => ({ p, i })).filter((x) => x.p.type === type);
        if (!rows.length) return null;
        return (
          <div key={type}>
            <div className="px-4 pb-1 pt-3 text-[11px] font-medium uppercase tracking-[0.08em] text-faint">{title} · {rows.length}</div>
            {rows.map(({ p, i }) => (
              <div key={i} ref={i === at ? on : undefined} className={cls("border-l-[3px]", i === at ? "border-ink-2 bg-card" : "border-transparent hover:bg-card/70")}>
                <button onClick={() => choose(i)} className="block w-full px-3.5 py-2 text-left">
                  <div className="flex items-start gap-2 text-[12.5px]">
                    <span className={cls("min-w-0 flex-1 break-words leading-snug", i === at ? "font-medium text-ink" : "text-body")}>{human(p.title)}</span>
                    <span className="num shrink-0 text-[11px] text-faint">{p.row ? `row ${p.row}` : p.page ? `p. ${p.page}` : ""}</span>
                  </div>
                  {i === at && <div className="mt-1 text-[12px] italic leading-snug text-muted">“{p.quote}”</div>}
                  {p.state === "held" && <div className="mt-1"><Badge tone="warn">held for a person</Badge></div>}
                </button>
                {i === at && follow && <button onClick={() => follow(p)} className="px-3.5 pb-2.5 text-[12px] font-medium text-ink-2 hover:underline">Follow its links →</button>}
              </div>
            ))}
          </div>
        );
      })}
    </div>
  );
}

const SOFT = "bg-[#ffdd33]/25 hover:bg-[#ffdd33]/45";
const STRONG = "bg-[#ffdd33]/45 ring-2 ring-[#c79a3a]";

function PageView({ doc, page, passages, active, activeQuote, quote, choose }: {
  doc: any; page: number; passages: Passage[]; active?: string; activeQuote?: string; quote?: string; choose: (i: number) => void;
}) {
  const { data, error } = useApi<{ text: string | null; marks: Mark[] }>(`/documents/${doc.id}/pages/${page}${quote ? `?quote=${encodeURIComponent(quote)}` : ""}`);
  const [drawn, setDrawn] = useState(false);
  const [broken, setBroken] = useState(false);
  const here = useRef<HTMLElement | null>(null);
  const isOn = (m: Mark) => m.key === active && m.quote === activeQuote;
  const current = data?.marks.find(isOn);
  const placed = !!(current?.boxes?.length || current?.span);
  const ready = !!data && (doc.kind === "text" || drawn);
  useEffect(() => {
    if (ready) here.current?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [ready, active, activeQuote]);
  const pick = (m: Mark) => { const i = passages.findIndex((p) => p.key === m.key && p.quote === m.quote); if (i >= 0) choose(i); };

  // Several objects can rest on one line: draw it once, with the chosen one on top.
  const others = useMemo(() => {
    const seen = new Set<string>();
    return (data?.marks ?? []).filter((m) => {
      const k = JSON.stringify(m.boxes ?? m.span);
      return (m.boxes?.length || m.span) && !seen.has(k) && !!seen.add(k);
    });
  }, [data]);

  return (
    <div className="overflow-auto bg-[#eceee9] p-6">
      {current && !placed && (
        <div className="mx-auto mb-3 max-w-[760px] rounded-lg border border-warn/25 bg-warn-soft px-3 py-2 text-[12.5px] text-warn">
          {doc.text_layer ? "This is the right page, but the line could not be placed on it. " : "This page is a scan with no text layer, so the line can't be marked on it. "}
          Look for: “{current.quote}”
        </div>
      )}
      {error && <div className="mx-auto mb-3 max-w-[760px] text-[12.5px] text-down">The marks for this page could not be loaded: {error}</div>}
      {doc.kind === "pages" ? (
        <div className="relative mx-auto max-w-[760px] bg-white shadow-[0_2px_16px_rgba(15,35,25,.12)]">
          {!drawn && <div className="grid h-[600px] place-items-center text-[13px] text-muted">{broken ? "This page could not be drawn." : "Drawing the page…"}</div>}
          <img src={`/api/documents/${doc.id}/pages/${page}/image.png`} onLoad={() => setDrawn(true)} onError={() => setBroken(true)} className={cls("w-full", drawn ? "block" : "hidden")} alt={`Page ${page} of ${doc.name}`} />
          {drawn && others.flatMap((m, i) => m.boxes!.map((b, j) => <Box key={`${i}-${j}`} b={b} className={cls("cursor-pointer", SOFT)} onClick={() => pick(m)} title={passages.find((p) => p.key === m.key)?.title} />))}
          {drawn && current?.boxes?.map((b, j) => <Box key={`on-${j}`} b={b} className={cls("pointer-events-none", STRONG)} at={j === 0 ? here : undefined} />)}
        </div>
      ) : (
        <pre className="mx-auto max-w-[760px] whitespace-pre-wrap break-words bg-white p-8 font-sans text-[13.5px] leading-[1.75] text-ink shadow-[0_2px_16px_rgba(15,35,25,.12)]">
          {data ? marked(data.text ?? "", others, current, pick, here) : "Opening…"}
        </pre>
      )}
    </div>
  );
}

function Box({ b: [x0, y0, x1, y1], className, onClick, title, at }: { b: number[]; className: string; onClick?: () => void; title?: string; at?: React.RefObject<HTMLElement | null> }) {
  const pad = 0.003;
  return <div ref={at as any} onClick={onClick} title={title} className={cls("absolute rounded-[2px] mix-blend-multiply transition-colors", className)}
    style={{ left: `${(x0 - pad) * 100}%`, top: `${(y0 - pad / 2) * 100}%`, width: `${(x1 - x0 + 2 * pad) * 100}%`, height: `${(y1 - y0 + pad) * 100}%` }} />;
}

/** Plain text cut at every mark's edges, so marks that overlap still leave each character printed once. */
function marked(text: string, marks: Mark[], current: Mark | undefined, pick: (m: Mark) => void, here: React.RefObject<HTMLElement | null>) {
  const spans = marks.filter((m) => m.span);
  const cur = current?.span;
  const cuts = [...new Set([0, text.length, ...spans.flatMap((m) => m.span!), ...(cur ?? [])])].sort((a, b) => a - b);
  return cuts.slice(0, -1).map((a, i) => {
    const t = text.slice(a, cuts[i + 1]);
    const on = !!cur && a >= cur[0] && a < cur[1];
    const m = spans.find((x) => a >= x.span![0] && a < x.span![1]);
    if (!on && !m) return <span key={a}>{t}</span>;
    return <mark key={a} ref={on && a === cur![0] ? (here as any) : undefined} onClick={() => !on && m && pick(m)}
      className={cls("rounded-[2px] text-ink", on ? "bg-[#ffdd33]/60 shadow-[0_2px_0_#c79a3a]" : cls("cursor-pointer", SOFT))}>{t}</mark>;
  });
}
