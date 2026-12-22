"use client";

import { ChangeEvent, FormEvent, useState } from "react";
import { CheckCircle2, Cloud, Edit3, FileUp, Plus, RefreshCw, Server, Trash2, X } from "lucide-react";
import { ClusterInput, MonitoringCluster } from "./use-clusters";

const emptyForm: ClusterInput = { name: "", description: "", kubeconfig: "" };

type Props = {
  clusters: MonitoringCluster[];
  loading: boolean;
  error: string;
  onCreate: (input: ClusterInput) => Promise<MonitoringCluster>;
  onUpdate: (id: string, input: ClusterInput & { clear_kubeconfig?: boolean }) => Promise<MonitoringCluster>;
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
  const [clearKubeconfig, setClearKubeconfig] = useState(false);

  const openCreate = () => { setEditing(null); setShowForm(true); setForm(emptyForm); setClearKubeconfig(false); setFormError(""); };
  const openEdit = (cluster: MonitoringCluster) => {
    setEditing(cluster); setShowForm(true);
    setForm({ name: cluster.name, description: cluster.description, kubeconfig: "", enabled: cluster.enabled });
    setClearKubeconfig(false); setFormError("");
  };

  const importKubeconfig = (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === "string") {
        setForm((current) => ({ ...current, kubeconfig: reader.result as string }));
        setFormError("");
      }
    };
    reader.onerror = () => setFormError("Unable to read the kubeconfig file.");
    reader.readAsText(file);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!editing && !form.kubeconfig?.trim()) { setFormError("Paste or import a kubeconfig before saving."); return; }
    setBusy("save"); setFormError("");
    try {
      if (editing) await onUpdate(editing.id, { ...form, ...(clearKubeconfig ? { clear_kubeconfig: true } : {}) });
      else await onCreate(form);
      onNotice(editing ? "Kubernetes cluster updated successfully." : "Kubernetes cluster added successfully.");
      setEditing(null); setShowForm(false); setForm(emptyForm); setClearKubeconfig(false);
    } catch (caught) {
      setFormError(caught instanceof Error ? caught.message : "Unable to save Kubernetes cluster.");
    } finally { setBusy(""); }
  };

  const test = async () => {
    if (!form.kubeconfig?.trim()) { setFormError("Paste or import a kubeconfig to test it."); return; }
    setBusy("test"); setFormError("");
    try { await onTest(form); onNotice("Kubernetes API and metrics-server are reachable."); }
    catch (caught) { setFormError(caught instanceof Error ? caught.message : "Kubernetes connection test failed."); }
    finally { setBusy(""); }
  };

  const remove = async (cluster: MonitoringCluster) => {
    if (!window.confirm(`Delete Kubernetes cluster “${cluster.name}”?`)) return;
    setBusy(cluster.id);
    try { await onDelete(cluster.id); onNotice("Kubernetes cluster deleted."); }
    catch (caught) { onNotice(caught instanceof Error ? caught.message : "Unable to delete Kubernetes cluster."); }
    finally { setBusy(""); }
  };

  return <div className="view-stack clusters-stack">
    <section className="clusters-toolbar">
      <div><span className="clusters-count">{clusters.length} configured</span><p>Each card represents one Kubernetes cluster connected with a server-side kubeconfig.</p></div>
      <div className="clusters-actions"><button className="filter-button" onClick={() => void onRefresh()} disabled={loading}><RefreshCw size={13} /> Refresh</button><button className="select-button" onClick={openCreate}><Plus size={14} /> Add cluster</button></div>
    </section>
    {error && <div className="live-error" role="alert">{error}</div>}
    {loading && !clusters.length && <div className="panel clusters-empty"><RefreshCw size={16} /> Loading Kubernetes clusters…</div>}
    {!loading && !clusters.length && <section className="panel clusters-empty"><Cloud size={22} /><strong>No Kubernetes cluster yet</strong><span>Import or paste a kubeconfig to start receiving Kubernetes API and metrics-server telemetry.</span><button className="select-button" onClick={openCreate}><Plus size={13} /> Add first cluster</button></section>}
    <div className="cluster-card-grid">
      {clusters.map((cluster) => <article className="panel cluster-card" key={cluster.id}>
        <div className="cluster-card-top"><div className="cluster-card-icon"><Server size={18} /></div><span className={`cluster-status ${cluster.status}`}><i />{cluster.status === "healthy" ? "Healthy" : cluster.status === "unavailable" ? "Unavailable" : "Not tested"}</span></div>
        <h2>{cluster.name}</h2><p className="cluster-description">{cluster.description || "No description provided."}</p><code>{cluster.kube_context ? `Context: ${cluster.kube_context}` : "Current context"}</code>
        <div className="cluster-card-meta"><span><CheckCircle2 size={13} /> {cluster.kubeconfig_configured ? "Kubeconfig encrypted" : "No kubeconfig"}</span><span>{cluster.enabled ? "Enabled" : "Disabled"}</span></div>
        <div className="cluster-card-footer"><span>{cluster.status_message}</span><div><button className="icon-button" onClick={() => void onTestSaved(cluster.id).then(() => onNotice("Kubernetes connection tested.")).catch((caught) => onNotice(caught instanceof Error ? caught.message : "Kubernetes connection test failed."))} disabled={Boolean(busy)} aria-label={`Test ${cluster.name}`}><RefreshCw size={14} /></button><button className="icon-button" onClick={() => openEdit(cluster)} aria-label={`Edit ${cluster.name}`}><Edit3 size={14} /></button><button className="icon-button danger-icon" onClick={() => void remove(cluster)} disabled={busy === cluster.id} aria-label={`Delete ${cluster.name}`}><Trash2 size={14} /></button></div></div>
      </article>)}
    </div>
    {showForm && <section className="panel cluster-form-panel"><div className="panel-heading"><div><h2>{editing ? "Edit Kubernetes cluster" : "Add Kubernetes cluster"}</h2><p>Kubeconfig is encrypted on the API server and is never returned to the browser.</p></div><button className="icon-button" onClick={() => { setEditing(null); setShowForm(false); setForm(emptyForm); }} aria-label="Close cluster form"><X size={17} /></button></div>
      <form onSubmit={submit} className="cluster-form"><label>Cluster name<input required maxLength={120} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} placeholder="Production cluster" /></label><label>Description<input maxLength={500} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} placeholder="Primary Kubernetes cluster" /></label><label>Import kubeconfig<input type="file" accept=".yaml,.yml,text/yaml" onChange={importKubeconfig} /></label><label>Kubeconfig {editing && <small>(leave blank to keep the saved kubeconfig)</small>}<textarea required={!editing} rows={10} spellCheck={false} value={form.kubeconfig} onChange={(event) => setForm({ ...form, kubeconfig: event.target.value })} placeholder={editing ? "Paste a replacement kubeconfig, or leave blank to keep the saved one" : "Paste the contents of ~/.kube/config here"} /></label><label className="checkbox-line"><input type="checkbox" checked={form.enabled !== false} onChange={(event) => setForm({ ...form, enabled: event.target.checked })} /> Include this cluster in monitoring</label>{editing?.kubeconfig_configured && <label className="checkbox-line"><input type="checkbox" checked={clearKubeconfig} onChange={(event) => setClearKubeconfig(event.target.checked)} /> Remove saved kubeconfig</label>}{formError && <div className="live-error" role="alert">{formError}</div>}<div className="settings-actions"><button type="button" className="filter-button" onClick={() => void test()} disabled={Boolean(busy) || !form.kubeconfig?.trim()}><RefreshCw size={13} />{busy === "test" ? "Testing…" : "Test connection"}</button><button type="submit" className="select-button" disabled={Boolean(busy)}>{busy === "save" ? "Saving…" : <><FileUp size={13} /> Save cluster</>}</button></div></form>
    </section>}
  </div>;
}
