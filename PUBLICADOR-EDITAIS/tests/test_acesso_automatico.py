import asyncio
import os
import shutil
import subprocess
import unittest
from unittest.mock import AsyncMock, Mock, patch

from playwright.async_api import async_playwright

import main
import publicador_sandbox as windows


class ConnectorTests(unittest.IsolatedAsyncioTestCase):
    async def test_connector_uses_private_stdin_and_fixed_task(self):
        env = dict(PUBLICADOR_WINDOWS_HOST="win.test", PUBLICADOR_WINDOWS_USER="operador",
                   PUBLICADOR_WINDOWS_PASSWORD="secret-test", PUBLICADOR_ECRIE_PASSWORD="portal-test")
        proc = Mock(returncode=0, communicate=AsyncMock())
        with patch.dict(os.environ, env), patch.object(windows, "interop_env",
                side_effect=[windows.SandboxError(), {}]), patch.object(
                asyncio, "create_subprocess_exec", return_value=proc) as run:
            await windows.ensure_connector()
        proc.communicate.assert_awaited_once_with(b"secret-test\n")
        self.assertNotIn("secret-test", str(run.call_args))
        self.assertNotIn("portal-test", str(run.call_args))
        self.assertEqual(run.call_args.args[-1], "schtasks.exe /Run /TN PublicadorConector")
        self.assertIn("StrictHostKeyChecking=yes", run.call_args.args)

    async def test_existing_connector_is_reused(self):
        with patch.dict(os.environ, PUBLICADOR_WINDOWS_HOST="win.test", PUBLICADOR_WINDOWS_USER="op",
                        PUBLICADOR_WINDOWS_PASSWORD="test"), patch.object(windows, "interop_env",
                        return_value={}), patch.object(asyncio, "create_subprocess_exec") as run:
            await windows.ensure_connector()
            run.assert_not_called()

    async def test_viewer_blocked_outside_challenge(self):
        session = main.BrowserSession()
        session.automatic = True
        session.token = "demo"
        session.sandbox = windows.EdgeSandbox()
        session.page = Mock(url=main.LOGIN_URL)
        socket = AsyncMock()
        socket.headers = {"origin": main.ALLOWED_ORIGIN}
        socket.receive_text.return_value = "demo"
        for session.starting in (True, False):
            await main.login_view(socket, session, main.ALLOWED_ORIGIN)
        socket.send_json.assert_not_called()
        self.assertEqual(socket.close.await_count, 2)

    async def test_incomplete_credentials_stop_before_launch(self):
        session = main.BrowserSession()
        session.sandbox = Mock(launch=AsyncMock())
        with patch.dict(os.environ, PUBLICADOR_ECRIE_USER="operator", PUBLICADOR_ECRIE_PASSWORD=""):
            await session._open_sandbox()
        session.sandbox.launch.assert_not_awaited()


class PortalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pw = await async_playwright().start()
        self.addAsyncCleanup(pw.stop)
        binary = shutil.which("google-chrome") or shutil.which("chromium") or pw.chromium.executable_path
        if not os.path.isfile(binary) or subprocess.run(
                [binary, "--version"], capture_output=True, timeout=10).returncode:
            self.skipTest("Chromium indisponível")
        browser = await pw.chromium.launch(executable_path=binary)
        self.addAsyncCleanup(browser.close)
        self.session = main.BrowserSession()
        self.page = self.session.page = await browser.new_page()
        self.requests = []

        async def respond(route):
            if route.request.method == "POST":
                self.requests.append((route.request.post_data, self.session.challenge))
                await route.fulfill(body="ok")
            else:
                await route.fulfill(content_type="text/html", body="""
                    <form method="post" action="/Sistema/Autenticado/Inicio.aspx">
                    <select id="ddlEstados"><option value="25">SP</option></select>
                    <select id="ddlCidades"><option value="saofrancisco">SF</option></select>
                    <input id="txtUsuario" name="u"><input id="txtPalavra" name="p" type="password">
                    <input name="cf-turnstile-response" type="hidden" value="ok">
                    <input type="submit" value="Acessar"></form>""")
        await self.page.route("**/*", respond)
        await self.page.goto(main.LOGIN_URL)

    async def test_no_interaction(self):
        await self.session._automatic_login("operator", "fake")
        self.assertEqual(self.requests, [("u=operator&p=fake&cf-turnstile-response=ok", False)])

    async def test_challenge_precedes_credentials(self):
        await self.page.eval_on_selector("input[type=hidden]", "el=>el.value=''")
        task = asyncio.create_task(self.session._automatic_login("operator", "fake"))
        try:
            async with asyncio.timeout(12):
                while not self.session.challenge:
                    await asyncio.sleep(0.1)
            self.assertEqual(await self.page.input_value("#txtPalavra"), "")
            self.assertEqual(await self.page.input_value("#txtUsuario"), "")
            await self.page.eval_on_selector("input[type=hidden]", "el=>el.value='done'")
            await task
            self.assertEqual(self.requests, [("u=operator&p=fake&cf-turnstile-response=done", False)])
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_failed_verification_can_be_reloaded_before_a_single_submission(self):
        await self.page.eval_on_selector("input[type=hidden]", "el=>el.value=''")
        task = asyncio.create_task(self.session._automatic_login("operator", "fake"))
        try:
            async with asyncio.timeout(12):
                while not self.session.challenge:
                    await asyncio.sleep(.1)
                await self.page.evaluate("""() => console.warn('[Cloudflare Turnstile] Error: 600010.')""")
                while "600010" not in self.session.status_message:
                    await asyncio.sleep(.1)
            self.assertEqual(self.requests, [])
            self.assertEqual(await self.page.input_value("#txtPalavra"), "")
            self.session.refresh_verification = True
            await asyncio.wait_for(task, 10)
            self.assertEqual(self.requests, [("u=operator&p=fake&cf-turnstile-response=ok", False)])
            self.assertFalse(self.session.challenge)
            self.assertIsNone(self.session.turnstile_code)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def test_rejected_login_is_never_retried(self):
        await self.page.eval_on_selector("form", "el=>el.action='/Sistema/Default.aspx'")
        with patch.object(self.page, "wait_for_url", side_effect=main.PlaywrightTimeoutError("fake")), \
             self.assertRaises(windows.SandboxError) as error:
            await self.session._automatic_login("operator", "fake")
        self.assertEqual(len(self.requests), 1)
        self.assertNotIn("fake", str(error.exception))
        self.assertFalse(self.session.challenge)

    async def test_untrusted_action_stops_without_credentials(self):
        await self.page.eval_on_selector("form", "el=>el.action='https://other.test/'")
        with self.assertRaises(windows.SandboxError) as error:
            await self.session._automatic_login("operator", "fake")
        self.assertNotIn("fake", str(error.exception))
        self.assertFalse(self.requests)
        self.assertEqual(await self.page.input_value("#txtPalavra"), "")
