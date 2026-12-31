import unittest
from unittest.mock import patch

import main


class StatusCacheTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, path, token=""):
        messages = []

        async def send(message):
            messages.append(message)

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        await main.app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
                        "method": "GET", "path": path, "query_string": b"",
                        "headers": [(b"x-publicador-token", token.encode())]}, receive, send)
        headers = dict(messages[0]["headers"])
        self.assertIn(b"no-store", headers[b"cache-control"])
        self.assertEqual(headers[b"x-publicador-commit"], b"a" * 40)
        return messages[0]["status"], b"".join(m.get("body", b"") for m in messages)

    async def test_expired_session_and_new_session(self):
        session = main.BrowserSession()
        session.startup_error = ("old", "old failure")
        session.token = "new"
        with patch.object(main, "DEPLOYED_COMMIT", "a" * 40), patch.object(main, "session", session):
            self.assertEqual((await self.request("/api/status", "old"))[0], 410)
            self.assertEqual((await self.request("/api/status", "invalid"))[0], 401)
            status, body = await self.request("/api/status", "new")
            self.assertEqual(status, 200)
            self.assertNotIn(b"old failure", body)
            self.assertIn(b"a" * 40, (await self.request("/api/health"))[1])
