import asyncio
import logging
import os
import tempfile
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from xml.etree import ElementTree

from aiortc import RTCPeerConnection, RTCConfiguration, RTCSessionDescription
from av import CodecContext, VideoFrame
from fastapi import HTTPException
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

import main
import publicador_sandbox as windows
import publicador_video as video

URL = "https://api.example.test/publicador-api"
KEY = "chave-de-teste-nao-utilizar"
ENV = {"PUBLICADOR_SANDBOX_URL": URL, "PUBLICADOR_SANDBOX_KEY": KEY}


def guest(secret, **headers):
    socket = AsyncMock()
    socket.headers = {"authorization": "Bearer " + secret, **headers}
    return socket


def login_page():
    page = Mock(url=main.LOGIN_URL)
    page.is_closed.return_value = False
    page.keyboard = AsyncMock()
    page.mouse = AsyncMock()
    return page


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, ENV))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(windows, "DIRECTORY", Path(folder)))
        self.wsb = self.enterContext(patch.object(windows, "wsb", AsyncMock(return_value="")))
        self.run_windows = self.enterContext(patch.object(windows, "run_windows", AsyncMock()))
        self.session = main.BrowserSession()
        self.enterContext(patch.object(main, "session", self.session))
        self.enterContext(patch.object(main, "last_login_attempt", -100.0))
        self.addAsyncCleanup(self.session.close)

    def test_disabled_by_default_and_https_only(self):
        with patch.dict(os.environ, PUBLICADOR_SANDBOX_URL=""):
            self.assertFalse(windows.enabled())
        for url in ["http://api.test/publicador-api", "https://user@api.test/publicador-api", URL + "?key=foo", URL + "/other"]:
            with patch.dict(os.environ, PUBLICADOR_SANDBOX_URL=url), self.assertRaises(windows.SandboxError):
                windows.edge_url()

    async def test_read_only_mapping_is_unique_and_cleaned(self):
        sandbox = windows.EdgeSandbox()
        host = sandbox.prepare()
        folder = sandbox.folder
        config = (folder / "publicador.wsb").read_text()
        root = ElementTree.fromstring(config)
        self.assertEqual(root.findtext("vGPU"), "Disable")
        self.assertEqual(root.findtext("ClipboardRedirection"), "Disable")
        self.assertEqual(root.findtext(".//HostFolder"), host)
        self.assertEqual(root.findtext(".//SandboxFolder"), r"C:\Publicador")
        self.assertEqual(root.findtext(".//ReadOnly"), "true")
        self.assertIn(r"C:\Publicador\iniciar.cmd", root.findtext(".//Command"))
        self.assertEqual((folder / "sessao.txt").read_text(), sandbox.secret)
        self.assertEqual((folder / "destino.txt").read_text(), "wss://api.example.test/publicador-api/api/sandbox/edge")
        self.assertNotIn(sandbox.secret, config)
        self.assertNotIn(KEY, "".join(f.read_text() for f in folder.iterdir()))
        await sandbox.close()
        self.assertFalse(folder.exists())
        self.wsb.assert_not_awaited()

    async def test_existing_sandbox_never_stopped_and_error_reaches_viewer(self):
        self.wsb.return_value = str(uuid.uuid4())
        response = await main.iniciar(main.ALLOWED_ORIGIN, KEY)
        await self.session.startup_task
        with self.assertRaises(HTTPException) as result:
            await main.status(response["token"])
        self.assertEqual(result.exception.status_code, 410)
        self.assertIn("Já existe", result.exception.detail)
        self.wsb.assert_awaited_once_with("list")
        self.run_windows.assert_not_called()
        self.assertIsNone(self.session.token)

    async def test_access_and_single_owner(self):
        for origin, key, status in [("https://wrong.test", KEY, 403), (main.ALLOWED_ORIGIN, "", 401)]:
            with self.assertRaises(HTTPException) as result:
                await main.iniciar(origin, key)
            self.assertEqual(result.exception.status_code, status)
        with patch.dict(os.environ, PUBLICADOR_SANDBOX_KEY="short"), self.assertRaises(HTTPException) as result:
            await main.iniciar(main.ALLOWED_ORIGIN, "short")
        self.assertEqual(result.exception.status_code, 503)
        self.wsb.assert_not_called()
        response = await main.iniciar(main.ALLOWED_ORIGIN, KEY)
        self.assertEqual(response["viewer"], "sandbox")
        self.assertTrue((await main.status(response["token"]))["starting"])
        with self.assertRaises(HTTPException) as result:
            await main.iniciar(main.ALLOWED_ORIGIN, KEY)
        self.assertEqual(result.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            await main.encerrar("outro")
        task = self.session.startup_task
        await main.encerrar(response["token"])
        self.assertTrue(task.done())

    async def test_relay_accepts_one_guest_and_stops_only_its_id(self):
        sandbox = windows.EdgeSandbox()
        self.addAsyncCleanup(sandbox.close)
        self.wsb.side_effect = ["", Mock(returncode=0), ""]
        launch = asyncio.create_task(sandbox.launch())
        await asyncio.sleep(0)
        for ws in [guest("wrong"), guest(sandbox.secret, origin=main.ALLOWED_ORIGIN)]:
            await sandbox.accept(ws)
            ws.close.assert_awaited_once_with(code=1008)
        remote = guest(sandbox.secret)
        queue = asyncio.Queue()
        remote.receive_text.side_effect = queue.get
        remote.send_text.side_effect = queue.put
        agent = asyncio.create_task(sandbox.accept(remote))
        endpoint = await asyncio.wait_for(launch, 3)
        self.assertTrue(endpoint.startswith("ws://127.0.0.1:"))
        other = guest(sandbox.secret)
        await sandbox.accept(other)
        other.close.assert_awaited_once_with(code=1008)
        self.enterContext(patch.object(logging.getLogger("websockets.server"), "disabled", True))
        with self.assertRaises(InvalidStatus) as exc:
            async with connect(endpoint, origin="https://wrong.test"):
                pass
        self.assertEqual(exc.exception.response.status_code, 403)
        async with connect(endpoint) as local:
            await local.send('{"id":1}')
            self.assertEqual(await asyncio.wait_for(local.recv(), 2), '{"id":1}')
        await asyncio.wait_for(agent, 2)
        await sandbox.close()
        self.assertIn("start --id " + sandbox.id, self.run_windows.await_args.args[-1])
        self.wsb.assert_any_await("connect", "--id", sandbox.id, wait=False)
        self.wsb.assert_awaited_with("stop", "--id", sandbox.id)
        self.assertTrue(sandbox.done.is_set())

    async def test_location_then_login_and_expiry(self):
        session = self.session
        async def connect_edge(endpoint):
            session.page = login_page()
            session.browser = Mock(close=AsyncMock())
        with patch.object(windows.EdgeSandbox, "launch", AsyncMock(return_value="local")), \
             patch.object(session, "_connect_automation", connect_edge), \
             patch.object(session, "_select_login_location", AsyncMock()) as select:
            token = await session.start_login()
            await session.startup_task
            select.assert_awaited_once()
            self.assertFalse((await main.status(token))["authenticated"])
            session.page.url = main.LICITACAO_URL
            self.assertTrue((await main.status(token))["authenticated"])
            session.last_activity = time.monotonic() - main.SESSION_IDLE_SECONDS - 1
            with self.assertRaises(HTTPException):
                await main.status(token)
            self.assertIsNone(session.sandbox)
            self.assertIsNone(session.token)

    async def test_inputs_restricted_to_login_tab(self):
        page = login_page()
        for event in [{"type":"click", "x":-1, "y":10}, {"type":"click", "x":0, "y":video.HEIGHT},
                      {"type":"key", "key":"Control+L"}, {"type":"text", "text":"\n"}, {"type":"eval"}]:
            self.assertFalse(await video.dispatch(page, event))
        self.assertTrue(await video.dispatch(page, {"type":"click", "x":101, "y":25}))
        page.mouse.click.assert_awaited_once_with(101, 25)
        self.assertTrue(await video.dispatch(page, {"type":"text", "text":"á"}))
        for page.url in [main.LICITACAO_URL, main.LOGIN_URL.replace(".br", ".br.example"), "http://ecrie.com.br/Sistema/"]:
            self.assertFalse(await video.dispatch(page, {"type":"text", "text":"x"}))
        page.keyboard.insert_text.assert_awaited_once_with("á")

    async def test_viewer_needs_origin_token_and_exclusive_login(self):
        session = self.session
        session.sandbox = windows.EdgeSandbox()
        session.token = "session"
        session.page = login_page()
        for origin, token, authenticated, viewer in [
            ("https://wrong.test", "session", False, None), (main.ALLOWED_ORIGIN, "wrong", False, None),
            (main.ALLOWED_ORIGIN, "session", True, None), (main.ALLOWED_ORIGIN, "session", False, object()),
        ]:
            socket = AsyncMock()
            socket.headers = {"origin": origin}
            socket.receive_text.return_value = token
            session.sandbox.viewer = viewer
            session.authenticated = authenticated
            await main.edge_login(socket)
            socket.send_json.assert_not_awaited()
            socket.close.assert_awaited()

    async def test_fallback_sends_only_login_frames(self):
        session = self.session
        session.sandbox = windows.EdgeSandbox()
        session.token = "local"
        session.page = login_page()
        session.page.screenshot = AsyncMock(return_value=b"jpeg")
        socket = AsyncMock()
        socket.headers = {"origin": main.ALLOWED_ORIGIN}
        async def read():
            if not session.sandbox.viewer:
                return session.token
            await asyncio.Event().wait()
        socket.receive_text.side_effect = read
        socket.send_bytes.side_effect = lambda data: setattr(session.page, "url", main.LICITACAO_URL)
        with patch.object(video, "video_offer", AsyncMock(side_effect=TimeoutError)):
            await asyncio.wait_for(main.edge_login(socket), 2)
        socket.send_bytes.assert_awaited_once_with(b"jpeg")
        self.assertIsNone(session.sandbox.viewer)

    async def test_webrtc_loopback_renders_video(self):
        self.enterContext(patch("aioice.ice.get_host_addresses", return_value=["127.0.0.1"]))
        socket = AsyncMock()
        frames = asyncio.Queue()
        sender = await video.video_offer(socket, frames)
        receiver = RTCPeerConnection(RTCConfiguration(iceServers=[]))
        try:
            offer = socket.send_json.await_args.args[0]
            await receiver.setRemoteDescription(RTCSessionDescription(**offer))
            await receiver.setLocalDescription(await receiver.createAnswer())
            await sender.setRemoteDescription(receiver.localDescription)
            self.assertEqual(sender.getTransceivers()[0].currentDirection, "sendonly")
            encoder = CodecContext.create("mjpeg", "w")
            encoder.width, encoder.height, encoder.pix_fmt = 320, 240, "yuvj420p"
            frame = VideoFrame(320, 240, "yuvj420p")
            for plane in frame.planes:
                plane.update(bytes(plane.buffer_size))
            jpeg = bytes(encoder.encode(frame)[0])
            track = receiver.getReceivers()[0].track
            for _ in range(6):
                await frames.put(jpeg)
                await asyncio.sleep(0.08)
            result = await asyncio.wait_for(track.recv(), 5)
            self.assertEqual((result.width, result.height), (320, 240))
        finally:
            await asyncio.gather(sender.close(), receiver.close())
