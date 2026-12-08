import { useEffect, useRef, useState } from "react";
import { Check, FolderOpen, FolderPlus, FolderSync, Globe, HardDriveUpload, Loader2, RefreshCw, Search, Sparkles, X } from "lucide-react";
import { api, cls, post, useApi } from "../lib";
import { Badge, Button, Card, Loading, Page, pollJob } from "../ui";
import { LiveFeed, activeCount, ago, uploadFiles, useActivity } from "../live";

const looksLikeLink = (s: string) => /drive\.google\.com|\/folders\/|[?&]id=/.test(s) || /^[A-Za-z0-9_-]{25,}$/.test(s.trim());

function Step({ n, title, done, children, right }: { n: number; title: string; done?: boolean; children: React.ReactNode; right?: React.ReactNode }) {
  return (
    <section className="rounded-2xl border border-line bg-card shadow-[0_1px_2px_rgba(21,94,69,0.04)]">
      <header className="flex items-center gap-3 border-b border-line px-5 py-3.5">
        <span className={cls("flex h-6 w-6 items-center justify-center rounded-full text-[12px] font-semibold", done ? "bg-up text-white" : "bg-forest text-white")}>
          {done ? <Check size={13} strokeWidth={3} /> : n}
        </span>
        <h3 className="flex-1 text-[13.5px] font-semibold text-ink">{title}</h3>
        <div className="text-[12px] text-muted">{right}</div>
      </header>
      <div className="p-5">{children}</div>
    </section>
  );
}

function Preview({ p }: { p: any }) {
  const kinds = Object.entries(p.kinds ?? {}).sort((a: any, b: any) => b[1] - a[1]);
  return (
    <div className="rounded-xl border border-line bg-paper px-4 py-3.5 rise">
      <div className="flex items-center gap-2">
        <FolderOpen size={16} className="text-ink" />
        <span className="font-medium text-ink">{p.name}</span>
      </div>
      <div className="mt-2.5 flex flex-wrap items-baseline gap-x-5 gap-y-1 text-[13px]">
        <span><span className="num text-[22px] font-semibold tracking-[-0.02em] text-ink">{p.files}{p.truncated ? "+" : ""}</span> <span className="text-muted">files the app can read</span></span>
        <span><span className="num text-[22px] font-semibold tracking-[-0.02em] text-ink">{p.subfolders}</span> <span className="text-muted">folders inside it, included</span></span>
      </div>
      {kinds.length > 0 && <div className="mt-2 flex flex-wrap gap-1.5">{kinds.map(([k, v]) => <Badge key={k}>{v as number} {k}</Badge>)}</div>}
      {p.sample?.length > 0 && (
        <ul className="mt-3 space-y-0.5 text-[12.5px] text-muted">
          {p.sample.slice(0, 5).map((f: any) => <li key={f.name + f.path} className="truncate">{f.path ? <span className="text-faint">{f.path} / </span> : null}{f.name}</li>)}
          {p.files > 5 && <li className="text-faint">and {p.files - 5} more</li>}
        </ul>
      )}
      {p.skipped_count > 0 && <p className="mt-2.5 text-[12px] text-warn">{p.skipped_count} file{p.skipped_count > 1 ? "s" : ""} in a format it does not read yet will be left alone: {p.skipped.slice(0, 3).join(", ")}{p.skipped_count > 3 ? "…" : ""}</p>}
    </div>
  );
}

