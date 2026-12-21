// Deterministic React hook harness for isolated TSX component behavior tests.
const fs = require("node:fs");
const vm = require("node:vm");
const ts = require("../web/node_modules/typescript");
const assert = require("node:assert/strict");

function mount(file, apiFetch, initialProps = {}, initialAuth = {}) {
  let tree, current, dirty = true, effects = [], props = initialProps;
  let auth = { ready: true, user: null, apiFetch, ...initialAuth };
  const instances = new Map();
  const hooks = {
    useState(initial) {
      const owner = current, index = owner.index++;
      if (!(index in owner.slots)) owner.slots[index] = { value: typeof initial === "function" ? initial() : initial };
      const slot = owner.slots[index];
      return [slot.value, next => { slot.value = typeof next === "function" ? next(slot.value) : next; dirty = true; }];
    },
    useRef(value) { return hooks.useState({ current: value })[0]; },
    useCallback(fn, deps) {
      const owner = current, index = owner.index++, old = owner.slots[index];
      if (!old || deps.some((value, i) => value !== old.deps[i])) owner.slots[index] = { value: fn, deps };
      return owner.slots[index].value;
    },
    useMemo(fn, deps) { return hooks.useCallback(fn, deps)(); },
    useEffect(fn, deps) {
      const owner = current, index = owner.index++, old = owner.slots[index];
      if (!old || !deps || deps.some((value, i) => value !== old.deps[i])) {
        const slot = { deps, cleanup: old?.cleanup }; owner.slots[index] = slot;
        effects.push(() => { slot.cleanup?.(); slot.cleanup = fn(); });
      }
    },
  };
  const jsx = (type, props) => ({ type, props: props || {} });
  const output = { exports: {} };
  const context = {
    exports: output.exports, module: output, AbortController, URLSearchParams, Date, Number, Promise,
    console, setTimeout, clearTimeout,
    require(name) {
      if (name === "react") return hooks;
      if (name === "react/jsx-runtime") return { jsx, jsxs: jsx, Fragment: "fragment" };
      if (name === "./auth-provider") return { useAuth: () => auth };
      if (name === "lucide-react") return new Proxy({}, { get: (_, name) => () => jsx("icon", { name }) });
      throw new Error(`Unexpected component dependency: ${name}`);
    },
  };
  vm.runInNewContext(ts.transpileModule(fs.readFileSync(file, "utf8"), {
    compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX, target: ts.ScriptTarget.ES2020 },
  }).outputText, context, { filename: file });
  const Component = output.exports.default;
  function expand(node, path = "root") {
    if (Array.isArray(node)) return node.map((child, index) => expand(child, `${path}.${index}`));
    if (node === null || typeof node !== "object") return node;
    if (typeof node.type === "function") {
      const key = `${path}:${node.type.name}`;
      if (!instances.has(key)) instances.set(key, { slots: [], index: 0 });
      current = instances.get(key); current.index = 0;
      return expand(node.type(node.props), key);
    }
    return { ...node, props: { ...node.props, children: expand(node.props.children, `${path}.children`) } };
  }
  function render() {
    dirty = false; tree = expand(jsx(Component, props));
    const pending = effects; effects = []; pending.forEach(effect => effect());
  }
  function all(node) {
    if (Array.isArray(node)) return node.flatMap(all);
    if (!node || typeof node !== "object") return [];
    return [node, ...all(node.props.children)];
  }
  function text(node) {
    if (Array.isArray(node)) return node.map(text).join("");
    if (node === null || node === undefined || typeof node === "boolean") return "";
    if (typeof node !== "object") return String(node);
    return text(node.props.children);
  }
  return {
    async flush() { for (let i = 0; i < 80; i++) { if (dirty) render(); await Promise.resolve(); } },
    all: () => all(tree), text: () => text(tree),
    button(label) { const found = all(tree).find(node => node.type === "button" && text(node).trim() === label); assert(found, `Missing button: ${label}`); return found; },
    update(next) { props = next; dirty = true; },
    auth(next) { auth = { ...auth, ...next }; dirty = true; },
    unmount() { instances.forEach(owner => owner.slots.forEach(slot => slot?.cleanup?.())); },
  };
}
function response(data, status = 200) { return { ok: status >= 200 && status < 300, status, json: async () => structuredClone(data) }; }
function deferred() { let resolve; const promise = new Promise(done => { resolve = done; }); return { promise, resolve }; }
module.exports = { mount, response, deferred };
