(function () {
  "use strict";

  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  var React = SDK.React;
  var h = React.createElement;
  var useState = SDK.hooks.useState;
  var useEffect = SDK.hooks.useEffect;
  var useCallback = SDK.hooks.useCallback;
  var useRef = React.useRef;
  var fetchJSON = SDK.fetchJSON;

  function formatNumber(value, digits) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return "—";
    return new Intl.NumberFormat(undefined, { maximumFractionDigits: digits || 0 }).format(Number(value));
  }

  function formatAge(value) {
    if (!value) return "just now";
    var timestamp = new Date(value).getTime();
    if (!Number.isFinite(timestamp)) return "time unavailable";
    var seconds = Math.max(0, Math.round((Date.now() - timestamp) / 1000));
    if (seconds < 60) return seconds + "s ago";
    if (seconds < 3600) return Math.floor(seconds / 60) + "m ago";
    return Math.floor(seconds / 3600) + "h ago";
  }

  function errorMessage(error) {
    if (error && typeof error.detail === "string") return error.detail;
    var raw = error && error.message ? String(error.message) : String(error || "Request failed");
    var match = raw.match(/^\d{3}:\s*(.*)$/s);
    var body = match ? match[1] : raw;
    try {
      var parsed = JSON.parse(body);
      if (parsed && typeof parsed.detail === "string") return parsed.detail;
    } catch (_ignored) { /* Keep the sanitized fallback below. */ }
    if (/^(401|403)\b/.test(raw)) return "Administrator access to the KubePilot API is required. Check the KubePilot API token in Hermes.";
    if (/^404\b/.test(raw)) return "This API endpoint is unavailable. Check the KubePilot API version.";
    return "The request failed. Check the connection to KubePilot and try again.";
  }

  function request(path, options) {
    var controller = new AbortController();
    var timer;
    var timeout = new Promise(function (resolve) {
      timer = setTimeout(function () {
        resolve({ ok: false, message: "The request timed out. Check the connection and try again.", timedOut: true });
        controller.abort();
      }, 35000);
    });
    var pending = Promise.resolve().then(function () {
      return fetchJSON(path, Object.assign({}, options, { signal: controller.signal }));
    }).then(function (data) {
      if (data && data.ok === false) return { ok: false, message: errorMessage(data) };
      if (!data || data.ok !== true || !data.data) return { ok: false, message: "KubePilot returned an invalid response. Try again." };
      return { ok: true, data: data };
    }).catch(function (error) { return { ok: false, message: errorMessage(error) }; });
    return Promise.race([pending, timeout]).then(function (response) {
      clearTimeout(timer);
      return response;
    });
  }

  function prometheusConfig(response) {
    var config = response.ok && response.data && response.data.ok === true && response.data.data;
    if (!config || typeof config.prometheus_url !== "string" || typeof config.token_configured !== "boolean"
        || ["environment", "setup"].indexOf(config.source) < 0 || !Array.isArray(config.allowed_hosts)
        || !config.allowed_hosts.every(function (host) { return typeof host === "string"; })) return null;
    if (config.prometheus_url && prometheusUrlError(config.prometheus_url)) return null;
    return { prometheus_url: config.prometheus_url, token_configured: config.token_configured,
      source: config.source, allowed_hosts: config.allowed_hosts };
  }

  function prometheusUrlError(value) {
    try {
      var url = new URL(value);
      if (["http:", "https:"].indexOf(url.protocol) < 0) return "Use an HTTP or HTTPS Prometheus URL.";
      if (url.username || url.password || url.search || url.hash) return "Use a URL without credentials, query parameters, or a fragment. Enter authentication in the bearer token field.";
      return "";
    } catch (_ignored) { return "Enter a complete Prometheus URL, including http:// or https://."; }
  }

  function configError(response, token) {
    var message = response.message || "KubePilot returned an invalid configuration response. Try reloading the configuration.";
    return token ? message.split(token).join("[redacted]") : message;
  }

  function toneForWorkload(item) {
    if (item.oom_count_24h > 0) return "critical";
    if (item.cpu_throttling_ratio > 0.2) return "warning";
    return "healthy";
  }

  function MetricCard(props) {
    return h("article", { className: "kp-metric-card" },
      h("div", { className: "kp-metric-label" }, props.label),
      h("div", { className: "kp-metric-value" }, props.value),
      h("div", { className: "kp-metric-caption" }, props.caption)
    );
  }

  function StatusPill(props) {
    return h("span", { className: "kp-status kp-status-" + props.tone },
      h("span", { className: "kp-status-dot", "aria-hidden": "true" }), props.children
    );
  }

  function PrometheusSetupForm(props) {
    var statePair = useState({ loading: true, busy: "", config: null, url: "", token: "", clearToken: false, error: "", message: "", reload: false });
    var state = statePair[0];
    var setState = statePair[1];
    var sequence = useRef(0);
    var pending = useRef(false);
    var loadConfig = useCallback(function () {
      if (pending.current) return;
      pending.current = true;
      var id = ++sequence.current;
      setState(function (previous) { return Object.assign({}, previous, { loading: true, error: "", message: "", reload: false }); });
      return request("/api/plugins/kubepilot/prometheus-config").then(function (response) {
        if (id !== sequence.current) return;
        pending.current = false;
        var config = prometheusConfig(response);
        setState({ loading: false, busy: "", config: config, url: config ? config.prometheus_url : "", token: "", clearToken: false,
          error: config ? "" : "Prometheus configuration unavailable. " + configError(response, ""), message: "", reload: !config });
      });
    }, []);

    useEffect(function () {
      loadConfig();
      return function () { sequence.current += 1; pending.current = false; };
    }, [loadConfig]);

    var config = state.config;
    var targetChanged = Boolean(config && state.url.trim().replace(/\/+$/, "") !== config.prometheus_url.replace(/\/+$/, ""));
    var needsTokenChoice = Boolean(targetChanged && config.token_configured && !state.token && !state.clearToken);
    var disabled = state.loading || Boolean(state.busy) || !config;

    function updateField(name, value) {
      setState(function (previous) {
        var next = Object.assign({}, previous, { error: "", message: "" });
        next[name] = value;
        if (name === "clearToken" && value) next.token = "";
        return next;
      });
    }

    function submit(action, event) {
      event.preventDefault();
      if (pending.current || !config) return;
      var url = state.url.trim();
      var validation = prometheusUrlError(url);
      if (needsTokenChoice) validation = "Changing the target requires a new bearer token or Remove saved token.";
      if (validation) {
        setState(function (previous) { return Object.assign({}, previous, { error: validation, message: "" }); });
        return;
      }
      pending.current = true;
      var id = ++sequence.current;
      var token = state.clearToken ? null : state.token || null;
      setState(function (previous) { return Object.assign({}, previous, { busy: action, error: "", message: "", reload: false }); });
      return request(action === "test" ? "/api/plugins/kubepilot/prometheus-config/test" : "/api/plugins/kubepilot/prometheus-config", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prometheus_url: url, prometheus_token: token, clear_token: state.clearToken })
      }).then(function (response) {
        if (id !== sequence.current) return;
        pending.current = false;
        var saved = action === "save" ? prometheusConfig(response) : null;
        var connected = response.ok && response.data && response.data.ok === true && response.data.data && response.data.data.status === "connected";
        if (!response.ok || (action === "save" ? !saved : !connected)) {
          var prefix = action === "save" ? "Save was not confirmed. " : "Connection test failed. ";
          var message = response.timedOut && action === "save"
            ? "The save request timed out. Reload saved configuration to check whether it was applied."
            : prefix + configError(response, token);
          setState(function (previous) { return Object.assign({}, previous, { busy: "", error: message, reload: Boolean(response.timedOut && action === "save") }); });
          return;
        }
        if (action === "test") {
          setState(function (previous) { return Object.assign({}, previous, { busy: "", message: "Connection successful. These changes have not been saved." }); });
          return;
        }
        setState({ loading: false, busy: "", config: saved, url: saved.prometheus_url, token: "", clearToken: false,
          error: "", message: "Configuration saved. KubePilot is using these settings.", reload: false });
        props.onSaved();
      });
    }

    return h("article", { className: "kp-panel kp-setup-card kp-prometheus-card", "aria-labelledby": "kp-prometheus-title" },
      h("div", { className: "kp-eyebrow" }, "PROMETHEUS"),
      h("h2", { id: "kp-prometheus-title", className: "kp-panel-title" }, "Configure telemetry"),
      h("p", { className: "kp-setup-copy" }, "KubePilot connects to Prometheus on your behalf. Saving applies and persists the configuration immediately. KubePilot API administrator access is required."),
      config && h("dl", { className: "kp-details kp-config-summary" },
        h("div", null, h("dt", null, "Configuration source"), h("dd", null, config.source === "environment" ? "Environment" : "Saved in Setup")),
        h("div", null, h("dt", null, "Prometheus token"), h("dd", null, h(StatusPill, { tone: config.token_configured ? "healthy" : "warning" }, config.token_configured ? "Saved token configured" : "No saved token")))
      ),
      h("form", { className: "kp-prometheus-form", "aria-labelledby": "kp-prometheus-title", "aria-busy": state.loading || Boolean(state.busy), autoComplete: "off", onSubmit: function (event) { return submit("save", event); } },
        h("fieldset", { className: "kp-form-fields", disabled: disabled },
          h("div", { className: "kp-form-field" },
            h("label", { htmlFor: "kp-prometheus-url" }, "PROMETHEUS_URL"),
            h("input", { id: "kp-prometheus-url", name: "prometheus_url", className: "kp-form-input", type: "url", required: true, value: state.url,
              placeholder: "http://prometheus:9090", autoComplete: "off", autoCapitalize: "none", spellCheck: false,
              "aria-describedby": "kp-prometheus-url-help kp-prometheus-hosts" + (needsTokenChoice ? " kp-prometheus-target-warning" : ""),
              onChange: function (event) { updateField("url", event.target.value); } }),
            h("p", { id: "kp-prometheus-url-help", className: "kp-field-help" }, "Use an HTTP or HTTPS endpoint reachable from the KubePilot host, without credentials or query parameters."),
            h("p", { id: "kp-prometheus-hosts", className: "kp-field-help" }, config && config.allowed_hosts.length
              ? "Allowed hosts: " + config.allowed_hosts.join(", ") : "The KubePilot host policy controls which targets are allowed.")
          ),
          h("div", { className: "kp-form-field" },
            h("label", { htmlFor: "kp-prometheus-token" }, "Prometheus bearer token ", h("span", { className: "kp-field-optional" }, "(optional)")),
            h("input", { id: "kp-prometheus-token", name: "prometheus_token", className: "kp-form-input", type: "password", value: state.token,
              disabled: state.clearToken, autoComplete: "new-password", autoCapitalize: "none", spellCheck: false,
              "aria-describedby": "kp-prometheus-token-help", onChange: function (event) { updateField("token", event.target.value); } }),
            h("p", { id: "kp-prometheus-token-help", className: "kp-field-help" }, "Leave blank to keep the saved token for the same target. This is the Prometheus token, separate from KUBEPILOT_API_TOKEN used by Hermes. Saved tokens are never shown.")
          ),
          h("label", { className: "kp-checkbox-label", htmlFor: "kp-prometheus-clear-token" },
            h("input", { id: "kp-prometheus-clear-token", type: "checkbox", checked: state.clearToken, disabled: !config || !config.token_configured,
              "aria-describedby": "kp-prometheus-clear-help", onChange: function (event) { updateField("clearToken", event.target.checked); } }),
            h("span", null, "Remove saved token")
          ),
          h("p", { id: "kp-prometheus-clear-help", className: "kp-field-help" }, "The token is removed only when you save. Test connection checks the configuration without saving it."),
          needsTokenChoice && h("p", { id: "kp-prometheus-target-warning", className: "kp-field-warning", role: "status" }, "The target has changed. Enter a new bearer token or select Remove saved token to continue."),
          h("div", { className: "kp-form-actions" },
            h("button", { className: "kp-secondary-button", type: "button", disabled: disabled || !state.url.trim() || needsTokenChoice,
              onClick: function (event) { return submit("test", event); } }, state.busy === "test" ? "Testing connection…" : "Test connection"),
            h("button", { className: "kp-refresh", type: "submit", disabled: disabled || !state.url.trim() || needsTokenChoice }, state.busy === "save" ? "Saving…" : "Save configuration")
          )
        ),
        h("p", { className: "kp-form-feedback" + (state.message ? " kp-form-success" : ""), role: "status", "aria-live": "polite", "aria-atomic": true },
          state.loading ? "Loading Prometheus configuration…" : state.busy === "test" ? "Testing connection without saving…" : state.busy === "save" ? "Saving Prometheus configuration…" : state.message),
        state.error && h("p", { className: "kp-form-feedback kp-form-error", role: "alert", "aria-atomic": true }, state.error),
        state.reload && h("button", { className: "kp-secondary-button", type: "button", disabled: disabled && Boolean(config), onClick: loadConfig }, "Reload saved configuration")
      )
    );
  }

  function SetupView(props) {
    var config = props.config;
    var apiHealthy = Boolean(props.health && props.health.status === "ok");
    var telemetryHealthy = Boolean(props.overview && props.errors.filter(function (message) {
      return message.indexOf("Prometheus") === 0 || message.indexOf("Workload") === 0;
    }).length === 0);
    var apiUrl = config && config.api_url ? config.api_url : "Not available";
    return h("section", { className: "kp-setup-grid", "aria-labelledby": "kp-setup-title" },
      h("article", { className: "kp-panel kp-setup-card" },
        h("div", { className: "kp-eyebrow" }, "CONNECTION"),
        h("h2", { id: "kp-setup-title", className: "kp-panel-title" }, "KubePilot API"),
        h("p", { className: "kp-setup-copy" }, "The Hermes page reads telemetry from KubePilot. It never connects to Kubernetes or Prometheus directly."),
        h("dl", { className: "kp-details" },
          h("div", null, h("dt", null, "API URL"), h("dd", { className: "kp-code-value" }, apiUrl)),
          h("div", null, h("dt", null, "API status"), h("dd", null, h(StatusPill, { tone: apiHealthy ? "healthy" : "warning" }, apiHealthy ? "Connected" : "Unavailable"))),
          h("div", null, h("dt", null, "KubePilot API token"), h("dd", null, h(StatusPill, { tone: config && config.token_configured ? "healthy" : "warning" }, config && config.token_configured ? "Configured" : "Missing"))),
          h("div", null, h("dt", null, "Telemetry status"), h("dd", null, h(StatusPill, { tone: telemetryHealthy ? "healthy" : "warning" }, telemetryHealthy ? "Prometheus live" : "Unavailable")))
        )
      ),
      h(PrometheusSetupForm, { onSaved: props.onSaved }),
      h("article", { className: "kp-panel kp-setup-card kp-setup-instructions" },
        h("div", { className: "kp-eyebrow" }, "REMEDIATION"),
        h("h2", { className: "kp-panel-title" }, "Complete setup"),
        h("ol", { className: "kp-setup-list" },
          h("li", null, "Keep the KubePilot API reachable from the Hermes host."),
          h("li", null, "Set the non-secret Hermes profile URL, then restart or rescan the Dashboard."),
          h("li", null, "Store KUBEPILOT_API_TOKEN in the Hermes secret/environment route. Use a KubePilot API admin token to manage Prometheus configuration."),
          h("li", null, "Use Configure telemetry to test and save the Prometheus URL and its optional bearer token. No Dashboard restart is needed after saving.")
        ),
        h("pre", { className: "kp-command", "aria-label": "Setup commands" },
          "hermes config set plugins.entries.kubepilot.settings.api_url http://127.0.0.1:8000"
        )
      ),
      props.errors.length > 0 && h("article", { className: "kp-panel kp-setup-card kp-diagnostics", role: "alert" },
        h("div", { className: "kp-eyebrow" }, "DIAGNOSTICS"),
        h("h2", { className: "kp-panel-title" }, "What needs attention"),
        h("ul", { className: "kp-error-list" }, props.errors.map(function (message, index) {
          return h("li", { key: String(index) }, message);
        }))
      )
    );
  }

  function OverviewView(props) {
    var overview = props.overview;
    var workloads = props.workloads || [];
    if (!overview) {
      return h("section", { className: "kp-panel kp-empty-state", role: "status" },
        h("div", { className: "kp-eyebrow" }, "SETUP REQUIRED"),
        h("h2", { className: "kp-panel-title" }, "Telemetry is not ready"),
        h("p", null, "Open the Setup menu for the exact connection status and the KubePilot/Prometheus configuration steps."),
        h("button", { className: "kp-secondary-button", type: "button", onClick: props.onSetup }, "Open Setup")
      );
    }
    return h(React.Fragment, null,
      h("section", { className: "kp-metrics", "aria-label": "Cluster summary" },
        h(MetricCard, { label: "Ready nodes", value: formatNumber(overview.nodes_ready) + " / " + formatNumber(overview.nodes_total), caption: "scheduler capacity" }),
        h(MetricCard, { label: "Running pods", value: formatNumber(overview.pods_running), caption: formatNumber(overview.pods_pending) + " pending" }),
        h(MetricCard, { label: "CPU usage", value: formatNumber(overview.cpu_cores, 2) + " cores", caption: "Prometheus snapshot" }),
        h(MetricCard, { label: "Memory usage", value: formatNumber(overview.memory_mib) + " MiB", caption: "Prometheus snapshot" })
      ),
      h("section", { className: "kp-panel kp-workloads", "aria-labelledby": "kp-workloads-title" },
        h("div", { className: "kp-panel-heading" },
          h("div", null,
            h("div", { className: "kp-eyebrow" }, "LIVE INVENTORY"),
            h("h2", { id: "kp-workloads-title", className: "kp-panel-title" }, "Workloads")
          ),
          h("span", { className: "kp-count" }, formatNumber(workloads.length) + " pods")
        ),
        workloads.length === 0
          ? h("div", { className: "kp-empty" }, "No workload metrics are available in the current Prometheus snapshot.")
          : h("div", { className: "kp-table-wrap" },
            h("table", { className: "kp-table" },
              h("thead", null, h("tr", null,
                h("th", null, "Workload"), h("th", null, "CPU"), h("th", null, "Memory"),
                h("th", null, "Throttling"), h("th", null, "OOM / 24h"), h("th", null, "State")
              )),
              h("tbody", null, workloads.map(function (item) {
                var tone = toneForWorkload(item);
                var stateLabel = tone === "critical" ? "OOM detected" : tone === "warning" ? "Throttled" : "Healthy";
                return h("tr", { key: item.namespace + "/" + item.pod },
                  h("td", { className: "kp-workload-name" }, h("strong", null, item.pod), h("span", null, item.namespace)),
                  h("td", null, formatNumber(item.cpu_millicores, 1) + "m"),
                  h("td", null, formatNumber(item.memory_mib, 1) + " MiB"),
                  h("td", null, formatNumber((item.cpu_throttling_ratio || 0) * 100, 1) + "%"),
                  h("td", null, formatNumber(item.oom_count_24h || 0)),
                  h("td", null, h(StatusPill, { tone: tone }, stateLabel))
                );
              }))
            )
          )
      ),
      h("p", { className: "kp-footnote" }, "Source: Prometheus via KubePilot API. This page never changes Kubernetes resources.")
    );
  }

  function KubePilotPage() {
    var statePair = useState({ loading: true, activeView: "overview", health: null, config: null, overview: null, workloads: [], errors: [] });
    var state = statePair[0];
    var setState = statePair[1];
    var loadSequence = useRef(0);
    var load = useCallback(function () {
      var id = ++loadSequence.current;
      setState(function (previous) {
        return Object.assign({}, previous, { loading: true, health: null, config: null, overview: null, workloads: [], errors: [] });
      });
      return Promise.all([
        request("/api/plugins/kubepilot/health"),
        request("/api/plugins/kubepilot/config"),
        request("/api/plugins/kubepilot/overview"),
        request("/api/plugins/kubepilot/workloads")
      ]).then(function (responses) {
        if (id !== loadSequence.current) return;
        var health = responses[0];
        var config = responses[1];
        var overview = responses[2];
        var workloads = responses[3];
        var errors = [];
        if (!health.ok) errors.push("KubePilot API: " + health.message);
        if (!config.ok) errors.push("Setup configuration: " + config.message);
        if (!overview.ok) errors.push("Prometheus overview: " + overview.message);
        if (!workloads.ok) errors.push("Workload telemetry: " + workloads.message);
        setState(function (previous) {
          return {
            loading: false,
            activeView: previous.activeView,
            health: health.ok ? health.data.data : null,
            config: config.ok ? config.data.data : null,
            overview: overview.ok ? overview.data.data : null,
            workloads: workloads.ok && workloads.data.data && Array.isArray(workloads.data.data.items) ? workloads.data.data.items : [],
            errors: errors
          };
        });
      });
    }, []);

    useEffect(function () {
      load();
      return function () { loadSequence.current += 1; };
    }, [load]);

    var apiHealthy = Boolean(state.health && state.health.status === "ok");
    var telemetryHealthy = Boolean(state.overview && state.errors.filter(function (message) {
      return message.indexOf("Prometheus") === 0 || message.indexOf("Workload") === 0;
    }).length === 0);
    var setupActive = state.activeView === "setup";

    return h("main", { className: "kp-page", "aria-labelledby": "kp-title" },
      h("header", { className: "kp-hero" },
        h("div", { className: "kp-eyebrow" }, "OBSERVABILITY / K3S"),
        h("div", { className: "kp-hero-row" },
          h("div", null,
            h("h1", { id: "kp-title", className: "kp-title" }, "KubePilot"),
            h("p", { className: "kp-subtitle" }, "Read-only cluster telemetry at a glance")
          ),
          h("button", { className: "kp-refresh", type: "button", onClick: load, disabled: state.loading, "aria-label": "Refresh telemetry" }, state.loading ? "Refreshing…" : "Refresh")
        ),
        h("div", { className: "kp-status-row" },
          h(StatusPill, { tone: apiHealthy ? "healthy" : "warning" }, apiHealthy ? "API connected" : "API unavailable"),
          h(StatusPill, { tone: telemetryHealthy ? "healthy" : "warning" }, telemetryHealthy ? "Prometheus telemetry live" : "Telemetry needs setup"),
          state.overview && h("span", { className: "kp-updated" }, "Updated " + formatAge(state.overview.observed_at))
        ),
        h("nav", { className: "kp-tabs", "aria-label": "KubePilot menu", role: "tablist" },
          h("button", { className: "kp-tab" + (!setupActive ? " kp-tab-active" : ""), type: "button", role: "tab", "aria-selected": !setupActive, onClick: function () { setState(function (previous) { return Object.assign({}, previous, { activeView: "overview" }); }); } }, "Overview"),
          h("button", { className: "kp-tab" + (setupActive ? " kp-tab-active" : ""), type: "button", role: "tab", "aria-selected": setupActive, onClick: function () { setState(function (previous) { return Object.assign({}, previous, { activeView: "setup" }); }); } }, "Setup")
        )
      ),
      state.errors.length > 0 && h("div", { className: "kp-alert", role: "alert" },
        h("strong", null, "Telemetry unavailable"),
        h("span", null, state.errors.join(" ")),
        h("button", { className: "kp-inline-action", type: "button", onClick: function () { setState(function (previous) { return Object.assign({}, previous, { activeView: "setup" }); }); } }, "Open Setup")
      ),
      !setupActive && !state.overview && state.loading && h("section", { className: "kp-panel kp-loading", "aria-live": "polite" }, h("div", { className: "kp-spinner", "aria-hidden": "true" }), h("span", null, "Loading current cluster telemetry…")),
      setupActive ? h(SetupView, { config: state.config, health: state.health, overview: state.overview, errors: state.errors, onSaved: load })
        : !state.loading && h(OverviewView, { overview: state.overview, workloads: state.workloads, onSetup: function () { setState(function (previous) { return Object.assign({}, previous, { activeView: "setup" }); }); } })
    );
  }

  window.__HERMES_PLUGINS__.register("kubepilot", KubePilotPage);
}());