function FolderPicker({ watched, onSaved, onCancel }: { watched: string[]; onSaved: () => void; onCancel?: () => void }) {
  const [q, setQ] = useState("");
  const [list, setList] = useState<any[] | null>(null);
  const [err, setErr] = useState("");
  const [pick, setPick] = useState<string | null>(null);
  const [prev, setPrev] = useState<any>(null);
  const [loadingPrev, setLoadingPrev] = useState(false);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    if (looksLikeLink(q)) { setPick(q.trim()); return; }
    const t = setTimeout(() => api(`/connect/folders?q=${encodeURIComponent(q)}`).then((r) => { setList(r.folders); setErr(""); }).catch((e) => setErr(String(e.message ?? e))), 250);
    return () => clearTimeout(t);
  }, [q]);
  useEffect(() => {
    if (!pick) { setPrev(null); return; }
    setLoadingPrev(true); setPrev(null); setErr("");
    api(`/connect/preview?folder=${encodeURIComponent(pick)}`).then(setPrev).catch((e) => setErr(String(e.message ?? e))).finally(() => setLoadingPrev(false));
  }, [pick]);
  const save = async () => { setSaving(true); await post("/connect/folder", { folder: prev.id, name: prev.name }); setSaving(false); onSaved(); };
  const already = prev && watched.includes(prev.id);
  return (
    <div className="space-y-3">
      <p className="text-[12.5px] text-muted">Pick a folder to see what is inside before anything is read. Its subfolders come with it.</p>
      <div className="relative">
        <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-faint" />
        <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search your folders by name, or paste a folder link"
          className="w-full rounded-lg border border-line bg-white py-2.5 pl-9 pr-3 text-[13.5px] outline-none focus:border-ink-2" />
      </div>
      {!looksLikeLink(q) && (
        <div className="max-h-[220px] divide-y divide-line overflow-y-auto rounded-lg border border-line">
          {list === null && !err && <div className="flex items-center gap-2 px-3 py-2.5 text-[12.5px] text-muted"><Loader2 size={13} className="animate-spin" /> Loading your folders</div>}
          {list?.length === 0 && <div className="px-3 py-2.5 text-[12.5px] text-muted">No folder matches “{q}”.</div>}
          {list?.map((f) => (
            <button key={f.id} onClick={() => setPick(f.id)}
              className={cls("flex w-full items-center gap-2.5 px-3 py-2 text-left text-[13px] hover:bg-[#f8f9f7]", pick === f.id && "bg-[#edf4ef]")}>
              <FolderOpen size={14} className="shrink-0 text-ink-2" />
              <span className="flex-1 truncate text-ink">{f.name}</span>
              {watched.includes(f.id) && <Badge tone="ok">watching</Badge>}
              <span className="shrink-0 text-[11.5px] text-faint">changed {ago(f.modifiedTime)}</span>
            </button>
          ))}
        </div>
      )}
      {err && <div className="rounded-lg bg-down-soft px-3 py-2 text-[12.5px] text-down">{err}</div>}
      {loadingPrev && <div className="flex items-center gap-2 text-[12.5px] text-muted"><Loader2 size={13} className="animate-spin" /> Looking inside the folder</div>}
      {prev && <Preview p={prev} />}
      <div className="flex items-center gap-3">
        {prev && !already && (
          <Button kind="primary" disabled={saving} onClick={save}><FolderSync size={14} /> {saving ? "Adding…" : `Watch this folder and read its ${prev.files} files`}</Button>
        )}
        {already && <span className="text-[12.5px] text-muted">Already watched.</span>}
        {onCancel && <button className="text-[12.5px] text-muted hover:text-ink" onClick={onCancel}>Cancel</button>}
      </div>
    </div>
  );
}

