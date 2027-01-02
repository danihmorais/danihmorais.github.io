import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import WebSocket
from starlette.websockets import WebSocketState

import main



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
        await main.close_socket(ws)
        self.assertEqual(sends, ["websocket.accept", "websocket.close"])

    async def test_no_second_close_after_disconnect(self):
        ws = AsyncMock()
        ws.client_state = WebSocketState.DISCONNECTED
        await main.close_socket(ws)
        ws.close.assert_not_awaited()

    async def test_remote_only_for_owner_and_official_origin(self):
        session = main.BrowserSession()
        session.token = "owner"
        session.vnc_port = 5987
        with patch.object(main, "session", session), patch.object(asyncio, "open_connection") as connect:
            for origin, token in [("https://example.test", "owner"), (main.ALLOWED_ORIGIN, "other")]:
                ws = AsyncMock(headers={"origin": origin})
                await main.remote_view(ws, token)
                ws.close.assert_awaited_once_with(code=1008)
                ws.accept.assert_not_awaited()
            connect.assert_not_called()

    async def test_remote_bridges_binary_frames_on_loopback(self):
        received = asyncio.Future()

        async def echo(reader, writer):
            try:
                data = await reader.readexactly(3)
                writer.write(data)
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        session = main.BrowserSession()
        session.token = "owner"
        async with await asyncio.start_server(echo, "127.0.0.1", 0) as server:
            session.vnc_port = server.sockets[0].getsockname()[1]
            frames = asyncio.Queue()
            frames.put_nowait({"type": "websocket.receive", "bytes": b"RFB"})
            ws = AsyncMock(headers={"origin": main.ALLOWED_ORIGIN})
            ws.receive = frames.get
            ws.send_bytes.side_effect = received.set_result
            with patch.object(main, "session", session):
                await asyncio.wait_for(main.remote_view(ws, "owner"), 3)
            self.assertEqual(received.result(), b"RFB")
            ws.accept.assert_awaited_once()
            ws.close.assert_awaited_once()
