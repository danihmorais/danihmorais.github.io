import RFB from "./vendor/novnc/core/rfb.js";

import { openEdge } from "./sandbox-view.js?v=20261230-4";

const API_BASE = String(window.PUBLICADOR_CONFIG?.API_BASE_URL || "").replace(/\/+$/, "");
const $ = (id) => document.getElementById(id);
function setText(id, value) {
  const element = $(id);
  if (element) element.textContent = value;
}
const state = { sandbox: false, edge: null, pollingToken: null, token: null, authenticated: false, file: null, avisoFile: null, licitacaoId: null, creationCompleted: false, rfb: null, polling: null, remoteFocus: null, remoteViewMode: "full", pdfReading: false };

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set("X-Publicador-Token", state.token);
  const url = new URL(API_BASE + path, window.location.href);
  // Avoid reusing an older cached error. Never put the session token in a URL.
  if (!options.method || options.method === "GET") url.searchParams.set("_", crypto.randomUUID());
  const response = await fetch(url, { ...options, headers, cache: "no-store" });
  let body = {};
  try { body = await response.json(); } catch {}
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : (body.detail ? JSON.stringify(body.detail) : "");
    const error = new Error(detail || ("Falha na API (HTTP " + response.status + ")."));
    error.status = response.status;
    throw error;
  }
  return body;
}

function notice(id, message, type = "") {
  const el = $(id);
  if (!el) {
    console.warn("[PUBLICADOR] Área de aviso indisponível:", id);
    return;
  }
  el.hidden = !message;
  el.className = "notice" + (type ? " " + type : "");
  el.textContent = message;
}