function Watched({ folders, w, lastReport, onChange, onAdd }: { folders: { id: string; name?: string }[]; w: any; lastReport: any; onChange: () => void; onAdd: () => void }) {
  const [confirm, setConfirm] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const remove = async (id: string) => { await post("/connect/folder/remove", { folder: id }); setConfirm(null); onChange(); };
  return (
    <div className="space-y-3">
      <ul className="divide-y divide-line rounded-xl border border-line">
        {folders.map((f) => (
          <li key={f.id} className="flex items-center gap-3 px-3.5 py-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-forest"><FolderOpen size={15} className="text-lime" /></div>
            <span className="min-w-0 flex-1 truncate text-[14px] font-medium text-ink">{f.name ?? (folders.length === 1 ? w?.folder_name : null) ?? f.id}</span>
            {confirm === f.id ? (
              <span className="flex items-center gap-2 text-[12px]">
                <span className="text-muted">Stop watching? Its documents leave the workspace.</span>
                <button className="font-medium text-down hover:underline" onClick={() => remove(f.id)}>Remove</button>
                <button className="text-muted hover:text-ink" onClick={() => setConfirm(null)}>Keep</button>
              </span>
            ) : (
              <button className="flex items-center gap-1 text-[12px] text-muted hover:text-down" onClick={() => setConfirm(f.id)}><X size={13} /> Remove</button>
            )}
          </li>
        ))}
      </ul>
      <div className="flex items-center gap-3">
        <Button onClick={onAdd}><FolderPlus size={14} /> Add another folder</Button>
        <Button onClick={async () => { setChecking(true); await post("/sync"); setTimeout(() => setChecking(false), 1500); }}><RefreshCw size={14} className={checking ? "animate-spin" : ""} /> Check now</Button>
        <span className="text-[12.5px] text-muted">
          {w?.state === "syncing" ? "Reading new files now" : w?.last_check ? `Checked ${ago(w.last_check)}, every ${w.poll_seconds}s` : "Starting the watcher"}
          {lastReport && <> · {lastReport.seen} files</>}
        </span>
      </div>
    </div>
  );
}

