from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import tempfile
import uuid
from contextlib import suppress
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree as ET

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosed

BASE = Path(__file__).resolve().parent / "sandbox"
SYSTEM32 = Path("/mnt/c/Windows/System32")
CONFIG = Path.home() / ".local" / "state" / "publicador"
DIRECTORY = Path("/mnt/d/PublicadorSandbox")
GUID = re.compile(r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b")
LOGIN_TIMEOUT = 210


class SandboxError(RuntimeError):
    pass


def enabled():
    return bool(os.getenv("PUBLICADOR_SANDBOX_URL", "").strip())


def edge_url():
    address = urlsplit(os.getenv("PUBLICADOR_SANDBOX_URL", "").strip())
    if (address.scheme != "https" or not address.hostname or address.username is not None
            or address.query or address.fragment or not address.path.rstrip("/").endswith("/publicador-api")):
        raise SandboxError("Configure PUBLICADOR_SANDBOX_URL com a URL HTTPS da API, incluindo /publicador-api.")
    return urlunsplit(("wss", address.netloc, address.path.rstrip("/") + "/api/sandbox/edge", "", ""))


def configuration(host_dir: str):
    root = ET.Element("Configuration")
    for key in ("vGPU", "ClipboardRedirection", "AudioInput", "VideoInput", "PrinterRedirection"):
        ET.SubElement(root, key).text = "Disable"
    ET.SubElement(root, "Networking").text = "Enable"
    folder = ET.SubElement(ET.SubElement(root, "MappedFolders"), "MappedFolder")
    ET.SubElement(folder, "HostFolder").text = host_dir
    ET.SubElement(folder, "SandboxFolder").text = r"C:\Publicador"
    ET.SubElement(folder, "ReadOnly").text = "true"
    ET.SubElement(ET.SubElement(root, "LogonCommand"), "Command").text = r"cmd.exe /d /c C:\Publicador\iniciar.cmd"
    return ET.tostring(root, encoding="unicode")


def child_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("PUBLICADOR_")}


def native_channel():
    channel = DIRECTORY / "conector-v1"
    if DIRECTORY.is_symlink() or channel.is_symlink():
        raise SandboxError("Confira a pasta privada do conector no disco D:.")
    return channel if channel.is_dir() else None


async def native_request(channel, action, session_id, folder="-", timeout=10):
    """Only fixed operations cross the local NTFS directory. Never pass a shell command."""
    nonce = uuid.uuid4().hex
    request = channel / (nonce + ".req")
    staging = channel / (nonce + ".tmp")
    reply = channel / (nonce + ".res")
    errors = {
        "busy": "Já existe uma Área Restrita aberta no servidor. Feche-a antes de iniciar o Publicador.",
        "list": "O conector não conseguiu listar as Áreas Restritas. Confira o wsb.exe.",
        "start": "O Windows não conseguiu iniciar a Área Restrita.",
        "connect": "O Windows não conseguiu conectar à Área Restrita.",
        "stop": "O Windows não confirmou o encerramento da Área Restrita.",
        "invalid": "O conector recusou o pedido. Confira a instalação do Publicador.",
    }
    try:
        with staging.open("x", encoding="ascii") as stream:
            stream.write(f"{action} {session_id} {folder}")
        staging.rename(request)
        async with asyncio.timeout(timeout):
            while True:
                try:
                    with reply.open(encoding="ascii") as stream:
                        status = stream.read(32).strip()
                    break
                except FileNotFoundError:
                    await asyncio.sleep(0.2)
        if status != "ok":
            raise SandboxError(errors.get(status, "Resposta inválida do conector do Windows."))
    except TimeoutError:
        raise SandboxError("O conector não respondeu. Confira a tarefa PublicadorConector e a sessão do Windows.") from None
    except (OSError, UnicodeError):
        raise SandboxError("Confira o acesso da API à pasta do conector em D:\\PublicadorSandbox.") from None
    finally:
        for path in (staging, request, reply):
            with suppress(OSError):
                path.unlink()


