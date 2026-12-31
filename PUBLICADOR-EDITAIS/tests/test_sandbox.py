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

from fastapi import HTTPException
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus

import main
import publicador_sandbox as windows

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
        async def answer(message):
            await queue.put("https://ecrie.com.br/Sistema/Autenticado/" if message == "login-status" else message)
        remote.send_text.side_effect = answer
        agent = asyncio.create_task(sandbox.accept(remote))
        await asyncio.wait_for(launch, 3)
        self.assertIsNone(sandbox.listener)
        with self.assertRaises(windows.SandboxError):
            await sandbox.open_relay()
        area = await sandbox.wait_for_login()
        self.assertTrue(main.BrowserSession._is_authenticated_url(area))
        endpoint = await sandbox.open_relay()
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

    async def test_manual_login_then_attach_and_expiry(self):
        session = self.session
        waiting, approved = asyncio.Event(), asyncio.Event()
        async def wait_for_login(sandbox):
            waiting.set()
            await approved.wait()
            return "https://ecrie.com.br/Sistema/Autenticado/"

        page = login_page()
        page.url = main.LICITACAO_URL
        browser = Mock(contexts=[Mock(pages=[page])], close=AsyncMock())
        driver = Mock(stop=AsyncMock())
        driver.chromium.connect_over_cdp = AsyncMock(return_value=browser)
        self.enterContext(patch.dict(os.environ, PUBLICADOR_ECRIE_USER="unused", PUBLICADOR_ECRIE_PASSWORD="unused"))
        self.enterContext(patch.object(windows.EdgeSandbox, "launch", AsyncMock()))
        self.enterContext(patch.object(windows.EdgeSandbox, "wait_for_login", wait_for_login))
        relay = self.enterContext(patch.object(windows.EdgeSandbox, "open_relay", AsyncMock(return_value="local")))
        pw = self.enterContext(patch.object(main, "async_playwright"))
        pw.return_value.start = AsyncMock(return_value=driver)
        token = await session.start_login()
        await asyncio.wait_for(waiting.wait(), 2)
        status = await main.status(token)
        self.assertTrue(status["waiting_for_login"])
        self.assertFalse(status["show_viewer"])
        self.assertFalse(status["authenticated"])
        self.assertIn("servidor Windows", status["message"])
        self.assertIsNone(session.page)
        relay.assert_not_awaited()
        pw.assert_not_called()
        approved.set()
        await asyncio.wait_for(session.startup_task, 2)
        self.assertTrue((await main.status(token))["authenticated"])
        self.assertFalse((await main.status(token))["waiting_for_login"])
        driver.chromium.connect_over_cdp.assert_awaited_once_with("local", timeout=15000)
        self.assertIs(session.page, page)
        session.last_activity = time.monotonic() - main.SESSION_IDLE_SECONDS - 1
        with self.assertRaises(HTTPException):
            await main.status(token)
        self.assertIsNone(session.sandbox)
        self.assertIsNone(session.token)
        driver.stop.assert_awaited_once()

    async def test_cancel_manual_login_stops_only_waiting_session(self):
        self.enterContext(patch.object(windows.EdgeSandbox, "launch", AsyncMock()))
        waiting = asyncio.Event()
        async def wait_for_login(sandbox):
            waiting.set()
            await asyncio.Event().wait()
        self.enterContext(patch.object(windows.EdgeSandbox, "wait_for_login", wait_for_login))
        with patch.object(main, "async_playwright") as pw:
            token = await self.session.start_login()
            await asyncio.wait_for(waiting.wait(), 2)
            sandbox, task = self.session.sandbox, self.session.startup_task
            await asyncio.wait_for(main.encerrar(token), 2)
            self.assertTrue(task.cancelled())
            self.assertTrue(sandbox.done.is_set())
            self.assertIsNone(self.session.token)
            pw.assert_not_called()

    async def test_no_login_video_even_with_valid_team_session(self):
        self.session.token = "local"
        self.session.sandbox = windows.EdgeSandbox()
        self.session.page = login_page()
        self.session.page.screenshot = AsyncMock()
        socket = AsyncMock()
        socket.headers = {"origin": main.ALLOWED_ORIGIN}
        socket.receive_text.return_value = self.session.token
        await main.edge_login(socket)
        socket.close.assert_awaited_once_with(code=1008)
        socket.accept.assert_not_awaited()
        self.session.page.screenshot.assert_not_awaited()
        socket.send_bytes.assert_not_awaited()
