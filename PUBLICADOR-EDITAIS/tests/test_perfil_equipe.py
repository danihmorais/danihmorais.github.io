import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import main


class TeamProfileTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.profile = self.root / "chrome-ecrie"
        self.enterContext(patch.object(main, "CHROME_PROFILE", self.profile))
        self.session = main.BrowserSession()
        self.addAsyncCleanup(self.session.close)

    async def test_two_logins_reuse_profile_but_rotate_token_and_require_new_visit(self):
        processes = []

        def launch(command, **kwargs):
            process = Mock()
            process.poll.return_value = 0
            processes.append(command)
            return process

        with patch.object(main.shutil, "which", side_effect=lambda name: "/usr/bin/" + name), \
                patch.object(main.subprocess, "Popen", side_effect=launch), \
                patch.object(self.session, "_wait_for_process", AsyncMock()), \
                patch.object(self.session, "_wait_for_tcp", AsyncMock()), \
                patch.object(self.session, "_wait_for_chromium", AsyncMock()):
            token = await self.session.start_login()
            self.assertEqual(self.profile.stat().st_mode & 0o777, 0o700)
            default = self.profile / "Default"
            default.mkdir()
            preferences = default / "Preferences"
            preferences.write_text('{"language":"pt-BR"}')
            db = sqlite3.connect(default / "History")
            self.addCleanup(db.close)
            db.execute("CREATE TABLE urls(id INTEGER PRIMARY KEY, url TEXT, last_visit_time INTEGER)")
            db.execute("INSERT INTO urls VALUES (1, ?, ?)", (main.LICITACAO_URL, self.session.visit_start_us))
            db.commit()
            self.assertEqual(self.session._last_portal_visit(), main.LICITACAO_URL)
            await self.session.close()
            self.assertFalse(self.session.authorized(token))
            second = await self.session.start_login()
            self.assertNotEqual(second, token)
            self.assertFalse(self.session.authorized(token))
            self.assertEqual(preferences.read_text(), '{"language":"pt-BR"}')
            self.assertIsNone(self.session._last_portal_visit())
            db.execute("UPDATE urls SET last_visit_time=?", (self.session.visit_start_us,))
            db.commit()
            self.assertEqual(self.session._last_portal_visit(), main.LICITACAO_URL)
            self.assertEqual([cmd[0] for cmd in processes].count("x11vnc"), 2)
            for cmd in (processes[2], processes[5]):
                self.assertIn(f"--user-data-dir={self.profile}", cmd)
                self.assertIn("--profile-directory=Default", cmd)
                self.assertFalse(any(arg.startswith("--remote-debugging") for arg in cmd))

    async def test_busy_profile_and_new_session_debugging(self):
        self.session._acquire_profile()
        state = self.profile / "Local State"
        port = self.profile / "DevToolsActivePort"
        port.write_text("9222")
        data = {"devtools": {"remote_debugging": {"user-enabled": True}}, "other": "opção"}
        state.write_text(json.dumps(data))
        other = main.BrowserSession()
        self.addAsyncCleanup(other.close)
        with self.assertRaises(BlockingIOError):
            other._acquire_profile()
        self.assertTrue(port.exists())
        self.assertEqual(json.loads(state.read_text()), data)
        await self.session.close()
        other._acquire_profile()
        data["devtools"]["remote_debugging"]["user-enabled"] = False
        self.assertEqual(json.loads(state.read_text()), data)
        self.assertIsNone(other._debug_endpoint())

    async def test_existing_chrome_lock_is_preserved(self):
        self.profile.mkdir()
        lock = self.profile / "SingletonLock"
        lock.symlink_to("server-123")
        with self.assertRaises(BlockingIOError):
            self.session._acquire_profile()
        self.assertTrue(lock.is_symlink())

    async def test_invalid_state_is_preserved_and_lock_released(self):
        self.profile.mkdir()
        state = self.profile / "Local State"
        state.write_text("{")
        with self.assertRaises(ValueError):
            self.session._acquire_profile()
        self.assertEqual(state.read_text(), "{")
        state.write_text("{}")
        self.session._acquire_profile()

    async def test_refuses_profile_symlink(self):
        self.profile.symlink_to(self.root)
        with self.assertRaises(OSError):
            self.session._acquire_profile()
