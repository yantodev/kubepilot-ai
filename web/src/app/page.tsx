"use client";

import { useMemo, useState } from "react";
import {
  Activity, ArrowDownRight, ArrowUpRight, Bell, Boxes, Check, ChevronDown,
  CircleHelp, Cpu, Gauge, LayoutDashboard, Menu, MoreHorizontal, Search,
  Server, Settings2, ShieldCheck, Sparkles, X, Zap, HardDrive,
} from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";\nimport ThemeToggle from "./theme-toggle";\nimport LiveMonitoring from "./live-monitoring";\nimport LiveRecommendations from "./live-recommendations";\nimport AuthControls from "./auth-controls";\nimport GovernancePanel from "./governance-panel";

type Workload = {
  name: string; namespace: string; cpu: number; memory: number; trend: string;
  status: "Healthy" | "Watch" | "At risk"; recommendation: string;
};

const chartData = [
  { time: "09:00", cpu: 42, memory: 58 }, { time: "10:00", cpu: 48, memory: 61 },
  { time: "11:00", cpu: 44, memory: 59 }, { time: "12:00", cpu: 57, memory: 65 },
  { time: "13:00", cpu: 52, memory: 63 }, { time: "14:00", cpu: 63, memory: 68 },
  { time: "15:00", cpu: 59, memory: 66 }, { time: "16:00", cpu: 54, memory: 64 },
  { time: "17:00", cpu: 49, memory: 62 },
];

const workloads: Workload[] = [
  { name: "api-gateway", namespace: "production", cpu: 68, memory: 72, trend: "+4.2%", status: "Healthy", recommendation: "Right-size CPU request" },
  { name: "checkout-service", namespace: "production", cpu: 84, memory: 88, trend: "+12.8%", status: "Watch", recommendation: "Review memory headroom" },
  { name: "user-service", namespace: "production", cpu: 32, memory: 46, trend: "−2.1%", status: "Healthy", recommendation: "Reduce CPU request by 15%" },
  { name: "worker-queue", namespace: "jobs", cpu: 91, memory: 79, trend: "+18.6%", status: "At risk", recommendation: "Investigate CPU saturation" },
  { name: "notification", namespace: "production", cpu: 24, memory: 38, trend: "−5.4%", status: "Healthy", recommendation: "Potential resource savings" },
];

const navItems = [
  { label: "Overview", icon: LayoutDashboard },
  { label: "Workloads", icon: Boxes },
  { label: "Monitoring", icon: Activity },
  { label: "AI insights", icon: Sparkles, count: "3" },
  { label: "Policies", icon: ShieldCheck },
];

