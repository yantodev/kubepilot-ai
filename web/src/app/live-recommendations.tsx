"use client";

import { useAuth } from "./auth-provider";

import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ClipboardCheck, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";

type Recommendation = {
  namespace: string; workload: string; mode: string;
  metrics: { cpu_p95_millicores: number; memory_p95_mib: number; metrics_age_seconds: number; cpu_request_millicores?: number; memory_request_mib?: number; cpu_throttling_ratio?: number; oom_count_24h?: number };
  recommendation: { cpu_request_millicores: number | null; memory_request_mib: number | null; rationale: string[]; requires_investigation: boolean };
};
const API = "/api";

export default function LiveRecommendations({ clusterId }: { clusterId?: string }) {
  const { apiFetch } = useAuth();
  const [items, setItems] = useState<Recommendation[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitted, setSubmitted] = useState<string[]>([]);
  const [busy, setBusy] = useState("");

  const refresh = async () => {
    setLoading(true);
    try {
      if (!clusterId) throw new Error("No monitoring cluster is configured. Open Clusters to add a Prometheus target.");
      const response = await apiFetch(`${API}/v1/recommendations/live?cluster_id=${encodeURIComponent(clusterId)}`);
      if (!response.ok) throw new Error("Recommendations unavailable. Operator/admin authentication and Prometheus metrics are required.");
      const payload = await response.json();
      setItems(payload.items || []);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load recommendations");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { refresh(); }, [apiFetch, clusterId]);

  const requestApproval = async (item: Recommendation) => {
    const key = item.namespace + "/" + item.workload;
    setBusy(key);
    try {
      const response = await apiFetch(`${API}/v1/governance/change-requests`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          namespace: item.namespace,
          workload: item.workload,
          cpu_request_millicores: item.recommendation.cpu_request_millicores,
          memory_request_mib: item.recommendation.memory_request_mib,
          rationale: item.recommendation.rationale,
        }),
      });
      if (!response.ok) throw new Error("Could not submit approval request. Verify operator authentication and API permissions.");
      setSubmitted((current) => [...current, key]);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      setBusy("");
    }
  };

  return (
    <section className="panel recommendations-panel">
      <div className="panel-heading">
        <div><h2><Sparkles size={15}/> Recommendations from live metrics</h2><p>Deterministic P95 right-sizing candidates · no automatic changes</p></div>
        <button className="select-button" onClick={refresh} disabled={loading}><RefreshCw size={13}/> Refresh</button>
      </div>
      {error && <div className="live-error"><ShieldAlert size={15}/>{error}</div>}
      {loading && !items.length && <div className="live-empty"><RefreshCw size={15}/> Loading Prometheus-derived recommendations…</div>}
      {!loading && !error && !items.length && <div className="live-empty">No eligible workload recommendations. Check Prometheus P95 recording/query availability.</div>}
      <div className="recommendation-list">
        {items.slice(0, 10).map((item) => {
          const key = item.namespace + "/" + item.workload;
          const blocked = item.recommendation.requires_investigation || item.recommendation.cpu_request_millicores === null;
          return <article className="recommendation-item" key={key}>
            <div className="recommendation-main">
              <div className="recommendation-title"><strong>{item.workload}</strong><span>{item.namespace}</span></div>
              <div className="recommendation-metrics">P95 CPU {item.metrics.cpu_p95_millicores.toFixed(0)}m · P95 memory {item.metrics.memory_p95_mib.toFixed(0)} MiB · current request {item.metrics.cpu_request_millicores?.toFixed(0) ?? "—"}m / {item.metrics.memory_request_mib?.toFixed(0) ?? "—"} MiB · throttling {item.metrics.cpu_throttling_ratio === undefined ? "—" : `${(item.metrics.cpu_throttling_ratio * 100).toFixed(1)}%`} · OOM 24h {item.metrics.oom_count_24h === undefined ? "—" : item.metrics.oom_count_24h} · age {item.metrics.metrics_age_seconds}s</div>
              {item.recommendation.rationale.map((reason, index) => <p key={index}>{reason}</p>)}
            </div>
            <div className="recommendation-candidate">
              {blocked ? <><span className="investigation-label"><AlertTriangle size={13}/> Investigation required</span><small>No resource candidate generated</small></> :
                <><b>{item.recommendation.cpu_request_millicores}m CPU</b><b>{item.recommendation.memory_request_mib} MiB RAM</b>
                  <button disabled={busy === key || submitted.includes(key)} onClick={() => requestApproval(item)}>
                    {submitted.includes(key) ? <><CheckCircle2 size={13}/> Submitted</> : <><ClipboardCheck size={13}/> Request approval</>}
                  </button></>}
            </div>
          </article>;
        })}
      </div>
      <div className="live-foot"><span>Recommendations are proposals only.</span><span>Approval does not apply Kubernetes changes in this release.</span></div>
    </section>
  );
}
