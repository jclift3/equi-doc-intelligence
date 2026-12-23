import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileText, Landmark, MessageSquareText, Search } from "lucide-react";
import { useDocView } from "./docview";
import { api, cls } from "./lib";

/** Escape a document snippet, then highlight the words the search matched ([[...]]). */
export function snippetHtml(s: string) {
  const esc = (s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return esc.replace(/\[\[(.+?)\]\]/g, '<mark class="rounded bg-lime px-0.5 text-ink">$1</mark>');
}

type Item = { kind: "ask" | "fund" | "doc"; label: string; sub?: string; html?: string; by?: string[]; go: () => void };

/** How a passage was found: its words, its meaning, or both. */
export function MatchTag({ by }: { by?: string[] }) {
  if (!by?.length) return null;
  const both = by.length > 1;
  return <span className={cls("shrink-0 rounded px-1.5 py-px text-[10px] font-medium", both ? "bg-lime text-ink" : by[0] === "meaning" ? "bg-llm-soft text-llm" : "bg-paper text-muted")}
    title={both ? "Matched on the words and on the meaning" : by[0] === "meaning" ? "Matched on meaning; the words differ" : "Matched on the words"}>{both ? "words + meaning" : by[0] === "meaning" ? "meaning" : "words"}</span>;
}

/** One search box for everything: funds by name, documents by their text, or ask the question. ⌘K / Ctrl-K. */
export function SearchPalette() {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [res, setRes] = useState<any>(null);
  const [i, setI] = useState(0);
  const nav = useNavigate();
  const { openDoc } = useDocView();
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setOpen((o) => !o); }
      if (e.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  useEffect(() => { if (open) { setTimeout(() => input.current?.focus(), 0); } else { setQ(""); setRes(null); } }, [open]);
  useEffect(() => {
    if (!q.trim()) { setRes(null); return; }
    const t = setTimeout(() => api(`/search?q=${encodeURIComponent(q)}&limit=6`).then(setRes).catch(() => setRes(null)), 150);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => setI(0), [res]);

  const close = (f: () => void) => () => { setOpen(false); f(); };
  const items: Item[] = q.trim() ? [
    { kind: "ask", label: q.trim(), sub: "Ask this", go: close(() => nav(`/ask?q=${encodeURIComponent(q.trim())}`)) },
    ...(res?.funds ?? []).map((f: any) => ({ kind: "fund" as const, label: f.fund, sub: `${f.values} values · latest ${f.last_period}`,
      go: close(() => nav(`/data?fund=${encodeURIComponent(f.fund)}`)) })),
    ...(res?.documents ?? []).map((d: any) => ({ kind: "doc" as const, label: d.document, sub: d.page ? `page ${d.page}` : undefined,
      html: snippetHtml(d.snippet), by: d.matched_by, go: close(() => openDoc({ doc: d.document_id, page: d.page, quote: d.snippet.replace(/\[\[|\]\]|…/g, "").trim() })) })),
  ] : [];

  const icon = { ask: MessageSquareText, fund: Landmark, doc: FileText };
  return (
    <>
      <button onClick={() => setOpen(true)}
        className="flex w-[340px] items-center gap-2 rounded-lg border border-line bg-card px-3 py-1.5 text-[13px] text-faint shadow-[0_1px_1px_rgba(13,58,43,.04)] transition hover:border-[#cfd5cc] hover:text-muted">
        <Search size={14} /> <span className="flex-1 text-left">Search funds, documents, or ask…</span><kbd className="rounded border border-line bg-paper px-1.5 font-sans text-[10.5px] text-muted">⌘K</kbd>
      </button>
      {open && (
        <div className="fixed inset-0 z-50 flex items-start justify-center bg-forest/25 pt-[12vh] backdrop-blur-[3px]" onClick={() => setOpen(false)}>
          <div className="slide w-[640px] overflow-hidden rounded-2xl border border-line bg-card text-body shadow-[0_24px_64px_rgba(15,35,25,.25)]" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center gap-3 border-b border-line px-5 py-4">
              <Search size={17} className="text-faint" />
              <input ref={input} autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search funds and documents, or ask a question"
                onKeyDown={(e) => {
                  if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, items.length - 1)); }
                  if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); }
                  if (e.key === "Enter" && items[i]) items[i].go();
                }}
                className="flex-1 bg-transparent text-[16px] outline-none placeholder:text-faint" />
              <kbd className="rounded border border-line px-1.5 text-[10.5px] text-faint">esc</kbd>
            </div>
            <div className="max-h-[60vh] overflow-y-auto p-2">
              {!q.trim() && <div className="px-3 py-6 text-center text-[13px] text-muted">Type a fund name, a phrase from a letter (“duration”, “Japan”), or a question.</div>}
              {items.map((it, j) => {
                const Icon = icon[it.kind];
                const head = j === 0 || items[j - 1].kind !== it.kind;
                return (
                  <div key={j}>
                    {head && <div className="px-3 pb-1 pt-3 text-[11.5px] font-medium text-faint">{{ ask: "Ask", fund: "Funds", doc: "Documents" }[it.kind]}</div>}
                    <button onMouseEnter={() => setI(j)} onClick={it.go}
                      className={cls("flex w-full items-start gap-3 rounded-xl px-3 py-2.5 text-left", j === i ? "bg-[#eef4ee]" : "")}>
                      <Icon size={15} className={cls("mt-0.5 shrink-0", it.kind === "ask" ? "text-gold" : "text-ink")} />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-baseline gap-2"><span className="truncate text-[13.5px] font-medium text-ink">{it.label}</span>{it.sub && <span className="shrink-0 text-[11.5px] text-faint">{it.sub}</span>}<MatchTag by={it.by} /></div>
                        {it.html && <div className="mt-0.5 line-clamp-2 text-[12px] leading-relaxed text-muted" dangerouslySetInnerHTML={{ __html: it.html }} />}
                      </div>
                    </button>
                  </div>
                );
              })}
              {res?.note && <div className="px-3 pt-2 text-[11.5px] text-warn">Keyword search only: no embedding model is loaded.</div>}
              {res && items.length === 1 && <div className="px-3 py-3 text-[12.5px] text-muted">No fund or document matches. Ask it instead.</div>}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
