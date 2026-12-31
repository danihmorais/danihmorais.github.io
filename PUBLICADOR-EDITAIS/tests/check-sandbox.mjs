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
let authenticated = false;
let poll;
async function fetch(url, options) {
  const route = url.pathname.split("/").at(-1);
  requests.push(route);
  if (route === "iniciar") assert.equal(options.headers.get("X-Publicador-Acesso"), "team");
  if (["status", "opcoes", "encerrar"].includes(route))
    assert.equal(options.headers.get("X-Publicador-Token"), "current");
  const responses = {
    health: {sandbox:true, login:"windows"},
    iniciar: {token:"current", viewer:"sandbox", message:"Iniciando"},
    status: {authenticated, starting:!authenticated, waiting_for_login:!authenticated, message:"Entre no Edge do servidor"},
    opcoes: {status:[{label:"Aberto", value:"1"}]},
    encerrar: {}
  };
  assert.ok(Object.hasOwn(responses, route));
  return {ok:true, json:async () => responses[route]};
}
const scope = {
  window: { PUBLICADOR_CONFIG: {API_BASE_URL:"https://api.test/publicador-api"}, location:{}, addEventListener() {} },
  document: { getElementById }, fetch, console, Headers, URL, crypto:webcrypto,
  RFB: class { constructor() { throw Error("Unexpected remote desktop"); } },
  Option: class {}, setInterval(handler) { poll = handler; return 1; }, clearInterval() { poll = null; }
};
runInNewContext(source.replace('import RFB from "./vendor/novnc/core/rfb.js";', ""), scope);
await new Promise(resolve => setImmediate(resolve));
const el = getElementById;
assert.equal(el("access-label").hidden, false);
assert.match(el("login-instructions").textContent, /Edge no servidor Windows/);
el("access-key").value = "team";
await el("login-form").submit({preventDefault() {}});
assert.equal(el("access-key").value, "");
assert.equal(el("pdf-file").disabled, true);
assert.equal(el("remote-wrap").hidden, true);
assert.match(el("login-button").textContent, /Aguardando login no servidor/);
assert.equal(el("login-notice").textContent, "Entre no Edge do servidor");
assert.deepEqual(requests, ["health", "iniciar", "status"]);
authenticated = true;
await poll();
await poll();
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
console.log("Login no Edge do servidor e liberação dos arquivos após autenticação validados.");
