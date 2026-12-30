import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import publicador_sandbox as windows


class NativeConnectorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.channel = self.root / "conector-v1"
        self.channel.mkdir()
        self.enterContext(patch.object(windows, "DIRECTORY", self.root))
        self.enterContext(patch.dict(os.environ, PUBLICADOR_SANDBOX_URL="https://example.test/publicador-api",
                                     PUBLICADOR_WINDOWS_USER="legacy"))
        self.enterContext(patch.object(windows, "interop_env", side_effect=AssertionError))
        self.enterContext(patch.object(windows, "run_windows", side_effect=AssertionError))

    async def respond(self, reply="ok"):
        async with asyncio.timeout(4):
            while not (paths := list(self.channel.glob("*.req"))):
                await asyncio.sleep(.01)
        path, = paths
        action = path.read_text().split()
        path.unlink()
        path.with_suffix(".res").write_text(reply)
        return action

    async def test_native_without_ssh_interop_or_cmd(self):
        check = asyncio.create_task(windows.ensure_connector())
        self.assertEqual(await self.respond(), ["ping", "-", "-"])
        await check
        sandbox = windows.EdgeSandbox()
        task = asyncio.create_task(sandbox.launch())
        op, sid, folder = await self.respond()
        self.assertEqual((op, sid, folder), ("start", sandbox.id, sandbox.folder.name))
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        close = asyncio.create_task(sandbox.close())
        self.assertEqual(await self.respond(), ["stop", sid, "-"])
        await close
        self.assertEqual(list(self.channel.iterdir()), [])

    async def test_timeout_cleans_request(self):
        with self.assertRaisesRegex(windows.SandboxError, "não respondeu"):
            await windows.native_request(self.channel, "ping", "-", timeout=.01)
        self.assertEqual(list(self.channel.iterdir()), [])

    async def test_busy_is_reported(self):
        task = asyncio.create_task(windows.native_request(self.channel, "start", "test"))
        await self.respond("busy")
        with self.assertRaisesRegex(windows.SandboxError, "Já existe"):
            await task

    async def test_refuses_symlink_channel(self):
        self.channel.rmdir()
        self.channel.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(windows.SandboxError):
            await windows.ensure_connector()
