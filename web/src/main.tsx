import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter, NavLink, Route, Routes } from "react-router-dom";
import { Activity, Bell, CheckSquare, FileText, FlaskConical, GitCompareArrows, LayoutDashboard, Link2, Network, MessageSquareText, Quote, Table2 } from "lucide-react";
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
import Runs from "./pages/Runs";
import Evals from "./pages/Evals";
import Documents from "./pages/Documents";
import Connect from "./pages/Connect";
import { SearchPalette } from "./search";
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
    { to: "/documents", label: "Documents", icon: FileText },
    { to: "/connect", label: "Connect", icon: Link2 },
  ] },
  { group: "Engineering", items: [
    { to: "/runs", label: "Runs", icon: Activity },
    { to: "/evals", label: "Evals", icon: FlaskConical },
  ] },
];

function Shell() {
  const { data } = useApi<any>("/overview", 10000);
  const { data: act } = useActivity(1500);
  const badges: Record<string, number> = { alerts: data?.alert_count ?? 0, review: data?.counts.review ?? 0 };
  return (
    <div className="flex h-full">
      <nav className="flex w-[232px] shrink-0 flex-col bg-forest text-white">
        <div className="px-6 pb-7 pt-7">
          <div className="font-display text-[25px] font-light leading-[1.05] !text-white">Document<br />Intelligence</div>
          <div className="mt-1.5 text-[11px] font-semibold uppercase tracking-[0.08em] text-[#e0a920]">Fund data, with proof</div>
        </div>
        <SearchPalette />
        <div className="flex-1 space-y-6 overflow-y-auto px-3">
          {NAV.map((g) => (
            <div key={g.group}>
              <div className="mb-1.5 px-3 text-[10.5px] font-semibold uppercase tracking-[0.14em] text-white/35">{g.group}</div>
              {g.items.map(({ to, label, icon: Icon, badge }) => (
                <NavLink key={to} to={to} end={to === "/"}
                  className={({ isActive }) => cls("mb-0.5 flex items-center gap-3 rounded-lg px-3 py-2 text-[13.5px] transition",
                    isActive ? "bg-white/10 font-medium text-white" : "text-white/65 hover:bg-white/5 hover:text-white")}>
                  <Icon size={16} strokeWidth={1.8} />
                  <span className="flex-1">{label}</span>
                  {badge && badges[badge] > 0 && <span className="num rounded-full bg-lime px-1.5 text-[11px] font-semibold text-forest">{badges[badge]}</span>}
                </NavLink>
              ))}
            </div>
          ))}
        </div>
        <div className="border-t border-white/10 px-6 py-4 text-[11.5px] leading-relaxed text-white/45">
          {data && <WatchStatus sync={{ ...data.sync, ...(act?.watch ?? {}) }} />}
          {data && !data.has_key && <div className="mt-1 text-lime">{data.hosted ? "No model key yet: browsing works. Add yours under Account to Ask and read files." : "No API key set: browsing works, ingesting and Ask don't."}</div>}
          {data?.hosted && <div className="mt-2 flex gap-3"><a className="text-white/70 hover:text-white" href="/account">Account</a><a className="text-white/70 hover:text-white" href="/logout">Sign out</a></div>}
        </div>
      </nav>
      <main className="h-full flex-1 overflow-y-auto">
        <Routes>
          <Route path="/" element={<Overview />} />
          <Route path="/data" element={<Data />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/managers" element={<Managers />} />
          <Route path="/ontology" element={<Ontology />} />
          <Route path="/alerts" element={<Alerts />} />
          <Route path="/ask" element={<Ask />} />
          <Route path="/review" element={<Review />} />
          <Route path="/documents" element={<Documents />} />
          <Route path="/connect" element={<Connect />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/evals" element={<Evals />} />
        </Routes>
      </main>
      <LiveDock data={act} />
      <DropAnywhere />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<StrictMode><HashRouter><Shell /></HashRouter></StrictMode>);
