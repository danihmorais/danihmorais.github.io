import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

import main
import publicador_sandbox as windows


class VerificacaoTests(unittest.IsolatedAsyncioTestCase):
    async def test_disconnect_while_closing_asgi(self):
        sends = []
        async def send(message):
            sends.append(message["type"])
            if message["type"] == "websocket.close":
                raise OSError("ClientDisconnected")

        events = asyncio.Queue()
        events.put_nowait({"type": "websocket.connect"})
        ws = WebSocket({"type": "websocket", "headers": []}, events.get, send)
        await ws.accept()
        await windows.close_socket(ws)
        self.assertEqual(sends, ["websocket.accept", "websocket.close"])

    async def test_no_second_close_after_disconnect(self):
        ws = AsyncMock()
        ws.client_state = WebSocketState.DISCONNECTED
        await windows.close_socket(ws)
        ws.close.assert_not_awaited()

    async def test_agent_closed_while_stopping(self):
        sandbox = windows.EdgeSandbox()
        sandbox.owned = True
        ws = AsyncMock()
        ws.headers = {"authorization": "Bearer " + sandbox.secret}
        ws.close.side_effect = WebSocketDisconnect(code=1006)
        task = asyncio.create_task(sandbox.accept(ws))
        await asyncio.wait_for(sandbox.ready.wait(), 2)
        sandbox.done.set()
        await task
        ws.close.assert_awaited_once()

    async def test_invalid_confirmation_or_disconnect_never_opens_relay(self):
        for reply in (main.LOGIN_URL, "https://other.test/Sistema/Autenticado/",
                      "https://ecrie.com.br/Sistema/Autenticado/?data=private", WebSocketDisconnect(1006)):
            with self.subTest(reply=reply):
                sandbox = windows.EdgeSandbox()
                sandbox.agent = AsyncMock()
                sandbox.agent.receive_text.side_effect = ["waiting", reply]
                with patch.object(asyncio, "sleep", AsyncMock()), self.assertRaises(windows.SandboxError):
                    await sandbox.wait_for_login()
                self.assertEqual(sandbox.agent.send_text.await_count, 2)
                with self.assertRaises(windows.SandboxError):
                    await sandbox.open_relay()
                self.assertIsNone(sandbox.listener)

    async def test_login_timeout_releases_sandbox_and_reports_to_owner(self):
        session = main.BrowserSession()
        self.addAsyncCleanup(session.close)
        self.enterContext(patch.object(main, "session", session))
        self.enterContext(patch.dict(os.environ, PUBLICADOR_SANDBOX_URL="https://example.test/publicador-api"))
        self.enterContext(patch.object(windows, "ensure_connector", AsyncMock()))
        self.enterContext(patch.object(windows.EdgeSandbox, "launch", AsyncMock()))
        self.enterContext(patch.object(windows.EdgeSandbox, "wait_for_login", AsyncMock(side_effect=TimeoutError)))
        with patch.object(main, "async_playwright") as pw:
            token = await session.start_login()
            sandbox = session.sandbox
            await asyncio.wait_for(session.startup_task, 2)
            self.assertTrue(sandbox.done.is_set())
            pw.assert_not_called()
            with self.assertRaises(HTTPException) as result:
                await main.status(token)
            self.assertEqual(result.exception.status_code, 410)
            self.assertIn("15 minutos", result.exception.detail)
