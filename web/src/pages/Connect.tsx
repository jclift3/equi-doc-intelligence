import { useRef, useState } from "react";
import { FolderSync, Globe, HardDriveUpload, Sparkles } from "lucide-react";
import { post, useApi } from "../lib";
import { Badge, Button, Card, Loading, Page, pollJob } from "../ui";

export default function Connect() {
  const { data: d, error, reload } = useApi<any>("/connect", 5000);
  const [folder, setFolder] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState("");
  const file = useRef<HTMLInputElement>(null);
  if (!d) return <Loading error={error} />;
  const job = async (name: string, start: () => Promise<any>) => {
    setBusy(name); setNote("");
    await start();
    pollJob(name, (j) => { setBusy(""); setNote(j.state === "failed" ? `Failed: ${j.detail}` : j.detail || "Done"); reload(); });
  };
  const upload = async (files: FileList | null) => {
    if (!files?.length) return;
    const fd = new FormData();
    [...files].forEach((f) => fd.append("files", f));
    await job("upload", () => fetch("/api/upload", { method: "POST", body: fd }));
  };
  return (
    <Page kicker="Operations" title="Connect" sub="Link a Google Drive folder and every file dropped into it is processed within a minute. Access is read-only.">
      <div className="grid grid-cols-2 gap-5">
        <Card title="Google Drive" right={d.connected ? <Badge tone="ok">connected, read-only</Badge> : <Badge>not connected</Badge>}>
          {!d.connected ? (
            <div className="space-y-3">
              {!d.has_client_file && <div className="rounded-lg bg-warn-soft px-3 py-2 text-[12.5px] text-warn">No OAuth client file found. See the README, Google OAuth setup.</div>}
              {d.token_error && <div className="rounded-lg bg-down-soft px-3 py-2 text-[12.5px] text-down">{d.token_error}</div>}
              <Button kind="primary" disabled={!d.has_client_file || busy === "oauth"} onClick={() => job("oauth", () => post("/connect/oauth"))}>
                {busy === "oauth" ? "Finish the Google sign-in in the tab that opened…" : "Connect Google Drive"}
              </Button>
            </div>
          ) : (
            <div className="space-y-3">
              <label className="block text-[12px] font-medium text-muted">Watched folder</label>
              <select value={folder || d.folder || ""} onChange={(e) => setFolder(e.target.value)} className="w-full rounded-lg border border-line px-3 py-2 text-[13px]">
                <option value="">Choose a folder…</option>
                {d.folder && !d.folders.some((f: any) => f.id === d.folder) && <option value={d.folder}>{d.folder}</option>}
                {d.folders.map((f: any) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </select>
              <input placeholder="…or paste a folder link" onChange={(e) => setFolder(e.target.value)} className="w-full rounded-lg border border-line px-3 py-2 text-[13px]" />
              <div className="flex gap-2">
                <Button kind="primary" onClick={async () => { await post("/connect/folder", { folder: folder || d.folder }); setNote("Saved. Sync started."); reload(); }}><FolderSync size={14} /> Save and sync</Button>
                <Button onClick={async () => { await post("/sync"); setNote("Sync started."); }}>Sync now</Button>
                <Button kind="danger" onClick={async () => { await post("/connect/disconnect"); reload(); }}>Disconnect</Button>
              </div>
              {d.last_report && (
                <p className="text-[12.5px] text-muted">Last sync {d.last_sync}: {d.last_report.seen} files seen, {d.last_report.ingested.length} new, {d.last_report.recovered.length} recovered, {d.last_report.errors.length} errors.</p>
              )}
            </div>
          )}
        </Card>
        <Card title="Without Drive">
          <div className="space-y-3">
            <input ref={file} type="file" multiple hidden accept=".pdf,.csv,.html,.htm,.eml,.txt" onChange={(e) => upload(e.target.files)} />
            <Button onClick={() => file.current?.click()} disabled={busy === "upload"}><HardDriveUpload size={14} /> {busy === "upload" ? "Processing…" : "Upload documents"}</Button>
            {d.demo_available && (
              <div>
                <Button onClick={() => job("demo", () => post("/demo"))} disabled={busy === "demo"}><Sparkles size={14} /> {busy === "demo" ? "Processing the demo corpus (about a minute)…" : "Load the demo corpus"}</Button>
                <p className="mt-2 text-[12px] text-muted">Synthetic manager documents with known answers: factsheets, letters, statements, CSV exports, scans and a decoy or two.</p>
              </div>
            )}
            {d.public_available > 0 && (
              <div>
                <Button onClick={() => job("public", () => post("/public"))} disabled={busy === "public"}><Globe size={14} /> {busy === "public" ? "Downloading and reading the public documents (a few minutes)…" : `Add ${d.public_available} real public fund documents`}</Button>
                <p className="mt-2 text-[12px] text-muted">Factsheets, monthly reports, a manager letter and an SEC filing that managers have published themselves. They are labelled "Real public" everywhere and link back to the original.</p>
              </div>
            )}
          </div>
        </Card>
      </div>
      {note && <div className="mt-4 rounded-xl border border-line bg-card px-4 py-3 text-[13px]">{note}</div>}
    </Page>
  );
}
