(function () {
  "use strict";
  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;
  var React = SDK.React, h = React.createElement;
  var useState = SDK.hooks.useState, useEffect = SDK.hooks.useEffect, useCallback = SDK.hooks.useCallback;
  var fetchJSON = SDK.fetchJSON;

  function formatNumber(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: digits || 0 }).format(Number(value));
  }
  function formatAge(value) {
    var timestamp = new Date(value).getTime();
    if (!Number.isFinite(timestamp)) return "time unavailable";
    var seconds = Math.max(0, Math.round((Date.now() - timestamp) / 1000));
    return seconds < 60 ? seconds + "s ago" : seconds < 3600 ? Math.floor(seconds / 60) + "m ago" : Math.floor(seconds / 3600) + "h ago";
  }
  function errorMessage(error) {
    if (error && typeof error.detail === "string") return error.detail;
    var raw = error && error.message ? String(error.message) : String(error || "Request failed");
    var match = raw.match(/^\d{3}:\s*(.*)$/s), body = match ? match[1] : raw;
    try { var parsed = JSON.parse(body); if (parsed && typeof parsed.detail === "string") return parsed.detail; } catch (_ignored) { }
    return "The request failed. Check the connection to KubePilot and try again.";
  }
  function request(path) {
    return Promise.resolve().then(function () { return fetchJSON(path); }).then(function (data) {
      if (!data || data.ok !== true || !data.data) return { ok: false, message: "KubePilot returned an invalid response. Try again." };
      return { ok: true, data: data.data };
    }).catch(function (error) { return { ok: false, message: errorMessage(error) }; });
  }
  function StatusPill(props) {
    return h("span", { className: "kp-status kp-status-" + props.tone }, h("span", { className: "kp-status-dot", "aria-hidden": "true" }), props.children);
  }
  function MetricCard(props) {
    return h("article", { className: "kp-metric-card" }, h("div", { className: "kp-metric-label" }, props.label), h("div", { className: "kp-metric-value" }, props.value), h("div", { className: "kp-metric-caption" }, props.caption));
  }
  function OverviewView(props) {
    var overview = props.overview, workloads = props.workloads || [];
    if (!overview) return h("section", { className: "kp-panel kp-empty" }, "No current Kubernetes telemetry is available.");
    var workloadRows = workloads.map(function (item) {
      return h("tr", { key: item.namespace + "/" + item.pod },
        h("td", { className: "kp-workload-name" }, h("strong", null, item.pod), h("span", null, item.namespace)),
        h("td", null, formatNumber(item.cpu_millicores) + "m"),
        h("td", null, formatNumber(item.memory_mib) + " MiB"),
        h("td", null, formatNumber(item.metrics_age_seconds) + "s")
      );
    });
    return h("div", null,
      h("section", { className: "kp-metrics", "aria-label": "Cluster summary" },
        h(MetricCard, { label: "CPU usage now", value: formatNumber(overview.cpu_cores, 2) + " cores", caption: "metrics-server snapshot" }),
        h(MetricCard, { label: "Memory usage now", value: formatNumber(overview.memory_mib) + " MiB", caption: "metrics-server snapshot" }),
        h(MetricCard, { label: "Ready nodes", value: overview.nodes_ready + " / " + overview.nodes_total, caption: "Kubernetes API snapshot" }),
        h(MetricCard, { label: "Running / pending", value: overview.pods_running + " / " + overview.pods_pending, caption: "Kubernetes API snapshot" })
      ),
      h("section", { className: "kp-panel kp-workloads", "aria-labelledby": "kp-workloads-title" },
        h("div", { className: "kp-section-heading" }, h("div", null, h("div", { className: "kp-eyebrow" }, "CURRENT USAGE"), h("h2", { id: "kp-workloads-title", className: "kp-panel-title" }, "Workloads")), h("span", { className: "kp-count" }, formatNumber(workloads.length) + " pods")),
        workloads.length === 0 ? h("div", { className: "kp-empty" }, "No workload metrics are available from metrics-server.") : h("div", { className: "kp-table-wrap" },
          h("table", { className: "kp-table" },
            h("thead", null, h("tr", null, h("th", null, "Workload"), h("th", null, "CPU now"), h("th", null, "Memory now"), h("th", null, "Age"))),
            h("tbody", null, workloadRows)
          )
        ),
        h("p", { className: "kp-footnote" }, "Source: Kubernetes API and metrics-server via KubePilot API. This page never changes Kubernetes resources.")
      )
    );
  }
  function KubePilotPage() {
    var pair = useState({ loading: true, health: null, config: null, overview: null, workloads: [], errors: [] }), state = pair[0], setState = pair[1];
    var load = useCallback(function () {
      setState(function (previous) { return Object.assign({}, previous, { loading: true, errors: [] }); });
      return Promise.all([request("/api/plugins/kubepilot/health"), request("/api/plugins/kubepilot/config"), request("/api/plugins/kubepilot/overview"), request("/api/plugins/kubepilot/workloads")]).then(function (responses) {
        var errors = [];
        if (!responses[0].ok) errors.push("KubePilot API: " + responses[0].message);
        if (!responses[1].ok) errors.push("Configuration: " + responses[1].message);
        if (!responses[2].ok) errors.push("Cluster telemetry: " + responses[2].message);
        if (!responses[3].ok) errors.push("Workload telemetry: " + responses[3].message);
        setState({ loading: false, health: responses[0].ok ? responses[0].data : null, config: responses[1].ok ? responses[1].data : null, overview: responses[2].ok ? responses[2].data : null, workloads: responses[3].ok && Array.isArray(responses[3].data.items) ? responses[3].data.items : [], errors: errors });
      });
    }, []);
    useEffect(function () { load(); }, [load]);
    var apiHealthy = Boolean(state.health && state.health.status === "ok"), telemetryHealthy = Boolean(state.overview && !state.errors.some(function (message) { return message.indexOf("telemetry") >= 0 || message.indexOf("workload") >= 0; }));
    return h("main", { className: "kp-page", "aria-labelledby": "kp-title" },
      h("header", { className: "kp-hero" }, h("div", { className: "kp-eyebrow" }, "KUBERNETES / READ ONLY"), h("div", { className: "kp-hero-row" }, h("div", null, h("h1", { id: "kp-title", className: "kp-title" }, "KubePilot"), h("p", { className: "kp-subtitle" }, "Current cluster telemetry at a glance")), h("button", { className: "kp-refresh", type: "button", onClick: load, disabled: state.loading }, state.loading ? "Refreshing…" : "Refresh")), h("div", { className: "kp-status-row" }, h(StatusPill, { tone: apiHealthy ? "healthy" : "warning" }, apiHealthy ? "API connected" : "API unavailable"), h(StatusPill, { tone: telemetryHealthy ? "healthy" : "warning" }, telemetryHealthy ? "Kubernetes telemetry live" : "Telemetry needs review"), state.overview && h("span", { className: "kp-updated" }, "Updated " + formatAge(state.overview.observed_at)))),
      state.errors.length > 0 && h("div", { className: "kp-alert", role: "alert" }, h("strong", null, "Telemetry unavailable"), h("span", null, state.errors.join(" "))),
      !state.overview && state.loading ? h("section", { className: "kp-panel kp-loading", "aria-live": "polite" }, h("div", { className: "kp-spinner", "aria-hidden": "true" }), h("span", null, "Loading current Kubernetes telemetry…")) : h(OverviewView, { overview: state.overview, workloads: state.workloads })
    );
  }
  window.__HERMES_PLUGINS__.register("kubepilot", KubePilotPage);
}());
