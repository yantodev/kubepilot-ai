#!/usr/bin/env node
// Standalone SDK behavior regression harness; run from the KubePilot repository root.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
let page, current, tree, dirty = true, effects = [], active = new Set();
const instances = new Map(), calls = [], waiting = [];
let configError = "", refreshGate = null, actionGate = null;
let saved = {prometheus_url:"http://prometheus:9090", token_configured:true, source:"environment", allowed_hosts:["prometheus","metrics.example.test"]};
const hooks = {
  useState(initial) {
    const owner=current, index=owner.index++;
    if (!owner.slots[index]) owner.slots[index]={value:initial};
    const slot=owner.slots[index];
    return [slot.value, value => {slot.value=typeof value==="function"?value(slot.value):value;dirty=true;}];
  },
  useRef(value) {return hooks.useState({current:value})[0];},
  useCallback(callback,deps) {
    const owner=current, index=owner.index++, previous=owner.slots[index];
    if (!previous || deps.some((dep,i)=>dep!==previous.deps[i])) owner.slots[index]={value:callback,deps};
    return owner.slots[index].value;
  },
  useEffect(callback,deps) {
    const owner=current, index=owner.index++, previous=owner.slots[index];
    if (!previous || deps.some((dep,i)=>dep!==previous.deps[i])) {
      const slot={deps,cleanup:previous?.cleanup}; owner.slots[index]=slot;
      effects.push(()=>{slot.cleanup?.();slot.cleanup=callback();});
    }
  }
};
const React={...hooks,Fragment:"fragment",createElement:(type,props,...children)=>({type,props:props||{},children:children.flat(Infinity)})};
function expand(node,path="root") {
  if (!node || typeof node!=="object") return node;
  if (typeof node.type==="function") {
    const key=path+":"+node.type.name;
    if(!instances.has(key)) instances.set(key,{slots:[],index:0});
    current=instances.get(key);current.index=0;active.add(key);
    return expand(node.type({...node.props,children:node.children}),key);
  }
  return {...node,children:node.children.map((child,i)=>expand(child,path+"."+i))};
}
function render() {
  dirty=false;active=new Set();tree=expand(React.createElement(page));
  for(const [key,owner] of instances) if(!active.has(key)) {owner.slots.forEach(slot=>slot?.cleanup?.());instances.delete(key);}
  const pending=effects;effects=[];pending.forEach(effect=>effect());
}
async function flush() {for(let i=0;i<15;i++){if(dirty)render();await Promise.resolve();}}
function all(node=tree) {return !node||typeof node!=="object"?[]:[node,...node.children.flatMap(child=>all(child))];}
function textOf(node) {return !node||typeof node!=="object"?String(node||""):node.children.map(textOf).join("");}
function button(label) {const found=all().find(node=>node.type==="button"&&textOf(node)===label);assert(found,"Missing button: "+label);return found;}
function input(type) {const found=all().find(node=>node.type==="input"&&node.props.type===type);assert(found,"Missing input: "+type);return found;}
function deferred() {let resolve;return {promise:new Promise(done=>resolve=done),resolve:value=>resolve(value)};}
async function fetchJSON(path,opts) {
  calls.push({path,opts});
  if(path.endsWith("/prometheus-config") && !opts?.method) {
    if(configError) throw new Error(configError);
    return {ok:true,data:{...saved}};
  }
  if(opts?.method==="POST") {
    const payload=JSON.parse(opts.body);
    if(actionGate) return actionGate.promise;
    if(path.endsWith("/test")) return {ok:true,data:{status:"connected"}};
    saved={...saved,prometheus_url:payload.prometheus_url,token_configured:payload.clear_token?false:Boolean(payload.prometheus_token)||saved.token_configured,source:"setup"};
    return {ok:true,data:{...saved}};
  }
  if(refreshGate) {
    const snapshot=await refreshGate.promise;
    if(snapshot && path.endsWith("/overview")) return {ok:true,data:snapshot};
  }
  if(path.endsWith("/health")) return {ok:true,data:{status:"ok"}};
  if(path.endsWith("/config")) return {ok:true,data:{api_url:"http://kubepilot:8000",token_configured:true}};
  if(path.endsWith("/overview")) return {ok:true,data:{nodes_ready:1,nodes_total:1}};
  return {ok:true,data:{items:[]}};
}
const timers=new Map();let timerId=0;
const context={window:{__HERMES_PLUGIN_SDK__:{React,hooks,fetchJSON},__HERMES_PLUGINS__:{register:(_,component)=>page=component}},setTimeout:(callback)=>{timers.set(++timerId,callback);return timerId;},clearTimeout:id=>timers.delete(id),AbortController,URL,Intl,Date,Number,Promise};
vm.runInNewContext(fs.readFileSync("plugins/hermes/kubepilot/dashboard/dist/index.js","utf8"),context);

