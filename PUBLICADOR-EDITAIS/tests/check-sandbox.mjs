import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { loginKey, position, openEdge } from "../sandbox-view.js";

const surface = {getBoundingClientRect: () => ({left:20, top:30, width:550, height:390})};
assert.deepEqual(position({clientX:295, clientY:225}, surface, 1100, 780), {x:550, y:390});
assert.equal(position({clientX:570, clientY:30}, surface, 1100, 780), null);
assert.deepEqual(loginKey({key:"ç"}), {type:"text", text:"ç"});
assert.deepEqual(loginKey({key:"Tab", shiftKey:true}), {type:"key", key:"Shift+Tab"});
assert.equal(loginKey({key:"F12"}), null);
assert.equal(loginKey({key:"l", ctrlKey:true}), null);
const html = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const elements = new Map();
function element() {
  return Object.assign(new EventTarget(), {
    getContext: () => ({ clearRect() {}, drawImage() {} }),
    style: {}, replaceChildren(...items) { this.children = items; }
  });
}
globalThis.document = {
  createElement: element,
  getElementById(id) {
    assert.ok(html.includes('id="' + id + '"'));
    if (!elements.has(id)) elements.set(id, element());
    return elements.get(id);
  }
};
let ws;
globalThis.WebSocket = class {
  static OPEN = 1;
  constructor(url) { ws = this; this.url = url.href; this.readyState = 1; this.sent = []; }
  send(data) { this.sent.push(data); }
  close() { this.readyState = 3; }
};
globalThis.createImageBitmap = async () => ({ close() {} });
assert.throws(() => openEdge("http://api.test", "secret"), /HTTPS/);
const viewer = openEdge("https://api.test/publicador-api", "secret");
assert.equal(ws.url,"wss://api.test/publicador-api/api/sandbox/login");
ws.onopen();
assert.deepEqual(ws.sent, ["secret"]);
const screen = elements.get("edge-surface");
const key = () => screen.dispatchEvent(Object.assign(new Event("keydown"), {key:"a"}));
key();
assert.equal(ws.sent.length, 1);
await ws.onmessage({ data: JSON.stringify({ type:"size", width:1100, height:780 }) });
await ws.onmessage({ data: new Blob(["image"]) });
key();
assert.deepEqual(JSON.parse(ws.sent[1]), {type:"text", text:"a"});
ws.onclose();
assert.equal(elements.get("edge-retry").hidden, false);
const first = ws;
elements.get("edge-retry").dispatchEvent(new Event("click"));
assert.notEqual(first, ws);
first.onclose();
assert.equal(elements.get("edge-retry").hidden, true);
viewer.disconnect();
assert.equal(ws.readyState, 3);
assert.equal(elements.get("edge-panel").hidden, true);
assert.deepEqual(screen.children, []);
console.log("Visualização do Sandbox, teclado, reconexão e encerramento validados.");

const refresh = elements.get("edge-refresh");
const alternative = elements.get("edge-alternative");
assert.equal(refresh.hidden, true);
assert.equal(alternative.hidden, true);
const challenge = openEdge("https://api.test/publicador-api", "session", 1);
ws.onopen();
await ws.onmessage({data:JSON.stringify({type:"size", width:1100, height:780})});
assert.equal(refresh.hidden, false);
assert.equal(alternative.hidden, false);
refresh.dispatchEvent(new Event("click"));
refresh.dispatchEvent(new Event("click"));
assert.deepEqual(ws.sent, ["session", JSON.stringify({type:"refresh_verification"})]);
await ws.onmessage({data:JSON.stringify({type:"refreshing"})});
ws.onclose();
assert.equal(elements.get("edge-retry").hidden, true);
assert.equal(refresh.hidden, true);
challenge.disconnect();
console.log("Recarga manual da verificação separada da reconexão de vídeo.");
