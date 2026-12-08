import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Check, ChevronDown, ChevronUp, CircleAlert, Copy, Eye, FileUp, FolderOpen, Loader2, Minus, X } from "lucide-react";
import { useApi, cls } from "./lib";

/** Send files to the same pipeline (and the same live feed) as files dropped into the watched Drive folder. */
export async function uploadFiles(files: FileList | File[] | null) {
  if (!files || !files.length) return 0;
  const fd = new FormData();
  [...files].forEach((f) => fd.append("files", f));
  const r = await fetch("/api/upload", { method: "POST", body: fd });
  return r.ok ? (await r.json()).queued : 0;
}

export const useActivity = (every = 1500) => useApi<any>("/activity", every);

export const ago = (iso?: string | null) => {
  if (!iso) return "";
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
  return s < 5 ? "just now" : s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
};

const ACTIVE = ["detected", "queued", "downloading", "reading"];
const STAGE: Record<string, { label: string; tone: string }> = {
  detected: { label: "New", tone: "bg-[#eeece6] text-muted" },
  queued: { label: "Queued", tone: "bg-[#eeece6] text-muted" },
  downloading: { label: "Fetching", tone: "bg-llm-soft text-llm" },
  reading: { label: "Reading", tone: "bg-llm-soft text-llm" },
  done: { label: "Done", tone: "bg-up-soft text-up" },
  review: { label: "Some held for review", tone: "bg-warn-soft text-warn" },
  skipped: { label: "Skipped", tone: "bg-[#eeece6] text-muted" },
  duplicate: { label: "Already read", tone: "bg-[#eeece6] text-muted" },
  unchanged: { label: "Unchanged", tone: "bg-[#eeece6] text-muted" },
  removed: { label: "Removed", tone: "bg-[#eeece6] text-muted" },
  failed: { label: "Failed", tone: "bg-down-soft text-down" },
};

function Icon({ stage }: { stage: string }) {
  const c = "shrink-0";
  if (ACTIVE.includes(stage)) return stage === "reading" || stage === "downloading" ? <Loader2 size={15} className={cls(c, "animate-spin text-llm")} /> : <Minus size={15} className={cls(c, "text-faint")} />;
  if (stage === "done") return <Check size={15} className={cls(c, "text-up")} />;
  if (stage === "review") return <Eye size={15} className={cls(c, "text-warn")} />;
  if (stage === "failed") return <CircleAlert size={15} className={cls(c, "text-down")} />;
  if (stage === "duplicate") return <Copy size={15} className={cls(c, "text-faint")} />;
  if (stage === "removed") return <X size={15} className={cls(c, "text-faint")} />;
  return <Minus size={15} className={cls(c, "text-faint")} />;
}

function outcome(i: any) {
  const s = i.summary;
  if (i.stage === "duplicate") return `Same file as ${s?.same_as}, read once`;
  if (i.stage === "removed") return "Deleted from the folder: its values left the tables";
  if (i.stage === "failed" || i.stage === "skipped") return i.error;
  if (i.stage === "reading") return `${i.step ?? "Starting"}${i.elapsed_ms ? ` · ${Math.round(i.elapsed_ms / 1000)}s` : ""}`;
  if (i.stage === "queued") return "Waiting its turn";
  if (i.stage === "downloading") return "Fetching from Drive";
  if (!s) return "";
  const parts = [];
  const n = (k: number, one: string, many: string) => `${k} ${k === 1 ? one : many}`;
  if (s.values_accepted || s.values_held) parts.push(`${n(s.values_accepted, "value", "values")} checked and kept${s.values_held ? `, ${s.values_held} held for a person` : ""}`);
  if (s.answers_accepted || s.answers_held) parts.push(`${n(s.answers_accepted, "answer", "answers")} to the questions${s.answers_held ? `, ${s.answers_held} held` : ""}`);
  if (!parts.length) parts.push(s.error ? s.error[0].toUpperCase() + s.error.slice(1) : "Read; nothing to extract");
  if (s.funds?.length) parts.push(s.funds.slice(0, 2).join(", ") + (s.funds.length > 2 ? ` +${s.funds.length - 2}` : ""));
  return parts.join(" · ") + (i.seconds ? ` · ${i.seconds}s` : "");
}

export function FeedRow({ i, compact }: { i: any; compact?: boolean }) {
  const st = STAGE[i.stage] ?? STAGE.detected;
  const body = (
    <div className={cls("flex items-start gap-3 rise", compact ? "px-4 py-2.5" : "px-5 py-3")}>
      <div className="pt-0.5"><Icon stage={i.stage} /></div>
      <div className="min-w-0 flex-1">
        <div className="flex items-center gap-2">
          <span className="truncate text-[13px] font-medium text-ink">{i.name}</span>
          <span className={cls("shrink-0 rounded-full px-1.5 py-px text-[10.5px] font-semibold", st.tone)}>{st.label}</span>
        </div>
        <div className="mt-0.5 truncate text-[12px] text-muted">
          {!compact && <span className="text-faint">{i.source}{i.path ? ` · ${i.path}` : ""} · </span>}
          {outcome(i)}
        </div>
      </div>
      {!compact && <div className="shrink-0 pt-0.5 text-[11.5px] text-faint">{ago(i.finished_at ?? i.detected_at)}</div>}
    </div>
  );
  return i.document_id && !ACTIVE.includes(i.stage) && i.stage !== "removed"
    ? <Link to={`/documents?doc=${i.document_id}`} className="block hover:bg-[#f8f7f2]">{body}</Link>
    : body;
}