(async()=>{
  const event={preventDefault(){}};
  await flush(); button("Setup").props.onClick(); await flush();
  assert.equal(input("url").props.value,saved.prometheus_url);
  assert.equal(input("password").props.value,"");
  assert.equal(all().find(node=>node.type==="form").props["aria-busy"],false);
  console.log("PASS safe GET fields and empty password");

  const telemetryBefore=calls.filter(call=>call.path.endsWith("/overview")).length;
  button("Test connection").props.onClick(event); await flush();
  let post=calls.filter(call=>call.opts?.method==="POST").at(-1);
  assert(post.path.endsWith("/test"));
  assert.deepEqual(JSON.parse(post.opts.body),{prometheus_url:saved.prometheus_url,prometheus_token:null,clear_token:false});
  assert(textOf(tree).includes("have not been saved"));
  assert.equal(calls.filter(call=>call.path.endsWith("/overview")).length,telemetryBefore);
  console.log("PASS test does not save or refresh telemetry; blank token preserves");

  input("url").props.onChange({target:{value:"http://metrics.example.test"}});
  await flush();
  assert(button("Save configuration").props.disabled);
  assert(textOf(tree).includes("target has changed"));
  input("password").props.onChange({target:{value:"fictional-new-token"}});
  await flush();
  assert.equal(button("Save configuration").props.disabled,false);
  button("Test connection").props.onClick(event); await flush();
  assert.equal(input("password").props.value,"fictional-new-token");
  assert(!textOf(tree).includes("fictional-new-token"));
  console.log("PASS target-change guard and successful test retains draft credentials");

  refreshGate=deferred();
  const form=all().find(node=>node.type==="form");
  form.props.onSubmit(event); form.props.onSubmit(event); await flush();
  assert.equal(calls.filter(call=>call.opts?.method==="POST"&&!call.path.endsWith("/test")).length,1);
  assert(textOf(tree).includes("Configuration saved."));
  assert.equal(input("password").props.value,"");
  assert.equal(input("url").props.value,"http://metrics.example.test");
  assert.equal(input("checkbox").props.checked,false);
  assert.equal(button("Refreshing…").props.disabled,true);
  assert.equal(instances.size>0,true);
  input("url").props.onChange({target:{value:"http://metrics.example.test/draft"}});
  await flush();
  assert.equal(input("url").props.value,"http://metrics.example.test/draft");
  refreshGate.resolve();refreshGate=null;await flush();
  assert.equal(input("url").props.value,"http://metrics.example.test/draft");
  input("url").props.onChange({target:{value:saved.prometheus_url}});await flush();
  console.log("PASS save clears credentials, suppresses duplicate POST, keeps Setup during refresh");

  refreshGate=deferred();
  all().find(node=>node.type==="form").props.onSubmit(event);
  await flush();
  assert(textOf(tree).includes("Configuration saved."));
  post=calls.filter(call=>call.opts?.method==="POST").at(-1);
  assert.equal(JSON.parse(post.opts.body).prometheus_token,null);
  refreshGate.resolve();refreshGate=null;await flush();
  assert(textOf(tree).includes("Configuration saved."));
  console.log("PASS success survives telemetry completion and later saves do not reuse token");

  input("checkbox").props.onChange({target:{checked:true}});await flush();
  assert(input("password").props.disabled);
  button("Test connection").props.onClick(event);await flush();
  post=calls.filter(call=>call.opts?.method==="POST").at(-1);
  assert.equal(JSON.parse(post.opts.body).clear_token,true);
  assert.equal(saved.token_configured,true);
  all().find(node=>node.type==="form").props.onSubmit(event);await flush();
  assert.equal(saved.token_configured,false);
  assert.equal(input("checkbox").props.checked,false);
  console.log("PASS explicit removal only persists on save");

  button("Overview").props.onClick();await flush();
  configError='403: {"detail":"KubePilot API admin role required."}';
  button("Setup").props.onClick();await flush();
  assert(textOf(tree).includes("Prometheus configuration unavailable."));
  assert(textOf(tree).includes("admin role required"));
  assert.equal(all().find(node=>node.type==="fieldset").props.disabled,true);
  button("Overview").props.onClick();await flush();
  assert(textOf(tree).includes("Ready nodes"));
  assert(!textOf(tree).includes("Prometheus configuration unavailable."));
  button("Setup").props.onClick();await flush();
  configError="";button("Reload saved configuration").props.onClick();await flush();
  assert.equal(all().find(node=>node.type==="fieldset").props.disabled,false);
  console.log("PASS GET 403 disables only config form; Overview and retry work");

  actionGate=deferred();
  input("password").props.onChange({target:{value:"fictional-sensitive-token"}});await flush();
  const rejected=button("Test connection").props.onClick(event);await flush();
  actionGate.resolve({ok:false,detail:"Invalid URL/allowlist: fictional-sensitive-token"});actionGate=null;await rejected;await flush();
  assert(!textOf(tree).includes("fictional-sensitive-token"));
  assert(textOf(tree).includes("[redacted]"));
  console.log("PASS safe action errors redact typed secrets");

  actionGate=deferred();
  const timedOut=all().find(node=>node.type==="form").props.onSubmit(event);await flush();
  assert.equal(timers.size,1);
  [...timers.values()][0]();await timedOut;await flush();
  assert(textOf(tree).includes("save request timed out"));
  assert.equal(all().find(node=>node.type==="form").props["aria-busy"],false);
  assert.equal(button("Reload saved configuration").props.disabled,false);
  actionGate.resolve({ok:true,data:{...saved,prometheus_url:"http://late-response.test"}});actionGate=null;await flush();
  assert.equal(input("url").props.value,saved.prometheus_url);
  console.log("PASS timeout settles busy state and ignores late results");

  button("Overview").props.onClick();await flush();
  const older=deferred();refreshGate=older;
  button("Refresh").props.onClick();await flush();
  button("Setup").props.onClick();await flush();
  const newer=deferred();refreshGate=newer;
  all().find(node=>node.type==="form").props.onSubmit(event);await flush();
  newer.resolve({nodes_ready:2,nodes_total:2});refreshGate=null;await flush();
  older.resolve({nodes_ready:9,nodes_total:9});await flush();
  assert(textOf(tree).includes("Configuration saved."));
  assert.equal(button("Refresh").props.disabled,false);
  assert.equal(timers.size,0);
  button("Overview").props.onClick();await flush();
  assert(textOf(tree).includes("2 / 2"));
  assert(!textOf(tree).includes("9 / 9"));
  console.log("PASS newest page load wins and stale telemetry is ignored");

  button("Setup").props.onClick();await flush();
  input("url").props.onChange({target:{value:"file:///etc/config"}});await flush();
  const beforeValidation=calls.length;
  button("Test connection").props.onClick(event);await flush();
  assert(textOf(tree).includes("HTTP or HTTPS"));
  assert.equal(calls.length,beforeValidation);
  input("url").props.onChange({target:{value:"http://credentials:forbidden@prometheus:9090?token=hidden"}});await flush();
  button("Test connection").props.onClick(event);await flush();
  assert(textOf(tree).includes("without credentials"));
  assert.equal(calls.length,beforeValidation);
  input("url").props.onChange({target:{value:saved.prometheus_url}});await flush();
  console.log("PASS URL validation blocks unsafe protocols and inline credentials without requests");

  actionGate=deferred();
  const invalidTarget=button("Test connection").props.onClick(event);await flush();
  actionGate.resolve({ok:false,detail:"Prometheus URL host is not allowed."});actionGate=null;
  await invalidTarget;await flush();
  assert(textOf(tree).includes("host is not allowed"));
  assert.equal(all().find(node=>node.type==="fieldset").props.disabled,false);
  console.log("PASS safe allowlist errors remain actionable");

  actionGate=deferred();
  const malformed=all().find(node=>node.type==="form").props.onSubmit(event);await flush();
  actionGate.resolve({ok:true,data:{prometheus_url:"http://bad-response.test",token_configured:"yes",source:"setup",allowed_hosts:[]}});actionGate=null;
  await malformed;await flush();
  assert(textOf(tree).includes("invalid configuration response"));
  assert.equal(input("url").props.value,saved.prometheus_url);
  assert.equal(all().find(node=>node.type==="form").props["aria-busy"],false);
  console.log("PASS malformed save responses cannot overwrite safe fields or leave pending state");
  console.log("All Prometheus UI behavior checks passed.");
})().catch(error=>{console.error(error);process.exitCode=1;});
