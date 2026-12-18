"use client";

import { FormEvent, useState } from "react";
import { CheckCircle2, Cloud, Edit3, Plus, RefreshCw, Server, Trash2, X } from "lucide-react";
import { ClusterInput, MonitoringCluster } from "./use-clusters";

const emptyForm: ClusterInput = { name: "", description: "", prometheus_url: "", prometheus_token: "" };

type Props = {
  clusters: MonitoringCluster[];
  loading: boolean;
  error: string;
  onCreate: (input: ClusterInput) => Promise<MonitoringCluster>;
  onUpdate: (id: string, input: ClusterInput & { clear_token?: boolean }) => Promise<MonitoringCluster>;
  onDelete: (id: string) => Promise<void>;
  onTest: (input: ClusterInput) => Promise<unknown>;
  onTestSaved: (id: string) => Promise<unknown>;
  onRefresh: () => Promise<void>;
  onNotice: (message: string) => void;
};

export default function ClustersView({ clusters, loading, error, onCreate, onUpdate, onDelete, onTest, onTestSaved, onRefresh, onNotice }: Props) {
  const [form, setForm] = useState<ClusterInput>(emptyForm);
  const [editing, setEditing] = useState<MonitoringCluster | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [busy, setBusy] = useState("");
  const [formError, setFormError] = useState("");
  const [clearToken, setClearToken] = useState(false);

  const openCreate = () => { setEditing(null); setShowForm(true); setForm(emptyForm); setClearToken(false); setFormError(""); };
  const openEdit = (cluster: MonitoringCluster) => {
    setEditing(cluster); setShowForm(true);
    setForm({ name: cluster.name, description: cluster.description, prometheus_url: cluster.prometheus_url, prometheus_token: "", enabled: cluster.enabled });
    setClearToken(false);
    setFormError("");
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy("save"); setFormError("");
    try {
      if (editing) await onUpdate(editing.id, { ...form, ...(clearToken ? { clear_token: true } : {}) });
      else await onCreate(form);
      onNotice(editing ? "Cluster updated successfully." : "Cluster added successfully.");
      setEditing(null); setShowForm(false); setForm(emptyForm); setClearToken(false);
    } catch (caught) {
      setFormError(caught instanceof Error ? caught.message : "Unable to save cluster.");
    } finally { setBusy(""); }
  };

  const test = async () => {
    setBusy("test"); setFormError("");
    try { await onTest(form); onNotice("Prometheus connection successful."); }
    catch (caught) { setFormError(caught instanceof Error ? caught.message : "Prometheus connection test failed."); }
    finally { setBusy(""); }
  };

  const remove = async (cluster: MonitoringCluster) => {
    if (!window.confirm(`Delete monitoring cluster “${cluster.name}”?`)) return;
    setBusy(cluster.id);
    try { await onDelete(cluster.id); onNotice("Cluster deleted."); }
    catch (caught) { onNotice(caught instanceof Error ? caught.message : "Unable to delete cluster."); }
    finally { setBusy(""); }
  };

  return <div className="view-stack clusters-stack">
    <section className="clusters-toolbar">
      <div><span className="clusters-count">{clusters.length} configured</span><p>Each card represents one Kubernetes cluster and its Prometheus endpoint.</p></div>
      <div className="clusters-actions"><button className="filter-button" onClick={() => void onRefresh()} disabled={loading}><RefreshCw size={13} /> Refresh</button><button className="select-button" onClick={openCreate}><Plus size={14} /> Add cluster</button></div>
    </section>
    {error && <div className="live-error" role="alert">{error}</div>}
    {loading && !clusters.length && <div className="panel clusters-empty"><RefreshCw size={16} /> Loading monitoring clusters…</div>}
    {!loading && !clusters.length && <section className="panel clusters-empty"><Cloud size={22} /><strong>No monitoring cluster yet</strong><span>Add a cluster to start receiving Prometheus telemetry.</span><button className="select-button" onClick={openCreate}><Plus size={13} /> Add first cluster</button></section>}
    <div className="cluster-card-grid">
      {clusters.map((cluster) => <article className="panel cluster-card" key={cluster.id}>
        <div className="cluster-card-top"><div className="cluster-card-icon"><Server size={18} /></div><span className={`cluster-status ${cluster.status}`}><i />{cluster.status === "healthy" ? "Healthy" : cluster.status === "unavailable" ? "Unavailable" : "Not tested"}</span></div>
        <h2>{cluster.name}</h2><p className="cluster-description">{cluster.description || "No description provided."}</p><code>{cluster.prometheus_url}</code>
        <div className="cluster-card-meta"><span><CheckCircle2 size={13} /> {cluster.token_configured ? "Bearer token configured" : "No bearer token"}</span><span>{cluster.enabled ? "Enabled" : "Disabled"}</span></div>
        <div className="cluster-card-footer"><span>{cluster.status_message}</span><div><button className="icon-button" onClick={() => void onTestSaved(cluster.id).then(() => onNotice("Prometheus connection tested.")).catch((caught) => onNotice(caught instanceof Error ? caught.message : "Prometheus connection test failed."))} disabled={Boolean(busy)} aria-label={`Test ${cluster.name}`}><RefreshCw size={14} /></button><button className="icon-button" onClick={() => openEdit(cluster)} aria-label={`Edit ${cluster.name}`}><Edit3 size={14} /></button><button className="icon-button danger-icon" onClick={() => void remove(cluster)} disabled={busy === cluster.id} aria-label={`Delete ${cluster.name}`}><Trash2 size={14} /></button></div></div>
      </article>)}
    </div>
    {showForm && <section className="panel cluster-form-panel"><div className="panel-heading"><div><h2>{editing ? "Edit monitoring cluster" : "Add monitoring cluster"}</h2><p>Prometheus settings are managed in this dashboard and are not read from .env.</p></div><button className="icon-button" onClick={() => { setEditing(null); setShowForm(false); setForm(emptyForm); }} aria-label="Close cluster form"><X size={17} /></button></div>
      <form onSubmit={submit} className="cluster-form"><label>Cluster name<input required maxLength={120} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="Production cluster" /></label><label>Description<input maxLength={500} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="Primary Kubernetes cluster" /></label><label>Prometheus URL<input required type="url" value={form.prometheus_url} onChange={(event) => setForm({ ...form, prometheus_url: event.target.value })} placeholder="https://prometheus.example.com" /></label><label>Prometheus bearer token <small>(optional; saved tokens are never shown)</small><input type="password" autoComplete="new-password" value={form.prometheus_token} onChange={(event) => setForm({ ...form, prometheus_token: event.target.value })} placeholder={editing?.token_configured ? "Leave blank to keep current token" : "Optional token"} /></label><label className="checkbox-line"><input type="checkbox" checked={form.enabled !== false} onChange={(event) => setForm({ ...form, enabled: event.target.checked })} /> Include this cluster in monitoring</label>{editing?.token_configured && <label className="checkbox-line"><input type="checkbox" checked={clearToken} onChange={(event) => setClearToken(event.target.checked)} /> Remove saved token</label>}{formError && <div className="live-error" role="alert">{formError}</div>}<div className="settings-actions"><button type="button" className="filter-button" onClick={() => void test()} disabled={Boolean(busy) || !form.prometheus_url}><RefreshCw size={13} />{busy === "test" ? "Testing…" : "Test connection"}</button><button type="submit" className="select-button" disabled={Boolean(busy)}>{busy === "save" ? "Saving…" : "Save cluster"}</button></div></form>
    </section>}
  </div>;
}