function todayISO() {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

function currentPublicationHour() {
  return String(new Date().getHours()).padStart(2, "0") + ":00";
}

function selectOptionByLabel(id, options, label) {
  const target = String(label).trim().toLocaleLowerCase("pt-BR");
  const match = (options || []).find(
    (option) => String(option.label || "").trim().toLocaleLowerCase("pt-BR") === target
  );
  if (!match) return false;
  $(id).value = match.value;
  return true;
}

function selectOptionInSelect(id, label) {
  const select = $(id);
  const target = String(label || "").trim().toLocaleLowerCase("pt-BR");
  const match = Array.from(select.options).find(
    (option) => option.value && option.textContent.trim().toLocaleLowerCase("pt-BR") === target
  );
  if (!match) return false;
  select.value = match.value;
  return true;
}

function setSelect(id, options, placeholder) {
  const select = $(id);
  select.replaceChildren(new Option(placeholder, ""));
  let selected = "";
  for (const option of options || []) {
    const item = new Option(option.label, option.value);
    if (option.selected) selected = option.value;
    select.add(item);
  }
  if (selected) select.value = selected;
  select.disabled = false;
}

function showCompletionMessage() {
  $("create-notice").hidden = true;
  $("attachment-notice").hidden = true;
  $("create-button").hidden = true;
  $("success-notice").hidden = false;
}

function resizeObjectField() {
  const field = $("objeto");
  if (!field) return;
  field.style.height = "auto";
  field.style.height = Math.max(72, field.scrollHeight) + "px";
}

function updateCreateButton() {
  $("create-button").disabled = !state.authenticated || !state.file || !state.avisoFile || state.creationCompleted;
}

function enableFileStep(connected) {
  state.authenticated = connected;
  setText("login-state", connected ? "Conectado" : "Desconectado");
  $("login-state").classList.toggle("ok", connected);
  $("file-card").classList.toggle("locked", !connected);
  setText("file-state", connected ? "Pronto para receber PDF" : "Aguardando conexão");
  $("file-state").classList.toggle("ok", connected);
  for (const id of ["pdf-file","aviso-file","titulo","objeto","numero","processo","data","hora","data-sessao","hora-sessao","setor","tipo","status","ano","dotacao","valor"]) {
    $(id).disabled = !connected;
  }
  if (connected) {
    $("data").value = todayISO();
    $("hora").value = currentPublicationHour();
  } else {
    $("data").value ||= todayISO();
  }
  updateCreateButton();
}

function updateRemoteFocusZoom() {
  const display = state.rfb?._display;
  const screen = $("remote-screen");
  const measuredFocus = state.remoteFocus || {
    x: 0,
    y: 165,
    width: 470,
    height: 690
  };
  if (!display || !display.width || !display.height) return false;

  const screenWidth = screen.clientWidth;
  const screenHeight = screen.clientHeight;
  if (!screenWidth || !screenHeight) return false;

  const focusX = Math.max(0, Number(measuredFocus.x) || 0);
  const focusY = Math.max(0, Number(measuredFocus.y) || 0);
  const focusWidth = Math.max(1, Math.min(display.width - focusX, Number(measuredFocus.width) || 470));
  const focusHeight = Math.max(1, Math.min(display.height - focusY, Number(measuredFocus.height) || 690));

  const scale = Math.min(
    screenWidth / focusWidth,
    screenHeight / focusHeight
  );

  const viewportWidth = Math.max(1, Math.min(focusWidth, Math.floor(screenWidth / scale)));
  const viewportHeight = Math.max(1, Math.min(focusHeight, Math.floor(screenHeight / scale)));

  screen.style.background = "#ffffff";
  state.rfb.scaleViewport = false;
  state.rfb.clipViewport = true;
  state.rfb.dragViewport = false;

  display.viewportChangeSize(viewportWidth, viewportHeight);
  display.scale = scale;

  const targetX = Math.max(0, Math.min(
    display.width - viewportWidth,
    Math.round(focusX)
  ));
  const targetY = Math.max(0, Math.min(
    display.height - viewportHeight,
    Math.round(focusY)
  ));
  const current = display._viewportLoc || { x: 0, y: 0 };
  display.viewportChangePos(targetX - current.x, targetY - current.y);

  const canvas = screen.querySelector("canvas");
  if (canvas) {
    canvas.style.width = Math.round(viewportWidth * scale) + "px";
    canvas.style.height = Math.round(viewportHeight * scale) + "px";
    canvas.style.margin = "0 auto";
    canvas.style.display = "block";
  }

  state.remoteViewMode = "fixed-focus";
  return true;
}

function showRemoteFullScreen() {
  if (!state.rfb) return;
  state.rfb.dragViewport = false;
  state.rfb.clipViewport = false;
  state.rfb.scaleViewport = true;
}

function forwardNumpadDigits(event) {
  const match = /^Numpad([0-9])$/.exec(event.code || "");
  if (!match || !state.rfb) return;

  const digit = match[1];
  event.preventDefault();
  event.stopImmediatePropagation();
  state.rfb.sendKey(0x30 + Number(digit), "Digit" + digit, event.type === "keydown");
}

$("remote-screen").addEventListener("keydown", forwardNumpadDigits, true);
$("remote-screen").addEventListener("keyup", forwardNumpadDigits, true);

function createRemoteViewer(token, focus) {
  $("remote-wrap").hidden = false;
  state.remoteFocus = focus || null;
  const endpoint = new URL(API_BASE + "/api/remote/" + encodeURIComponent(token));
  endpoint.protocol = endpoint.protocol === "https:" ? "wss:" : "ws:";
  state.rfb?.disconnect();
  state.rfb = new RFB($("remote-screen"), endpoint.toString(), {});
  state.rfb.scaleViewport = true;
  state.rfb.resizeSession = false;
  state.rfb.showDotCursor = true;
  state.rfb.addEventListener("connect", async () => {
    if (updateRemoteFocusZoom()) {
      setTimeout(updateRemoteFocusZoom, 150);
    } else {
      showRemoteFullScreen();
    }
  });
  state.rfb.addEventListener("desktopname", () => {
    if (state.remoteViewMode === "fixed-focus") {
      updateRemoteFocusZoom();
    }
  });
}

function closeViewer() {
  state.edge?.disconnect();
  state.edge = null;
  state.rfb?.disconnect();
  state.rfb = null;
  $("remote-wrap").hidden = true;
}

async function pollStatus() {
  const current = state.token;
  if (!current || state.pollingToken === current) return;
  state.pollingToken = current;
  try {
    const result = await api("/api/status");
    if (state.token !== current) return;
    const showViewer = result.show_viewer ?? !result.starting;
    const verification = result.verification_number || 0;
    if (state.edge && (!showViewer || state.edge.verification !== verification)) closeViewer();
    if (state.sandbox && showViewer && !result.authenticated && !state.edge && !state.authenticated) {
      state.edge = openEdge(API_BASE, current, verification);
    }
    if (result.authenticated && !state.authenticated) {
      closeViewer();
      $("login-form").hidden = true;
      $("logout-button").hidden = false;
      const options = await api("/api/opcoes");
      if (state.token !== current) return;
      enableFileStep(true);
      setSelect("setor", options.setor, "Selecione o setor");
      setSelect("tipo", options.tipo, "Selecione o tipo / modalidade");
      setSelect("status", options.status, "Selecione o status");
      setSelect("ano", options.ano, "Selecione o ano");
      $("ano").value = String(new Date().getFullYear());
      if (selectOptionByLabel("status", options.status, "Aberto")) {
        notice("login-notice", "Conectado ao eCrie. A janela de login foi fechada. Selecione o PDF para iniciar.", "success");
      } else {
        notice("login-notice", "Conectado ao eCrie. A janela de login foi fechada, mas a opção de status “Aberto” não foi encontrada entre as opções do portal.", "info");
      }
    } else if (!result.authenticated && state.authenticated) {
      await endSession();
      notice("login-notice", "A sessão do eCrie expirou. Inicie outra sessão.", "error");
    } else if (!result.authenticated && result.message) {
      notice("login-notice", result.message, result.verification_error ? "error" : "info");
    }
  } catch (error) {
    if (state.token !== current) return;
    if ([401, 403, 410].includes(error.status)) await endSession();
    notice("login-notice", error.message, "error");
  } finally {
    if (state.pollingToken === current) state.pollingToken = null;
  }
}

function stopPolling() {
  if (state.polling) clearInterval(state.polling);
  state.polling = null;
}

let needsAccess = false;
function showAccess() {
  needsAccess = true;
  $("access-label").hidden = false;
  $("access-key").required = true;
}

if (API_BASE) {
  api("/api/health", {cache: "no-store"}).then(info => {
    if (info.sandbox && !state.token) showAccess();
  }).catch(() => {}); // Older deployments still signal the password requirement via 401.
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!API_BASE || state.token || $("login-button").disabled) return;
  $("login-button").disabled = true;
  setText("login-button", "Conectando…");
  notice(
    "login-notice",
    "Iniciando a conexão com o portal…"
  );
  const access = $("access-key").value;
  $("access-key").value = "";
  try {
    const result = await api("/api/iniciar", {
      method: "POST", headers: access ? {"X-Publicador-Acesso": encodeURIComponent(access)} : {}
    });
    state.token = result.token;
    state.sandbox = result.viewer === "sandbox";
    $("access-label").hidden = true;
    $("logout-button").hidden = false;
    if (!state.sandbox) createRemoteViewer(result.token, result.focus);
    notice("login-notice", result.message, "info");
    setText("login-button", "Aguardando acesso…");
    state.polling = setInterval(pollStatus, 1800);
    await pollStatus();
  } catch (error) {
    $("login-button").disabled = false;
    setText("login-button", "Acessar eCrie");
    if (error.status === 401) {
      showAccess();
      $("access-key").focus();
    }
    notice("login-notice", error.message, error.status === 401 && !access ? "info" : "error");
  }
});

