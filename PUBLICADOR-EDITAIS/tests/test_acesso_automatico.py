import asyncio
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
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


class ManualLoginTests(unittest.IsolatedAsyncioTestCase):
    async def test_untrusted_urls_never_start_playwright(self):
        session = main.BrowserSession()
        with patch.object(main, "async_playwright") as playwright:
            for url in (main.LOGIN_URL, main.LOGIN_URL + "?next=/Sistema/Autenticado/",
                        "https://ecrie.com.br.invalid/Sistema/Autenticado/",
                        "http://ecrie.com.br/Sistema/Autenticado/",
                        "https://user@ecrie.com.br/Sistema/Autenticado/",
                        "https://ecrie.com.br:9000/Sistema/Autenticado/",
                        "https://ecrie.com.br/Sistema/AutenticadoFake/", "about:blank"):
                with self.subTest(url=url), self.assertRaises(RuntimeError):
                    await session._connect_automation(url, endpoint="local")
            playwright.assert_not_called()

    async def test_ubuntu_waits_for_authenticated_page(self):
        session = main.BrowserSession()
        session.chromium_process = Mock()
        session.chromium_process.poll.return_value = None
        session._read_cdp_targets = AsyncMock(return_value=[
            {"type": "page", "url": main.LOGIN_URL},
            {"type": "iframe", "url": main.LICITACAO_URL},
            {"type": "page", "url": "https://example.test/Sistema/Autenticado/"},
        ])
        with patch.object(main, "async_playwright") as playwright:
            await session._wait_for_chromium()
            self.assertFalse(await session.refresh_authentication())
            playwright.assert_not_called()

    async def test_redirect_to_login_during_attach_discards_connection(self):
        session = main.BrowserSession()
        driver = Mock(stop=AsyncMock())
        page = Mock(url=main.LOGIN_URL)
        page.is_closed.return_value = False
        driver.chromium.connect_over_cdp = AsyncMock(return_value=Mock(contexts=[Mock(pages=[page])]))
        with patch.object(main, "async_playwright") as pw:
            pw.return_value.start = AsyncMock(return_value=driver)
            with self.assertRaises(RuntimeError):
                await session._connect_automation(main.LICITACAO_URL, endpoint="local")
        driver.stop.assert_awaited_once()
        self.assertIsNone(session.page)
        self.assertIsNone(session.playwright)

    async def test_attach_to_same_chromium_tab_after_login_on_simulated_portal(self):
        # The independent harness serves both pages locally. Only the application attach is under test.
        binary = shutil.which("google-chrome") or shutil.which("chromium")
        if not binary or subprocess.run([binary, "--version"], capture_output=True, timeout=10).returncode:
            self.skipTest("Chromium indisponível")
        harness = await async_playwright().start()
        self.addAsyncCleanup(harness.stop)
        folder = self.enterContext(tempfile.TemporaryDirectory())
        context = await harness.chromium.launch_persistent_context(
            folder, executable_path=binary, args=["--remote-debugging-port=0"])
        self.addAsyncCleanup(context.close)
        page = context.pages[0]
        await page.route("**/*", lambda route: route.fulfill(content_type="text/html", body="<p>Simulação</p>"))
        await page.goto(main.LOGIN_URL)
        await page.evaluate("window.sessionStorage.setItem('test', 'same-tab')")
        session = main.BrowserSession()
        session.cdp_port = int((Path(folder) / "DevToolsActivePort").read_text().splitlines()[0])
        session.chromium_process = Mock()
        session.chromium_process.poll.return_value = None
        with patch.object(main, "async_playwright", wraps=async_playwright) as pw:
            self.assertFalse(await session.refresh_authentication())
            pw.assert_not_called()
            await page.goto(main.LICITACAO_URL)
            self.assertTrue(await session.refresh_authentication())
            self.addAsyncCleanup(session.playwright.stop)
            pw.assert_called_once()
            self.assertEqual(await session.page.evaluate("window.sessionStorage.getItem('test')"), "same-tab")