export default function Dashboard() {
  const [active, setActive] = useState("Overview");
  const [period, setPeriod] = useState("24 hours");
  const [query, setQuery] = useState("");
  const [mobileNav, setMobileNav] = useState(false);
  const [notice, setNotice] = useState("");
  const filtered = useMemo(
    () => workloads.filter((w) => (w.name + w.namespace).toLowerCase().includes(query.toLowerCase())),
    [query],
  );

  return (
    <main className="app-shell">
      <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark"><Boxes size={19} strokeWidth={2.3} /></div>
          <div><strong>KubePilot</strong><span>INTELLIGENCE</span></div>
          <button className="icon-button close-nav" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={18} /></button>
        </div>
        <div className="cluster-switch">
          <div className="cluster-icon"><Server size={16} /></div>
          <div className="cluster-copy"><span>CLUSTER</span><strong>production-us-01</strong></div>
          <ChevronDown size={15} className="muted-icon" />
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="nav-list">
          {navItems.map(({ label, icon: Icon, count }) => (
            <button key={label} onClick={() => { setActive(label); setMobileNav(false); }} className={`nav-item ${active === label ? "active" : ""}`}>
              <Icon size={18} strokeWidth={1.9} /><span>{label}</span>{count && <em>{count}</em>}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-tip"><div className="tip-icon"><Sparkles size={16} /></div><strong>Smarter resource planning</strong><p>Get clear, explainable recommendations from your workload metrics.</p><button onClick={() => setActive("AI insights")}>Explore insights <ArrowUpRight size={13} /></button></div>
          <button className="nav-item"><Settings2 size={18} /><span>Settings</span></button>
          <div className="profile-row"><div className="avatar">YD</div><div><strong>Workspace Admin</strong><span>Administrator</span></div><MoreHorizontal size={18} className="muted-icon" /></div>
        </div>
      </aside>

      {mobileNav && <button aria-label="Close menu overlay" className="mobile-scrim" onClick={() => setMobileNav(false)} />}
      <section className="main-area">
        <header className="topbar">
          <div className="topbar-left"><button className="icon-button mobile-menu" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={20} /></button><span className="breadcrumb">Workspace</span><span className="crumb-slash">/</span><strong>{active}</strong></div>
          <div className="topbar-right"><div className="live-indicator"><i /> Prometheus workspace</div><ThemeToggle /><button className="icon-button notification-button" aria-label="Notifications" onClick={() => setNotice("You’re all caught up. No new notifications.")}><Bell size={18} /><b /></button><AuthControls /></div>
        </header>

        <div className="content">
          <div className="page-heading">
            <div><div className="eyebrow">TUESDAY, DECEMBER 1, 2026 <span>·</span> CLUSTER HEALTH</div><h1>{active === "Overview" ? "Good morning" : active}</h1><p>{active === "Overview" ? "Here’s what’s happening across your Kubernetes environment." : `Your ${active.toLowerCase()} workspace at a glance.`}</p></div>
            <button className="date-button" onClick={() => setPeriod(period === "24 hours" ? "7 days" : "24 hours")}><Activity size={15} /> Last {period} <ChevronDown size={14} /></button>
          </div>

          {notice && <div className="notice"><Check size={15} />{notice}<button onClick={() => setNotice("")} aria-label="Dismiss"><X size={15} /></button></div>}

          <LiveMonitoring />\n          <LiveRecommendations />\n          <GovernancePanel />\n\n          <div className="demo-note">Preview metrics below are sample data. Use Live cluster telemetry above for current Prometheus readings.</div>\n          <div className="metric-grid">
            <Metric icon={<Boxes size={17} />} label="Total workloads" value="48" delta="4.8%" positive detail="vs. previous period" />
            <Metric icon={<Cpu size={17} />} label="CPU utilization" value="56.8%" delta="2.4%" positive detail="cluster average" />
            <Metric icon={<HardDrive size={17} />} label="Memory usage" value="68.2%" delta="3.1%" negative detail="cluster average" />
            <Metric icon={<Gauge size={17} />} label="Optimization score" value="82" suffix="/100" delta="6 pts" positive detail="policy-weighted score" />
          </div>

          <div className="overview-grid">
            <section className="panel usage-panel">
              <div className="panel-heading"><div><h2>Resource utilization</h2><p>CPU and memory consumption over time</p></div><button className="select-button" onClick={() => setPeriod(period === "24 hours" ? "7 days" : "24 hours")}>{period}<ChevronDown size={14} /></button></div>
              <div className="chart-legend"><span><i className="legend-cpu" /> CPU</span><span><i className="legend-memory" /> Memory</span><span className="chart-unit">UTILIZATION (%)</span></div>
              <div className="chart-wrap"><ResponsiveContainer width="100%" height="100%"><AreaChart data={chartData} margin={{ top: 8, right: 5, left: -22, bottom: 0 }}><defs><linearGradient id="cpuFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#3478f6" stopOpacity={0.19} /><stop offset="95%" stopColor="#3478f6" stopOpacity={0} /></linearGradient><linearGradient id="memoryFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#28b88a" stopOpacity={0.13} /><stop offset="95%" stopColor="#28b88a" stopOpacity={0} /></linearGradient></defs><CartesianGrid stroke="#edf0f5" strokeDasharray="3 5" vertical={false} /><XAxis dataKey="time" tickLine={false} axisLine={false} tick={{ fill: "#9299a7", fontSize: 11 }} dy={10} /><YAxis domain={[0, 100]} ticks={[0, 25, 50, 75, 100]} tickLine={false} axisLine={false} tick={{ fill: "#9299a7", fontSize: 11 }} /><Tooltip contentStyle={{ border: "1px solid #e9edf3", borderRadius: 12, boxShadow: "0 8px 24px #17233a12", fontSize: 12 }} /><Area type="monotone" dataKey="memory" name="Memory" stroke="#28b88a" strokeWidth={2.2} fill="url(#memoryFill)" /><Area type="monotone" dataKey="cpu" name="CPU" stroke="#3478f6" strokeWidth={2.4} fill="url(#cpuFill)" /></AreaChart></ResponsiveContainer></div>
              <div className="chart-foot"><span><i className="pulse-dot" /> Metrics refreshed 2 min ago</span><span>Source: Prometheus <span className="source-readonly">READ ONLY</span></span></div>
            </section>

            <section className="panel health-panel">
              <div className="panel-heading"><div><h2>Cluster health</h2><p>Current infrastructure status</p></div><button className="more-button" aria-label="More cluster options"><MoreHorizontal size={19} /></button></div>
              <div className="health-score"><div className="score-ring"><div><strong>96</strong><span>HEALTHY</span></div></div><div className="health-summary"><strong>All systems operational</strong><span>No critical incidents detected</span><div className="health-bar"><i /></div><small>96% health score</small></div></div>
              <div className="health-list"><HealthRow label="Nodes online" value="8 / 8" /><HealthRow label="Pods running" value="126 / 129" /><HealthRow label="SLO compliance" value="99.94%" /><HealthRow label="Pending alerts" value="2" warning /></div>
            </section>
          </div>

          <section className="panel workload-panel">
            <div className="panel-heading workload-heading"><div><h2>Workload performance</h2><p>Resource consumption and optimization opportunities</p></div><div className="table-actions"><label className="search-box"><Search size={15} /><input placeholder="Search workloads..." value={query} onChange={(e) => setQuery(e.target.value)} /></label><button className="filter-button" onClick={() => setQuery("")}>Reset <X size={13} /></button></div></div>
            <div className="table-scroll"><table><thead><tr><th>WORKLOAD</th><th>CPU USAGE</th><th>MEMORY</th><th>24H TREND</th><th>STATUS</th><th>AI RECOMMENDATION</th></tr></thead><tbody>{filtered.map((w) => <tr key={w.name}><td><div className="workload-name"><div className="workload-icon"><Boxes size={15} /></div><div><strong>{w.name}</strong><span>{w.namespace}</span></div></div></td><td><UsageBar value={w.cpu} color="blue" /></td><td><UsageBar value={w.memory} color="green" /></td><td><span className={w.trend.startsWith("+") ? "trend-up" : "trend-down"}>{w.trend}</span></td><td><span className={`status-pill ${w.status.toLowerCase().replace(" ", "-")}`}><i />{w.status}</span></td><td><span className="recommendation"><Sparkles size={13} />{w.recommendation}</span></td></tr>)}</tbody></table>{filtered.length === 0 && <div className="empty-state">No workloads match “{query}”.</div>}</div>
            <div className="table-footer"><span>Showing <strong>{filtered.length}</strong> of 48 workloads <span className="demo-tag">SAMPLE DATA</span></span><button onClick={() => setActive("Workloads")}>View all workloads <ArrowUpRight size={14} /></button></div>
          </section>

          <div className="bottom-grid">
            <section className="insight-card"><div className="insight-symbol"><Sparkles size={18} /></div><div className="insight-content"><div className="insight-label">AI-POWERED INSIGHT <span>3 NEW</span></div><h3>Potential 18% compute cost reduction</h3><p>3 workloads show consistent CPU over-provisioning across the last 7 days. Review right-sizing candidates before your next deployment window.</p><button onClick={() => setActive("AI insights")}>Review recommendations <ArrowUpRight size={14} /></button></div><div className="insight-decoration"><Zap size={78} /></div></section>
            <section className="panel policy-panel"><div className="panel-heading"><div><h2>Policy guardrails</h2><p>Safety controls for recommendations</p></div><ShieldCheck size={20} className="policy-icon" /></div><div className="policy-row"><span><Check size={14} /> Stale metrics protection</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> SLO breach detection</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> OOM event protection</span><b>Enabled</b></div><div className="policy-note"><ShieldCheck size={14} /> Recommendations only · No cluster changes</div></section>
          </div>
          <footer className="footer"><span>© 2026 KubePilot AI</span><span><i /> Recommendation-only mode <span className="footer-divider">·</span> <a href="https://github.com/yantodev/kubepilot-ai" target="_blank" rel="noreferrer">Documentation <ArrowUpRight size={11} /></a></span></footer>
        </div>
      </section>
    </main>
  );
}

function Metric({ icon, label, value, suffix, delta, positive, detail }: { icon: React.ReactNode; label: string; value: string; suffix?: string; delta: string; positive: boolean; detail: string }) {
  return <section className="panel metric-card"><div className="metric-top"><span className="metric-icon">{icon}</span><span className={positive ? "metric-delta positive" : "metric-delta negative"}>{positive ? <ArrowDownRight size={13} /> : <ArrowUpRight size={13} />}{delta}</span></div><div className="metric-value">{value}<small>{suffix}</small></div><div className="metric-label">{label}</div><div className="metric-detail">{detail}</div></section>;
}
function HealthRow({ label, value, warning }: { label: string; value: string; warning?: boolean }) {
  return <div className="health-row"><span>{label}</span><strong className={warning ? "warning-text" : ""}>{value}</strong></div>;
}
function UsageBar({ value, color }: { value: number; color: "blue" | "green" }) {
  return <div className="usage-cell"><div className="usage-track"><i className={color} style={{ width: `${value}%` }} /></div><span>{value}%</span></div>;
}
