"use client";

import { useAuth } from "./auth-provider";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ClipboardCheck, RefreshCw, ShieldAlert, Sparkles } from "lucide-react";

type Recommendation = {
  namespace: string; workload: string; mode: string;
  metrics: { cpu_p95_millicores: number; memory_p95_mib: number; metrics_age_seconds: number; cpu_request_millicores?: number; memory_request_mib?: number; cpu_throttling_ratio?: number; oom_count_24h?: number | null };
  recommendation: { cpu_request_millicores: number | null; memory_request_mib: number | null; rationale: string[]; requires_investigation: boolean };
  status: "health" | "warning" | "danger";
  analysis?: AIAnalysis;
  analysis_error?: string;
};

type AIAnalysis = {
  summary: string;
  priority: "low" | "medium" | "high";
  confidence: "low" | "medium" | "high";
  risks: string[];
  next_steps: string[];
  source: "llm";
};

const API = "/api";
async function apiError(response: Response, fallback: string) {
  const body = await response.json().catch(() => null);
  return typeof body?.detail === "string" ? body.detail : fallback;
}

export default function LiveRecommendations({ clusterId }: { clusterId?: string }) {
  const { apiFetch, ready } = useAuth();
  const [items, setItems] = useState<Recommendation[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitted, setSubmitted] = useState<string[]>([]);
  const [busy, setBusy] = useState("");
  const [analyses, setAnalyses] = useState<Record<string, AIAnalysis>>({});
  const [analysisErrors, setAnalysisErrors] = useState<Record<string, string>>({});
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const pageSize = 5;
  const scope = useRef({ clusterId, apiFetch, ready });
  const generation = useRef(0);
  const sequence = useRef(0);
  const actionBusy = useRef(false);
  if (scope.current.clusterId !== clusterId || scope.current.apiFetch !== apiFetch || scope.current.ready !== ready) {
    generation.current++;
    scope.current = { clusterId, apiFetch, ready };
  }

  const analyze = async (item: Recommendation) => {
    if (!clusterId || !ready || actionBusy.current || loading) return;
    actionBusy.current = true;
    const started = generation.current;
    const key = item.namespace + "/" + item.workload;
    setBusy(`ai:${key}`);
    setAnalysisErrors((current) => ({ ...current, [key]: "" }));
    try {
      const response = await apiFetch(`${API}/v1/recommendations/ai-analysis`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cluster_id: clusterId, namespace: item.namespace, workload: item.workload }),
      });
      if (!response.ok) {
        throw new Error(await apiError(response, "LLM analysis failed."));
      }
      const payload = await response.json() as { analysis?: AIAnalysis };
      if (!payload.analysis || payload.analysis.source !== "llm") throw new Error("LLM returned incomplete analysis.");
      if (started === generation.current) setAnalyses((current) => ({ ...current, [key]: payload.analysis as AIAnalysis }));
    } catch (caught) {
      if (started === generation.current) setAnalysisErrors((current) => ({ ...current, [key]: caught instanceof Error ? caught.message : "LLM analysis failed." }));
    } finally {
      if (started === generation.current) { actionBusy.current = false; setBusy(""); }
    }
  };

  const refresh = async (targetPage = page) => {
    if (!ready || actionBusy.current) return;
    const started = generation.current, request = ++sequence.current;
    const current = () => started === generation.current && request === sequence.current;
    setLoading(true);
    try {
      if (!clusterId) throw new Error("No monitoring cluster is configured. Open Clusters to add a Prometheus target.");
      const response = await apiFetch(`${API}/v1/recommendations/live?cluster_id=${encodeURIComponent(clusterId)}&page=${targetPage}&limit=${pageSize}`);
      if (!response.ok) throw new Error(await apiError(response, "Recommendations unavailable. Operator/admin authentication and Prometheus metrics are required."));
      const payload = await response.json() as { items?: Recommendation[]; page?: number; total?: number; has_more?: boolean };
      if (!current()) return;
      setItems(Array.isArray(payload.items) ? payload.items : []);
      setPage(payload.page || targetPage);
      setTotal(payload.total || 0);
      setHasMore(Boolean(payload.has_more));
      const serverAnalyses: Record<string, AIAnalysis> = {};
      const serverErrors: Record<string, string> = {};
      for (const item of payload.items || []) {
        const key = item.namespace + "/" + item.workload;
        if (item.analysis) serverAnalyses[key] = item.analysis;
        if (item.analysis_error) serverErrors[key] = item.analysis_error;
      }
      setAnalyses(serverAnalyses);
      setAnalysisErrors(serverErrors);
      setError("");
    } catch (e) {
      if (current()) { setItems([]); setTotal(0); setHasMore(false); setError(e instanceof Error ? e.message : "Unable to load recommendations"); }
    } finally {
      if (current()) setLoading(false);
    }
  };

  useEffect(() => {
    setPage(1); setItems([]); setSubmitted([]); setAnalyses({}); setAnalysisErrors({}); setBusy(""); setError(""); setTotal(0); setHasMore(false); setLoading(true); actionBusy.current = false;
    void refresh(1);
    return () => { generation.current++; sequence.current++; };
  }, [apiFetch, clusterId, ready]);

  const requestApproval = async (item: Recommendation) => {
    if (!clusterId || !ready || loading || actionBusy.current || item.metrics.oom_count_24h == null || item.recommendation.requires_investigation || item.recommendation.cpu_request_millicores === null || item.recommendation.memory_request_mib === null) return;
    actionBusy.current = true;
    const started = generation.current;
    const key = item.namespace + "/" + item.workload;
    setBusy(key);
    try {
      const response = await apiFetch(`${API}/v1/governance/change-requests`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          cluster_id: clusterId,
          namespace: item.namespace,
          workload: item.workload,
          cpu_request_millicores: item.recommendation.cpu_request_millicores,
          memory_request_mib: item.recommendation.memory_request_mib,
          rationale: item.recommendation.rationale,
        }),
      });
      if (!response.ok) throw new Error(await apiError(response, "Could not submit approval request. Refresh evidence and verify API permissions."));
      if (started === generation.current) { setSubmitted((current) => [...current, key]); setError(""); }
    } catch (e) {
      if (started === generation.current) setError(e instanceof Error ? e.message : "Request failed");
    } finally {
      if (started === generation.current) { actionBusy.current = false; setBusy(""); }
    }
  };

  return (
    <section className="panel recommendations-panel">
      <div className="panel-heading">
        <div><h2><Sparkles size={15}/> Recommendations from live metrics</h2><p>Deterministic P95 right-sizing candidates · no automatic changes</p></div>
        <button className="select-button" onClick={() => void refresh()} disabled={!ready || loading || Boolean(busy)}><RefreshCw size={13}/> Refresh</button>
      </div>
      {error && <div className="live-error"><ShieldAlert size={15}/>{error}</div>}
      {loading && !items.length && <div className="live-empty"><RefreshCw size={15}/> Loading Prometheus-derived recommendations…</div>}
      {!loading && !error && !items.length && <div className="live-empty">No eligible workload recommendations. Check Prometheus P95 recording/query availability.</div>}
      <div className="recommendation-list">
        {items.slice(0, pageSize).map((item) => {
          const key = item.namespace + "/" + item.workload;
          const blocked = item.recommendation.requires_investigation || item.recommendation.cpu_request_millicores === null;
          const missingSafety = item.metrics.oom_count_24h == null;
          return <article className="recommendation-item" key={key}>
            <div className="recommendation-main">
              <div className="recommendation-title"><strong>{item.workload}</strong><span>{item.namespace}</span><span className={`recommendation-status ${item.status}`}>{item.status}</span></div>
              <div className="recommendation-metrics">P95 CPU {item.metrics.cpu_p95_millicores.toFixed(0)}m · P95 memory {item.metrics.memory_p95_mib.toFixed(0)} MiB · current request {item.metrics.cpu_request_millicores?.toFixed(0) ?? "—"}m / {item.metrics.memory_request_mib?.toFixed(0) ?? "—"} MiB · throttling {item.metrics.cpu_throttling_ratio === undefined ? "—" : `${(item.metrics.cpu_throttling_ratio * 100).toFixed(1)}%`} · OOM 24h {item.metrics.oom_count_24h == null ? "Unknown" : item.metrics.oom_count_24h} · age {item.metrics.metrics_age_seconds}s</div>
              {missingSafety && <p className="approval-block-reason">OOM evidence is missing. Approval is blocked until kube-state-metrics provides explicit safety evidence.</p>}
              {item.recommendation.rationale.map((reason, index) => <p key={index}>{reason}</p>)}
              {analyses[key] && <div className="ai-analysis-card"><div className="ai-analysis-top"><strong>AI analysis</strong><span className={`ai-priority ${analyses[key].priority}`}>{analyses[key].priority} priority · {analyses[key].confidence} confidence</span></div><p>{analyses[key].summary}</p>{analyses[key].risks.length > 0 && <div><b>Risks</b><ul>{analyses[key].risks.map((risk, index) => <li key={index}>{risk}</li>)}</ul></div>}{analyses[key].next_steps.length > 0 && <div><b>Next steps</b><ul>{analyses[key].next_steps.map((step, index) => <li key={index}>{step}</li>)}</ul></div>}<small>LLM explains the evidence; deterministic recommendation remains authoritative.</small></div>}
              {analysisErrors[key] && <div className="live-error"><ShieldAlert size={13}/>{analysisErrors[key]}</div>}
            </div>
            <div className="recommendation-candidate">
              {blocked ? <><span className="investigation-label"><AlertTriangle size={13}/> Investigation required</span><small>No resource candidate generated</small></> :
                <><b>{item.recommendation.cpu_request_millicores}m CPU</b><b>{item.recommendation.memory_request_mib} MiB RAM</b>
                  <button disabled={missingSafety || !ready || loading || Boolean(busy) || submitted.includes(key)} onClick={() => requestApproval(item)}>
                    {submitted.includes(key) ? <><CheckCircle2 size={13}/> Submitted</> : <><ClipboardCheck size={13}/> Request approval</>}
                  </button></>}
              {item.status === "health" && <button className="ai-analyze-button" disabled={!ready || loading || Boolean(busy)} onClick={() => void analyze(item)}>
                <Sparkles size={13}/>{busy === `ai:${key}` ? "Analyzing…" : analyses[key] ? "Analyze again" : "Analyze with AI"}
              </button>}
            </div>
          </article>;
        })}
      </div>
      <div className="recommendations-pagination"><span>{total === 0 ? "0 items" : `${((page - 1) * pageSize) + 1}–${Math.min(page * pageSize, total)} of ${total}`}</span><div><button className="filter-button" disabled={loading || page <= 1} onClick={() => void refresh(page - 1)}>Previous</button><span>Page {page}</span><button className="filter-button" disabled={loading || !hasMore} onClick={() => void refresh(page + 1)}>Next</button></div></div>
      <div className="live-foot"><span>Recommendations are proposals only.</span><span>Danger/warning items are analyzed automatically; health items can be analyzed manually.</span></div>
    </section>
  );
}
