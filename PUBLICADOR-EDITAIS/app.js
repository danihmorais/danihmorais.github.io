import RFB from "./vendor/novnc/core/rfb.js";

const API_BASE = String(window.PUBLICADOR_CONFIG?.API_BASE_URL || "").replace(/\/+$/, "");
const $ = (id) => document.getElementById(id);
const state = { token: null, authenticated: false, file: null, avisoFile: null, licitacaoId: null, rfb: null, polling: null, remoteFocus: null, remoteViewMode: "full", pdfReading: false };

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

function showCreatedSummary(message, manageUrl = "") {
  $("created-summary").hidden = false;
  $("created-summary-text").textContent = message;
  const link = $("manage-link");
  if (manageUrl) {
    link.href = manageUrl;
    link.textContent = "Abrir gerenciamento da licitação no eCrie";
    link.hidden = false;
  } else {
    link.removeAttribute("href");
    link.hidden = true;
  }
}

function updateAttachmentOptions(options) {
  const hasOptions = Array.isArray(options) && options.length > 0;
  setSelect("tipo-anexo", options, hasOptions ? "Selecione o tipo de documento" : "Opções ainda não carregadas");
  $("tipo-anexo").disabled = !hasOptions;
  $("reload-attachment-options").hidden = hasOptions || !state.licitacaoId;
  $("attach-button").disabled = !state.file || !hasOptions;
  return hasOptions;
}

function updateCreateButton() {
  $("create-button").disabled = !state.authenticated || !state.file || !state.avisoFile;
}

function enableFileStep(connected) {
  state.authenticated = connected;
  $("login-state").textContent = connected ? "Conectado" : "Desconectado";
  $("login-state").classList.toggle("ok", connected);
  $("file-card").classList.toggle("locked", !connected);
  $("file-state").textContent = connected ? "Pronto para receber PDF" : "Aguardando conexão";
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
    x: 300,
    y: 340,
    width: 840,
    height: 400
  };
  if (!display || !display.width || !display.height) return false;

  const screenWidth = screen.clientWidth;
  const screenHeight = screen.clientHeight;
  if (!screenWidth || !screenHeight) return false;

  const leftPadding = 24;
  const topPadding = 140;
  const rightPadding = 36;
  const bottomPadding = 24;
  const left = Math.max(0, Number(measuredFocus.x) - leftPadding);
  const top = Math.max(0, Number(measuredFocus.y) - topPadding);
  const right = Math.min(
    display.width,
    Number(measuredFocus.x) + Number(measuredFocus.width) + rightPadding
  );
  const bottom = Math.min(
    display.height,
    Number(measuredFocus.y) + Number(measuredFocus.height) + bottomPadding
  );
  const regionWidth = Math.max(1, right - left);
  const regionHeight = Math.max(1, bottom - top);
  const fitScale = Math.min(
    screenWidth / regionWidth,
    screenHeight / regionHeight
  );
  const minimumScale = Math.max(
    screenWidth / display.width,
    screenHeight / display.height
  );
  const maxViewportWidth = Math.min(
    display.width,
    Math.max(520, Math.floor(display.width * 0.48))
  );
  const cropScale = screenWidth / maxViewportWidth;
  const scale = Math.max(
    minimumScale,
    Math.min(3.2, Math.max(fitScale * 1.08, cropScale))
  );
  const viewportWidth = Math.max(
    1,
    Math.min(maxViewportWidth, Math.ceil(screenWidth / scale))
  );
  const viewportHeight = Math.max(
    1,
    Math.min(display.height, Math.ceil(screenHeight / scale))
  );

  state.rfb.scaleViewport = false;
  state.rfb.clipViewport = true;
  state.rfb.dragViewport = false;
  display.viewportChangeSize(viewportWidth, viewportHeight);
  display.scale = scale;

  const targetX = Math.max(0, Math.min(
    display.width - viewportWidth,
    Math.round(left)
  ));
  const upperOffset = -80;
  const targetY = Math.max(0, Math.min(
    display.height - viewportHeight,
    Math.round(
      Number(measuredFocus.y) + Number(measuredFocus.height) / 2 +
      upperOffset - viewportHeight / 2
    )
  ));
  const current = display._viewportLoc || { x: 0, y: 0 };
  display.viewportChangePos(targetX - current.x, targetY - current.y);

  state.remoteViewMode = "fixed-focus";
  return true;
}

function showRemoteFullScreen() {
  if (!state.rfb) return;
  state.rfb.dragViewport = false;
  state.rfb.clipViewport = false;
  state.rfb.scaleViewport = true;
  $("remote-state").textContent = "Janela conectada · tela inteira";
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
  $("remote-state").textContent = "Conectando…";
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
      $("remote-state").textContent = "Janela conectada · enquadramento fixo";
    } else {
      showRemoteFullScreen();
    }
  });
  state.rfb.addEventListener("disconnect", () => {
    $("remote-state").textContent = "Janela desconectada";
  });
  state.rfb.addEventListener("securityfailure", () => {
    $("remote-state").textContent = "Falha na conexão da janela";
  });
}