async def ensure_connector():
    channel = native_channel()
    if channel:
        await native_request(channel, "ping", "-", timeout=12)
        return
    host = os.getenv("PUBLICADOR_WINDOWS_HOST", "").strip()
    user = os.getenv("PUBLICADOR_WINDOWS_USER", "").strip()
    password = os.getenv("PUBLICADOR_WINDOWS_PASSWORD", "")
    if not any((host, user, password)):
        return  # Existing manual connector
    if not (re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host) and user and password
            and not any(c in password for c in "\r\n\0")):
        raise SandboxError("Confira a configuração de acesso ao Windows na API.")
    try:
        interop_env()
        return
    except SandboxError:
        pass

    # The password travels over a private pipe. Only start the pre-registered task.
    try:
        proc = await asyncio.create_subprocess_exec(
            "sshpass", "-d0", "ssh", "-nT", "-F", "/dev/null",
            "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
            "-o", "PreferredAuthentications=password", "-o", "NumberOfPasswordPrompts=1",
            "-l", user, host, "schtasks.exe /Run /TN PublicadorConector",
            env=child_env(), stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            await asyncio.wait_for(proc.communicate(password.encode() + b"\n"), 15)
        finally:
            if proc.returncode is None:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.wait()
    except (OSError, TimeoutError):
        raise SandboxError("Falha ao iniciar o conector. Confira SSH e sshpass no servidor.") from None
    if proc.returncode:
        raise SandboxError("Confira a chave do host SSH, a conta Windows e a tarefa PublicadorConector.")
    for _ in range(40):
        await asyncio.sleep(0.5)
        try:
            interop_env()
            return
        except SandboxError:
            pass
    raise SandboxError("O conector não respondeu. Confira a sessão Windows e o usuário do WSL.")


def interop_env():
    env = child_env()
    try:
        sock = (CONFIG / "interop").read_text().strip()
    except FileNotFoundError:
        sock = ""
    if not re.fullmatch(r"/run/WSL/\d+_interop", sock) or not Path(sock).is_socket():
        raise SandboxError("Conector indisponível. Confira a instalação de PublicadorConector e o acesso a D:\\PublicadorSandbox.")
    env["WSL_INTEROP"] = sock
    return env


async def run_windows(*args, wait=True):
    try:
        proc = await asyncio.create_subprocess_exec(
            str(SYSTEM32 / args[0]), *args[1:], cwd=SYSTEM32, env=interop_env(),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE if wait else asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise SandboxError("O Ubuntu não conseguiu iniciar o gerenciador do Windows Sandbox.") from exc
    if not wait:
        return proc
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 40)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode:
        raise SandboxError("Falha no wsb.exe. Confira a sessão do Windows e a Área Restrita.")
    return out.decode("utf-8", errors="replace")


async def wsb(*args, wait=True):
    return await run_windows("cmd.exe", "/d", "/c", "wsb.exe", *args, wait=wait)


async def close_socket(socket: WebSocket, *, code=1000):
    # The peer may have gone away between the last frame and the close handshake.
    if (socket.client_state is WebSocketState.DISCONNECTED
            or socket.application_state is WebSocketState.DISCONNECTED):
        return
    with suppress(WebSocketDisconnect, OSError, RuntimeError):
        await socket.close(code=code)


async def pair(first, second):
    tasks = [asyncio.create_task(first), asyncio.create_task(second)]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


class EdgeSandbox:
    def __init__(self):
        self.id = str(uuid.uuid4())
        self.secret = secrets.token_urlsafe(48)
        self.local_path = "/" + secrets.token_urlsafe(32)
        self.folder = None
        self.owned = False
        self.ready = asyncio.Event()
        self.done = asyncio.Event()
        self.agent = None
        self.client = None
        self.listener = None
        self.login_confirmed = False
        self.connect_process = None
        self.channel = None

    def prepare(self):
        url = edge_url()
        if not DIRECTORY.is_dir() or DIRECTORY.is_symlink():
            raise SandboxError("Confira a pasta no disco D: e o conector do servidor.")
        self.folder = Path(tempfile.mkdtemp(prefix="edge-", dir=DIRECTORY))
        shutil.copyfile(BASE / "Edge.cs", self.folder / "Edge.cs")
        (self.folder / "iniciar.cmd").write_text(
            (BASE / "iniciar.cmd").read_text(encoding="ascii"), encoding="ascii", newline="\r\n"
        )
        (self.folder / "sessao.txt").write_text(self.secret, encoding="ascii")
        (self.folder / "destino.txt").write_text(url, encoding="utf-8")
        host = "D:\\PublicadorSandbox\\" + self.folder.name
        (self.folder / "publicador.wsb").write_text(configuration(host), encoding="utf-8")
        return host

    async def launch(self):
        self.channel = native_channel()
        if not self.channel and GUID.search(await wsb("list")):
            raise SandboxError("Já existe uma Área Restrita aberta no servidor. Feche-a antes de iniciar o Publicador.")
        host = self.prepare()
        if not re.fullmatch(r"D:\\PublicadorSandbox\\edge-[a-z0-9_]+", host):
            raise SandboxError("Pasta de inicialização do Publicador inválida.")
        self.owned = True
        if self.channel:
            start = asyncio.create_task(native_request(
                self.channel, "start", self.id, self.folder.name, timeout=95
            ))
        else:
            command = (
                f"$xml = [IO.File]::ReadAllText('{host}\\publicador.wsb'); "
                f"& wsb.exe start --id {self.id} --config $xml; exit $LASTEXITCODE"
            )
            start = asyncio.create_task(run_windows(
                "WindowsPowerShell/v1.0/powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command
            ))
        try:
            await asyncio.shield(start)
        except asyncio.CancelledError:
            await asyncio.gather(start, return_exceptions=True)
            raise
        if not self.channel:
            self.connect_process = await wsb("connect", "--id", self.id, wait=False)
        await asyncio.wait_for(self.ready.wait(), 85)
        if self.done.is_set() or self.agent is None:
            raise SandboxError("O Edge perdeu a conexão com a API durante a abertura.")

    async def wait_for_login(self) -> str:
        # During manual login the guest accepts only a status query. No CDP relay yet.
        try:
            while not self.done.is_set() and self.agent:
                async with asyncio.timeout(20):
                    await self.agent.send_text("login-status")
                    status = await self.agent.receive_text()
                if status != "waiting":
                    if not re.fullmatch(r"https://(?:[a-z0-9-]+\.)*ecrie\.com\.br/Sistema/Autenticado/", status):
                        raise SandboxError("O Edge não confirmou o acesso ao eCrie.")
                    self.login_confirmed = True
                    return status
                await asyncio.sleep(1)
        except (WebSocketDisconnect, OSError, RuntimeError, KeyError):
            pass
        raise SandboxError("A comunicação com o Edge foi interrompida durante o login no servidor.")

    async def open_relay(self) -> str:
        if not self.login_confirmed or self.done.is_set() or not self.agent or self.listener:
            raise SandboxError("O Edge não está disponível para conectar à aba autenticada.")
        self.listener = await serve(self._local, "127.0.0.1", 0, max_size=64 * 1024 * 1024,
                                    compression=None, origins=[None], close_timeout=1)
        port = self.listener.sockets[0].getsockname()[1]
        return f"ws://127.0.0.1:{port}{self.local_path}"

    async def accept(self, socket: WebSocket):
        header = socket.headers.get("authorization", "")
        if (self.agent is not None or not self.owned or self.done.is_set() or socket.headers.get("origin")
                or not secrets.compare_digest(header.encode(), ("Bearer " + self.secret).encode())):
            await close_socket(socket, code=1008)
            return
        self.agent = socket
        try:
            await socket.accept()
            self.ready.set()
            await self.done.wait()
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            self.done.set()
            self.ready.set()
            await close_socket(socket)

    async def _local(self, client):
        if (self.client is not None or self.done.is_set() or not self.agent or
                not secrets.compare_digest(client.request.path.encode(), self.local_path.encode())):
            await client.close(1008)
            return
        self.client = client

        async def to_edge():
            async for data in client:
                await self.agent.send_text(data)

        async def from_edge():
            while True:
                data = await self.agent.receive_text()
                await client.send(data)

        try:
            await pair(to_edge(), from_edge())
        except (WebSocketDisconnect, ConnectionClosed, RuntimeError, OSError):
            pass
        finally:
            self.done.set()

    async def close(self):
        self.done.set()
        if self.listener:
            self.listener.close()
            await self.listener.wait_closed()
        if self.owned:
            try:
                if self.channel:
                    await native_request(self.channel, "stop", self.id, timeout=20)
                else:
                    await asyncio.wait_for(wsb("stop", "--id", self.id), 15)
            except (TimeoutError, OSError, SandboxError):
                print("[PUBLICADOR] Confira se a Área Restrita do Publicador foi encerrada.", flush=True)
            self.owned = False
        if self.connect_process and self.connect_process.returncode is None:
            try:
                await asyncio.wait_for(self.connect_process.wait(), 2)
            except TimeoutError:
                with suppress(ProcessLookupError):
                    self.connect_process.terminate()
        if self.folder:
            shutil.rmtree(self.folder, ignore_errors=True)
            self.folder = None
