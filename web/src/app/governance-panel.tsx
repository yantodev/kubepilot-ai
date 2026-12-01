"use client";

import { useCallback, useEffect, useState } from "react";
import { Check, ClipboardList, History, RefreshCw, ShieldX } from "lucide-react";
import { useAuth } from "./auth-provider";

const API = process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000";
type RequestItem = {
  id: string; namespace: string; workload: string; cpu_request_millicores: number;
  memory_request_mib: number; status: string; requested_by: string; rationale: string;
};
type AuditItem = { id: string; actor: string; action: string; detail: string; created_at: string };

export default function GovernancePanel() {
  const { apiFetch } = useAuth();
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [events, setEvents] = useState<AuditItem[]>([]);
  const [note, setNote] = useState("Reviewed against workload metrics and policy guardrails.");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [isAdmin, setIsAdmin] = useState(false);
  const [roleLabel, setRoleLabel] = useState("Checking role");

  const refresh = useCallback(async () => {
    try {
      const meResponse = await apiFetch(`${API}/v1/auth/me`);
      if (meResponse.ok) {
        const me = await meResponse.json();
        const roles: string[] = me.roles || [];
        setIsAdmin(roles.includes("admin"));
        setRoleLabel(roles.includes("admin") ? "Administrator" : roles.includes("operator") ? "Operator" : "Viewer");
      }
      const response = await apiFetch(`${API}/v1/governance/change-requests`);
      if (!response.ok) throw new Error("Approval queue requires an authenticated viewer, operator or admin session.");
      const data = await response.json();
      setRequests(data.items || []);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to load approval queue");
    }
    try {
      const response = await apiFetch(`${API}/v1/governance/audit`);
      if (response.ok) {
        const data = await response.json();
        setEvents(data.items || []);
      }
    } catch { /* Audit access is admin-only; queue remains usable without it. */ }
  }, [apiFetch]);

  useEffect(() => { refresh(); }, [refresh]);

  const decide = async (id: string, decision: "approve" | "reject") => {
    setBusy(id);
    setMessage("");
    try {
      const response = await apiFetch(`${API}/v1/governance/change-requests/${id}/${decision}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note }),
      });
      if (!response.ok) {
        const detail = await response.json().catch(() => ({}));
        throw new Error(detail.detail || "Decision rejected by API policy");
      }
      setMessage(`Request ${decision}d. This records the decision only; no Kubernetes resources were changed.`);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Unable to record decision");
    } finally {
      setBusy("");
    }
  };

  return (
    <section className="panel governance-panel">
      <div className="panel-heading">
        <div><h2><ClipboardList size={15}/> Approval & audit center</h2><p>Two-person approval workflow · all decisions are recorded</p></div>
        <div className="governance-heading-actions"><span className="role-pill">{roleLabel}</span><button className="select-button" onClick={refresh}><RefreshCw size={13}/> Refresh</button></div>
      </div>
      {error && <div className="live-error"><ShieldX size={14}/>{error}</div>}
      {message && <div className="governance-message"><Check size={14}/>{message}</div>}
      <label className="decision-note">Decision note
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={1000}/>
      </label>
      <div className="governance-section-title">Change requests <span>{requests.filter((r) => r.status === "pending").length} pending</span></div>
      <div className="governance-list">
        {requests.slice(0, 8).map((item) => <div className="governance-request" key={item.id}>
          <div><strong>{item.workload}</strong><small>{item.namespace} · requested by {item.requested_by}</small><span>{item.cpu_request_millicores}m CPU · {item.memory_request_mib} MiB memory</span></div>
          <div className="governance-actions"><span className={`request-status ${item.status}`}>{item.status}</span>
            {item.status === "pending" && isAdmin && <><button disabled={busy === item.id} onClick={() => decide(item.id, "approve")}>Approve</button><button className="reject" disabled={busy === item.id} onClick={() => decide(item.id, "reject")}>Reject</button></>}
          </div>
        </div>)}
        {!requests.length && !error && <p className="live-empty">No change requests have been submitted.</p>}
      </div>
      <div className="governance-section-title"><History size={14}/> Audit trail <span>Admin access</span></div>
      <div className="audit-list">
        {events.slice(0, 6).map((event) => <div key={event.id}><strong>{event.action}</strong><span>{event.actor} · {event.detail}</span><small>{new Date(event.created_at).toLocaleString()}</small></div>)}
        {!events.length && <p className="live-empty">Audit events are visible to administrators only.</p>}
      </div>
      <div className="live-foot"><span>Approving a proposal does not apply it to Kubernetes.</span><span>Dynamic tuning remains disabled.</span></div>
    </section>
  );
}
