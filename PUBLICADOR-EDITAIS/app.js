import RFB from "./vendor/novnc/core/rfb.js";

const API_BASE = String(window.PUBLICADOR_CONFIG?.API_BASE_URL || "").replace(/\/+$/, "");
const $ = (id) => document.getElementById(id);
const state = { token: null, authenticated: false, file: null, licitacaoId: null, rfb: null, polling: null, remoteZoom: 100, remoteFocus: null, remoteViewMode: "full", remoteBaseScale: 1 };

async function api(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (state.token) headers.set("X-Publicador-Token", state.token);
  const response = await fetch(API_BASE + path, { ...options, headers });
  let body = {};
  try { body = await response.json(); } catch {}
  if (!response.ok) {
    const detail = typeof body.detail === "string" ? body.detail : (body.detail ? JSON.stringify(body.detail) : "");
    throw new Error(detail || ("Falha na API (HTTP " + response.status + ")."));
  }
  return body;
}

function notice(id, message, type = "") {
  const el = $(id);
  el.hidden = !message;
  el.className = "notice" + (type ? " " + type : "");
  el.textContent = message;
}

function todayISO() {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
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

function enableFileStep(connected) {
  state.authenticated = connected;
  $("login-state").textContent = connected ? "Conectado" : "Desconectado";
  $("login-state").classList.toggle("ok", connected);
  $("file-card").classList.toggle("locked", !connected);
  $("file-state").textContent = connected ? "Pronto para receber PDF" : "Aguardando conexão";
  $("file-state").classList.toggle("ok", connected);
  for (const id of ["pdf-file","titulo","objeto","numero","processo","data","hora","data-sessao","hora-sessao","setor","tipo","status","ano","dotacao","valor"]) {
    $(id).disabled = !connected;
  }
  $("data").value ||= todayISO();
  $("create-button").disabled = !connected || !state.file;
}

function setRemoteZoomControls(connected) {
  for (const id of ["remote-zoom-out", "remote-zoom-in", "remote-zoom-reset", "remote-focus", "remote-view-full"]) {
    $(id).disabled = !connected;
  }
  const zoomMode = connected && state.remoteViewMode !== "full";
  for (const id of ["remote-zoom-out", "remote-zoom-in", "remote-zoom-reset"]) {
    $(id).disabled = !zoomMode;
  }
}

function updateRemoteFocusZoom(percent = state.remoteZoom) {
  const display = state.rfb?._display;
  const screen = $("remote-screen");
  const focus = state.remoteFocus;
  if (!display || !focus || !display.width || !display.height) return false;

  const screenWidth = screen.clientWidth;
  const screenHeight = screen.clientHeight;
  if (!screenWidth || !screenHeight) return false;

  const padding = 38;
  const left = Math.max(0, Number(focus.x) - padding);
  const top = Math.max(0, Number(focus.y) - padding);
  const right = Math.min(display.width, Number(focus.x) + Number(focus.width) + padding);
  const bottom = Math.min(display.height, Number(focus.y) + Number(focus.height) + padding);
  const regionWidth = Math.max(1, right - left);
  const regionHeight = Math.max(1, bottom - top);
  const fitScale = Math.min(screenWidth / regionWidth, screenHeight / regionHeight) * 0.94;
  const minimumScale = Math.max(screenWidth / display.width, screenHeight / display.height);
  const baseScale = Math.max(minimumScale, Math.min(2.5, fitScale));
  const scale = Math.max(minimumScale, Math.min(3.2, baseScale * percent / 100));
  const viewportWidth = Math.max(1, Math.min(display.width, Math.ceil(screenWidth / scale)));
  const viewportHeight = Math.max(1, Math.min(display.height, Math.ceil(screenHeight / scale)));

  state.rfb.scaleViewport = false;
  state.rfb.clipViewport = true;
  state.rfb.dragViewport = true;
  display.viewportChangeSize(viewportWidth, viewportHeight);
  display.scale = scale;

  const targetX = Math.max(0, Math.min(
    display.width - viewportWidth,
    Math.round(Number(focus.x) + Number(focus.width) / 2 - viewportWidth / 2)
  ));
  const targetY = Math.max(0, Math.min(
    display.height - viewportHeight,
    Math.round(Number(focus.y) + Number(focus.height) / 2 - viewportHeight / 2)
  ));
  const current = display._viewportLoc || { x: 0, y: 0 };
  display.viewportChangePos(targetX - current.x, targetY - current.y);

  state.remoteZoom = percent;
  state.remoteViewMode = "focus";
  $("remote-zoom-level").textContent = percent + "%";
  setRemoteZoomControls(true);
  return true;
}

function updateRemoteCenterZoom(percent = state.remoteZoom) {
  const display = state.rfb?._display;
  const screen = $("remote-screen");
  if (!display || !display.width || !display.height) return false;

  const screenWidth = screen.clientWidth;
  const screenHeight = screen.clientHeight;
  if (!screenWidth || !screenHeight) return false;

  const fitScale = Math.min(
    screenWidth / display.width,
    screenHeight / display.height
  );
  const scale = Math.max(0.1, Math.min(3.2, fitScale * percent / 100));
  const viewportWidth = Math.max(1, Math.min(display.width, Math.ceil(screenWidth / scale)));
  const viewportHeight = Math.max(1, Math.min(display.height, Math.ceil(screenHeight / scale)));

  state.rfb.scaleViewport = false;
  state.rfb.clipViewport = true;
  state.rfb.dragViewport = true;
  display.viewportChangeSize(viewportWidth, viewportHeight);
  display.scale = scale;

  const targetX = Math.max(0, Math.floor((display.width - viewportWidth) / 2));
  const targetY = Math.max(0, Math.floor((display.height - viewportHeight) / 2));
  const current = display._viewportLoc || { x: 0, y: 0 };
  display.viewportChangePos(targetX - current.x, targetY - current.y);

  state.remoteZoom = percent;
  state.remoteViewMode = "center";
  $("remote-zoom-level").textContent = percent + "%";
  setRemoteZoomControls(true);
  return true;
}

async function focusRemoteLogin(showNotice = true) {
  if (!state.rfb) return;
  if (state.remoteFocus && updateRemoteFocusZoom(100)) {
    $("remote-state").textContent = "Janela conectada · foco no login";
    if (showNotice) notice("login-notice", "Visualização reenquadrada nos campos de login.", "info");
    return;
  }
  if (updateRemoteCenterZoom(100)) {
    $("remote-state").textContent = "Janela conectada · visualização centralizada";
    if (showNotice) {
      notice(
        "login-notice",
        "Visualização centralizada. Use o zoom e arraste a janela para ajustar o enquadramento.",
        "info"
      );
    }
  }
}

function showRemoteFullScreen() {
  if (!state.rfb) return;
  state.rfb.dragViewport = false;
  state.rfb.clipViewport = false;
  state.rfb.scaleViewport = true;
  state.remoteViewMode = "full";
  state.remoteZoom = 100;
  $("remote-zoom-level").textContent = "100%";
  $("remote-state").textContent = "Janela conectada · tela inteira";
  setRemoteZoomControls(true);
}

function changeRemoteZoom(step) {
  if (!state.rfb || state.remoteViewMode === "full") return;
  const next = Math.max(70, Math.min(180, state.remoteZoom + step));
  if (next === state.remoteZoom) return;
  if (state.remoteFocus && state.remoteViewMode === "focus") updateRemoteFocusZoom(next);
  else updateRemoteCenterZoom(next);
}

function resetRemoteZoom() {
  if (!state.rfb) return;
  if (state.remoteViewMode === "focus") updateRemoteFocusZoom(100);
  else if (state.remoteViewMode === "center") updateRemoteCenterZoom(100);
  else showRemoteFullScreen();
}

function createRemoteViewer(token, focus) {
  $("remote-wrap").hidden = false;
  $("remote-state").textContent = "Conectando…";
  state.remoteFocus = focus || null;
  state.remoteViewMode = "full";
  state.remoteZoom = 100;
  $("remote-zoom-level").textContent = "100%";
  setRemoteZoomControls(false);
  const endpoint = new URL(API_BASE + "/api/remote/" + encodeURIComponent(token));
  endpoint.protocol = endpoint.protocol === "https:" ? "wss:" : "ws:";
  state.rfb?.disconnect();
  state.rfb = new RFB($("remote-screen"), endpoint.toString(), {});
  state.rfb.scaleViewport = true;
  state.rfb.resizeSession = false;
  state.rfb.showDotCursor = true;
  state.rfb.addEventListener("connect", async () => {
    if (state.remoteFocus && updateRemoteFocusZoom(100)) {
      $("remote-state").textContent = "Janela conectada · foco no login";
    } else {
      await focusRemoteLogin(false);
      if (state.remoteViewMode !== "focus") showRemoteFullScreen();
    }
    setRemoteZoomControls(true);
  });
  state.rfb.addEventListener("disconnect", () => {
    $("remote-state").textContent = "Janela desconectada";
    setRemoteZoomControls(false);
  });
  state.rfb.addEventListener("securityfailure", () => {
    $("remote-state").textContent = "Falha na conexão da janela";
    setRemoteZoomControls(false);
  });
}

$("remote-zoom-out").addEventListener("click", () => changeRemoteZoom(-10));
$("remote-zoom-in").addEventListener("click", () => changeRemoteZoom(10));
$("remote-zoom-reset").addEventListener("click", resetRemoteZoom);
$("remote-focus").addEventListener("click", () => focusRemoteLogin(true));
$("remote-view-full").addEventListener("click", showRemoteFullScreen);

async function pollStatus() {
  if (!state.token) return;
  try {
    const result = await api("/api/status");
    if (result.authenticated && !state.authenticated) {
      showRemoteFullScreen();
      enableFileStep(true);
      $("remote-state").textContent = "Sessão autenticada";
      notice("login-notice", "Conectado ao eCrie. Selecione o PDF para iniciar.", "success");
      const options = await api("/api/opcoes");
      setSelect("setor", options.setor, "Selecione o setor");
      setSelect("tipo", options.tipo, "Selecione o tipo / modalidade");
      setSelect("status", options.status, "Selecione o status");
      setSelect("ano", options.ano, "Selecione o ano");
      $("ano").value = String(new Date().getFullYear());
    } else if (!result.authenticated && state.authenticated) {
      stopPolling();
      state.rfb?.disconnect();
      state.rfb = null;
      state.token = null;
      $("remote-wrap").hidden = true;
      $("login-button").disabled = false;
      $("login-button").textContent = "Abrir Chromium convencional";
      enableFileStep(false);
      notice("login-notice", result.message || "A sessão do eCrie expirou. Inicie outra sessão.", "error");
    } else if (!result.authenticated && result.message) {
      $("remote-state").textContent = "Aguardando autenticação";
      notice("login-notice", result.message, "info");
    }
  } catch (error) {
    if (error.message.includes("inválida") || error.message.includes("expirada") || error.message.includes("inatividade")) {
      stopPolling();
      state.rfb?.disconnect();
      state.rfb = null;
      state.token = null;
      enableFileStep(false);
      $("login-button").disabled = false;
      $("login-button").textContent = "Abrir Chromium convencional";
      notice("login-notice", "A sessão do Publicador expirou. Inicie outra sessão.", "error");
    }
  }
}

function stopPolling() {
  if (state.polling) clearInterval(state.polling);
  state.polling = null;
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!API_BASE) return;
  $("login-button").disabled = true;
  $("login-button").textContent = "Iniciando Chromium…";
  notice(
    "login-notice",
    "Iniciando o navegador convencional do Ubuntu. O login e a verificação serão feitos manualmente na janela remota."
  );
  try {
    const result = await api("/api/iniciar", { method: "POST" });
    state.token = result.token;
    createRemoteViewer(result.token, result.focus);
    notice("login-notice", result.message, "info");
    $("login-button").textContent = "Aguardando login manual…";
    state.polling = setInterval(pollStatus, 1800);
    await pollStatus();
  } catch (error) {
    $("login-button").disabled = false;
    $("login-button").textContent = "Abrir Chromium convencional";
    notice("login-notice", error.message, "error");
  }
});