export function LiveFeed({ items, empty }: { items: any[]; empty?: string }) {
  if (!items.length) return <div className="px-5 py-8 text-center text-[13px] text-muted">{empty ?? "Nothing new yet. Drop a file in the folder, or onto this page."}</div>;
  return <div className="divide-y divide-line">{items.map((i) => <FeedRow key={i.key + i.seq} i={i} />)}</div>;
}

export const activeCount = (items: any[]) => items.filter((i) => ACTIVE.includes(i.stage)).length;

/** Floating panel, on every page, while new files are being read and for a minute after. */
export function LiveDock({ data }: { data: any }) {
  const where = useLocation();
  const [open, setOpen] = useState(true);
  const [hidden, setHidden] = useState<number>(0);
  const items: any[] = (data?.items ?? []).filter((i: any) => i.seq > hidden);
  const recent = items.filter((i) => ACTIVE.includes(i.stage) || (Date.now() - new Date(i.finished_at ?? i.updated_at).getTime()) < 90_000);
  if (!recent.length || where.pathname === "/connect") return null;  // Connect shows the full feed
  const busy = activeCount(recent);
  const done = recent.length - busy;
  return (
    <div className="fixed bottom-5 right-5 z-40 w-[400px] overflow-hidden rounded-2xl border border-line bg-card shadow-[0_12px_40px_rgba(15,35,25,0.18)] slide">
      <div className="flex items-center gap-2 bg-forest px-4 py-2.5 text-white">
        {busy ? <Loader2 size={14} className="animate-spin text-lime" /> : <Check size={14} className="text-lime" />}
        <div className="flex-1 text-[12.5px] font-medium">
          {busy ? `${busy} new file${busy > 1 ? "s" : ""} in progress` : "New files read"}{done && busy ? ` · ${done} done` : ""}
        </div>
        <button onClick={() => setOpen(!open)} className="text-white/60 hover:text-white">{open ? <ChevronDown size={15} /> : <ChevronUp size={15} />}</button>
        <button onClick={() => setHidden(Math.max(...items.map((i) => i.seq)))} className="text-white/60 hover:text-white"><X size={15} /></button>
      </div>
      {open && (
        <div className="max-h-[320px] divide-y divide-line overflow-y-auto">
          {recent.slice(0, 12).map((i) => <FeedRow key={i.key + i.seq} i={i} compact />)}
        </div>
      )}
      {open && <Link to="/connect" className="block border-t border-line px-4 py-2 text-[12px] font-medium text-ink-2 hover:bg-[#f8f7f2]">Open the live feed</Link>}
    </div>
  );
}

/** Drop files anywhere in the app: they are read like files added to the watched folder. */
export function DropAnywhere() {
  const [over, setOver] = useState(false);
  const depth = useRef(0);
  useEffect(() => {
    const hasFiles = (e: DragEvent) => [...(e.dataTransfer?.types ?? [])].includes("Files");
    const enter = (e: DragEvent) => { if (!hasFiles(e)) return; depth.current++; setOver(true); };
    const leave = (e: DragEvent) => { if (!hasFiles(e)) return; depth.current = Math.max(0, depth.current - 1); if (!depth.current) setOver(false); };
    const overH = (e: DragEvent) => { if (hasFiles(e)) e.preventDefault(); };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault(); depth.current = 0; setOver(false);
      uploadFiles(e.dataTransfer?.files ?? null);
    };
    window.addEventListener("dragenter", enter); window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", overH); window.addEventListener("drop", drop);
    return () => { window.removeEventListener("dragenter", enter); window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", overH); window.removeEventListener("drop", drop); };
  }, []);
  if (!over) return null;
  return (
    <div className="pointer-events-none fixed inset-0 z-[60] flex items-center justify-center bg-forest/70 backdrop-blur-[2px]">
      <div className="rounded-3xl border-2 border-dashed border-lime px-16 py-12 text-center text-white">
        <FileUp size={36} className="mx-auto text-lime" />
        <div className="mt-4 font-display text-[30px] font-normal !text-white">Drop to read these documents</div>
        <div className="mt-1 text-[13px] text-white/70">Same pipeline and the same checks as a file added to the Drive folder</div>
      </div>
    </div>
  );
}

/** Sidebar line: which folder is watched and when it was last checked. */
export function WatchStatus({ sync }: { sync: any }) {
  const [, tick] = useState(0);
  useEffect(() => { const t = setInterval(() => tick((x) => x + 1), 1000); return () => clearInterval(t); }, []);
  if (!sync?.folder) return <Link to="/connect" className="flex items-center gap-2 font-medium text-ink hover:text-ink-2"><FolderOpen size={13} /> Choose a Drive folder to watch</Link>;
  const live = !sync.error && sync.state !== "idle";
  return (
    <div>
      <div className="flex items-center gap-2 font-medium text-ink">
        <span className="relative flex h-2 w-2">
          {live && <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-up opacity-40" />}
          <span className={cls("relative inline-flex h-2 w-2 rounded-full", live ? "bg-up" : "bg-warn")} />
        </span>
        <span className="truncate">Watching {sync.folder_name ? `“${sync.folder_name}”` : "Drive"}</span>
      </div>
      <div className="mt-0.5 pl-4 text-faint">{sync.state === "syncing" ? "reading new files…" : sync.last_check ? `checked ${ago(sync.last_check)}, every ${sync.poll_seconds ?? sync.interval}s` : "starting…"}</div>
    </div>
  );
}
