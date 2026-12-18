"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./auth-provider";

export type MonitoringOverview = {
  observed_at: string;
  source: "prometheus";
  cpu_cores: number;
  memory_mib: number;
  pods_running: number;
  pods_pending: number;
  nodes_ready: number;
  nodes_total: number;
};

export type MonitoringWorkload = {
  namespace: string;
  pod: string;
  cpu_millicores?: number;
  memory_mib?: number;
  cpu_p95_millicores?: number;
  memory_p95_mib?: number;
  metrics_age_seconds?: number;
  cpu_request_millicores?: number;
  memory_request_mib?: number;
  cpu_throttling_ratio?: number;
  oom_count_24h?: number;
};

export type MonitoringData = {
  overview: MonitoringOverview | null;
  workloads: MonitoringWorkload[];
  loading: boolean;
  error: string;
  observedAt: string;
  refresh: () => Promise<void>;
};

const API = "/api";

function isFiniteNonNegative(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function isNonNegativeInteger(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 0;
}

function isOverview(value: unknown): value is MonitoringOverview {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<MonitoringOverview>;
  const podsRunning = candidate.pods_running;
  const podsPending = candidate.pods_pending;
  const nodesReady = candidate.nodes_ready;
  const nodesTotal = candidate.nodes_total;
  return candidate.source === "prometheus" &&
    typeof candidate.observed_at === "string" && !Number.isNaN(Date.parse(candidate.observed_at)) &&
    isFiniteNonNegative(candidate.cpu_cores) && isFiniteNonNegative(candidate.memory_mib) &&
    isNonNegativeInteger(podsRunning) && isNonNegativeInteger(podsPending) &&
    isNonNegativeInteger(nodesReady) && isNonNegativeInteger(nodesTotal) && nodesTotal > 0 &&
    podsRunning + podsPending >= podsRunning && nodesReady <= nodesTotal;
}

function isOptionalMetric(value: unknown, integer = false): boolean {
  return value === undefined || (isFiniteNonNegative(value) && (!integer || Number.isInteger(value)));
}

function isWorkload(value: unknown): value is MonitoringWorkload {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<MonitoringWorkload>;
  return typeof candidate.namespace === "string" && candidate.namespace.length > 0 &&
    typeof candidate.pod === "string" && candidate.pod.length > 0 &&
    isOptionalMetric(candidate.cpu_millicores) && isOptionalMetric(candidate.memory_mib) &&
    isOptionalMetric(candidate.cpu_p95_millicores) && isOptionalMetric(candidate.memory_p95_mib) &&
    isOptionalMetric(candidate.metrics_age_seconds) &&
    isOptionalMetric(candidate.cpu_request_millicores) && isOptionalMetric(candidate.memory_request_mib) &&
    isOptionalMetric(candidate.cpu_throttling_ratio) &&
    (candidate.cpu_throttling_ratio === undefined || candidate.cpu_throttling_ratio <= 1) &&
    isOptionalMetric(candidate.oom_count_24h, true);
}

export function useMonitoringData(clusterId?: string): MonitoringData {
  const { apiFetch } = useAuth();
  const [overview, setOverview] = useState<MonitoringOverview | null>(null);
  const [workloads, setWorkloads] = useState<MonitoringWorkload[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [observedAt, setObservedAt] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    try {
      if (!clusterId) {
        throw new Error("No monitoring cluster is configured. Open Clusters to add a Prometheus target.");
      }
      const suffix = `?cluster_id=${encodeURIComponent(clusterId)}`;
      const [summaryResponse, workloadsResponse] = await Promise.all([
        apiFetch(`${API}/v1/monitoring/overview${suffix}`),
        apiFetch(`${API}/v1/monitoring/workloads${suffix}`),
      ]);
      if (!summaryResponse.ok || !workloadsResponse.ok) {
        throw new Error("Prometheus telemetry is unavailable. Check API URL, authentication and scrape targets.");
      }
      const [summary, workloadPayload] = await Promise.all([
        summaryResponse.json() as Promise<unknown>,
        workloadsResponse.json() as Promise<unknown>,
      ]);
      const items = workloadPayload && typeof workloadPayload === "object" &&
        Array.isArray((workloadPayload as { items?: unknown }).items)
        ? (workloadPayload as { items: unknown[] }).items
        : null;
      if (!isOverview(summary) || !items || !items.every(isWorkload)) {
        throw new Error("Prometheus returned incomplete or malformed telemetry. No values were displayed.");
      }
      setOverview(summary);
      setWorkloads(items);
      setObservedAt(summary.observed_at);
      setError("");
    } catch (caught) {
      setOverview(null);
      setWorkloads([]);
      setObservedAt("");
      setError(caught instanceof Error ? caught.message : "Unable to load live telemetry.");
    } finally {
      setLoading(false);
    }
  }, [apiFetch, clusterId]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 30000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return { overview, workloads, loading, error, observedAt, refresh };
}
