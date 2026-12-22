"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./auth-provider";

export type MonitoringOverview = {
  observed_at: string;
  source: "kubernetes";
  metrics_source: "metrics-server";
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
  cpu_millicores: number;
  memory_mib: number;
  metrics_age_seconds: number;
  cpu_request_millicores?: number | null;
  memory_request_mib?: number | null;
  cpu_throttling_ratio?: number | null;
  oom_count_24h?: number | null;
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

function isNullableMetric(value: unknown, integer = false) {
  return value === undefined || value === null || (isFiniteNonNegative(value) && (!integer || Number.isInteger(value)));
}

function isOverview(value: unknown): value is MonitoringOverview {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<MonitoringOverview>;
  return candidate.source === "kubernetes" && candidate.metrics_source === "metrics-server" &&
    typeof candidate.observed_at === "string" && !Number.isNaN(Date.parse(candidate.observed_at)) &&
    isFiniteNonNegative(candidate.cpu_cores) && isFiniteNonNegative(candidate.memory_mib) &&
    isNonNegativeInteger(candidate.pods_running) && isNonNegativeInteger(candidate.pods_pending) &&
    isNonNegativeInteger(candidate.nodes_ready) && isNonNegativeInteger(candidate.nodes_total) &&
    candidate.nodes_total > 0 && candidate.nodes_ready <= candidate.nodes_total;
}

function isWorkload(value: unknown): value is MonitoringWorkload {
  if (!value || typeof value !== "object") return false;
  const candidate = value as Partial<MonitoringWorkload>;
  return typeof candidate.namespace === "string" && candidate.namespace.length > 0 &&
    typeof candidate.pod === "string" && candidate.pod.length > 0 &&
    isFiniteNonNegative(candidate.cpu_millicores) && isFiniteNonNegative(candidate.memory_mib) &&
    isFiniteNonNegative(candidate.metrics_age_seconds) &&
    isNullableMetric(candidate.cpu_request_millicores) && isNullableMetric(candidate.memory_request_mib) &&
    isNullableMetric(candidate.cpu_throttling_ratio) &&
    (candidate.cpu_throttling_ratio === undefined || candidate.cpu_throttling_ratio === null || candidate.cpu_throttling_ratio <= 1) &&
    isNullableMetric(candidate.oom_count_24h, true);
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
      if (!clusterId) throw new Error("No Kubernetes cluster is configured. Open Clusters to import a kubeconfig.");
      const suffix = `?cluster_id=${encodeURIComponent(clusterId)}`;
      const [summaryResponse, workloadsResponse] = await Promise.all([
        apiFetch(`${API}/v1/monitoring/overview${suffix}`),
        apiFetch(`${API}/v1/monitoring/workloads${suffix}`),
      ]);
      if (!summaryResponse.ok || !workloadsResponse.ok) {
        throw new Error("Kubernetes API or metrics-server telemetry is unavailable. Check the kubeconfig and metrics-server.");
      }
      const [summary, workloadPayload] = await Promise.all([
        summaryResponse.json() as Promise<unknown>, workloadsResponse.json() as Promise<unknown>,
      ]);
      const items = workloadPayload && typeof workloadPayload === "object" &&
        (workloadPayload as { source?: unknown }).source === "kubernetes" &&
        (workloadPayload as { metrics_source?: unknown }).metrics_source === "metrics-server" &&
        Array.isArray((workloadPayload as { items?: unknown }).items)
        ? (workloadPayload as { items: unknown[] }).items : null;
      if (!isOverview(summary) || !items || !items.every(isWorkload)) {
        throw new Error("Kubernetes returned incomplete or malformed telemetry. No values were displayed.");
      }
      setOverview(summary); setWorkloads(items); setObservedAt(summary.observed_at); setError("");
    } catch (caught) {
      setOverview(null); setWorkloads([]); setObservedAt("");
      setError(caught instanceof Error ? caught.message : "Unable to load live Kubernetes telemetry.");
    } finally { setLoading(false); }
  }, [apiFetch, clusterId]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 30000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  return { overview, workloads, loading, error, observedAt, refresh };
}
