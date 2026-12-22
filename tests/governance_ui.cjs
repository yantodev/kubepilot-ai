const assert = require("node:assert/strict");
const fs = require("node:fs");
const { mount, response, deferred } = require("./frontend_harness.cjs");
const calls = [];
const fetch = async (url) => {
  calls.push(url);
  if (url.includes("/auth/me")) return response({ subject: "admin-b", roles: ["admin"] });
  if (url.includes("/policies")) return response({ mode: "recommendation-only", metrics_max_age_seconds: 120, resource_bounds: { min_cpu_request_millicores: 50, max_cpu_request_millicores: 8000, min_memory_request_mib: 64, max_memory_request_mib: 32768 }, controls: [{ id: "slo_source", label: "SLO breach detection", status: "not_configured", detail: "No live SLO source" }] });
  return response({ items: [], total: 0, page: 1, limit: 10, has_more: false });
};
const request = (changes = {}) => ({ id: "request-1", cluster_id: "cluster-a", cluster_name: "Alpha", namespace: "demo", workload: "api", cpu_request_millicores: 130, memory_request_mib: 120, rationale: "Current usage evidence", status: "pending", requested_by: "operator-a", can_approve: true, can_reject: true, approval_block_reason: null, decided_by: null, decision_note: null, created_at: "2026-12-01T00:00:00", decided_at: null, ...changes });
const pageOf = (items, changes = {}) => ({ items, total: items.length, page: 1, limit: 10, has_more: false, ...changes });
(async () => {
  const ui = mount("web/src/app/governance-panel.tsx", fetch, { clusterId: "cluster-a" });
  await ui.flush();
  assert(calls.some(url => url.includes("/governance/policies")), "Policies capabilities must be fetched from the server");
  assert(calls.some(url => url.includes("cluster_id=cluster-a")), "Queue must be cluster-filtered");
  assert(ui.text().includes("Not configured"), "Missing SLO integration must not be rendered as enabled");
  ui.unmount();
  console.log("PASS dynamic policy status and cluster scope");
  const page = fs.readFileSync("web/src/app/page.tsx", "utf8");
  assert(!page.includes("Stale metrics protection</span><b>Enabled"), "Page must not duplicate hardcoded policy status");
  assert(page.includes("<GovernancePanel clusterId={activeClusterId || undefined}"), "Overview governance must receive the selected cluster");
  assert(page.includes("<PoliciesView clusterId={activeClusterId || undefined}"), "Policies view must receive the selected cluster");
  console.log("PASS page integration uses live policy capability panel");

  const posts = [];
  let denied = false, queued = request({ can_approve: false, approval_block_reason: "Requester cannot approve their own request" });
  const decisions = deferred();
  const approvalFetch = async (url, options) => {
    if (url.includes("/auth/me") && denied) return response({ detail: "Session expired" }, 401);
    if (options?.method === "POST") { posts.push({ url, body: JSON.parse(options.body) }); return decisions.promise; }
    if (url.includes("change-requests")) return response(pageOf([queued], { total: 11, has_more: true }));
    return fetch(url);
  };
  const approval = mount("web/src/app/governance-panel.tsx", approvalFetch, { clusterId: "cluster-a" });
  await approval.flush();
  assert.equal(approval.button("Approve").props.disabled, true);
  assert(approval.text().includes("Requester cannot approve"));
  assert(approval.text().includes("Current usage evidence"));
  approval.all().find(node => node.type === "input").props.onChange({ target: { value: "   " } });
  await approval.flush();
  assert.equal(approval.button("Reject").props.disabled, true);
  approval.all().find(node => node.type === "input").props.onChange({ target: { value: "  Reviewed evidence  " } });
  await approval.flush();
  const click = approval.button("Reject").props.onClick;
  click(); click(); await approval.flush();
  assert.equal(posts.length, 1, "Double clicks cannot submit duplicate decisions");
  assert.equal(posts[0].body.note, "Reviewed evidence");
  decisions.resolve(response({ detail: [{ msg: "Validation error" }] }, 422)); await approval.flush();
  assert(approval.text().includes("Decision rejected by API policy"), "Validation arrays render a safe error");
  assert(!approval.text().includes("[object Object]"));
  approval.button("Next requests").props.onClick(); await approval.flush();
  denied = true; approval.button("Refresh").props.onClick(); await approval.flush();
  assert(!approval.text().includes("Current usage evidence"), "Expired session clears old requests");
  assert(!approval.text().includes("Administrator"), "Expired session clears privileged role");
  approval.unmount();
  console.log("PASS permission hints, trimmed notes, duplicate action protection, validation errors, and expired session");

  const gated = deferred();
  const raceFetch = async (url) => {
    if (url.includes("change-requests") && url.includes("cluster_id=cluster-a")) return gated.promise;
    if (url.includes("change-requests")) return response(pageOf([request({ workload: "Beta workload", cluster_id: "cluster-b" })]));
    return fetch(url);
  };
  const race = mount("web/src/app/governance-panel.tsx", raceFetch, { clusterId: "cluster-a" });
  await race.flush(); race.update({ clusterId: "cluster-b" }); await race.flush();
  gated.resolve(response(pageOf([request({ workload: "Stale Alpha workload" })]))); await race.flush();
  assert(race.text().includes("Beta workload"));
  assert(!race.text().includes("Stale Alpha workload"));
  race.auth({ ready: false }); await race.flush();
  race.all().find(node => node.type === "input").props.onChange({ target: { value: "Unready session" } }); await race.flush();
  assert(!race.text().includes("Beta workload"), "An unready authentication context clears privileged data");
  race.unmount();
  console.log("PASS out-of-order responses and auth readiness");

  let forbidden = false;
  const expired = mount("web/src/app/governance-panel.tsx", async (url) => {
    if (forbidden && url.includes("change-requests")) return response({ detail: "Insufficient role" }, 403);
    if (url.includes("change-requests")) return response(pageOf([request()]));
    return fetch(url);
  }, { clusterId: "cluster-a" });
  await expired.flush(); forbidden = true; expired.button("Refresh").props.onClick(); await expired.flush();
  assert(!expired.text().includes("Administrator"), "Queue access denial must invalidate the previously verified role");
  assert(!expired.text().includes("Current usage evidence"));
  expired.unmount();
  console.log("PASS access denial invalidates privileged state");

  const history = [];
  let finalStatus = "pending";
  const success = mount("web/src/app/governance-panel.tsx", async (url, options) => {
    history.push(url);
    if (options?.method === "POST") { finalStatus = "approved"; return response(request({ status: finalStatus })); }
    if (url.includes("change-requests")) return response(pageOf([request({ status: finalStatus })], { total: 11, has_more: !url.includes("page=2") }));
    return fetch(url);
  }, { clusterId: "cluster-a" });
  await success.flush(); success.button("Approve").props.onClick(); await success.flush();
  assert(success.text().includes("Request approved. No Kubernetes resources were changed."));
  success.button("Next requests").props.onClick(); await success.flush();
  assert(history.some(url => url.includes("change-requests?page=2")));
  success.unmount();

  const viewer = mount("web/src/app/governance-panel.tsx", async (url) => {
    if (url.includes("auth/me")) return response({ subject: "viewer", roles: ["viewer"] });
    if (url.includes("audit")) throw new Error("Viewer must not request audit");
    return fetch(url);
  }, { clusterId: "cluster-a" });
  await viewer.flush();
  assert(viewer.text().includes("Audit events are visible to administrators only."));
  viewer.unmount();
  console.log("PASS successful decision refresh, pagination, and viewer audit boundary");
})().catch(error => { console.error(error); process.exitCode = 1; });
