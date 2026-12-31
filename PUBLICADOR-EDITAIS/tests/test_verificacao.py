import asyncio
import contextlib
import io
import json
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

import main
import publicador_sandbox as windows
import publicador_video as video


class VerificacaoTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = main.BrowserSession()
        self.session.token = "local"
        self.session.sandbox = windows.EdgeSandbox()
        self.session.page = Mock(url=main.LOGIN_URL)
        self.session.page.is_closed.return_value = False
        self.session.page.screenshot = AsyncMock(return_value=b"jpeg")
        self.session.automatic = self.session.starting = self.session.challenge = True
        self.session.verification_number = 1
        self.enterContext(patch.object(video, "video_offer", AsyncMock(return_value=None)))

    async def test_disconnect_while_closing_asgi(self):
        # Reproduce a client disappearing after the last frame, before websocket.close.
        sends = []
        async def send(message):
            sends.append(message["type"])
            if message["type"] == "websocket.close":
                raise OSError("ClientDisconnected")

        events = asyncio.Queue()
        events.put_nowait({"type": "websocket.connect"})
        events.put_nowait({"type": "websocket.receive", "text": self.session.token})
        events.put_nowait({"type": "websocket.receive", "text": "null"})
        scope = {"type": "websocket", "headers": [(b"origin", main.ALLOWED_ORIGIN.encode())]}
        ws = WebSocket(scope, events.get, send)
        await asyncio.wait_for(video.login_view(ws, self.session, main.ALLOWED_ORIGIN), 2)
        self.assertIn("websocket.close", sends)
        self.assertIsNone(self.session.sandbox.viewer)
        self.assertEqual(self.session.token, "local")
        self.assertTrue(self.session.challenge)

    async def test_no_second_close_after_disconnect(self):
        ws = AsyncMock()
        ws.client_state = WebSocketState.DISCONNECTED
        await windows.close_socket(ws)
        ws.close.assert_not_awaited()

    async def test_agent_closed_while_stopping(self):
        sandbox = self.session.sandbox
        sandbox.owned = True
        ws = AsyncMock()
        ws.headers = {"authorization": "Bearer " + sandbox.secret}
        ws.close.side_effect = WebSocketDisconnect(code=1006)
        task = asyncio.create_task(sandbox.accept(ws))
        await asyncio.wait_for(sandbox.ready.wait(), 2)
        sandbox.done.set()
        await task
        ws.close.assert_awaited_once()

    async def test_refresh_requires_active_authorized_challenge(self):
        for token, active, allowed in [("wrong", True, False), ("local", False, False), ("local", True, True)]:
            self.session.automatic = self.session.starting = self.session.challenge = active
            ws = AsyncMock()
            ws.headers = {"origin": main.ALLOWED_ORIGIN}
            ws.receive_text.side_effect = [token, json.dumps({"type":"refresh_verification"}), "null"]
            ws.close.side_effect = WebSocketDisconnect(code=1006)
            await asyncio.wait_for(video.login_view(ws, self.session, main.ALLOWED_ORIGIN), 2)
            self.assertEqual(self.session.refresh_verification, allowed)
            self.assertIsNone(self.session.sandbox.viewer)
            if allowed:
                ws.send_json.assert_any_await({"type": "refreshing"})

    async def test_error_code_only_and_no_false_success_after_widget_disappears(self):
        session = self.session
        session.challenge = False
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            session._turnstile_error(Mock(text="Outro erro 600010"))
            self.assertIsNone(session.turnstile_code)
            session._turnstile_error(Mock(text="[Cloudflare Turnstile] Error: 600010. secret"))
        self.assertNotIn("secret", output.getvalue())
        self.assertEqual(session.turnstile_code, "600010")
        session.page.evaluate = AsyncMock(side_effect=["pending", "absent"])
        async def request_refresh(_):
            self.assertTrue(session.challenge)
            self.assertIn("600010", session.status_message)
            session.refresh_verification = True

        with patch.object(asyncio, "sleep", request_refresh):
            self.assertFalse(await session._wait_cloudflare())
        self.assertFalse(session.challenge)

    async def test_explicit_refresh_opens_only_login_before_submit(self):
        s = self.session
        s.page.goto = AsyncMock()
        s._select_login_location = AsyncMock()
        s._wait_cloudflare = AsyncMock(side_effect=[True, False, True, True])
        await s._prepare_verified_login()
        s.page.goto.assert_awaited_once_with(main.LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
        self.assertEqual(s._select_login_location.await_count, 2)
        self.assertEqual(s.page.remove_listener.call_count, 2)
        s.page.evaluate_handle.assert_not_called()
