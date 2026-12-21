"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Check, ClipboardList, History, RefreshCw, ShieldCheck, ShieldX } from "lucide-react";
import { useAuth } from "./auth-provider";

const API = "/api";
type RequestItem = {
  id: string; namespace: string; workload: string; cpu_request_millicores: number;
  memory_request_mib: number; status: string; requested_by: string; rationale: string;
  cluster_id: string | null; cluster_name: string | null; can_approve: boolean; can_reject: boolean;
  approval_block_reason: string | null; decided_by: string | null; decision_note: string | null;
  created_at: string; decided_at: string | null;
};
type AuditItem = { id: string; actor: string; action: string; detail: string; created_at: string; resource_id: string; resource_type: string };
type Page<T> = { items: T[]; total: number; page: number; limit: number; has_more: boolean };
type Policies = {
  mode: string; metrics_max_age_seconds: number;
  controls: { id: string; label: string; status: string; detail: string }[];
  resource_bounds: { min_cpu_request_millicores: number; max_cpu_request_millicores: number; min_memory_request_mib: number; max_memory_request_mib: number };
};
const emptyPage = <T,>(): Page<T> => ({ items: [], total: 0, page: 1, limit: 10, has_more: false });
const statusLabels: Record<string, string> = { enforced: "Enforced", not_configured: "Not configured", not_implemented: "Not implemented", disabled: "Disabled" };
const dateLabel = (value: string) => new Date(/[Zz]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`).toLocaleString();
async function readResponse(response: Response, fallback: string) {
  const body = await response.json().catch(() => null);
  if (!response.ok) throw new Error(typeof body?.detail === "string" ? body.detail : fallback);
  return body;
}

export default function GovernancePanel({ clusterId }: { clusterId?: string }) {
  const { apiFetch, ready } = useAuth();
  const [requests, setRequests] = useState<Page<RequestItem>>(emptyPage);
  const [events, setEvents] = useState<Page<AuditItem>>(emptyPage);
  const [policies, setPolicies] = useState<Policies | null>(null);
  const [note, setNote] = useState("Reviewed against workload metrics and policy guardrails.");
  const [error, setError] = useState("");
  const [policyError, setPolicyError] = useState("");
  const [auditError, setAuditError] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [loading, setLoading] = useState(true);
  const [isAdmin, setIsAdmin] = useState(false);
  const [roleLabel, setRoleLabel] = useState("Checking role");
  const [page, setPage] = useState(1);
  const [auditPage, setAuditPage] = useState(1);
  const revision = useRef(0);
  const action = useRef(false);
  const controller = useRef<AbortController | null>(null);
  const scope = useRef({ clusterId, apiFetch, ready });
  // Invalidate in-flight responses before a new scope can render old controls.
  const scopeChanged = scope.current.clusterId !== clusterId || scope.current.apiFetch !== apiFetch || scope.current.ready !== ready;
  if (scopeChanged) { revision.current++; controller.current?.abort(); scope.current = { clusterId, apiFetch, ready }; }

  const refresh = useCallback(async () => {
    if (!ready) {
      setRequests(emptyPage()); setEvents(emptyPage()); setPolicies(null); setIsAdmin(false); setRoleLabel("Checking role"); setLoading(true);
      return;
    }
    const sequence = ++revision.current;
    controller.current?.abort();
    const abort = new AbortController(); controller.current = abort;
    const current = () => sequence === revision.current && !abort.signal.aborted;
    const load = async (url: string, fallback: string) => {
      const response = await apiFetch(url, { signal: abort.signal });
      if ((response.status === 401 || response.status === 403) && current()) {
        setRequests(emptyPage()); setEvents(emptyPage()); setPolicies(null); setIsAdmin(false);
        setRoleLabel("Session unavailable"); setError("Access denied. Refresh your session before reviewing requests.");
        setPolicyError("Unable to verify policy capabilities for this session.");
        setAuditError("Unable to verify audit access for this session."); setLoading(false); abort.abort();
      }
      return readResponse(response, fallback);
    };
    setLoading(true); setRequests(emptyPage()); setEvents(emptyPage()); setPolicies(null);
    setIsAdmin(false); setRoleLabel("Checking role"); setError(""); setPolicyError(""); setAuditError("");
    try {
      const me = await load(`${API}/v1/auth/me`, "Unable to verify your session. Sign in again.");
      if (!current()) return;
      const admin = Array.isArray(me?.roles) && me.roles.includes("admin");
      setIsAdmin(admin); setRoleLabel(admin ? "Administrator" : me?.roles?.includes("operator") ? "Operator" : "Viewer");
      const query = (target: number) => new URLSearchParams({ page: String(target), limit: "10", ...(clusterId ? { cluster_id: clusterId } : {}) }).toString();
      await Promise.all([
        (async () => {
          try {
            const data = await load(`${API}/v1/governance/change-requests?${query(page)}`, "Unable to load approval queue.");
            if (current()) setRequests(data);
          } catch (caught) { if (current()) setError(caught instanceof Error ? caught.message : "Unable to load approval queue."); }
        })(),
        (async () => {
          try {
            const data = await load(`${API}/v1/governance/policies`, "Unable to verify policy capabilities.");
            if (current()) setPolicies(data);
          } catch (caught) { if (current()) setPolicyError(caught instanceof Error ? caught.message : "Unable to verify policy capabilities."); }
        })(),
        (async () => {
          if (!admin) { if (current()) setAuditError("Audit events are visible to administrators only."); return; }
          try {
            const data = await load(`${API}/v1/governance/audit?${query(auditPage)}`, "Unable to load audit trail.");
            if (current()) setEvents(data);
          } catch (caught) { if (current()) setAuditError(caught instanceof Error ? caught.message : "Unable to load audit trail."); }
        })(),
      ]);
    } catch (e) {
      if (current()) {
        setRoleLabel("Session unavailable");
        setError(e instanceof Error ? e.message : "Unable to verify session.");
        setPolicyError("Policy capabilities are unavailable until your session is verified.");
        setAuditError("Audit trail is unavailable until your session is verified.");
      }
    } finally { if (current()) setLoading(false); }
  }, [apiFetch, ready, clusterId, page, auditPage]);

  useEffect(() => { setPage(1); setAuditPage(1); setMessage(""); setBusy(""); action.current = false; }, [apiFetch, clusterId]);
  useEffect(() => { void refresh(); return () => { revision.current++; controller.current?.abort(); }; }, [refresh]);

  const decide = async (id: string, decision: "approve" | "reject") => {
    const item = requests.items.find(row => row.id === id);
    if (!ready || scopeChanged || action.current || loading || !isAdmin || note.trim().length < 3 || note.trim().length > 1000 || !(decision === "approve" ? item?.can_approve : item?.can_reject)) return;
    action.current = true; setBusy(id); setMessage(""); setError("");
    const sequence = revision.current;
    try {
      const response = await apiFetch(`${API}/v1/governance/change-requests/${encodeURIComponent(id)}/${decision}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ note: note.trim() }), signal: controller.current?.signal,
      });
      await readResponse(response, "Decision rejected by API policy. Refresh the queue and review the evidence.");
      if (sequence !== revision.current) return;
      setMessage(`Request ${decision === "approve" ? "approved" : "rejected"}. No Kubernetes resources were changed.`);
      await refresh();
    } catch (e) {
      if (sequence === revision.current) setError(e instanceof Error ? e.message : "Unable to record decision.");
    } finally {
      // A changed scope owns a different action lifecycle.
      if (scope.current.clusterId === clusterId && scope.current.apiFetch === apiFetch) { action.current = false; setBusy(""); }
    }
  };
  const controlsDisabled = scopeChanged || !ready || loading || Boolean(busy);
  const pagination = (kind: "requests" | "audit") => {
    const data = kind === "requests" ? requests : events;
    const target = kind === "requests" ? page : auditPage;
    const update = kind === "requests" ? setPage : setAuditPage;
    return <div className="recommendations-pagination"><span>{data.total} {kind === "requests" ? "requests" : "events"}</span><div><button className="filter-button" disabled={controlsDisabled || target <= 1} onClick={() => update(target - 1)}>Previous {kind}</button><span>Page {target}</span><button className="filter-button" disabled={controlsDisabled || !data.has_more} onClick={() => update(target + 1)}>Next {kind}</button></div></div>;
  };

  return (
    <>
    <section className="panel governance-panel">
      <div className="panel-heading">
        <div><h2><ClipboardList size={15}/> Approval & audit center</h2><p>Two-person approval workflow · all decisions are recorded</p></div>
        <div className="governance-heading-actions"><span className="role-pill">{scopeChanged ? "Checking role" : roleLabel}</span><button className="select-button" disabled={controlsDisabled} onClick={() => void refresh()}><RefreshCw size={13}/> Refresh</button></div>
      </div>
      <p className="governance-scope">{clusterId ? "Selected cluster and unscoped legacy history" : "All clusters and unscoped legacy history"} · Roles are workspace-wide.</p>
      {error && <div className="live-error" role="alert"><ShieldX size={14}/>{error}</div>}
      {message && <div className="governance-message" role="status"><Check size={14}/>{message}</div>}
      {(!ready || loading || scopeChanged) && <p className="live-empty">Loading approval and policy data…</p>}
      <label className="decision-note">Decision note
        <input value={note} disabled={controlsDisabled || !isAdmin} onChange={(e) => setNote(e.target.value)} maxLength={1000} minLength={3}/>
      </label>
      {note.trim().length < 3 && <p className="approval-block-reason">Enter a decision note of at least 3 non-whitespace characters.</p>}
      <div className="governance-section-title">Change requests <span>{requests.items.filter((r) => r.status === "pending").length} pending on this page</span></div>
      <div className="governance-list">
        {!scopeChanged && requests.items.map((item) => <div className="governance-request" key={item.id}>
          <div className="governance-request-detail"><strong>{item.workload}</strong><small>{item.cluster_id ? `${item.cluster_name || "Missing cluster"} · ${item.cluster_id}` : "Legacy · no cluster identity"}</small><small>{item.namespace} · requested by {item.requested_by}</small><span>{item.cpu_request_millicores}m CPU · {item.memory_request_mib} MiB memory</span><small>Request {item.id} · {dateLabel(item.created_at)}</small><p className="request-rationale">{item.rationale.replace(/\\n/g, "\n")}</p>{item.decided_by && <small>{item.decided_by} · {item.decision_note} · {item.decided_at && dateLabel(item.decided_at)}</small>}{item.status === "pending" && item.approval_block_reason && <p className="approval-block-reason">{item.approval_block_reason}</p>}</div>
          <div className="governance-actions"><span className={`request-status ${item.status}`}>{item.status}</span>
            {item.status === "pending" && isAdmin && <><button title={item.approval_block_reason || "Revalidate fresh evidence and approve"} disabled={controlsDisabled || !item.can_approve || note.trim().length < 3} onClick={() => void decide(item.id, "approve")}>Approve</button><button className="reject" disabled={controlsDisabled || !item.can_reject || note.trim().length < 3} onClick={() => void decide(item.id, "reject")}>Reject</button></>}
          </div>
        </div>)}
        {!loading && !requests.items.length && !error && <p className="live-empty">No change requests on this page. Submit a proposal from AI insights.</p>}
      </div>
      {pagination("requests")}
      <div className="governance-section-title"><History size={14}/> Audit trail <span>Admin access</span></div>
      <div className="audit-list">
        {!scopeChanged && events.items.map((event) => <div key={event.id}><strong>{event.action}</strong><span>{event.actor} · {event.detail}</span><small>{event.resource_type} · {event.resource_id} · {dateLabel(event.created_at)}</small></div>)}
        {auditError && <p className={isAdmin ? "live-error" : "live-empty"}>{auditError}</p>}
        {!loading && isAdmin && !auditError && !events.items.length && <p className="live-empty">No audit events on this page.</p>}
      </div>
      {isAdmin && pagination("audit")}
      <div className="live-foot"><span>Approving a proposal does not apply it to Kubernetes.</span><span>Dynamic tuning remains disabled.</span></div>
    </section>
    <section className="panel policy-panel"><div className="panel-heading"><div><h2>Policy guardrails</h2><p>Actual backend capabilities · not editable in this release</p></div><ShieldCheck size={20}/></div>
      {policyError && <div className="live-error" role="alert">{policyError}</div>}
      {!policies && !policyError && <p className="live-empty">Verifying policy capabilities…</p>}
      {!scopeChanged && policies?.controls.map(control => <div className="policy-row" key={control.id}><div><strong>{control.label}</strong><p>{control.detail}</p></div><b className={`policy-status ${control.status}`}>{statusLabels[control.status] || "Unknown"}</b></div>)}
      {!scopeChanged && policies && <div className="policy-note">CPU {policies.resource_bounds.min_cpu_request_millicores}–{policies.resource_bounds.max_cpu_request_millicores}m · Memory {policies.resource_bounds.min_memory_request_mib}–{policies.resource_bounds.max_memory_request_mib} MiB · Maximum evidence age {policies.metrics_max_age_seconds}s. Approval records intent only; no cluster changes.</div>}
    </section>
    </>
  );
}
