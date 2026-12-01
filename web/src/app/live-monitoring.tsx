"use client";

import { useAuth } from "./auth-provider";

import { useEffect, useState } from "react";
import { Activity, AlertCircle, Boxes, Cpu, HardDrive, RefreshCw, Server } from "lucide-react";

type Overview = {
  observed_at: string; source: string; cpu_cores: number; memory_mib: number;
  pods_running: number; pods_pending: number; nodes_ready: number; nodes_total: number;
};
type Workload = { namespace: string; pod: string; cpu_millicores?: number; memory_mib?: number; cpu_p95_millicores?: number; memory_p95_mib?: number };

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";

export default function LiveMonitoring() {
  const { apiFetch } = useAuth();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [workloads, setWorkloads] = useState<Workload[]>([]);
  const [error, setError] = useState("");
  const [updated, setUpdated] = useState("");

  useEffect(() => {
    let active = true;
    const refresh = async () => {
      try {
        const [summaryResponse, workloadsResponse] = await Promise.all([
          apiFetch(`${API}/v1/monitoring/overview`),
          apiFetch(`${API}/v1/monitoring/workloads`),
        ]);
        if (!summaryResponse.ok || !workloadsResponse.ok) throw new Error("API or Prometheus is unavailable. Check API URL, authentication and Prometheus connection.");
        const [summary, workloadPayload] = await Promise.all([summaryResponse.json(), workloadsResponse.json()]);
        if (!active) return;
        setOverview(summary);
        setWorkloads(workloadPayload.items || []);
        setUpdated(new Date().toLocaleTimeString());
        setError("");
      } catch (e) {
        if (active) setError(e instanceof Error ? e.message : "Unable to load live metrics");
      }
    };
    refresh();
    const timer = window.setInterval(refresh, 30000);
    return () => { active = false; window.clearInterval(timer); };
  }, [apiFetch]);

  return (
    <section className="panel live-panel">
      <div className="panel-heading">
        <div><h2><Activity size={15} /> Live cluster telemetry</h2><p>Prometheus · refresh interval 30 seconds</p></div>
        <span className={overview ? "live-state connected" : "live-state"}><i />{overview ? "Connected" : "Waiting for API"}</span>
      </div>
      {error && <div className="live-error"><AlertCircle size={15} />{error}</div>}
      {overview ? <>
        <div className="live-metrics">
          <div><Cpu size={16}/><span>CPU consumption</span><strong>{overview.cpu_cores.toFixed(2)} cores</strong></div>
          <div><HardDrive size={16}/><span>Memory working set</span><strong>{overview.memory_mib.toLocaleString()} MiB</strong></div>
          <div><Boxes size={16}/><span>Running / pending pods</span><strong>{overview.pods_running} / {overview.pods_pending}</strong></div>
          <div><Server size={16}/><span>Ready nodes</span><strong>{overview.nodes_ready} / {overview.nodes_total}</strong></div>
        </div>
        <div className="live-workloads-head"><strong>Live pod-level workload metrics</strong><span>{workloads.length} series</span></div>
        <div className="live-workloads">
          {workloads.slice(0, 8).map((item) => <div className="live-workload" key={item.namespace + "/" + item.pod}>
            <span><b>{item.pod}</b><small>{item.namespace}</small></span>
            <span>{item.cpu_millicores?.toFixed(0) ?? "—"}m CPU</span>
            <span>{item.memory_mib?.toFixed(0) ?? "—"} MiB</span>
          </div>)}
          {!workloads.length && <p className="live-empty">No pod metrics returned. Check kube-state-metrics and cAdvisor scrape targets.</p>}
        </div>
        <div className="live-foot"><span><i /> Last successful refresh {updated}</span><span>Source: Prometheus HTTP API · read only</span></div>
      </> : <div className="live-empty"><RefreshCw size={16}/> Waiting for a successful Prometheus response. Demo values below are not live telemetry.</div>}
    </section>
  );
}
