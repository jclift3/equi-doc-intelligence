import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter, NavLink, Route, Routes, useLocation } from "react-router-dom";
import { Activity, Bell, ChevronRight, CheckSquare, Flag, FileText, FlaskConical, GitCompareArrows, LayoutDashboard, Link2, Network, MessageSquareText, Quote, Table2 } from "lucide-react";
import "./styles.css";
import { cls, useApi } from "./lib";
import Overview from "./pages/Overview";
import Data from "./pages/Data";
import Compare from "./pages/Compare";
import Alerts from "./pages/Alerts";
import Managers from "./pages/Managers";
import Ontology from "./pages/Ontology";
import Ask from "./pages/Ask";
import Review from "./pages/Review";
import Feedback from "./pages/Feedback";
import Runs from "./pages/Runs";
import Evals from "./pages/Evals";
import Documents from "./pages/Documents";
import Connect from "./pages/Connect";
import { SearchPalette } from "./search";
import { DocViewProvider } from "./docview";
import { DropAnywhere, LiveDock, WatchStatus, useActivity } from "./live";

const NAV = [
  { group: "Portfolio", items: [
    { to: "/", label: "Overview", icon: LayoutDashboard },
    { to: "/data", label: "Data", icon: Table2 },
    { to: "/compare", label: "Compare", icon: GitCompareArrows },
    { to: "/managers", label: "Manager letters", icon: Quote },
    { to: "/ontology", label: "Ontology", icon: Network },
    { to: "/alerts", label: "Alerts", icon: Bell, badge: "alerts" },
    { to: "/ask", label: "Ask", icon: MessageSquareText },
  ] },
  { group: "Operations", items: [
    { to: "/review", label: "Review queue", icon: CheckSquare, badge: "review" },
    { to: "/feedback", label: "Feedback", icon: Flag, badge: "flags" },
    { to: "/documents", label: "Documents", icon: FileText },
    { to: "/connect", label: "Connect", icon: Link2 },
  ] },
  { group: "Engineering", items: [
    { to: "/runs", label: "Runs", icon: Activity },
    { to: "/evals", label: "Evals", icon: FlaskConical },
  ] },
];

function Crumb() {
  const { pathname } = useLocation();
  for (const g of NAV) for (const it of g.items) if (it.to === pathname) return (
    <div className="flex items-center gap-2 text-[13px]"><span className="text-faint">{g.group}</span><ChevronRight size={13} className="text-faint" /><span className="font-medium text-ink">{it.label}</span></div>
  );
  return null;
}

function Shell() {
  const { data } = useApi<any>("/overview", 10000);
  const { data: act } = useActivity(1500);
  const badges: Record<string, number> = { alerts: data?.alert_count ?? 0, review: data?.counts.review ?? 0, flags: data?.counts.flags_open ?? 0 };
  return (
    <div className="flex h-full">
      <nav className="flex w-[244px] shrink-0 flex-col border-r border-line bg-sidebar">
        <div className="flex items-center gap-3 px-5 pb-6 pt-6">
          <div className="grid h-9 w-9 shrink-0 place-items-center rounded-[10px] bg-forest shadow-[inset_0_1px_0_rgba(255,255,255,.14),0_1px_2px_rgba(6,25,15,.3)]">
            <span className="font-display text-[20px] leading-none !text-lime">D</span>
          </div>
          <div className="min-w-0">
            <div className="text-[14px] font-semibold leading-tight tracking-[-0.01em] text-ink">Document Intelligence</div>
            <div className="mt-0.5 text-[11.5px] text-muted">Fund data, with proof</div>
          </div>
        </div>
        <div className="flex-1 space-y-5 overflow-y-auto px-3">
          {NAV.map((g) => (
            <div key={g.group}>
              <div className="mb-1 px-2.5 text-[11px] font-medium text-faint">{g.group}</div>
              {g.items.map(({ to, label, icon: Icon, badge }) => (
                <NavLink key={to} to={to} end={to === "/"}
                  className={({ isActive }) => cls("group relative mb-px flex items-center gap-2.5 rounded-lg px-2.5 py-[7px] text-[13.5px] transition",
                    isActive ? "bg-card font-medium text-ink shadow-[0_1px_2px_rgba(13,58,43,.06)] ring-1 ring-line" : "text-[#46504a] hover:bg-black/[0.04] hover:text-ink")}>
                  {({ isActive }) => (<>
                    {isActive && <span className="absolute -left-3 top-1.5 bottom-1.5 w-[3px] rounded-r bg-ink-2" />}
                    <Icon size={16} strokeWidth={1.8} className={isActive ? "text-ink-2" : "text-faint group-hover:text-muted"} />
                    <span className="flex-1">{label}</span>
                    {badge && badges[badge] > 0 && <span className={cls("num rounded-md px-1.5 text-[11px] font-semibold",
                      badge === "alerts" ? "bg-down-soft text-down" : "bg-warn-soft text-warn")}>{badges[badge]}</span>}
                  </>)}
                </NavLink>
              ))}
            </div>
          ))}
        </div>
        <div className="m-3 rounded-xl border border-line bg-card px-3.5 py-3 text-[12px] leading-relaxed text-muted">
          {data && <WatchStatus sync={{ ...data.sync, ...(act?.watch ?? {}) }} />}
          {data && !data.has_key && <div className="mt-1.5 text-warn">{data.hosted ? "No model key yet: browsing works. Add yours under Account to Ask and read files." : "No model key set: browsing works, reading new files and Ask don't."}</div>}
          {data?.hosted && <div className="mt-2 flex gap-3"><a className="text-muted hover:text-ink" href="/account">Account</a><a className="text-muted hover:text-ink" href="/logout">Sign out</a></div>}
        </div>
      </nav>
      <main className="flex h-full min-w-0 flex-1 flex-col">
        <header className="z-30 flex h-14 shrink-0 items-center justify-between gap-6 border-b border-line bg-paper/85 px-10 backdrop-blur-md">
          <Crumb />
          <SearchPalette />
        </header>
        <div className="min-h-0 flex-1 overflow-y-auto">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/data" element={<Data />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/managers" element={<Managers />} />
          <Route path="/ontology" element={<Ontology />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/review" element={<Review />} />
          <Route path="/feedback" element={<Feedback />} />
          <Route path="/documents" element={<Documents />} />
          <Route path="/connect" element={<Connect />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/evals" element={<Evals />} />
        </Routes>
        </div>
      </main>
      <LiveDock data={act} />
      <DropAnywhere />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><HashRouter><DocViewProvider><Shell /></DocViewProvider></HashRouter></StrictMode>);