async function usePdf(file) {
  if (!file) return;
  if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
    notice("create-notice", "Selecione um arquivo PDF.", "error");
    return;
  }
  if (file.size > 40 * 1024 * 1024) {
    notice("create-notice", "O PDF excede o limite de 40 MB.", "error");
    return;
  }
  state.file = file;
  $("file-name").textContent = file.name;
  $("titulo-anexo").value = file.name.replace(/\.pdf$/i, "");
  $("data-anexo").value = todayISO();
  $("create-button").disabled = true;
  notice("create-notice", "Lendo o texto do PDF para sugerir os dados do cadastro…");
  const form = new FormData();
  form.append("file", file);
  try {
    const result = await api("/api/analisar-pdf", { method: "POST", body: form });
    $("titulo").value = result.titulo || file.name.replace(/\.pdf$/i, "");
    $("objeto").value = result.objeto || "";
    $("numero").value = result.numero || "";
    $("processo").value = result.processo || "";
    $("valor").value = result.valor_estimado || "";
    $("create-button").disabled = !state.authenticated;
    notice(
      "create-notice",
      result.tem_texto === "true"
        ? "Leitura concluída (" + result.paginas_lidas + " página(s)). Revise os dados antes do cadastro."
        : "O PDF não contém texto selecionável. Preencha os campos manualmente.",
      "info"
    );
  } catch (error) {
    $("create-button").disabled = true;
    notice("create-notice", error.message, "error");
  }
}

