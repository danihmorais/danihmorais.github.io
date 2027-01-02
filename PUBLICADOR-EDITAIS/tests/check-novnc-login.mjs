import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { webcrypto } from "node:crypto";

const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const source = readFileSync(new URL("../app.js", import.meta.url), "utf8");
assert.doesNotMatch(html, /edge-panel|edge-surface|edge-refresh/);
assert.doesNotMatch(source, /sandbox-view|sandbox\/login/);

const elements = new Map();
function getElementById(id) {
  if (!elements.has(id)) {
    const tag = html.match(new RegExp('<[^>]*id="' + id + '"[^>]*>'))?.[0];
    assert.ok(tag, id);
    elements.set(id, {
      value: "", style: {}, classList: {toggle() {}},
      hidden: tag.includes(" hidden"), disabled: tag.includes(" disabled"),
      addEventListener(type, handler) { this[type] = handler; },
      replaceChildren() {}, add() {}
    });
  }
  return elements.get(id);
}
const requests = [];
let authenticated = false, ready = false, allow = false;
let poll, viewer;
async function fetch(url, options) {
  const route = url.pathname.split("/").at(-1);
  requests.push(route);
  if (route === "iniciar") assert.equal(options.headers.get("X-Publicador-Acesso"), "team");
  if (["status", "conectar", "opcoes", "encerrar"].includes(route))
    assert.equal(options.headers.get("X-Publicador-Token"), "current");
  if (route === "conectar") {
    assert.equal(options.method, "POST");
    if (!allow) return {ok:false, status:502, json:async () => ({detail:"Recusado"})};
    authenticated = true;
  }
  const responses = {
    conectar: {authenticated},
    iniciar: {token:"current", viewer:"remote", message:"Iniciando"},
    status: {authenticated, ready_to_connect:ready, message:"Faça login no eCrie"},
    opcoes: {status:[{label:"Aberto", value:"1"}]},
    encerrar: {}
  };
  assert.ok(Object.hasOwn(responses, route));
  return {ok:true, json:async () => responses[route]};
}
const scope = {
  window: { PUBLICADOR_CONFIG: {API_BASE_URL:"https://api.test/publicador-api"}, location:{}, addEventListener() {} },
  document: { getElementById }, fetch, console, Headers, URL, crypto:webcrypto,
  RFB: class {
    constructor(screen, url) {
      assert.equal(screen, getElementById("remote-screen"));
      assert.equal(url, "wss://api.test/publicador-api/api/remote/current");
      viewer = this;
    }
    addEventListener(type, handler) { this[type + "Handler"] = handler; }
    disconnect() { this.closed = true; this.disconnectHandler(); }
  },
  Option: class {}, setInterval(handler) { poll = handler; return 1; }, clearInterval() { poll = null; }
};
runInNewContext(source.replace('import RFB from "./vendor/novnc/core/rfb.js";', ""), scope);
await new Promise(resolve => setImmediate(resolve));
const el = getElementById;
assert.equal(el("access-label").hidden, false);
assert.match(html, /id="access-key" required/);
el("access-key").value = "team";
await el("login-form").submit({preventDefault() {}});
assert.equal(el("access-key").value, "");
assert.equal(el("pdf-file").disabled, true);
assert.equal(el("remote-wrap").hidden, false);
assert.equal(viewer.scaleViewport, true);
assert.equal(el("login-notice").textContent, "Faça login no eCrie");
assert.deepEqual(requests, ["iniciar", "status"]);
assert.equal(el("connect-tools").hidden, true);
await el("connect-button").click();
assert.ok(!requests.includes("conectar"));
ready = true;
await poll();
assert.equal(el("connect-tools").hidden, false);
assert.equal(viewer.closed, undefined);
await el("connect-button").click();
await poll();
assert.equal(el("login-notice").textContent, "Recusado");
assert.equal(el("remote-wrap").hidden, false);
assert.equal(el("pdf-file").disabled, true);
allow = true;
await el("connect-button").click();
assert.equal(el("connect-tools").hidden, true);
await poll();
assert.equal(viewer.closed, true);
assert.equal(el("login-form").hidden, true);
assert.equal(el("remote-wrap").hidden, true);
assert.equal(el("pdf-file").disabled, false);
assert.equal(el("aviso-file").disabled, false);
assert.equal(requests.filter(r => r === "opcoes").length, 1);
await el("logout-button").click();
assert.equal(poll, null);
assert.equal(requests.at(-1), "encerrar");
assert.equal(el("access-label").hidden, false);
assert.equal(el("pdf-file").disabled, true);
authenticated = false;
el("access-key").value = "team";
await el("login-form").submit({preventDefault() {}});
await viewer.disconnectHandler();
assert.equal(requests.at(-1), "encerrar");
assert.equal(el("login-form").hidden, false);
assert.equal(el("remote-wrap").hidden, true);
assert.match(el("login-notice").textContent, /conexão.*caiu/);
console.log("Acesso noVNC, autenticação e desconexão validados.");
