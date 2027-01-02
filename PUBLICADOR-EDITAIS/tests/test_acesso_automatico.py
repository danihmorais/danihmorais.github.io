import sqlite3
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from playwright.async_api import async_playwright

import main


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

    def prepare(self):
        session = main.BrowserSession()
        session.chromium_process = Mock()
        session.chromium_process.poll.return_value = None
        session.token = "current"
        session.chromium_profile_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        profile = session.chromium_profile_dir / "Default"
        profile.mkdir()
        self.enterContext(patch.object(main, "session", session))
        self.db = sqlite3.connect(profile / "History")
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE urls (id INTEGER PRIMARY KEY, url TEXT, last_visit_time INTEGER)")
        return session

    def visit(self, url):
        self.db.execute("INSERT INTO urls(url, last_visit_time) VALUES (?, 1)", (url,))
        self.db.commit()

    async def test_status_and_early_click_never_connect(self):
        session = self.prepare()
        (session.chromium_profile_dir / "SingletonLock").symlink_to("host-123")
        await session._wait_for_chromium()
        with patch.object(main, "async_playwright") as pw, patch.object(session, "_debug_endpoint") as endpoint:
            for url in (main.LOGIN_URL, "https://ecrie.com.br.invalid/Sistema/Autenticado/"):
                self.visit(url)
                self.assertFalse((await main.status("current"))["ready_to_connect"])
                with self.assertRaises(main.HTTPException) as caught:
                    await main.conectar(main.ALLOWED_ORIGIN, "current")
                self.assertEqual(caught.exception.status_code, 409)
            self.visit(main.LICITACAO_URL)
            self.assertTrue((await main.status("current"))["ready_to_connect"])
            self.visit(main.LOGIN_URL)
            self.assertFalse((await main.status("current"))["ready_to_connect"])
            endpoint.assert_not_called()
            pw.assert_not_called()

    async def test_authorization_and_endpoint_validation(self):
        session = self.prepare()
        self.visit(main.LICITACAO_URL)
        for origin, token, code in ((main.ALLOWED_ORIGIN, "wrong", 401), ("https://invalid.test", "current", 403),
                                    (main.ALLOWED_ORIGIN, "current", 409)):
            with self.assertRaises(main.HTTPException) as caught:
                await main.conectar(origin, token)
            self.assertEqual(caught.exception.status_code, code)
        port = session.chromium_profile_dir / "DevToolsActivePort"
        for data in ("0", "65536", "1234\n//example.com", "1234\n/devtools/browser@host", ""):
            port.write_text(data)
            self.assertIsNone(session._debug_endpoint())
        port.write_text("9222")
        self.assertEqual(session._debug_endpoint(), "ws://127.0.0.1:9222/devtools/browser")

    async def test_denial_and_explicit_retry_on_same_session(self):
        session = self.prepare()
        self.visit(main.LICITACAO_URL)
        (session.chromium_profile_dir / "DevToolsActivePort").write_text("9222\n/devtools/browser/abc")
        page = Mock(url=main.LICITACAO_URL)
        page.is_closed.return_value = False
        driver = Mock(stop=AsyncMock())
        driver.chromium.connect_over_cdp = AsyncMock(side_effect=[TimeoutError(), Mock(contexts=[Mock(pages=[page])])])
        with patch.object(main, "async_playwright") as pw:
            pw.return_value.start = AsyncMock(return_value=driver)
            with self.assertRaises(main.HTTPException) as caught:
                await main.conectar(main.ALLOWED_ORIGIN, "current")
            self.assertEqual(caught.exception.status_code, 502)
            self.assertFalse((await main.status("current"))["authenticated"])
            driver.stop.assert_awaited_once()
            for _ in range(2):
                self.assertTrue((await main.conectar(main.ALLOWED_ORIGIN, "current"))["authenticated"])
            self.assertEqual(driver.chromium.connect_over_cdp.await_count, 2)
            self.assertIs(session.page, page)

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
        session.chromium_profile_dir = Path(folder)
        session.chromium_process = Mock()
        session.chromium_process.poll.return_value = None
        with patch.object(main, "async_playwright", wraps=async_playwright) as pw:
            self.assertFalse(await session.refresh_authentication())
            pw.assert_not_called()
            await page.goto(main.LICITACAO_URL)
            await session._connect_automation(page.url, endpoint=session._debug_endpoint())
            self.assertTrue(await session.refresh_authentication())
            self.addAsyncCleanup(session.playwright.stop)
            pw.assert_called_once()
            self.assertEqual(await session.page.evaluate("window.sessionStorage.getItem('test')"), "same-tab")