export default function Connect() {
  const { data: d, error, reload } = useApi<any>("/connect", 5000);
  const { data: act } = useActivity(1500);
  const [busy, setBusy] = useState("");
  const [note, setNote] = useState("");
  const [choosing, setChoosing] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  if (!d) return <Loading error={error} />;
  const job = async (name: string, start: () => Promise<any>) => {
    setBusy(name); setNote("");
    await start();
    pollJob(name, (j) => { setBusy(""); setNote(j.state === "failed" ? `Failed: ${j.detail}` : j.detail || "Done"); reload(); });
  };
  const items: any[] = act?.items ?? [];
  const busyN = activeCount(items);
  const w = d.watch ?? act?.watch;
  const watched: { id: string; name?: string }[] = d.watched ?? (d.folder ? [{ id: d.folder }] : []);
  const showPicker = d.connected && (choosing || watched.length === 0);
  return (
    <Page kicker="Operations" title="Connect" sub="Choose the Google Drive folders the app should watch: one, a few, or one per fund. Nothing else in your Drive is read. Anything added to a watched folder, or to a folder inside it, is read within seconds and goes through the same checks. You can also drop files anywhere in the app.">
      {!d.has_key && <div className="mb-5 rounded-xl bg-warn-soft px-4 py-3 text-[13px] text-warn">{d.hosted ? <>No model key yet, so new files will be found but not read. <a className="underline" href="/account">Add yours</a>; it is kept for your session only.</> : "No model key is set on this machine, so new files will be found but not read. Add one to .env and restart."}</div>}
      <div className="grid grid-cols-12 gap-5">
        <div className="col-span-7 space-y-5">
          <Step n={1} title="Connect Google Drive" done={d.connected}
            right={d.connected && <button className="hover:text-down" onClick={async () => { await post("/connect/disconnect"); reload(); }}>Disconnect</button>}>
            {d.connected ? (
              <p className="text-[13px] text-muted">Connected with read-only access. The app can list and read files; it cannot change, move or delete anything in your Drive.</p>
            ) : (
              <div className="space-y-3">
                <p className="text-[13px] text-muted">One sign-in with Google. Access is read-only.</p>
                {!d.has_client_file && <div className="rounded-lg bg-warn-soft px-3 py-2 text-[12.5px] text-warn">{d.hosted ? "Google sign-in is not configured on this deployment yet." : "No OAuth client file found. See the README, Google OAuth setup."}</div>}
                {d.token_error && <div className="rounded-lg bg-down-soft px-3 py-2 text-[12.5px] text-down">{d.token_error}</div>}
                <Button kind="primary" disabled={!d.has_client_file || busy === "oauth"} onClick={() => d.hosted ? (window.location.href = "/api/connect/oauth/start") : job("oauth", () => post("/connect/oauth"))}>
                  {busy === "oauth" ? "Finish the Google sign-in in the tab that opened…" : "Connect Google Drive"}
                </Button>
              </div>
            )}
          </Step>

          <Step n={2} title="Choose folders to watch" done={watched.length > 0 && !choosing}
            right={watched.length > 0 && <span>{watched.length} watched</span>}>
            {!d.connected ? (
              <p className="text-[13px] text-muted">After connecting, add the folders to watch: search by name or paste a folder link. Nothing in your Drive is read until you add a folder, and you see what is inside first.</p>
            ) : (
              <div className="space-y-4">
                {watched.length > 0 && <Watched folders={watched} w={w} lastReport={d.last_report} onChange={reload} onAdd={() => setChoosing(true)} />}
                {watched.length === 0 && <p className="text-[13px] text-muted">Nothing in your Drive is read until you add a folder here. Add one folder, a few, or one per fund.</p>}
                {showPicker && <FolderPicker watched={watched.map((f) => f.id)} onSaved={() => { setChoosing(false); reload(); }} onCancel={watched.length > 0 ? () => setChoosing(false) : undefined} />}
              </div>
            )}
          </Step>

          <Card title="Other ways in">
            <div className="grid grid-cols-3 gap-4">
              <div>
                <input ref={file} type="file" multiple hidden accept=".pdf,.csv,.html,.htm,.eml,.txt" onChange={async (e) => { const n = await uploadFiles(e.target.files); setNote(`${n} file${n === 1 ? "" : "s"} added to the queue.`); e.target.value = ""; }} />
                <Button onClick={() => file.current?.click()}><HardDriveUpload size={14} /> Upload files</Button>
                <p className="mt-2 text-[12px] leading-relaxed text-muted">Or drag them onto any page. A file that is also in the Drive folder is read once.</p>
              </div>
              {d.demo_available && (
                <div>
                  <Button onClick={() => job("demo", () => post("/demo"))} disabled={busy === "demo"}><Sparkles size={14} /> {busy === "demo" ? "Reading…" : "Demo corpus"}</Button>
                  <p className="mt-2 text-[12px] leading-relaxed text-muted">Synthetic manager documents with known answers, scans and decoys included.</p>
                </div>
              )}
              {d.public_available > 0 && (
                <div>
                  <Button onClick={() => job("public", () => post("/public"))} disabled={busy === "public"}><Globe size={14} /> {busy === "public" ? "Reading…" : `${d.public_available} real documents`}</Button>
                  <p className="mt-2 text-[12px] leading-relaxed text-muted">Published by managers, exchanges and the SEC. Labelled “Real public”.</p>
                </div>
              )}
            </div>
          </Card>
          {note && <div className="rounded-xl border border-line bg-card px-4 py-3 text-[13px]">{note}</div>}
        </div>

        <div className="col-span-5">
          <section className="sticky top-6 rounded-2xl border border-line bg-card shadow-[0_1px_2px_rgba(21,94,69,0.04)]">
            <header className="flex items-center gap-3 border-b border-line px-5 py-3.5">
              <span className={cls("flex h-6 w-6 items-center justify-center rounded-full text-[12px] font-semibold", items.length ? "bg-up text-white" : "bg-forest text-white")}>3</span>
              <h3 className="flex-1 text-[13.5px] font-semibold text-ink">Live: new files as they are read</h3>
              {busyN > 0 ? <Badge tone="llm"><Loader2 size={11} className="animate-spin" /> {busyN} in progress</Badge> : items.length > 0 && <Badge tone="ok">up to date</Badge>}
            </header>
            <div className="max-h-[640px] overflow-y-auto">
              <LiveFeed items={items} empty={watched.length ? "Nothing new since the app started. Drop a file into a watched folder, or onto this page, and watch it here." : "Add a folder, and its files appear here as they are read."} />
            </div>
            <footer className="border-t border-line px-5 py-2.5 text-[11.5px] leading-relaxed text-faint">
              Each file: fetched, read, every value checked against its page, then the set of questions answered and checked by a second agent. Click a finished file for the evidence.
            </footer>
          </section>
        </div>
      </div>
    </Page>
  );
}