async function usePdf(file) {
  if (!file || state.pdfReading) return;
  if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
    notice("create-notice", "Selecione um arquivo PDF.", "error");
    return;
  }
  if (file.size > 40 * 1024 * 1024) {
    notice("create-notice", "O PDF excede o limite de 40 MB.", "error");
    return;
  }

  state.file = file;
  state.pdfReading = true;
  $("data").value = todayISO();
  $("hora").value = currentPublicationHour();
  setText("file-name", file.name);
  $("pdf-file").disabled = true;
  $("file-card").setAttribute("aria-busy", "true");
  $("pdf-reading").hidden = false;
  setText("pdf-reading-message", "Lendo o PDF, extraindo os dados e identificando a modalidade. Aguarde…");
  $("create-button").disabled = true;
  notice("create-notice", "");

  const form = new FormData();
  form.append("file", file);
  try {
    const result = await api("/api/analisar-pdf", { method: "POST", body: form });
    $("titulo").value = result.titulo || "";
    $("objeto").value = result.objeto || "";
    resizeObjectField();
    $("numero").value = result.numero || "";
    $("processo").value = result.processo || "";
    $("valor").value = result.valor_estimado || "";
    $("data-sessao").value = result.data_sessao || "";
    $("hora-sessao").value = result.hora_sessao || "";

    const tipoSelecionado = result.tipo ? selectOptionInSelect("tipo", result.tipo) : false;
    $("create-button").disabled = !state.authenticated;

    let message = result.tem_texto === "true"
      ? "Leitura concluída (" + result.paginas_lidas + " página(s)). Revise os dados antes do cadastro."
      : "O PDF não contém texto selecionável. Preencha os campos manualmente.";
    if (result.tipo && tipoSelecionado) {
      message += " Modalidade identificada e selecionada: " + result.tipo + ".";
    } else if (result.tipo) {
      message += " Modalidade identificada: " + result.tipo + ". Essa opção não foi encontrada no eCrie; selecione-a manualmente.";
    } else if (result.tem_texto === "true") {
      message += " Não foi possível identificar a modalidade no texto; selecione uma das opções disponíveis.";
    }
    notice("create-notice", message, result.tem_texto === "true" ? "success" : "info");
  } catch (error) {
    $("create-button").disabled = true;
    notice("create-notice", error.message, "error");
  } finally {
    state.pdfReading = false;
    $("pdf-reading").hidden = true;
    $("file-card").removeAttribute("aria-busy");
    $("pdf-file").disabled = !state.authenticated;
  }
  updateCreateButton();
}

