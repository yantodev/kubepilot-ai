"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Activity, ArrowUpRight, Bell, Boxes, Check, CheckCircle2,
  ChevronDown, CircleHelp, Cloud, Cpu, HardDrive, KeyRound,
  LayoutDashboard, Menu, MoreHorizontal, Palette, Search, Server,
  Plus, Settings2, ShieldCheck, Sparkles, UserRound, X, Zap,
} from "lucide-react";
import ThemeToggle from "./theme-toggle";
import LiveMonitoring from "./live-monitoring";
import LiveRecommendations from "./live-recommendations";
import AuthControls from "./auth-controls";
import GovernancePanel from "./governance-panel";
import { MonitoringData, MonitoringOverview, MonitoringWorkload, useMonitoringData } from "./use-monitoring-data";
import ClustersView from "./clusters-view";
import { useClusters } from "./use-clusters";

type WorkspaceView = "Overview" | "Dashboard" | "Workloads" | "Monitoring" | "AI insights" | "Policies" | "Settings";

const navItems: Array<{ label: WorkspaceView; icon: typeof LayoutDashboard }> = [
  { label: "Overview", icon: LayoutDashboard },
  { label: "Dashboard", icon: Cloud },
  { label: "Workloads", icon: Boxes },
  { label: "Monitoring", icon: Activity },
  { label: "AI insights", icon: Sparkles },
  { label: "Policies", icon: ShieldCheck },
  { label: "Settings", icon: Settings2 },
];

const viewCopy: Record<WorkspaceView, { eyebrow: string; title: string; description: string }> = {
  Overview: { eyebrow: "CLUSTER SNAPSHOT", title: "Good morning", description: "Here’s what is happening across your Kubernetes environment right now." },
  Workloads: { eyebrow: "LIVE RESOURCE INVENTORY", title: "Workloads", description: "Search current pod telemetry returned by your Prometheus workspace." },
  Dashboard: { eyebrow: "MONITORING TARGETS", title: "Dashboard", description: "Manage the Kubernetes clusters and Prometheus endpoints monitored by KubePilot." },
  Monitoring: { eyebrow: "LIVE TELEMETRY", title: "Monitoring", description: "Inspect read-only metrics sourced from your Prometheus workspace." },
  "AI insights": { eyebrow: "RECOMMENDATION CENTER", title: "AI insights", description: "Review explainable, policy-guarded recommendations before requesting approval." },
  Policies: { eyebrow: "GOVERNANCE", title: "Policies", description: "Manage approval decisions and inspect the safety controls protecting recommendations." },
  Settings: { eyebrow: "WORKSPACE CONFIGURATION", title: "Settings", description: "Review appearance, connection and access settings for this workspace." },
};

