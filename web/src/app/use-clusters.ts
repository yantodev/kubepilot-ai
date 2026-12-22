"use client";

import { useCallback, useEffect, useState } from "react";
import { useAuth } from "./auth-provider";

export type MonitoringCluster = {
  id: string;
  name: string;
  description: string;
  kube_context: string | null;
  kubeconfig_configured: boolean;
  enabled: boolean;
  status: "unknown" | "healthy" | "unavailable";
  status_message: string;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
};

export type ClusterInput = {
  name: string;
  description: string;
  kubeconfig?: string;
  enabled?: boolean;
};

export type ClusterUpdate = Partial<ClusterInput> & { clear_kubeconfig?: boolean };

type ClusterList = { items?: unknown };
const API = "/api";

function errorText(response: Response, fallback: string) {
  return response.json().then((body: unknown) => {
    if (body && typeof body === "object" && typeof (body as { detail?: unknown }).detail === "string") {
      return (body as { detail: string }).detail;
    }
    return fallback;
  }).catch(() => fallback);
}

function isCluster(value: unknown): value is MonitoringCluster {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<MonitoringCluster>;
  return typeof item.id === "string" && item.id.length > 0 &&
    typeof item.name === "string" && typeof item.description === "string" &&
    (typeof item.kube_context === "string" || item.kube_context === null) &&
    typeof item.kubeconfig_configured === "boolean" && typeof item.enabled === "boolean" &&
    (item.status === "unknown" || item.status === "healthy" || item.status === "unavailable") &&
    typeof item.status_message === "string";
}

export function useClusters() {
  const { apiFetch, ready } = useAuth();
  const [clusters, setClusters] = useState<MonitoringCluster[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    if (!ready) return;
    setLoading(true);
    try {
      const response = await apiFetch(`${API}/v1/clusters`);
      if (!response.ok) throw new Error(await errorText(response, "Unable to load Kubernetes clusters."));
      const payload = await response.json() as ClusterList;
      if (!Array.isArray(payload.items) || !payload.items.every(isCluster)) {
        throw new Error("KubePilot returned malformed cluster configuration.");
      }
      setClusters(payload.items);
      setError("");
    } catch (caught) {
      setClusters([]);
      setError(caught instanceof Error ? caught.message : "Unable to load Kubernetes clusters.");
    } finally {
      setLoading(false);
    }
  }, [apiFetch, ready]);

  useEffect(() => { void refresh(); }, [refresh]);

  const createCluster = useCallback(async (input: ClusterInput) => {
    const response = await apiFetch(`${API}/v1/clusters`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(input),
    });
    if (!response.ok) throw new Error(await errorText(response, "Unable to create Kubernetes cluster."));
    const cluster = await response.json() as MonitoringCluster;
    if (!isCluster(cluster)) throw new Error("KubePilot returned malformed cluster data.");
    await refresh();
    return cluster;
  }, [apiFetch, refresh]);

  const updateCluster = useCallback(async (id: string, input: ClusterUpdate) => {
    const payload = { ...input };
    if (!payload.kubeconfig) delete payload.kubeconfig;
    const response = await apiFetch(`${API}/v1/clusters/${encodeURIComponent(id)}`, {
      method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
    if (!response.ok) throw new Error(await errorText(response, "Unable to update Kubernetes cluster."));
    const cluster = await response.json() as MonitoringCluster;
    if (!isCluster(cluster)) throw new Error("KubePilot returned malformed cluster data.");
    await refresh();
    return cluster;
  }, [apiFetch, refresh]);

  const deleteCluster = useCallback(async (id: string) => {
    const response = await apiFetch(`${API}/v1/clusters/${encodeURIComponent(id)}`, { method: "DELETE" });
    if (!response.ok) throw new Error(await errorText(response, "Unable to delete Kubernetes cluster."));
    await refresh();
  }, [apiFetch, refresh]);

  const testCluster = useCallback(async (input: ClusterInput) => {
    const response = await apiFetch(`${API}/v1/clusters/test`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ kubeconfig: input.kubeconfig }),
    });
    if (!response.ok) throw new Error(await errorText(response, "Kubernetes API or metrics-server connection test failed."));
    return response.json();
  }, [apiFetch]);

  const testSavedCluster = useCallback(async (id: string) => {
    const response = await apiFetch(`${API}/v1/clusters/${encodeURIComponent(id)}/test`, { method: "POST" });
    await refresh();
    if (!response.ok) throw new Error(await errorText(response, "Kubernetes API or metrics-server connection test failed."));
    return response.json();
  }, [apiFetch, refresh]);

  return { clusters, loading, error, refresh, createCluster, updateCluster, deleteCluster, testCluster, testSavedCluster };
}
