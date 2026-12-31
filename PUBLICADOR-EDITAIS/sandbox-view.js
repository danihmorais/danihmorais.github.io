const keys = new Set(["Tab", "Enter", "Escape", "Backspace", "Delete", "Home", "End", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"]);

export function position(event, element, width, height) {
  const box = element.getBoundingClientRect();
  if (!box.width || !box.height) return null;
  const x = Math.floor((event.clientX - box.left) * width / box.width);
  const y = Math.floor((event.clientY - box.top) * height / box.height);
  if (x < 0 || y < 0 || x >= width || y >= height) return null;
  return { x, y };
}

export function loginKey(event) {
  if (event.metaKey || event.altKey || event.ctrlKey || event.isComposing) return null;
  if (keys.has(event.key)) return { type: "key", key: event.shiftKey && event.key === "Tab" ? "Shift+Tab" : event.key };
  if (event.key?.length === 1) return { type: "text", text: event.key };
  return null;
}

export function openEdge(api, token, verification = 0) {
  const panel = document.getElementById("edge-panel");
  const retry = document.getElementById("edge-retry");
  const refresh = document.getElementById("edge-refresh");
  const alternative = document.getElementById("edge-alternative");
  alternative.hidden = !verification;
  let refreshing = false;
  const surface = document.getElementById("edge-surface");
  const status = document.getElementById("edge-status");
  const endpoint = new URL(api + "/api/sandbox/login");
  if (endpoint.protocol !== "https:") throw new Error("O acesso à Área Restrita exige HTTPS.");
  endpoint.protocol = "wss:";
  panel.hidden = false;
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  video.autoplay = true;
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", { alpha: false });
  let socket, peer, watch, stopped = false, ready = false, rendering = false, lastMove = 0;
  const controls = new AbortController();
  const options = { signal: controls.signal };
  const tell = text => { status.textContent = text; };
  const send = data => {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify(data));
  };

  function dropVideo() {
    clearInterval(watch);
    if (!video.hidden) send({ type: "video", playing: false });
    video.hidden = true;
    video.onplaying = null;
    video.srcObject = null;
    canvas.hidden = false;
    const old = peer;
    peer = null;
    old?.close();
  }

  async function negotiate(sdp) {
    if (!window.RTCPeerConnection || peer) return;
    const rtc = new RTCPeerConnection({ iceServers: [] });
    peer = rtc;
    rtc.onconnectionstatechange = () => {
      if (rtc === peer && ["failed", "disconnected", "closed"].includes(rtc.connectionState)) dropVideo();
    };
    rtc.ontrack = ({track}) => {
      if (peer !== rtc || track.kind !== "video") return;
      video.srcObject = new MediaStream([track]);
      video.onplaying = () => {
        if (peer !== rtc || !socket) return;
        video.hidden = false;
        canvas.hidden = true;
        ready = true;
        send({ type: "video", playing: true });
        tell("Edge conectado · WebRTC");
        clearInterval(watch);
        let last = -1;
        watch = setInterval(() => {
          if (video.currentTime === last) dropVideo();
          last = video.currentTime;
        }, 4500);
      };
      video.play().catch(() => { if (peer === rtc) dropVideo(); });
    };
    await rtc.setRemoteDescription({type:"offer", sdp});
    await rtc.setLocalDescription(await rtc.createAnswer());
    if (rtc.iceGatheringState !== "complete") {
      await new Promise(resolve => {
        const timer = setTimeout(resolve, 5000);
        rtc.onicegatheringstatechange = () => {
          if (rtc.iceGatheringState === "complete") {
            clearTimeout(timer);
            resolve();
          }
        };
      });
    }
    if (rtc === peer) send({type:"answer", sdp:rtc.localDescription.sdp});
  }

  function detach() {
    refresh.hidden = true;
    const previous = socket;
    socket = null;
    ready = false;
    previous?.close();
    dropVideo();
    ctx.clearRect(0, 0, canvas.width, canvas.height);
  }

  function start() {
    if (stopped) return;
    detach();
    refreshing = false;
    refresh.disabled = false;
    retry.hidden = true;
    surface.replaceChildren(canvas, video);
    tell("Conectando à janela do Edge…");
    const ws = new WebSocket(endpoint);
    socket = ws;
    ws.onopen = () => { if (ws === socket) ws.send(token); };
    ws.onmessage = async ({data}) => {
      if (socket !== ws) return;
      if (typeof data === "string") {
        const msg = JSON.parse(data);
        if (msg.type === "size") {
          refresh.hidden = !verification;
          canvas.width = msg.width;
          canvas.height = msg.height;
          surface.style.aspectRatio = msg.width + " / " + msg.height;
        } else if (msg.type === "refreshing") {
          refreshing = true;
          ready = false;
          tell("Recarregando a verificação…");
        } else if (msg.type === "offer") {
          negotiate(msg.sdp).catch(() => { if (socket === ws) dropVideo(); });
        }
        return;
      }
      if (rendering || !video.hidden) return;
      rendering = true;
      try {
        const bitmap = await createImageBitmap(data);
        if (socket === ws && video.hidden) {
          ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
          ready = true;
          tell("Edge conectado · WebSocket");
        }
        bitmap.close();
      } catch {
        if (socket === ws) tell("Falha ao receber a imagem. Tente reconectar.");
      } finally { rendering = false; }
    };
    ws.onclose = () => {
      if (socket !== ws || stopped) return;
      detach();
      if (refreshing) {
        tell("Recarregando a verificação…");
        return;
      }
      tell("Transmissão encerrada. Se a verificação estiver pendente, reconecte o vídeo.");
      retry.hidden = false;
    };
  }

  surface.addEventListener("click", event => {
    if (!ready) return;
    surface.focus({preventScroll:true});
    const point = position(event, surface, canvas.width, canvas.height);
    if (point) send({type:"click", ...point});
  }, options);
  surface.addEventListener("pointermove", event => {
    if (!ready || event.pointerType !== "mouse" || performance.now() - lastMove < 75) return;
    lastMove = performance.now();
    const point = position(event, surface, canvas.width, canvas.height);
    if (point) send({type:"move", ...point});
  }, options);
  surface.addEventListener("keydown", event => {
    if (!ready) return;
    const msg = loginKey(event);
    if (msg) { event.preventDefault(); send(msg); }
  }, options);
  surface.addEventListener("paste", event => {
    if (!ready) return;
    event.preventDefault();
    const text = event.clipboardData.getData("text/plain");
    if (text && text.length <= 128) send({type:"text", text});
  }, options);
  surface.addEventListener("wheel", event => {
    if (!ready || document.activeElement !== surface || event.ctrlKey) return;
    event.preventDefault();
    send({type:"scroll", dy:Math.round(event.deltaY)});
  }, {...options, passive:false});
  refresh.addEventListener("click", () => {
    if (!verification || refresh.disabled || socket?.readyState !== WebSocket.OPEN) return;
    refresh.disabled = true;
    send({type:"refresh_verification"});
  }, options);
  retry.addEventListener("click", start, options);
  start();
  return {verification, disconnect() {
    stopped = true;
    controls.abort();
    detach();
    surface.replaceChildren();
    panel.hidden = true;
  }};
}
