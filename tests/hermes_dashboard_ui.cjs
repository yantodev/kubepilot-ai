#!/usr/bin/env node
// Standalone Hermes Dashboard regression harness for the Kubernetes API UI.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

let page, current, tree, dirty = true, effects = [];
const instances = new Map();
const calls = [];
let snapshot = 1;

const hooks = {
  useState(initial) {
    const owner = current;
    const index = owner.index++;
    if (!owner.slots[index]) owner.slots[index] = { value: initial };
    const slot = owner.slots[index];
    return [slot.value, value => {
      slot.value = typeof value === "function" ? value(slot.value) : value;
      dirty = true;
    }];
  },
  useCallback(callback, deps) {
    const owner = current;
    const index = owner.index++;
    const previous = owner.slots[index];
    if (!previous || deps.some((dep, i) => dep !== previous.deps[i])) {
      owner.slots[index] = { value: callback, deps };
    }
    return owner.slots[index].value;
  },
  useEffect(callback, deps) {
    const owner = current;
    const index = owner.index++;
    const previous = owner.slots[index];
    if (!previous || deps.some((dep, i) => dep !== previous.deps[i])) {
      const slot = { deps, cleanup: previous?.cleanup };
      owner.slots[index] = slot;
      effects.push(() => {
        slot.cleanup?.();
        slot.cleanup = callback();
      });
    }
  },
};

const React = {
  ...hooks,
  createElement: (type, props, ...children) => ({
    type,
    props: props || {},
    children: children.flat(Infinity),
  }),
};

function expand(node, path = "root") {
  if (!node || typeof node !== "object") return node;
  if (typeof node.type === "function") {
    const key = `${path}:${node.type.name}`;
    if (!instances.has(key)) instances.set(key, { slots: [], index: 0 });
    current = instances.get(key);
    current.index = 0;
    return expand(node.type({ ...node.props, children: node.children }), key);
  }
  return { ...node, children: node.children.map((child, index) => expand(child, `${path}.${index}`)) };
}

function render() {
  dirty = false;
  tree = expand(React.createElement(page));
  const pending = effects;
  effects = [];
  pending.forEach(effect => effect());
}

async function flush() {
  for (let attempt = 0; attempt < 20; attempt += 1) {
    if (dirty) render();
    await Promise.resolve();
  }
}

function all(node = tree) {
  return !node || typeof node !== "object" ? [] : [node, ...node.children.flatMap(child => all(child))];
}

function textOf(node) {
  return !node || typeof node !== "object" ? String(node || "") : node.children.map(textOf).join("");
}

function button(label) {
  const result = all().find(node => node.type === "button" && textOf(node) === label);
  assert(result, `Missing button: ${label}`);
  return result;
}

function payload(path) {
  if (path.endsWith("/health")) return { ok: true, data: { status: "ok" } };
  if (path.endsWith("/config")) {
    return { ok: true, data: { api_url: "http://127.0.0.1:8000", token_configured: false, telemetry_source: "kubernetes", metrics_source: "metrics-server" } };
  }
  if (path.endsWith("/overview")) {
    return { ok: true, data: {
      observed_at: "2026-12-22T10:00:00+00:00", source: "kubernetes", metrics_source: "metrics-server",
      cpu_cores: snapshot, memory_mib: 128, pods_running: 1, pods_pending: 0,
      nodes_ready: snapshot, nodes_total: snapshot,
    } };
  }
  return { ok: true, data: {
    source: "kubernetes", metrics_source: "metrics-server",
    items: [{ namespace: "demo", pod: "web-0", cpu_millicores: 25, memory_mib: 64, metrics_age_seconds: 12 }],
  } };
}

async function fetchJSON(path, options) {
  calls.push({ path, options });
  return payload(path);
}

const context = {
  window: {
    __HERMES_PLUGIN_SDK__: { React, hooks, fetchJSON },
    __HERMES_PLUGINS__: { register: (_, component) => { page = component; } },
  },
  Intl,
  Date,
  Number,
  Promise,
};
vm.runInNewContext(fs.readFileSync("plugins/hermes/kubepilot/dashboard/dist/index.js", "utf8"), context);

(async () => {
  await flush();
  const initial = textOf(tree);
  assert(initial.includes("CPU usage now"));
  assert(initial.includes("CURRENT USAGE"));
  assert(initial.includes("metrics-server"));
  assert(initial.includes("web-0"));
  assert(!initial.includes("Prometheus"));
  assert(!initial.includes("P95"));
  assert(calls.every(call => !call.path.includes("prometheus")));
  assert(calls.every(call => !call.options?.method || call.options.method === "GET"));
  console.log("PASS current Kubernetes and metrics-server telemetry is displayed without Prometheus/P95 labels");

  snapshot = 2;
  button("Refresh").props.onClick();
  await flush();
  assert(textOf(tree).includes("2 / 2"));
  console.log("PASS refresh replaces the displayed cluster snapshot");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