function useAvisoWord(file) {
  state.avisoFile = null;
  setText("aviso-file-name", "");
  notice("aviso-notice", "");

  if (!file) {
    updateCreateButton();
    return;
  }
  if (!file.name.toLowerCase().endsWith(".docx")) {
    $("aviso-file").value = "";
    notice("aviso-notice", "O AVISO DE LICITAÇÃO deve ser enviado em Word (.docx).", "error");
    updateCreateButton();
    return;
  }
  if (file.size > 40 * 1024 * 1024) {
    $("aviso-file").value = "";
    notice("aviso-notice", "O Word do AVISO DE LICITAÇÃO excede o limite de 40 MB.", "error");
    updateCreateButton();
    return;
  }

  state.avisoFile = file;
  setText("aviso-file-name", file.name);
  notice(
    "aviso-notice",
    "AVISO selecionado. O conteúdo será inserido no cadastro preservando negritos, itálicos, sublinhados, alinhamentos e tabelas.",
    "success"
  );
  updateCreateButton();
}

$("pdf-file").addEventListener("change", (event) => usePdf(event.target.files?.[0]));
$("aviso-file").addEventListener("change", (event) => useAvisoWord(event.target.files?.[0]));
$("dropzone").addEventListener("dragover", (event) => { event.preventDefault(); $("dropzone").classList.add("drag"); });
$("dropzone").addEventListener("dragleave", () => $("dropzone").classList.remove("drag"));
$("dropzone").addEventListener("drop", (event) => {
  event.preventDefault();
  $("dropzone").classList.remove("drag");
  const file = event.dataTransfer.files?.[0];
  if (file) usePdf(file);
});
$("aviso-dropzone").addEventListener("dragover", (event) => {
  event.preventDefault();
  $("aviso-dropzone").classList.add("drag");
});
$("aviso-dropzone").addEventListener("dragleave", () => $("aviso-dropzone").classList.remove("drag"));
$("aviso-dropzone").addEventListener("drop", (event) => {
  event.preventDefault();
  $("aviso-dropzone").classList.remove("drag");
  const file = event.dataTransfer.files?.[0];
  if (file) useAvisoWord(file);
});

