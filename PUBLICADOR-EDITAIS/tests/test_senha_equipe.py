import asyncio
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import quote

from fastapi import HTTPException

import main
import publicador_acesso as access


class SenhaEquipeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "publicador" / "senha-equipe"
        self.enterContext(patch.object(access, "PASSWORD_FILE", self.file))
        self.enterContext(patch.dict(os.environ, PUBLICADOR_SANDBOX_KEY="k" * 32,
                                     PUBLICADOR_SANDBOX_URL="https://example.test/publicador-api"))
        self.session = main.BrowserSession()
        self.session.start_login = AsyncMock(return_value="token-de-teste")
        self.enterContext(patch.object(main, "session", self.session))
        self.enterContext(patch.object(main, "team_password", access.TeamPassword()))
        self.enterContext(patch.object(main, "last_login_attempt", -100.0))
        self.password = "Fictícia %20 +ç!? /"
        self.header = quote(self.password, safe="")

    async def configure(self, *answers):
        output = io.StringIO()
        with patch("sys.stdin.isatty", return_value=True), redirect_stdout(output), \
             patch("getpass.getpass", side_effect=answers):
            await asyncio.to_thread(access.configure, "senha" if answers else "remover-senha")
        for answer in answers:
            self.assertNotIn(answer, output.getvalue())

    async def reject(self, header, status=401, origin=main.ALLOWED_ORIGIN):
        with self.assertRaises(HTTPException) as raised:
            await main.iniciar(origin, header)
        self.assertEqual(raised.exception.status_code, status)
        self.assertNotIn(self.password, raised.exception.detail)
        self.session.start_login.assert_not_called()
        return raised.exception

    async def test_unicode_alias_grants_access_without_disclosing_key(self):
        await self.reject(self.header)
        await self.configure(self.password, self.password)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(self.password.encode(), self.file.read_bytes())
        await self.reject(self.header, 403, "https://other.test")
        await self.reject(self.header + "x")
        result = await main.iniciar(main.ALLOWED_ORIGIN, self.header)
        self.assertEqual(result["viewer"], "remote")
        self.assertEqual(result["token"], "token-de-teste")
        self.assertNotIn(self.password, str(result))
        self.assertNotIn("k" * 32, str(result))
        self.assertFalse(main.team_password.failures)

    async def test_change_and_remove_apply_without_restart(self):
        await self.configure(self.password, self.password)
        first = self.file.read_bytes()
        await self.configure(self.password, self.password)
        self.assertNotEqual(self.file.read_bytes(), first)
        replacement = "uma frase de teste"
        await self.configure(replacement, replacement)
        await self.reject(self.header)
        self.assertTrue(await main.team_password.verify(quote(replacement)))
        await self.configure()
        self.assertFalse(self.file.exists())
        await self.reject(quote(replacement))
        await main.iniciar(main.ALLOWED_ORIGIN, "k" * 32)
        self.session.start_login.assert_awaited_once()

    async def test_cancelled_or_invalid_change_preserves_existing_record(self):
        await self.configure(self.password, self.password)
        previous = self.file.read_bytes()
        with patch("sys.stdin.isatty", return_value=False), self.assertRaises(SystemExit):
            access.configure("senha")
        for answers in [("curta",), (" " * 15,), ("x" * 129,), ("uma senha de teste", "outra senha")]:
            with self.assertRaises(SystemExit):
                await self.configure(*answers)
        self.assertEqual(self.file.read_bytes(), previous)

    async def test_failures_are_limited_but_original_key_remains_available(self):
        await self.configure(self.password, self.password)
        with patch.object(access, "_digest", return_value=bytes(32)) as digest:
            for _ in range(5):
                await self.reject("incorreta")
            error = await self.reject(self.header, 429)
            self.assertEqual(error.headers["Retry-After"], "60")
            self.assertEqual(digest.call_count, 5)
            await main.iniciar(main.ALLOWED_ORIGIN, "k" * 32)
            self.session.start_login.assert_awaited_once()
        with patch.object(access, "time") as clock:
            clock.monotonic.return_value = main.team_password.failures[0] + 61
            self.assertTrue(await main.team_password.verify(self.header))

    async def test_password_cannot_replace_an_unconfigured_key(self):
        await self.configure(self.password, self.password)
        with patch.dict(os.environ, PUBLICADOR_SANDBOX_KEY=""):
            await self.reject(self.header, 503)
        self.file.write_bytes(b"invalid")
        await self.reject(self.header)
        await main.iniciar(main.ALLOWED_ORIGIN, "k" * 32)
        self.session.start_login.assert_awaited_once()

    async def test_only_one_password_check_runs_at_a_time(self):
        await self.configure(self.password, self.password)
        entered, release = asyncio.Event(), asyncio.Event()

        async def slow_check(*args):
            entered.set()
            await release.wait()
            return bytes(32)

        with patch.object(access.asyncio, "to_thread", side_effect=slow_check):
            first = asyncio.create_task(main.team_password.verify(self.header))
            await asyncio.wait_for(entered.wait(), 1)
            await self.reject(self.header, 429)
            release.set()
            self.assertFalse(await first)

    async def test_remote_requires_access_even_without_windows_and_preserves_owner(self):
        with patch.dict(os.environ, PUBLICADOR_SANDBOX_URL=""):
            await self.reject("")
            await self.reject("incorreta")
            result = await main.iniciar(main.ALLOWED_ORIGIN, "k" * 32)
            self.assertEqual(result["viewer"], "remote")
            self.session.token = result["token"]
            with self.assertRaises(HTTPException) as raised:
                await main.iniciar(main.ALLOWED_ORIGIN, "k" * 32)
            self.assertEqual(raised.exception.status_code, 409)
            self.session.start_login.assert_awaited_once()
        info = await main.health()
        self.assertFalse(info["sandbox"])
        self.assertEqual(info["login"], "remote")
        self.assertNotIn("PUBLICADOR_SANDBOX_KEY", main.child_env())
