"use client";

import { Activity, AlertCircle, Boxes, Cpu, HardDrive, RefreshCw, Server } from "lucide-react";

import type { MonitoringData } from "./use-monitoring-data";

export default function LiveMonitoring({ data }: { data: MonitoringData }) {
  const { overview, workloads, error, loading, observedAt, refresh } = data;
  const updated = observedAt ? new Date(observedAt).toLocaleTimeString() : "—";

  return (
    <section className="panel live-panel">
      <div className="panel-heading">
        <div><h2><Activity size={15} /> Live cluster telemetry</h2><p>Kubernetes API + metrics-server · refresh interval 30 seconds</p></div>
        <div className="live-heading-actions">
          <span className={overview ? "live-state connected" : "live-state"}><i />{overview ? "Connected" : loading ? "Checking" : "Unavailable"}</span>
          <button className="select-button live-refresh" onClick={() => void refresh()} disabled={loading} aria-label="Refresh live telemetry"><RefreshCw size={13} />Refresh</button>
        </div>
      </div>
      {error && <div className="live-error" role="alert"><AlertCircle size={15} />{error}</div>}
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
          {!workloads.length && <p className="live-empty">No pod metrics returned. Check that metrics-server is installed and serving the Metrics API.</p>}
        </div>
        <div className="live-foot"><span><i /> Last successful refresh {updated}</span><span>Source: Kubernetes API + metrics-server · read only</span></div>
      </> : <div className="live-empty"><RefreshCw size={16}/> Waiting for a successful Kubernetes response. No telemetry values are displayed until the API returns a valid snapshot.</div>}
    </section>
  );
}