$("pdf-file").addEventListener("change", (event) => usePdf(event.target.files?.[0]));
$("dropzone").addEventListener("dragover", (event) => { event.preventDefault(); $("dropzone").classList.add("drag"); });
$("dropzone").addEventListener("dragleave", () => $("dropzone").classList.remove("drag"));
$("dropzone").addEventListener("drop", (event) => {
  event.preventDefault();
  $("dropzone").classList.remove("drag");
  const file = event.dataTransfer.files?.[0];
  if (file) usePdf(file);
});

$("create-button").addEventListener("click", async () => {
  const metadata = {
    titulo: $("titulo").value.trim(),
    objeto: $("objeto").value.trim(),
    numero: $("numero").value.trim(),
    processo: $("processo").value.trim(),
    data: $("data").value,
    hora: $("hora").value,
    data_sessao: $("data-sessao").value,
    hora_sessao: $("hora-sessao").value,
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
  $("create-button").disabled = true;
  $("create-button").textContent = "Cadastrando…";
  notice("create-notice", "Enviando o cadastro da licitação ao eCrie…");
  const form = new FormData();
  form.append("metadata_json", JSON.stringify(metadata));
  try {
    const result = await api("/api/cadastrar", { method: "POST", body: form });
    state.licitacaoId = result.licitacao_id;
    $("created-summary").hidden = false;
    $("created-summary").textContent = "Licitação cadastrada. Identificador interno do eCrie: " + state.licitacaoId + ".";
    $("attachment-card").classList.remove("locked");
    $("attachment-state").textContent = "Licitação cadastrada";
    $("attachment-state").classList.add("ok");
    setSelect("tipo-anexo", result.attachment_options, "Selecione o tipo de documento");
    for (const id of ["titulo-anexo","data-anexo","hora-anexo","observacao-anexo"]) $(id).disabled = false;
    $("attach-button").disabled = !state.file;
    notice("create-notice", "Cadastro concluído. Selecione o tipo de documento e envie o PDF.", "success");
  } catch (error) {
    notice("create-notice", error.message, "error");
    if (error.message.includes("identificador não foi confirmado") || error.message.includes("não retornou o identificador")) {
      $("create-button").textContent = "Cadastro enviado · confira o navegador";
    } else {
      $("create-button").disabled = false;
      $("create-button").textContent = "Cadastrar licitação";
    }
  }
});

$("attach-button").addEventListener("click", async () => {
  if (!state.file || !state.licitacaoId) return;
  const metadata = {
    tipo_anexo: $("tipo-anexo").value,
    titulo_anexo: $("titulo-anexo").value.trim(),
    observacao: $("observacao-anexo").value.trim(),
    data_anexo: $("data-anexo").value,
    hora_anexo: $("hora-anexo").value
  };
  if (!metadata.tipo_anexo || !metadata.titulo_anexo || !metadata.data_anexo) {
    notice("attachment-notice", "Selecione o tipo de documento e confira o título e a data do anexo.", "error");
    return;
  }
  $("attach-button").disabled = true;
  $("attach-button").textContent = "Enviando PDF…";
  notice("attachment-notice", "Anexando o PDF à licitação cadastrada…");
  const form = new FormData();
  form.append("metadata_json", JSON.stringify(metadata));
  form.append("file", state.file, state.file.name);
  try {
    const result = await api("/api/anexar", { method: "POST", body: form });
    if (result.status === "attached") {
      notice("attachment-notice", "PDF " + result.filename + " enviado para a licitação " + result.licitacao_id + ".", "success");
      $("attachment-state").textContent = "PDF enviado";
      $("attachment-state").classList.add("ok");
      $("attach-button").textContent = "PDF enviado";
    } else {
      notice("attachment-notice", result.message, "info");
      $("attach-button").disabled = true;
      $("attach-button").textContent = "Envio submetido · confira no eCrie";
    }
  } catch (error) {
    notice("attachment-notice", error.message, "error");
    $("attach-button").disabled = false;
    $("attach-button").textContent = "Tentar anexar novamente";
  }
});

async function endSession() {
  stopPolling();
  if (state.token) {
    try { await api("/api/encerrar", { method: "POST" }); } catch {}
  }
  state.rfb?.disconnect();
  state.rfb = null;
  state.token = null;
  state.file = null;
  state.licitacaoId = null;
  state.remoteFocus = null;
  state.remoteViewMode = "full";
  $("login-button").disabled = false;
  $("login-button").textContent = "Abrir Chromium convencional";
  $("remote-wrap").hidden = true;
  $("file-name").textContent = "";
  $("pdf-file").value = "";
  $("created-summary").hidden = true;
  $("attachment-card").classList.add("locked");
  $("attachment-state").textContent = "Aguardando cadastro";
  $("attachment-state").classList.remove("ok");
  $("attach-button").disabled = true;
  $("attach-button").textContent = "Anexar PDF à licitação";
  enableFileStep(false);
  notice("login-notice", "Sessão encerrada. O navegador remoto foi fechado.", "info");
}

$("logout-button").addEventListener("click", endSession);

window.addEventListener("pagehide", () => {
  stopPolling();
  state.rfb?.disconnect();
  if (state.token && API_BASE) {
    fetch(API_BASE + "/api/encerrar", {
      method: "POST",
      headers: { "X-Publicador-Token": state.token },
      keepalive: true
    }).catch(() => {});
  }
});

$("data").value = todayISO();
$("data-anexo").value = todayISO();