async function pollStatus() {
  if (!state.token) return;
  try {
    const result = await api("/api/status");
    if (result.authenticated && !state.authenticated) {
      state.rfb?.disconnect();
      state.rfb = null;
      $("remote-wrap").hidden = true;
      $("login-form").hidden = true;
      $("logout-button").hidden = false;
      enableFileStep(true);
      const options = await api("/api/opcoes");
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
      stopPolling();
      state.rfb?.disconnect();
      state.rfb = null;
      state.token = null;
      $("remote-wrap").hidden = true;
      $("login-form").hidden = false;
      $("logout-button").hidden = true;
      $("login-button").disabled = false;
      $("login-button").textContent = "Abrir Chromium convencional";
      enableFileStep(false);
      notice("login-notice", result.message || "A sessão do eCrie expirou. Inicie outra sessão.", "error");
    } else if (!result.authenticated && result.message) {
      $("remote-state").textContent = "Aguardando login manual";
      notice("login-notice", result.message, "info");
    }
  } catch (error) {
    if (error.message.includes("inválida") || error.message.includes("expirada") || error.message.includes("inatividade")) {
      stopPolling();
      state.rfb?.disconnect();
      state.rfb = null;
      state.token = null;
      $("remote-wrap").hidden = true;
      $("login-form").hidden = false;
      $("logout-button").hidden = true;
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
    "Iniciando o Chromium e selecionando automaticamente São Paulo e São Francisco. Depois, faça o login manual na janela remota."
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
  $("file-name").textContent = file.name;
  $("titulo-anexo").value = file.name.replace(/\.pdf$/i, "");
  $("data-anexo").value = todayISO();
  $("pdf-file").disabled = true;
  $("file-card").setAttribute("aria-busy", "true");
  $("pdf-reading").hidden = false;
  $("pdf-reading-message").textContent = "Lendo o PDF, extraindo os dados e identificando a modalidade. Aguarde…";
  $("create-button").disabled = true;
  notice("create-notice", "");

  const form = new FormData();
  form.append("file", file);
  try {
    const result = await api("/api/analisar-pdf", { method: "POST", body: form });
    $("titulo").value = result.titulo || "";
    $("objeto").value = result.objeto || "";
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
  $("aviso-file-name").textContent = "";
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
  $("aviso-file-name").textContent = file.name;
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
  form.append("aviso", state.avisoFile, state.avisoFile.name);
  try {
    const result = await api("/api/cadastrar", { method: "POST", body: form });
    if (result.status === "pending_id") {
      state.licitacaoId = null;
      showCreatedSummary(result.message);
      $("create-button").disabled = true;
      $("create-button").textContent = "Cadastro enviado · confira no eCrie";
      notice("create-notice", result.message, "info");
      return;
    }
    state.licitacaoId = result.licitacao_id;
    showCreatedSummary(
      "Licitação cadastrada. Identificador interno do eCrie: " + state.licitacaoId + ".",
      result.gerenciar_url
    );
    $("attachment-card").classList.remove("locked");
    $("attachment-state").textContent = "Licitação cadastrada";
    $("attachment-state").classList.add("ok");
    const optionsLoaded = updateAttachmentOptions(result.attachment_options);
    for (const id of ["titulo-anexo","data-anexo","hora-anexo","observacao-anexo"]) $(id).disabled = false;
    if (optionsLoaded) {
      notice("create-notice", "Cadastro concluído. Selecione o tipo de documento e envie o PDF.", "success");
    } else {
      notice("create-notice", result.message || "A licitação foi cadastrada, mas as opções de anexo ainda não foram carregadas. O cadastro não será repetido.", "info");
    }
  } catch (error) {
    notice("create-notice", error.message, "error");
    if (error.message.includes("identificador não foi confirmado") || error.message.includes("não retornou o identificador")) {
      $("create-button").textContent = "Cadastro enviado · confira o navegador";
    } else {
      $("create-button").textContent = "Cadastrar licitação";
      updateCreateButton();
    }
  }
});

$("reload-attachment-options").addEventListener("click", async () => {
  if (!state.licitacaoId) return;
  const button = $("reload-attachment-options");
  button.disabled = true;
  button.textContent = "Carregando opções…";
  notice("attachment-notice", "Abrindo o gerenciamento da licitação e consultando novamente os tipos de anexo…");
  try {
    const result = await api("/api/opcoes-anexo", { method: "POST" });
    const optionsLoaded = updateAttachmentOptions(result.attachment_options);
    if (optionsLoaded) {
      notice("attachment-notice", "As opções de anexo foram carregadas. Selecione o tipo de documento e envie o PDF.", "success");
    } else {
      notice("attachment-notice", result.message || "O eCrie ainda não disponibilizou as opções de anexo. O cadastro permanece confirmado.", "info");
    }
  } catch (error) {
    notice("attachment-notice", error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Recarregar opções de anexo";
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
  state.avisoFile = null;
  state.licitacaoId = null;
  $("login-button").disabled = false;
  $("login-button").textContent = "Abrir Chromium convencional";
  $("login-form").hidden = false;
  $("logout-button").hidden = true;
  $("remote-wrap").hidden = true;
  $("file-name").textContent = "";
  $("pdf-file").value = "";
  $("aviso-file").value = "";
  $("aviso-file-name").textContent = "";
  notice("aviso-notice", "");
  $("created-summary").hidden = true;
  $("created-summary-text").textContent = "";
  $("manage-link").hidden = true;
  $("manage-link").removeAttribute("href");
  $("reload-attachment-options").hidden = true;
  $("reload-attachment-options").disabled = false;
  $("reload-attachment-options").textContent = "Recarregar opções de anexo";
  $("titulo-anexo").value = "";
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