export default function Dashboard() {
  const [active, setActive] = useState<WorkspaceView>("Overview");
  const [query, setQuery] = useState("");
  const [mobileNav, setMobileNav] = useState(false);
  const [notice, setNotice] = useState("");
  const [clusterOpen, setClusterOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [today, setToday] = useState("");
  const clustersData = useClusters();
  const [selectedCluster, setSelectedCluster] = useState("");
  const activeCluster = clustersData.clusters.find((cluster) => cluster.id === selectedCluster) || clustersData.clusters[0];
  const activeClusterId = activeCluster?.id || "";
  const telemetry = useMonitoringData(activeClusterId || undefined);
  const filtered = useMemo(
    () => telemetry.workloads.filter((workload) => (workload.pod + workload.namespace).toLowerCase().includes(query.toLowerCase())),
    [query, telemetry.workloads],
  );

  useEffect(() => {
    setToday(new Intl.DateTimeFormat("en-US", {
      weekday: "long", month: "long", day: "numeric", year: "numeric",
    }).format(new Date()).toUpperCase());
  }, []);

  const selectView = (view: WorkspaceView) => {
    setActive(view);
    setMobileNav(false);
    setClusterOpen(false);
    setProfileOpen(false);
  };

  return (
    <main className="app-shell">
      <aside className={`sidebar ${mobileNav ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-mark"><Boxes size={19} strokeWidth={2.3} /></div>
          <div><strong>KubePilot</strong><span>INTELLIGENCE</span></div>
          <button className="icon-button close-nav" onClick={() => setMobileNav(false)} aria-label="Close navigation"><X size={18} /></button>
        </div>
        <div className="cluster-picker">
          <button className="cluster-switch" onClick={() => { setClusterOpen((open) => !open); setProfileOpen(false); }} aria-expanded={clusterOpen} aria-haspopup="listbox">
            <div className="cluster-icon"><Server size={16} /></div>
            <div className="cluster-copy"><span>CONFIGURED CLUSTER</span><strong>{activeCluster?.name || "No cluster selected"}</strong></div>
            <ChevronDown size={15} className={`muted-icon ${clusterOpen ? "rotated" : ""}`} />
          </button>
          {clusterOpen && <div className="sidebar-popover cluster-popover" role="listbox" aria-label="Available clusters">
            <div className="popover-label">MONITORED CLUSTERS</div>
            {clustersData.clusters.filter((cluster) => cluster.enabled).map((cluster) => <button key={cluster.id} className={`cluster-option ${activeClusterId === cluster.id ? "selected" : ""}`} role="option" aria-selected={activeClusterId === cluster.id} onClick={() => { setSelectedCluster(cluster.id); setClusterOpen(false); setNotice(`${cluster.name} selected.`); }}>
              <span className="cluster-option-icon"><Cloud size={14} /></span>
              <span><strong>{cluster.name}</strong><small>{activeClusterId === cluster.id && telemetry.overview ? "Prometheus connected" : cluster.status === "healthy" ? "Healthy" : cluster.status === "unavailable" ? "Unavailable" : "Not tested"}</small></span>
              {activeClusterId === cluster.id && <CheckCircle2 size={14} />}
            </button>)}
            {!clustersData.clusters.length && <div className="popover-empty"><CircleHelp size={14} />Add a cluster first</div>}
            <button className="popover-add-cluster" onClick={() => selectView("Dashboard")}><Plus size={13} />Manage clusters</button>
          </div>}
        </div>
        <div className="nav-caption">WORKSPACE</div>
        <nav className="nav-list" aria-label="Workspace sections">
          {navItems.map(({ label, icon: Icon }) => (
            <button key={label} onClick={() => selectView(label)} className={`nav-item ${active === label ? "active" : ""}`} aria-current={active === label ? "page" : undefined}>
              <Icon size={18} strokeWidth={1.9} /><span>{label}</span>
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-tip"><div className="tip-icon"><Sparkles size={16} /></div><strong>Smarter resource planning</strong><p>Get clear, explainable recommendations from your live workload metrics.</p><button onClick={() => selectView("AI insights")}>Explore insights <ArrowUpRight size={13} /></button></div>
          <div className="profile-menu-wrap">
            <button className="profile-row" onClick={() => { setProfileOpen((open) => !open); setClusterOpen(false); }} aria-expanded={profileOpen} aria-haspopup="menu">
              <div className="avatar">YD</div><div><strong>Workspace Admin</strong><span>Administrator</span></div><MoreHorizontal size={18} className="muted-icon" />
            </button>
            {profileOpen && <div className="sidebar-popover profile-popover" role="menu">
              <div className="profile-popover-heading"><span className="avatar"><UserRound size={14} /></span><span><strong>Workspace Admin</strong><small>Administrator access</small></span></div>
              <button role="menuitem" onClick={() => selectView("Settings")}><Settings2 size={14} />Workspace settings</button>
              <button role="menuitem" onClick={() => setNotice("Your profile is managed by the configured OIDC provider.")}><KeyRound size={14} />Authentication details</button>
            </div>}
          </div>
        </div>
      </aside>

      {mobileNav && <button aria-label="Close menu overlay" className="mobile-scrim" onClick={() => setMobileNav(false)} />}
      <section className="main-area">
        <header className="topbar">
          <div className="topbar-left"><button className="icon-button mobile-menu" onClick={() => setMobileNav(true)} aria-label="Open navigation"><Menu size={20} /></button><span className="breadcrumb">Workspace</span><span className="crumb-slash">/</span><strong>{active}</strong></div>
          <div className="topbar-right"><div className="live-indicator"><i /> {telemetry.overview ? "Prometheus connected" : telemetry.loading ? "Checking telemetry" : "Telemetry unavailable"}</div><ThemeToggle /><button className="icon-button notification-button" aria-label="Notifications" onClick={() => setNotice("You’re all caught up. No new notifications.")}><Bell size={18} /><b /></button><AuthControls /></div>
        </header>

        <div className="content">
          <div className="page-heading">
            <div><div className="eyebrow">{today || "CURRENT DATE"} <span>·</span> {viewCopy[active].eyebrow}</div><h1>{viewCopy[active].title}</h1><p>{viewCopy[active].description}</p></div>
            <span className="date-button snapshot-badge"><Activity size={15} /> Live snapshot</span>
          </div>

          {notice && <div className="notice"><Check size={15} />{notice}<button onClick={() => setNotice("")} aria-label="Dismiss"><X size={15} /></button></div>}

          {active === "Overview" ? <>
            <LiveMonitoring data={telemetry} />
            <LiveRecommendations clusterId={activeClusterId || undefined} />
            <GovernancePanel />
            {telemetry.overview ? <OverviewData overview={telemetry.overview} workloads={telemetry.workloads} query={query} filtered={filtered} onQueryChange={setQuery} onReset={() => setQuery("")} onOpenWorkloads={() => selectView("Workloads")} /> : <TelemetryBoundary loading={telemetry.loading} error={telemetry.error} />}
          </>            : active === "Dashboard" ? <ClustersView clusters={clustersData.clusters} loading={clustersData.loading} error={clustersData.error} onCreate={clustersData.createCluster} onUpdate={clustersData.updateCluster} onDelete={clustersData.deleteCluster} onTest={clustersData.testCluster} onTestSaved={clustersData.testSavedCluster} onRefresh={clustersData.refresh} onNotice={setNotice} />
            : active === "Workloads" ? <WorkloadsView data={telemetry} filtered={filtered} query={query} onQueryChange={setQuery} onReset={() => setQuery("")} onOpenMonitoring={() => selectView("Monitoring")} />
            : active === "Monitoring" ? <MonitoringView data={telemetry} />
            : active === "AI insights" ? <InsightsView clusterId={activeClusterId || undefined} onOpenPolicies={() => selectView("Policies")} />
            : active === "Policies" ? <PoliciesView />
            : <SettingsView selectedCluster={activeCluster?.name || "None"} onOpenMonitoring={() => selectView("Monitoring")} onShowNotice={setNotice} />}
          <footer className="footer"><span>© 2026 KubePilot AI</span><span><i /> Recommendation-only mode <span className="footer-divider">·</span> <a href="https://github.com/yantodev/kubepilot-ai" target="_blank" rel="noreferrer">Documentation <ArrowUpRight size={11} /></a></span></footer>
        </div>
      </section>
    </main>
  );
}

function OverviewData({ overview, workloads, query, filtered, onQueryChange, onReset, onOpenWorkloads }: { overview: MonitoringOverview; workloads: MonitoringWorkload[]; query: string; filtered: MonitoringWorkload[]; onQueryChange: (value: string) => void; onReset: () => void; onOpenWorkloads: () => void }) {
  const healthy = overview.nodes_total > 0 && overview.nodes_ready === overview.nodes_total && overview.pods_pending === 0;
  const observed = formatObservedAt(overview.observed_at);
  const topWorkloads = [...workloads].sort((left, right) => (right.cpu_millicores ?? 0) - (left.cpu_millicores ?? 0)).slice(0, 8);
  return <>
    <div className="metric-grid">
      <Metric icon={<Boxes size={17} />} label="Live pod series" value={String(workloads.length)} detail={`Observed ${observed}`} />
      <Metric icon={<Cpu size={17} />} label="CPU consumption" value={overview.cpu_cores.toFixed(2)} suffix="cores" detail="Current Prometheus snapshot" />
      <Metric icon={<HardDrive size={17} />} label="Memory working set" value={overview.memory_mib.toLocaleString()} suffix="MiB" detail="Current Prometheus snapshot" />
      <Metric icon={<Server size={17} />} label="Ready nodes" value={`${overview.nodes_ready}/${overview.nodes_total}`} detail="Current Prometheus snapshot" />
    </div>
    <div className="overview-grid">
      <section className="panel usage-panel">
        <div className="panel-heading"><div><h2>Current workload utilization</h2><p>Top live pod series by CPU consumption · observed {observed}</p></div><span className="source-readonly">PROMETHEUS</span></div>
        <div className="snapshot-list">{topWorkloads.map((workload) => <div className="snapshot-row" key={`${workload.namespace}/${workload.pod}`}><div className="workload-name"><div className="workload-icon"><Boxes size={15} /></div><div><strong>{workload.pod}</strong><span>{workload.namespace}</span></div></div><div className="snapshot-values"><span>{formatMetric(workload.cpu_millicores, "m CPU")}</span><span>{formatMetric(workload.memory_mib, "MiB")}</span></div></div>)}{!topWorkloads.length && <div className="empty-state">No live pod metrics returned.</div>}</div>
        <div className="live-foot"><span><i /> Snapshot observed {observed}</span><span>Read-only Prometheus data</span></div>
      </section>
      <section className="panel health-panel">
        <div className="panel-heading"><div><h2>Cluster health</h2><p>Derived only from current Prometheus counts</p></div><ShieldCheck size={20} className="policy-icon" /></div>
        <div className="health-summary health-summary-wide"><span className={`health-state ${healthy ? "healthy" : "warning"}`}><i />{healthy ? "HEALTHY" : "REVIEW"}</span><strong>{healthy ? "All reported nodes are ready" : "Telemetry needs review"}</strong><span>{overview.pods_pending} pending pods · observed {observed}</span></div>
        <div className="health-list"><HealthRow label="Nodes ready" value={`${overview.nodes_ready} / ${overview.nodes_total}`} /><HealthRow label="Pods running" value={String(overview.pods_running)} /><HealthRow label="Pods pending" value={String(overview.pods_pending)} warning={overview.pods_pending > 0} /><HealthRow label="Live pod series" value={String(workloads.length)} /></div>
      </section>
    </div>
    <LiveWorkloadTable workloads={workloads} filtered={filtered} query={query} onQueryChange={onQueryChange} onReset={onReset} compact onOpenWorkloads={onOpenWorkloads} />
    <section className="panel read-only-panel"><div className="panel-heading"><div><h2>Overview data boundary</h2><p>No simulated operational values</p></div><Activity size={19} className="policy-icon" /></div><p>Overview cards and workload rows above use the current Prometheus snapshot. Historical utilization, SLO compliance, alert counts and optimization scores are intentionally omitted because the API does not expose those series yet.</p><div className="policy-note"><ShieldCheck size={14} /> Values are read only · no Kubernetes changes</div></section>
  </>;
}

function TelemetryBoundary({ loading, error }: { loading: boolean; error: string }) {
  return <section className="panel read-only-panel telemetry-boundary" role="status"><div className="panel-heading"><div><h2>{loading ? "Waiting for live telemetry" : "Live telemetry unavailable"}</h2><p>Overview values are hidden until the snapshot is valid.</p></div><Activity size={19} className="policy-icon" /></div><p>{error || "Connect the KubePilot API to Prometheus, then refresh this page."}</p><div className="policy-note"><ShieldCheck size={14} /> No fallback or sample data is displayed</div></section>;
}

function Metric({ icon, label, value, suffix, detail }: { icon: React.ReactNode; label: string; value: string; suffix?: string; detail: string }) {
  return <section className="panel metric-card"><div className="metric-top"><span className="metric-icon">{icon}</span><span className="metric-live-state"><i /> LIVE</span></div><div className="metric-value">{value}<small>{suffix}</small></div><div className="metric-label">{label}</div><div className="metric-detail">{detail}</div></section>;
}

function HealthRow({ label, value, warning }: { label: string; value: string; warning?: boolean }) {
  return <div className="health-row"><span>{label}</span><strong className={warning ? "warning-text" : ""}>{value}</strong></div>;
}

function formatObservedAt(value: string) {
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? "unknown time" : parsed.toLocaleTimeString();
}

function formatMetric(value: number | undefined, suffix: string) {
  return value === undefined ? `— ${suffix}` : `${value.toLocaleString(undefined, { maximumFractionDigits: 1 })} ${suffix}`;
}

function LiveWorkloadTable({ workloads, filtered, query, onQueryChange, onReset, compact = false, onOpenWorkloads }: { workloads: MonitoringWorkload[]; filtered: MonitoringWorkload[]; query: string; onQueryChange: (value: string) => void; onReset: () => void; compact?: boolean; onOpenWorkloads?: () => void }) {
  const rows = compact ? filtered.slice(0, 8) : filtered;
  return <section className="panel workload-panel">
    <div className="panel-heading workload-heading"><div><h2>Live workload telemetry</h2><p>{compact ? "Current pod-level metrics from Prometheus" : "Search current pod-level metrics from Prometheus"}</p></div><div className="table-actions"><label className="search-box"><Search size={15} /><input aria-label="Search live workloads" placeholder="Search pods..." value={query} onChange={(event) => onQueryChange(event.target.value)} /></label><button className="filter-button" onClick={onReset}>Reset <X size={13} /></button></div></div>
    <div className="table-scroll"><table><thead><tr><th>POD</th><th>CPU</th><th>MEMORY</th><th>CPU P95</th><th>MEMORY P95</th><th>METRIC AGE</th></tr></thead><tbody>{rows.map((workload) => { const stale = workload.metrics_age_seconds !== undefined && workload.metrics_age_seconds > 300; return <tr key={`${workload.namespace}/${workload.pod}`}><td><div className="workload-name"><div className="workload-icon"><Boxes size={15} /></div><div><strong>{workload.pod}</strong><span>{workload.namespace}</span></div></div></td><td className="metric-cell">{formatMetric(workload.cpu_millicores, "m")}</td><td className="metric-cell">{formatMetric(workload.memory_mib, "MiB")}</td><td className="metric-cell">{formatMetric(workload.cpu_p95_millicores, "m")}</td><td className="metric-cell">{formatMetric(workload.memory_p95_mib, "MiB")}</td><td><span className={`telemetry-age ${stale ? "stale" : ""}`}>{formatMetric(workload.metrics_age_seconds, "s")}</span></td></tr>; })}</tbody></table>{!rows.length && <div className="empty-state">{query ? `No live pods match “${query}”.` : "No live workload metrics returned."}</div>}</div>
    <div className="table-footer"><span>Showing <strong>{rows.length}</strong> of {workloads.length} live pod series <span className="demo-tag">PROMETHEUS</span></span>{compact && onOpenWorkloads ? <button onClick={onOpenWorkloads}>View all live workloads <ArrowUpRight size={14} /></button> : <span>Read-only telemetry</span>}</div>
  </section>;
}

function WorkloadsView({ data, filtered, query, onQueryChange, onReset, onOpenMonitoring }: { data: MonitoringData; filtered: MonitoringWorkload[]; query: string; onQueryChange: (value: string) => void; onReset: () => void; onOpenMonitoring: () => void }) {
  return <div className="view-stack">
    {data.overview ? <LiveWorkloadTable workloads={data.workloads} filtered={filtered} query={query} onQueryChange={onQueryChange} onReset={onReset} /> : <TelemetryBoundary loading={data.loading} error={data.error} />}
    <section className="panel read-only-panel"><div className="panel-heading"><div><h2>Live data boundary</h2><p>Operational decisions must use Prometheus telemetry.</p></div><Cloud size={19} className="policy-icon" /></div><p>Workload rows are current pod-level telemetry. Historical trends and deployment ownership are not inferred when the API does not provide them.</p><button className="select-button" onClick={onOpenMonitoring}>Open live monitoring <ArrowUpRight size={13} /></button></section>
  </div>;
}

function MonitoringView({ data }: { data: MonitoringData }) {
  return <div className="view-stack">
    <LiveMonitoring data={data} />
    <section className="panel read-only-panel"><div className="panel-heading"><div><h2>Monitoring contract</h2><p>Safe operational visibility</p></div><ShieldCheck size={19} className="policy-icon" /></div><div className="policy-row"><span><Check size={14} /> Prometheus data is read only</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> Stale metrics fail closed</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> Kubernetes writes are disabled</span><b>Disabled</b></div><div className="policy-note"><Activity size={14} /> Refresh interval · 30 seconds</div></section>
  </div>;
}

function InsightsView({ onOpenPolicies, clusterId }: { onOpenPolicies: () => void; clusterId?: string }) {
  return <div className="view-stack">
    <LiveRecommendations clusterId={clusterId} />
    <section className="insight-card insight-card-wide"><div className="insight-symbol"><Sparkles size={18} /></div><div className="insight-content"><div className="insight-label">HOW RECOMMENDATIONS WORK</div><h3>Evidence first, changes never automatic</h3><p>CPU and memory candidates are calculated deterministically from fresh P95 metrics. Stale data, OOM events, and policy concerns block a candidate for investigation.</p><button onClick={onOpenPolicies}>Review policy guardrails <ArrowUpRight size={14} /></button></div><div className="insight-decoration"><Zap size={78} /></div></section>
  </div>;
}

function PoliciesView() {
  return <div className="view-stack">
    <GovernancePanel />
    <section className="panel policy-panel"><div className="panel-heading"><div><h2>Policy guardrails</h2><p>Controls that keep recommendations explainable and safe</p></div><ShieldCheck size={20} className="policy-icon" /></div><div className="policy-row"><span><Check size={14} /> Stale metrics protection</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> SLO breach detection</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> OOM event protection</span><b>Enabled</b></div><div className="policy-row"><span><Check size={14} /> Namespace-scoped approvals</span><b>Enabled</b></div><div className="policy-note"><ShieldCheck size={14} /> Approval records intent only · no cluster changes</div></section>
  </div>;
}

function SettingsView({ selectedCluster, onOpenMonitoring, onShowNotice }: { selectedCluster: string; onOpenMonitoring: () => void; onShowNotice: (message: string) => void }) {
  const oidcConfigured = Boolean(process.env.NEXT_PUBLIC_OIDC_AUTHORITY && process.env.NEXT_PUBLIC_OIDC_CLIENT_ID);
  return <div className="view-stack settings-stack">
    <section className="panel settings-panel"><div className="panel-heading"><div><h2>Workspace settings</h2><p>Local preferences are saved in this browser.</p></div><Settings2 size={19} className="policy-icon" /></div>
      <div className="settings-row"><div className="settings-row-icon"><Palette size={16} /></div><div><strong>Appearance</strong><span>Switch between system, light and dark themes.</span></div><ThemeToggle /></div>
      <div className="settings-row"><div className="settings-row-icon"><Server size={16} /></div><div><strong>Active cluster</strong><span>Telemetry and recommendations use the cluster selected in the sidebar.</span></div><b className="settings-value">{selectedCluster}</b></div>
      <div className="settings-row"><div className="settings-row-icon"><KeyRound size={16} /></div><div><strong>Authentication</strong><span>{oidcConfigured ? "OIDC Authorization Code + PKCE is configured." : "Local development mode is active; OIDC variables are not configured."}</span></div><b className="settings-value">{oidcConfigured ? "OIDC" : "LOCAL"}</b></div>
      <div className="settings-actions"><button className="select-button" onClick={onOpenMonitoring}><Activity size={13} /> Check live telemetry</button><button className="filter-button" onClick={() => onShowNotice("Workspace preferences are stored locally in this browser.")}><CheckCircle2 size={13} /> Verify preferences</button></div>
    </section>
    <section className="panel read-only-panel"><div className="panel-heading"><div><h2>Safety mode</h2><p>Current product boundary</p></div><ShieldCheck size={19} className="policy-icon" /></div><p>KubePilot is running in recommendation-only mode. The frontend can inspect telemetry and request approvals, but it cannot mutate Kubernetes resources.</p><div className="policy-note"><ShieldCheck size={14} /> Kubernetes writer · not configured</div></section>
  </div>;
}
