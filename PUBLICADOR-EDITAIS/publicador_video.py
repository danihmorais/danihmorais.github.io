from __future__ import annotations

import asyncio
import json
import logging
import time
from fractions import Fraction
from urllib.parse import urlparse

from fastapi import WebSocket, WebSocketDisconnect
from playwright.async_api import Error as BrowserError

from publicador_sandbox import close_socket, pair

WIDTH, HEIGHT = 1100, 780
NAVIGATION = {"Tab", "Enter", "Escape", "Backspace", "Delete", "Home", "End",
              "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Shift+Tab"}


def login_url(url):
    parsed = urlparse(url)
    return (parsed.scheme == "https" and parsed.hostname == "ecrie.com.br"
            and parsed.path.casefold() in ("/sistema/default.aspx", "/sistema/"))


async def dispatch(page, msg):
    if not login_url(page.url):
        return False
    action = msg.get("type")
    if action in ("click", "move"):
        x, y = msg.get("x"), msg.get("y")
        if type(x) is not int or type(y) is not int or not (0 <= x < WIDTH and 0 <= y < HEIGHT):
            return False
        if action == "click":
            await page.mouse.click(x, y)
        else:
            await page.mouse.move(x, y)
    elif action == "scroll" and type(msg.get("dy")) is int:
        await page.mouse.wheel(0, max(-600, min(600, msg["dy"])))
    elif action == "key" and isinstance(msg.get("key"), str) and msg["key"] in NAVIGATION:
        await page.keyboard.press(msg["key"])
    elif action == "text" and isinstance(msg.get("text"), str) and 0 < len(msg["text"]) <= 128 and msg["text"].isprintable():
        await page.keyboard.insert_text(msg["text"])
    else:
        return False
    return True


async def video_offer(socket, frames):
    from aiortc import RTCPeerConnection, RTCConfiguration, VideoStreamTrack
    from av import CodecContext, Packet

    class LoginTrack(VideoStreamTrack):
        def __init__(self):
            super().__init__()
            self.start = time.monotonic()
            self.codec = CodecContext.create("mjpeg", "r")

        async def recv(self):
            jpeg = await frames.get()
            frame = self.codec.decode(Packet(jpeg))[0].reformat(format="yuv420p")
            frame.pts = int((time.monotonic() - self.start) * 90000)
            frame.time_base = Fraction(1, 90000)
            return frame

    conn = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    try:
        conn.addTransceiver(LoginTrack(), direction="sendonly")
        await conn.setLocalDescription(await conn.createOffer())
        await socket.send_json({"type": "offer", "sdp": conn.localDescription.sdp})
        return conn
    except BaseException:
        await conn.close()
        raise


async def login_view(socket: WebSocket, session, origin):
    if socket.headers.get("origin") != origin:
        await close_socket(socket, code=1008)
        return
    conn = None
    sandbox = None
    frames = asyncio.Queue(maxsize=1)
    try:
        await socket.accept()
        token = await asyncio.wait_for(socket.receive_text(), 5)
        if len(token) > 128 or not token.isascii() or not session.authorized(token):
            return
        page = session.page
        sandbox = session.sandbox
        if (not sandbox or sandbox.viewer or session.authenticated
                or ((session.starting or session.automatic) and not session.challenge)
                or not page or not login_url(page.url)):
            return
        verification = session.verification_number
        sandbox.viewer = socket
        using_rtc = False
        answered = False

        def active():
            return (session.authorized(token) and session.sandbox is sandbox
                    and session.verification_number == verification and not session.refresh_verification
                    and not sandbox.done.is_set() and not session.authenticated
                    and (session.challenge or (not session.starting and not session.automatic))
                    and not page.is_closed() and login_url(page.url))

        await socket.send_json({"type": "size", "width": WIDTH, "height": HEIGHT})
        try:
            conn = await asyncio.wait_for(video_offer(socket, frames), 5)
        except WebSocketDisconnect:
            return
        except Exception as exc:
            logging.info("Publicador: vídeo via WebSocket (%s)", type(exc).__name__)

        async def send_frames():
            while active():
                try:
                    jpeg = await page.screenshot(type="jpeg", quality=74, timeout=5000, scale="css")
                except BrowserError:
                    if active():
                        raise
                    return
                if not active():
                    return
                if conn and conn.connectionState not in ("failed", "closed"):
                    if frames.full():
                        frames.get_nowait()
                    frames.put_nowait(jpeg)
                if not (using_rtc and conn and conn.connectionState == "connected"):
                    await asyncio.wait_for(socket.send_bytes(jpeg), 5)
                await asyncio.sleep(0.12)

        async def inputs():
            nonlocal using_rtc, answered
            window, count = time.monotonic(), 0
            while active():
                raw = await socket.receive_text()
                if len(raw) > 32768 or not active():
                    return
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    return
                now = time.monotonic()
                if now - window >= 1:
                    count = 0
                    window = now
                count += 1
                if count > 90:
                    return
                if msg.get("type") == "answer" and conn and not answered:
                    answered = True
                    sdp = msg.get("sdp")
                    if not isinstance(sdp, str) or [s.split()[0] for s in sdp.splitlines() if s.startswith("m=")] != ["m=video"]:
                        return
                    try:
                        from aiortc import RTCSessionDescription
                        await conn.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="answer"))
                    except Exception:
                        await conn.close()
                elif msg.get("type") == "video":
                    using_rtc = msg.get("playing") is True
                elif msg.get("type") == "refresh_verification":
                    if session.starting and session.automatic and session.challenge:
                        session.refresh_verification = True
                        session.touch()
                        await socket.send_json({"type": "refreshing"})
                        return
                elif await dispatch(page, msg):
                    session.touch()

        await pair(send_frames(), inputs())
    except (TimeoutError, WebSocketDisconnect, BrowserError, ValueError, KeyError, RuntimeError, OSError):
        pass
    finally:
        if sandbox and sandbox.viewer is socket:
            sandbox.viewer = None
        try:
            if conn:
                await conn.close()
        finally:
            await close_socket(socket)
