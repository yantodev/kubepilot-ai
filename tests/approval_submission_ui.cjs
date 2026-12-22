const assert = require("node:assert/strict");
const { mount, response, deferred } = require("./frontend_harness.cjs");
const item = { namespace: "demo", workload: "api", mode: "recommendation-only", metrics: { cpu_millicores: 100, memory_mib: 100, metrics_age_seconds: 10, oom_count_24h: 0 }, recommendation: { cpu_request_millicores: 130, memory_request_mib: 120, rationale: ["Current usage evidence"], requires_investigation: false }, status: "health" };
const page = { items: [item], page: 1, total: 1, has_more: false };
(async () => {
  const posts = [], gate = deferred();
  const fetch = async (url, opts) => {
    if (opts?.method === "POST") { posts.push(JSON.parse(opts.body)); return gate.promise; }
    return response(page);
  };
  const ui = mount("web/src/app/live-recommendations.tsx", fetch, { clusterId: "cluster-a" });
  await ui.flush();
  ui.button("Request approval").props.onClick(); await ui.flush();
  assert.equal(posts[0].cluster_id, "cluster-a", "Approval payload must bind to the selected cluster");
  ui.update({ clusterId: "cluster-b" }); await ui.flush();
  gate.resolve(response({ id: "test-request" }, 201)); await ui.flush();
  assert(!ui.text().includes("Submitted"), "Old-cluster approval cannot mark a new cluster as submitted");
  ui.unmount();
  console.log("PASS cluster-bound submission and stale action response isolation");
  const missing = mount("web/src/app/live-recommendations.tsx", async () => response({ ...page, items: [{ ...item, metrics: { ...item.metrics, oom_count_24h: null } }] }), { clusterId: "cluster-a" });
  await missing.flush();
  assert.equal(missing.button("Request approval").props.disabled, true, "Missing OOM evidence must block submission");
  assert(missing.text().includes("OOM history is not exposed by metrics-server"));
  missing.unmount();
  console.log("PASS missing safety evidence is explained before submission");
})().catch(error => { console.error(error); process.exitCode = 1; });