$("create-button").addEventListener("click", async () => {
  if (state.creationCompleted) return;
  if (!state.file || !state.avisoFile) {
    notice("create-notice", "Selecione o Edital em PDF e o AVISO DE LICITAÇÃO em Word (.docx) antes do cadastro.", "error");
    return;
  }
  const metadata = {
    titulo: $("titulo").value.trim(),
    objeto: $("objeto").value.trim(),
    numero: $("numero").value.trim(),
    processo: $("processo").value.trim(),
    data: $("data").value,
    hora: $("hora").value.trim(),
    data_sessao: $("data-sessao").value,
    hora_sessao: $("hora-sessao").value.trim(),
    setor: $("setor").value,
    tipo: $("tipo").value,
    status: $("status").value,
    ano: $("ano").value,
    dotacao: $("dotacao").value.trim(),
    valor_estimado: $("valor").value.trim()
  };
  const missing = ["titulo","objeto","numero","data","setor","tipo","status","ano"].filter(key => !metadata[key]);
  if (missing.length) {
    notice("create-notice", "Preencha os campos obrigatórios e selecione as opções do eCrie.", "error");
    return;
  }
  const validTime = (value) => /^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(value);
  if (!validTime(metadata.hora) || (metadata.hora_sessao && !validTime(metadata.hora_sessao))) {
    notice("create-notice", "Informe os horários no formato 24 horas (HH:MM), por exemplo, 14:30.", "error");
    return;
  }

  $("create-button").disabled = true;
  setText("create-button", "Cadastrando…");
  notice("attachment-notice", "");
  notice("create-notice", "");
  $("success-notice").hidden = true;
  const form = new FormData();
  form.append("metadata_json", JSON.stringify(metadata));
  form.append("aviso", state.avisoFile, state.avisoFile.name);
  try {
    const result = await api("/api/cadastrar", { method: "POST", body: form });
    if (result.status === "pending_id") {
      state.creationCompleted = true;
      setText("create-button", "Cadastro pendente de confirmação");
      notice("create-notice", "O eCrie não confirmou automaticamente o identificador do cadastro. Verifique o portal antes de iniciar outro cadastro.", "error");
      return;
    }

    state.licitacaoId = result.licitacao_id;
    state.creationCompleted = true;
    setText("create-button", "Cadastrando Edital…");

    const attachmentForm = new FormData();
    attachmentForm.append("metadata_json", JSON.stringify({
      titulo_anexo: state.file.name.replace(/\.pdf$/i, ""),
      observacao: "",
      data_anexo: todayISO(),
      hora_anexo: currentPublicationHour()
    }));
    attachmentForm.append("file", state.file, state.file.name);

    try {
      const attachmentResult = await api("/api/anexar", { method: "POST", body: attachmentForm });
      if (attachmentResult.status === "attached") {
        showCompletionMessage();
      } else {
        notice(
          "attachment-notice",
          attachmentResult.message || "Não foi possível confirmar automaticamente a inclusão do Edital. Verifique o portal antes de realizar uma nova tentativa.",
          "error"
        );
        setText("create-button", "Cadastro concluído · confira o anexo");
      }
    } catch (attachmentError) {
      notice(
        "attachment-notice",
        "O Edital não pôde ser anexado automaticamente: " + attachmentError.message + " Verifique o portal antes de realizar uma nova tentativa.",
        "error"
      );
      setText("create-button", "Cadastro concluído · anexo pendente");
    }
  } catch (error) {
    notice("create-notice", error.message, "error");
    if (error.message.includes("identificador não foi confirmado") || error.message.includes("não retornou o identificador")) {
      state.creationCompleted = true;
      setText("create-button", "Cadastro pendente de confirmação");
    } else {
      setText("create-button", "Cadastrar licitação");
      updateCreateButton();
    }
  }
});

async function endSession() {
  stopPolling();
  closeViewer();
  const closing = state.token ? api("/api/encerrar", {method:"POST"}).catch(() => {}) : null;
  state.token = null;
  state.sandbox = false;
  $("logout-button").disabled = true;
  notice("login-notice", "Encerrando o acesso ao eCrie…", "info");
  await closing;
  $("logout-button").disabled = false;
  state.file = null;
  state.avisoFile = null;
  state.licitacaoId = null;
  state.creationCompleted = false;
  $("login-button").disabled = false;
  setText("login-button", "Acessar eCrie");
  $("login-form").hidden = false;
  if (needsAccess) showAccess();
  $("logout-button").hidden = true;
  $("remote-wrap").hidden = true;
  setText("file-name", "");
  $("pdf-file").value = "";
  $("aviso-file").value = "";
  setText("aviso-file-name", "");
  notice("aviso-notice", "");
  $("success-notice").hidden = true;
  $("create-button").hidden = false;
  notice("attachment-notice", "");
  notice("create-notice", "");
  enableFileStep(false);
  notice("login-notice", "Acesso encerrado.", "info");
}

$("logout-button").addEventListener("click", endSession);
$("objeto").addEventListener("input", resizeObjectField);
window.addEventListener("resize", resizeObjectField);
resizeObjectField();

window.addEventListener("pagehide", () => {
  stopPolling();
  closeViewer();
  if (state.token && API_BASE) {
    fetch(API_BASE + "/api/encerrar", {
      method: "POST",
      headers: { "X-Publicador-Token": state.token },
      keepalive: true
    }).catch(() => {});
  }
});

$("data").value = todayISO();
