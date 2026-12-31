from __future__ import annotations

import asyncio
import html
import io
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unicodedata
import urllib.request
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from pypdf import PdfReader
from docx import Document as WordDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.table import Table as WordTable
from docx.text.hyperlink import Hyperlink as WordHyperlink
from docx.text.paragraph import Paragraph as WordParagraph
from docx.text.run import Run as WordRun
from playwright.async_api import Error as PlaywrightError, Browser, BrowserContext, Page, Playwright, TimeoutError as PlaywrightTimeoutError, async_playwright

import publicador_sandbox as windows
from publicador_acesso import TeamPassword, TooManyAttempts
from publicador_video import HEIGHT, WIDTH, login_view, login_url


BASE_DIR = Path(__file__).resolve().parent
LOGIN_URL = "https://ecrie.com.br/Sistema/Default.aspx"
ECRIE_STATE_VALUE = "25"
ECRIE_CITY_VALUE = "saofrancisco"
LICITACAO_URL = "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx"
LISTAGEM_URL = "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Listagem.aspx"
ATTACHMENT_SELECT_ID = "cphConteudoPagina_ddlTipoLicitacaoAnexo"
ATTACHMENT_SELECT_NAME = "ctl00$cphConteudoPagina$ddlTipoLicitacaoAnexo"
ALLOWED_ORIGIN = "https://danihmorais.github.io"
MAX_PDF_BYTES = 40 * 1024 * 1024
MAX_DOCX_BYTES = 40 * 1024 * 1024
SESSION_IDLE_SECONDS = 30 * 60

app = FastAPI(title="Publicador de Editais", docs_url=None, redoc_url=None)


def _deployed_commit():
    # Capture at import so a subsequent checkout cannot change a running worker's version.
    if not (BASE_DIR.parent / ".git").exists():
        return None
    try:
        revision = subprocess.check_output(
            ["git", "rev-parse", "--verify", "HEAD"], cwd=BASE_DIR.parent,
            stderr=subprocess.DEVNULL, text=True, timeout=2,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None


DEPLOYED_COMMIT = _deployed_commit()


@app.middleware("http")
async def prevent_session_cache(request, call_next):
    response = await call_next(request)
    # Include HTTPException responses (especially cacheable 410 startup failures).
    response.headers["Cache-Control"] = "private, no-store"
    if DEPLOYED_COMMIT:
        response.headers["X-Publicador-Commit"] = DEPLOYED_COMMIT
    return response


class BrowserSession:
    def __init__(self) -> None:
        self.sandbox: windows.EdgeSandbox | None = None
        self.automatic = False
        self.challenge = False
        self.verification_number = 0
        self.refresh_verification = False
        self.turnstile_code = None
        self.starting = False
        self.startup_error: tuple[str, str] | None = None
        self.startup_task: asyncio.Task | None = None
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.xvfb: subprocess.Popen | None = None
        self.x11vnc: subprocess.Popen | None = None
        self.chromium_process: subprocess.Popen | None = None
        self.chromium_profile_dir: Path | None = None
        self.cdp_port: int | None = None
        self.display: str | None = None
        self.vnc_port: int | None = None
        self.token: str | None = None
        self.authenticated = False
        self.licitacao_id: str | None = None
        self.creation_pending = False
        self.attachment_pending = False
        self.status_message = "Aguardando autenticação."
        self.login_focus: dict[str, int | float | bool] | None = None
        self.last_activity = time.monotonic()
        self.lock = asyncio.Lock()
        self.cleanup_task: asyncio.Task | None = None

    def authorized(self, token: str | None) -> bool:
        return bool(self.token and token and token.isascii() and secrets.compare_digest(self.token, token))

    def touch(self) -> None:
        self.last_activity = time.monotonic()

    async def close(self) -> None:
        cleanup_task = self.cleanup_task
        self.cleanup_task = None
        if cleanup_task and cleanup_task is not asyncio.current_task():
            cleanup_task.cancel()

        self.authenticated = False
        self.token = None
        self.licitacao_id = None
        self.creation_pending = False
        self.attachment_pending = False
        self.login_focus = None

        startup, self.startup_task = self.startup_task, None
        if startup and startup is not asyncio.current_task():
            startup.cancel()
            await asyncio.gather(startup, return_exceptions=True)
        self.automatic = False
        self.challenge = False
        self.verification_number = 0
        self.refresh_verification = False
        self.turnstile_code = None
        self.starting = False
        self.startup_error = None
        if self.browser:
            try:
                await asyncio.wait_for(self.browser.close(), 5)
            except Exception:
                pass
        if self.playwright:
            try:
                await asyncio.wait_for(self.playwright.stop(), 5)
            except Exception:
                pass

        if self.sandbox:
            sandbox, self.sandbox = self.sandbox, None
            await sandbox.close()

        if self.chromium_process and self.chromium_process.poll() is None:
            try:
                os.killpg(self.chromium_process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            for _ in range(40):
                if self.chromium_process.poll() is not None:
                    break
                await asyncio.sleep(0.1)
            if self.chromium_process.poll() is None:
                try:
                    os.killpg(self.chromium_process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                await asyncio.sleep(0.1)

        for process in (self.x11vnc, self.xvfb):
            if process and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()

        if self.chromium_profile_dir:
            shutil.rmtree(self.chromium_profile_dir, ignore_errors=True)

        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.xvfb = None
        self.x11vnc = None
        self.chromium_process = None
        self.chromium_profile_dir = None
        self.cdp_port = None
        self.display = None
        self.vnc_port = None
        self.status_message = "Sessão encerrada."

    def _allocate_display(self) -> str:
        for number in range(101, 200):
            if not Path(f"/tmp/.X11-unix/X{number}").exists():
                return f":{number}"
        raise RuntimeError("Não há display X11 livre para abrir a janela remota.")

    @staticmethod
    def _allocate_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    async def _wait_for_process(self, process: subprocess.Popen, display: str | None = None) -> None:
        if display is None:
            if process.poll() is not None:
                raise RuntimeError("Falha ao iniciar o servidor VNC.")
            return
        for _ in range(60):
            if process.poll() is not None:
                raise RuntimeError("Falha ao iniciar a área gráfica do navegador remoto.")
            if display and Path(f"/tmp/.X11-unix/X{display.lstrip(':')}").exists():
                return
            await asyncio.sleep(0.15)
        raise RuntimeError("Tempo limite ao iniciar a área gráfica do navegador remoto.")

    @staticmethod
    def _find_chromium() -> str:
        configured = os.environ.get("PUBLICADOR_CHROMIUM_PATH", "").strip()
        if configured:
            candidate = Path(configured).expanduser()
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
            raise RuntimeError(
                "PUBLICADOR_CHROMIUM_PATH aponta para um executável inexistente ou sem permissão."
            )

        for name in (
            "chromium",
            "chromium-browser",
            "google-chrome",
            "google-chrome-stable",
        ):
            executable = shutil.which(name)
            if executable:
                return executable

        raise RuntimeError(
            "Não encontrei um Chromium ou Google Chrome instalado no Ubuntu. "
            "Instale um navegador do sistema ou configure PUBLICADOR_CHROMIUM_PATH."
        )

    @staticmethod
    def _build_chromium_command(
        executable: str,
        profile_dir: Path,
        cdp_port: int,
    ) -> list[str]:
        return [
            executable,
            f"--user-data-dir={profile_dir}",
            "--remote-debugging-address=127.0.0.1",
            f"--remote-debugging-port={cdp_port}",
            "--window-position=0,0",
            "--window-size=1440,900",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            LOGIN_URL,
        ]

    @staticmethod
    def _is_authenticated_url(url: str) -> bool:
        parsed = urlparse(url)
        hostname = (parsed.hostname or "").casefold()
        return (
            parsed.scheme == "https"
            and (hostname == "ecrie.com.br" or hostname.endswith(".ecrie.com.br"))
            and parsed.path.casefold().startswith("/sistema/autenticado/")
        )

    async def _read_cdp_targets(self) -> list[dict]:
        if not self.cdp_port:
            return []

        def read_targets() -> list[dict]:
            url = f"http://127.0.0.1:{self.cdp_port}/json/list"
            with urllib.request.urlopen(url, timeout=1.5) as response:
                payload = json.load(response)
            return payload if isinstance(payload, list) else []

        try:
            return await asyncio.to_thread(read_targets)
        except (OSError, ValueError, TimeoutError):
            return []

    async def _wait_for_chromium(self) -> None:
        for _ in range(80):
            if not self.chromium_process or self.chromium_process.poll() is not None:
                raise RuntimeError(
                    "O Chromium do sistema encerrou antes de abrir a página do eCrie. "
                    "Confira a instalação e os logs do serviço."
                )
            targets = await self._read_cdp_targets()
            if any(
                target.get("type") == "page"
                and (
                    (urlparse(target.get("url", "")).hostname or "").casefold() == "ecrie.com.br"
                    or (urlparse(target.get("url", "")).hostname or "").casefold().endswith(".ecrie.com.br")
                )
                for target in targets
            ):
                return
            await asyncio.sleep(0.25)
        raise RuntimeError(
            "O Chromium abriu, mas não disponibilizou a janela do eCrie pela interface local de depuração."
        )

    async def _connect_automation(self, endpoint=None) -> None:
        if self.page and not self.page.is_closed():
            return
        if not endpoint and not self.cdp_port:
            raise RuntimeError("A porta local do Chromium não está disponível.")

        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.connect_over_cdp(
                endpoint or f"http://127.0.0.1:{self.cdp_port}",
                timeout=15000,
            )
            if endpoint:
                self.playwright = playwright
                self.browser = browser
                for _ in range(50):
                    pages = [p for ctx in browser.contexts for p in ctx.pages if login_url(p.url)]
                    if pages:
                        self.page = pages[0]
                        self.context = self.page.context
                        self.page.set_default_timeout(20000)
                        await self.page.set_viewport_size({"width": WIDTH, "height": HEIGHT})
                        return
                    await asyncio.sleep(0.2)
                raise windows.SandboxError("O Edge abriu, mas a tela de acesso do eCrie não foi encontrada.")
            contexts = browser.contexts
            if not contexts:
                raise RuntimeError("O Chromium não apresentou um contexto de navegação.")

            context = contexts[0]
            pages = context.pages
            page = next(
                (candidate for candidate in pages if self._is_authenticated_url(candidate.url)),
                None,
            )
            if page is None:
                page = next(
                    (
                        candidate for candidate in pages
                        if (
                            (urlparse(candidate.url).hostname or "").casefold() == "ecrie.com.br"
                            or (urlparse(candidate.url).hostname or "").casefold().endswith(".ecrie.com.br")
                        )
                    ),
                    None,
                )
            if page is None:
                raise RuntimeError("A aba do eCrie não foi encontrada no Chromium.")

            page.set_default_timeout(20000)
            self.playwright = playwright
            self.browser = browser
            self.context = context
            self.page = page
        except BaseException:
            try:
                await playwright.stop()
            except Exception:
                pass
            raise

    async def _select_login_location(self) -> None:
        if not self.page or self.page.is_closed():
            raise RuntimeError("A aba do eCrie não está disponível para selecionar o município.")

        estado = self.page.locator("#ddlEstados")
        cidade = self.page.locator("#ddlCidades")
        await estado.wait_for(state="visible", timeout=30000)

        estado_atual = await estado.input_value()
        if estado_atual != ECRIE_STATE_VALUE:
            async with self.page.expect_navigation(
                wait_until="domcontentloaded",
                timeout=30000,
            ):
                await estado.select_option(value=ECRIE_STATE_VALUE)

        await self.page.wait_for_function(
            """() => {
                const select = document.querySelector("#ddlCidades");
                return select && Array.from(select.options).some(
                    option => option.value === "saofrancisco"
                );
            }""",
            timeout=30000,
        )

        cidade_atual = await cidade.input_value()
        if cidade_atual != ECRIE_CITY_VALUE:
            async with self.page.expect_navigation(
                wait_until="domcontentloaded",
                timeout=30000,
            ):
                await cidade.select_option(value=ECRIE_CITY_VALUE)

        usuario = self.page.locator(
            'input[id$="txtUsuario"], input[name$="txtUsuario"]'
        ).first
        senha = self.page.locator(
            'input[id$="txtPalavra"], input[name$="txtPalavra"]'
        ).first

        try:
            await usuario.wait_for(state="visible", timeout=30000)
            await senha.wait_for(state="visible", timeout=30000)
        except PlaywrightTimeoutError as exc:
            diagnostico = await self.page.evaluate("""() => ({
                estados: document.querySelector("#ddlEstados")?.value || "",
                cidades: document.querySelector("#ddlCidades")?.value || "",
                inputs: Array.from(document.querySelectorAll("input")).map(el => ({
                    type: el.type,
                    id: el.id,
                    name: el.name,
                    visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length)
                })),
                iframes: document.querySelectorAll("iframe").length
            })""")
            print(
                f"[PUBLICADOR] Login não apareceu após selecionar estado/cidade: {diagnostico}",
                flush=True,
            )
            raise RuntimeError(
                "São Paulo e São Francisco foram selecionados, mas os campos de login "
                "não apareceram. Consulte o diagnóstico nos logs do backend."
            ) from exc

        print(
            f"[PUBLICADOR] Localidade selecionada automaticamente: "
            f"São Paulo ({ECRIE_STATE_VALUE}) / São Francisco ({ECRIE_CITY_VALUE}).",
            flush=True,
        )

    def _turnstile_error(self, event):
        # Only keep the numeric Turnstile code. Never log page content or URLs.
        message = getattr(event, "text", None) or getattr(event, "message", "")
        match = re.search(r"\[Cloudflare Turnstile\]\s*Error:\s*([0-9]{6})\b", message, re.I)
        if match and self.turnstile_code != match[1]:
            self.turnstile_code = match[1]
            print(f"[PUBLICADOR] Turnstile retornou o código {match[1]}.", flush=True)

    def _verification_message(self):
        code = self.turnstile_code
        if not code:
            return "Conclua a verificação do Cloudflare na janela abaixo."
        if code == "200500":
            detail = "O Edge não carregou a verificação. Confira o acesso a challenges.cloudflare.com."
        elif code == "200100":
            detail = "Confira a data, a hora e o cache da rede do servidor."
        elif code in ("110600", "110620"):
            detail = "A verificação expirou. Recarregue a verificação."
        elif code in ("110100", "110110", "110200", "400020", "400021", "400070"):
            detail = "O responsável pelo eCrie precisa conferir a configuração do Turnstile."
        else:
            detail = "A verificação falhou. Se o erro persistir, abra o eCrie diretamente no navegador."
        return f"Cloudflare ({code}). {detail}"

    async def _wait_cloudflare(self, *, before_location=False):
        # The user may request a new login page, but only Turnstile can approve a challenge.
        began = time.monotonic()
        pending = False
        try:
            while True:
                if not login_url(self.page.url):
                    raise windows.SandboxError("A página de acesso do eCrie mudou.")
                try:
                    state = await self.page.evaluate("""before => {
                        if (before && document.querySelector('#ddlEstados')) return 'ready';
                        const response = document.querySelector('[name="cf-turnstile-response"]');
                        if (response?.value) return 'ready';
                        const widget = document.querySelector(
                            '.cf-turnstile, #challenge-running, #challenge-stage, #challenge-form, ' +
                            'iframe[src*="challenges.cloudflare.com"], iframe[title*="Cloudflare" i]');
                        if (widget || response || document.querySelector('[id^="cf-chl-widget-"]'))
                            return 'pending';
                        return document.readyState === 'complete' ? 'absent' : 'loading';
                    }""", before_location)
                except PlaywrightError:
                    if self.page.is_closed():
                        raise
                    state = "loading"
                if self.refresh_verification:
                    return False
                elapsed = time.monotonic() - began
                if state == "ready":
                    return True
                if state == "pending" or self.turnstile_code:
                    pending = True
                # An empty frame during a failed widget's reload is not approval.
                if state == "absent" and not pending and elapsed >= 2:
                    return True
                if pending and (elapsed >= 7 or self.turnstile_code):
                    if not self.challenge:
                        self.verification_number += 1
                        self.challenge = True
                    self.status_message = self._verification_message()
                await asyncio.sleep(0.4)
        finally:
            self.challenge = False
            self.status_message = "Conectando ao eCrie…"

    async def _prepare_verified_login(self):
        page = self.page
        page.on("console", self._turnstile_error)
        page.on("pageerror", self._turnstile_error)
        try:
            while True:
                if await self._wait_cloudflare(before_location=True):
                    self.turnstile_code = None
                    await self._select_login_location()
                    if await self._wait_cloudflare():
                        return
                # A fresh GET only on explicit request, before filling or submitting anything.
                self.refresh_verification = False
                self.turnstile_code = None
                self.status_message = "Reabrindo a verificação do eCrie…"
                await page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
        finally:
            page.remove_listener("console", self._turnstile_error)
            page.remove_listener("pageerror", self._turnstile_error)
            self.turnstile_code = None
            self.refresh_verification = False

    async def _automatic_login(self, user, password):
        try:
            async with asyncio.timeout(300):
                await self._prepare_verified_login()
                # Resolve and validate all controls in the same document, after video stops.
                button = await self.page.evaluate_handle("""([user, password, state, city]) => {
                    const field = id => document.querySelector('input[id$="' + id + '"],input[name$="' + id + '"]');
                    const login = field('txtUsuario'), secret = field('txtPalavra');
                    const form = login?.form;
                    if (location.origin !== 'https://ecrie.com.br' ||
                        !['/sistema/', '/sistema/default.aspx'].includes(location.pathname.toLowerCase()) ||
                        document.querySelector('#ddlEstados')?.value !== state ||
                        document.querySelector('#ddlCidades')?.value !== city ||
                        !form || form !== secret?.form || secret.type !== 'password' ||
                        form.method !== 'post' || new URL(form.action).origin !== location.origin)
                        throw Error('Unexpected login form');
                    const submit = [...form.querySelectorAll('button,input[type=submit],input[type=button],a')]
                        .find(el => el.getClientRects().length && !el.disabled &&
                            /^(acessar|entrar|login)$/i.test((el.value || el.textContent).trim()) &&
                            !el.hasAttribute('formaction'));
                    if (!submit) throw Error('Missing login button');
                    for (const [input, value] of [[login,user],[secret,password]]) {
                        input.value = value;
                        input.dispatchEvent(new Event('input', {bubbles:true}));
                        input.dispatchEvent(new Event('change', {bubbles:true}));
                    }
                    return submit;
                }""", [user, password, ECRIE_STATE_VALUE, ECRIE_CITY_VALUE])
                await button.as_element().click(timeout=10000)
                await self.page.wait_for_url(self._is_authenticated_url, timeout=25000,
                                             wait_until="domcontentloaded")
                self.status_message = "Acesso conectado ao eCrie."
        except TimeoutError:
            raise windows.SandboxError("Tempo esgotado na verificação do eCrie. Inicie outra sessão.") from None
        except (PlaywrightError, RuntimeError):
            raise windows.SandboxError("Acesso não confirmado. Confira o portal e as credenciais do eCrie na API.") from None

    async def _open_sandbox(self):
        try:
            user = os.getenv("PUBLICADOR_ECRIE_USER", "").strip()
            password = os.getenv("PUBLICADOR_ECRIE_PASSWORD", "")
            self.automatic = bool(user or password or os.getenv("PUBLICADOR_WINDOWS_USER"))
            if self.automatic and not (user and password):
                raise windows.SandboxError("Configure usuário e senha do eCrie na API.")
            async with asyncio.timeout(windows.LOGIN_TIMEOUT):
                await windows.ensure_connector()
                endpoint = await self.sandbox.launch()
                self.status_message = "Conectando ao Edge da Área Restrita…"
                await self._connect_automation(endpoint)
            if user:
                await self._automatic_login(user, password)
            else:
                self.status_message = "Selecionando São Paulo e São Francisco…"
                try:
                    await asyncio.wait_for(self._select_login_location(), 18)
                except (TimeoutError, PlaywrightTimeoutError, RuntimeError):
                    if not self.page or self.page.is_closed() or not login_url(self.page.url):
                        raise
                    self.status_message = "Confira o estado e o município e faça o login no eCrie."
                else:
                    self.status_message = "Faça o login e conclua a verificação no eCrie."
            self.touch()
            self.starting = False
            return
        except windows.SandboxError as exc:
            error = str(exc)
        except TimeoutError:
            error = "Tempo esgotado ao abrir o Edge. Confira o conector e o WebSocket da API."
        except Exception as exc:
            print(f"[PUBLICADOR] Falha na Área Restrita: {type(exc).__name__}", flush=True)
            error = "Não foi possível abrir a Área Restrita. Confira o conector no servidor."
        async with self.lock:
            if self.startup_task is asyncio.current_task() and self.token:
                token = self.token
                await self.close()
                self.startup_error = (token, error)

    async def start_login(self) -> str:
        await self.close()
        if windows.enabled():
            self.token = secrets.token_urlsafe(32)
            self.sandbox = windows.EdgeSandbox()
            self.starting = True
            self.status_message = "Iniciando o Windows Sandbox no servidor…"
            self.touch()
            self.startup_task = asyncio.create_task(self._open_sandbox())
            self.cleanup_task = asyncio.create_task(self._watch_idle(self.token))
            return self.token

        missing = [name for name in ("Xvfb", "x11vnc") if shutil.which(name) is None]
        if missing:
            raise RuntimeError(
                "O servidor ainda não tem os componentes de janela remota. "
                "Instale xvfb e x11vnc no Ubuntu e reinicie o backend."
            )

        chromium_executable = self._find_chromium()
        self.display = self._allocate_display()
        self.vnc_port = self._allocate_port()
        self.cdp_port = self._allocate_port()
        while self.cdp_port == self.vnc_port:
            self.cdp_port = self._allocate_port()
        self.chromium_profile_dir = Path(tempfile.mkdtemp(prefix="publicador-ecrie-"))
        self.token = secrets.token_urlsafe(32)

        self.xvfb = subprocess.Popen(
            [
                "Xvfb", self.display, "-screen", "0", "1440x900x24",
                "-nolisten", "tcp", "-ac",
            ],
            env=windows.child_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        await self._wait_for_process(self.xvfb, self.display)

        self.x11vnc = subprocess.Popen(
            [
                "x11vnc", "-display", self.display, "-localhost", "-nopw",
                "-forever", "-shared", "-rfbport", str(self.vnc_port), "-quiet",
            ],
            env=windows.child_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        await self._wait_for_process(self.x11vnc)
        await self._wait_for_tcp(self.vnc_port)

        browser_env = windows.child_env()
        browser_env["DISPLAY"] = self.display
        self.chromium_process = subprocess.Popen(
            self._build_chromium_command(
                chromium_executable,
                self.chromium_profile_dir,
                self.cdp_port,
            ),
            env=browser_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        await self._wait_for_chromium()
        await self._connect_automation()
        await self._select_login_location()
        self.login_focus = await self._measure_login_focus()
        print(
            "[PUBLICADOR] RECORTE_LOGIN "
            + json.dumps(self.login_focus or {}, ensure_ascii=False),
            flush=True,
        )

        self.status_message = "Aguardando autenticação no eCrie."
        self.authenticated = False
        self.licitacao_id = None
        self.creation_pending = False
        self.attachment_pending = False
        self.touch()
        self.cleanup_task = asyncio.create_task(self._watch_idle(self.token))
        return self.token

    async def _measure_login_focus(self) -> dict[str, int | float | bool] | None:
        if not self.page or self.page.is_closed():
            return None
        last_focus = None
        for _ in range(12):
            try:
                focus = await self.page.evaluate("""() => {
                    const visible = (element) => {
                        const rect = element.getBoundingClientRect();
                        const style = getComputedStyle(element);
                        return rect.width > 2 && rect.height > 2 &&
                            style.display !== "none" &&
                            style.visibility !== "hidden" &&
                            Number(style.opacity) !== 0;
                    };

                    const fields = Array.from(document.querySelectorAll(
                        'input[id$="txtUsuario"], input[name$="txtUsuario"], ' +
                        'input[id$="txtPalavra"], input[name$="txtPalavra"]'
                    )).filter(visible);
                    if (fields.length < 2) return null;

                    const challenges = Array.from(document.querySelectorAll(
                        'iframe, .cf-turnstile, .g-recaptcha, [data-sitekey], ' +
                        '[id*="captcha" i], [class*="captcha" i], [id*="turnstile" i]'
                    )).filter((element) => {
                        const identity = [
                            element.getAttribute("src") || "",
                            element.getAttribute("title") || "",
                            element.getAttribute("id") || "",
                            element.getAttribute("class") || "",
                            element.getAttribute("aria-label") || ""
                        ].join(" ").toLowerCase();
                        return visible(element) &&
                            /cloudflare|turnstile|recaptcha|re-captcha|captcha|cf-chl|challenge/.test(identity);
                    });

                    const submit = Array.from(document.querySelectorAll(
                        'input[type="submit"], button'
                    )).filter((element) => {
                        const label = (
                            element.value || element.textContent || ""
                        ).trim().toLowerCase();
                        return visible(element) &&
                            /acessar|entrar|login/.test(label);
                    }).slice(0, 1);

                    const branding = Array.from(document.querySelectorAll(
                        'img, svg, [role="img"], [class*="logo" i], [id*="logo" i], ' +
                        '[class*="brasao" i], [id*="brasao" i]'
                    )).filter((element) => {
                        const rect = element.getBoundingClientRect();
                        return visible(element) && rect.left < 620 && rect.top < 420;
                    });

                    const elements = Array.from(new Set([
                        ...branding,
                        ...fields,
                        ...challenges,
                        ...submit
                    ]));

                    const rects = elements.map((element) => element.getBoundingClientRect());
                    const top = Math.min(...rects.map((r) => r.top));
                    const bottom = Math.max(...rects.map((r) => r.bottom));

                    const loginInput = fields[0];
                    let whiteContainer = loginInput.parentElement;
                    while (whiteContainer && whiteContainer !== document.body) {
                        const rect = whiteContainer.getBoundingClientRect();
                        if (rect.width >= 380 && rect.width <= 600) {
                            break;
                        }
                        whiteContainer = whiteContainer.parentElement;
                    }
                    const whiteColumnRight = whiteContainer && whiteContainer !== document.body
                        ? Math.floor(whiteContainer.getBoundingClientRect().right) + 50
                        : 470;

                    const chromeBarHeight = window.outerHeight - window.innerHeight;
                    const offsetY = chromeBarHeight > 0 ? chromeBarHeight : 82;

                    const x = 0;
                    const y = Math.max(0, Math.floor(offsetY + top - 28));
                    const width = whiteColumnRight;

                    const extraBottomForCloudflare = challenges.length > 0 ? 45 : 135;
                    const targetBottom = offsetY + bottom + extraBottomForCloudflare;
                    const height = Math.max(1, Math.min(900 - y, Math.ceil(targetBottom - y)));

                    return {
                        x,
                        y,
                        width,
                        height,
                        has_challenge: challenges.length > 0,
                        has_branding: branding.length > 0,
                        field_count: fields.length,
                        challenge_count: challenges.length,
                        branding_count: branding.length
                    };
                }""")
            except Exception:
                return last_focus
            if focus:
                last_focus = focus
                if focus.get("has_challenge") and focus.get("has_branding"):
                    return focus
            await asyncio.sleep(0.5)
        return last_focus

    async def _watch_idle(self, session_token: str) -> None:
        try:
            while self.token == session_token:
                await asyncio.sleep(30)
                if time.monotonic() - self.last_activity <= SESSION_IDLE_SECONDS:
                    continue
                async with self.lock:
                    if self.token == session_token and time.monotonic() - self.last_activity > SESSION_IDLE_SECONDS:
                        await self.close()
                        return
        except asyncio.CancelledError:
            return

    @staticmethod
    async def _wait_for_tcp(port: int) -> None:
        for _ in range(60):
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.close()
                await writer.wait_closed()
                return
            except OSError:
                await asyncio.sleep(0.15)
        raise RuntimeError("O servidor de janela remota não iniciou.")

    async def refresh_authentication(self) -> bool:
        if self.sandbox:
            if self.starting or self.sandbox.done.is_set():
                return False
            if not self.page or self.page.is_closed() or not self.browser or not self.browser.is_connected():
                return False
            self.authenticated = self._is_authenticated_url(self.page.url)
            if self.authenticated:
                self.status_message = "Acesso conectado ao eCrie."
            return self.authenticated
        if self.page and self.page.is_closed():
            self.page = None
            self.context = None
            self.browser = None
            self.authenticated = False

        if not self.page:
            if not self.chromium_process or self.chromium_process.poll() is not None:
                self.authenticated = False
                self.status_message = (
                    "A sessão do eCrie foi encerrada. Inicie um novo acesso."
                )
                return False

            targets = await self._read_cdp_targets()
            authenticated_target = next(
                (
                    target for target in targets
                    if target.get("type") == "page"
                    and self._is_authenticated_url(target.get("url", ""))
                ),
                None,
            )
            if not authenticated_target:
                self.authenticated = False
                self.status_message = "Aguardando autenticação no eCrie."
                return False

            try:
                await self._connect_automation()
            except Exception as exc:
                self.authenticated = False
                self.status_message = "O acesso foi realizado, mas não foi possível concluir a conexão. Tente novamente ou contate o suporte."
                print(f"[PUBLICADOR] Falha ao conectar ao Chromium via CDP após login: {exc}", flush=True)
                return False

        if not self.page or self.page.is_closed():
            self.authenticated = False
            self.status_message = "O acesso ao eCrie foi encerrado. Inicie uma nova sessão."
            return False

        self.authenticated = self._is_authenticated_url(self.page.url)
        if self.authenticated:
            self.status_message = "Acesso conectado ao eCrie."
            self.touch()
        else:
            self.status_message = "Aguardando autenticação no eCrie."
        return self.authenticated



session = BrowserSession()
last_login_attempt = 0.0
team_password = TeamPassword()


class LicitacaoData(BaseModel):
    titulo: str = Field(min_length=1, max_length=250)
    objeto: str = Field(min_length=1, max_length=50000)
    numero: str = Field(min_length=2, max_length=3, pattern=r"^\d{2,3}$")
    processo: str = Field(default="", max_length=80)
    data: str
    hora: str = "08:00"
    data_sessao: str = ""
    hora_sessao: str = ""
    setor: str = Field(min_length=1, max_length=80)
    tipo: str = Field(min_length=1, max_length=80)
    status: str = Field(min_length=1, max_length=80)
    ano: str = Field(min_length=4, max_length=4)
    dotacao: str = Field(default="", max_length=1000)
    valor_estimado: str = Field(default="", max_length=80)


class AttachmentData(BaseModel):
    titulo_anexo: str = Field(min_length=1, max_length=250)
    observacao: str = Field(default="", max_length=2000)
    data_anexo: str
    hora_anexo: str = "08:00"


def _formatar_data(value: str) -> str:
    if not value:
        return ""
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(value, fmt).strftime("%d/%m/%Y")
        except ValueError:
            pass
    raise ValueError("Data inválida. Informe uma data válida.")


def _formatar_hora(value: str) -> str:
    hora = (value or "").strip()
    if not hora:
        return ""
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", hora):
        raise ValueError("Hora inválida. Informe o horário no formato 24 horas (HH:MM).")
    return hora


def _style_chain(style):
    while style is not None:
        yield style
        style = style.base_style


def _valor_estilo_word(run, paragraph, attribute: str):
    value = getattr(run, attribute, None)
    if value is not None:
        return value

    value = getattr(run.font, attribute, None)
    if value is not None:
        return value

    for style in _style_chain(run.style):
        value = getattr(style.font, attribute, None)
        if value is not None:
            return value

    for style in _style_chain(paragraph.style):
        value = getattr(style.font, attribute, None)
        if value is not None:
            return value

    return None


def _valor_formatacao_paragrafo(paragraph, attribute: str):
    value = getattr(paragraph.paragraph_format, attribute, None)
    if value is not None:
        return value

    for style in _style_chain(paragraph.style):
        value = getattr(style.paragraph_format, attribute, None)
        if value is not None:
            return value

    return None


def _formatar_run_word(run, paragraph) -> str:
    text = html.escape(run.text, quote=False)
    text = text.replace("\t", "&emsp;").replace("\n", "<br>")
    if not text:
        return ""

    tags = []
    if _valor_estilo_word(run, paragraph, "bold"):
        tags.append("strong")
    if _valor_estilo_word(run, paragraph, "italic"):
        tags.append("em")
    underline = _valor_estilo_word(run, paragraph, "underline")
    if underline not in (None, False):
        tags.append("u")
    if _valor_estilo_word(run, paragraph, "strike"):
        tags.append("s")
    if _valor_estilo_word(run, paragraph, "double_strike"):
        tags.append("s")
    if _valor_estilo_word(run, paragraph, "superscript"):
        tags.append("sup")
    elif _valor_estilo_word(run, paragraph, "subscript"):
        tags.append("sub")

    styles = []
    font_name = _valor_estilo_word(run, paragraph, "name")
    font_size = _valor_estilo_word(run, paragraph, "size")
    all_caps = _valor_estilo_word(run, paragraph, "all_caps")
    small_caps = _valor_estilo_word(run, paragraph, "small_caps")
    if font_name:
        styles.append("font-family:'" + html.escape(str(font_name), quote=True) + "'")
    if font_size:
        styles.append(f"font-size:{font_size.pt:g}pt")
    if all_caps:
        styles.append("text-transform:uppercase")
    if small_caps:
        styles.append("font-variant:small-caps")

    run_properties = run._r.rPr
    if run_properties is not None:
        character_spacing = run_properties.find(qn("w:spacing"))
        if character_spacing is not None:
            spacing_value = character_spacing.get(qn("w:val"))
            if spacing_value is not None:
                try:
                    styles.append(f"letter-spacing:{int(spacing_value) / 20:g}pt")
                except ValueError:
                    pass

    style_fonts = [run.font]
    style_fonts.extend(style.font for style in _style_chain(run.style))
    style_fonts.extend(style.font for style in _style_chain(paragraph.style))
    for font in style_fonts:
        try:
            rgb = font.color.rgb
        except Exception:
            rgb = None
        if rgb:
            styles.append(f"color:#{rgb}")
            break

    if styles:
        text = '<span style="' + ";".join(styles) + '">' + text + "</span>"
    for tag in reversed(tags):
        text = f"<{tag}>{text}</{tag}>"
    return text


def _formatar_hyperlink_word(hyperlink: WordHyperlink, paragraph) -> str:
    contents = "".join(
        _formatar_run_word(run, paragraph)
        for run in hyperlink.runs
    )
    target = (hyperlink.url or "").strip()
    if not target:
        return contents
    parsed = urlparse(target)
    if parsed.scheme.casefold() not in {"http", "https", "mailto"}:
        return contents
    return '<a href="' + html.escape(target, quote=True) + '">' + contents + "</a>"


def _formatar_paragrafo_word(paragraph) -> str:
    contents_parts = []
    for item in paragraph.iter_inner_content():
        if isinstance(item, WordRun):
            contents_parts.append(_formatar_run_word(item, paragraph))
        elif isinstance(item, WordHyperlink):
            contents_parts.append(_formatar_hyperlink_word(item, paragraph))
    contents = "".join(contents_parts)
    if not contents:
        contents = "&nbsp;"

    style_name = (paragraph.style.name or "").strip().casefold()
    heading = re.match(r"heading\s+([1-6])", style_name)
    if heading:
        tag = "h" + heading.group(1)
    elif style_name == "title":
        tag = "h1"
    elif style_name == "subtitle":
        tag = "h2"
    else:
        tag = "p"

    styles = []
    alignment = _valor_formatacao_paragrafo(paragraph, "alignment")
    if alignment == WD_ALIGN_PARAGRAPH.CENTER:
        styles.append("text-align:center")
    elif alignment == WD_ALIGN_PARAGRAPH.RIGHT:
        styles.append("text-align:right")
    elif alignment == WD_ALIGN_PARAGRAPH.JUSTIFY:
        styles.append("text-align:justify")
    elif alignment == WD_ALIGN_PARAGRAPH.LEFT:
        styles.append("text-align:left")

    for attribute, css_name in (
        ("left_indent", "margin-left"),
        ("right_indent", "margin-right"),
        ("first_line_indent", "text-indent"),
        ("space_before", "margin-top"),
        ("space_after", "margin-bottom"),
    ):
        value = _valor_formatacao_paragrafo(paragraph, attribute)
        if value is not None:
            styles.append(f"{css_name}:{value.pt:g}pt")
        elif attribute == "space_before":
            styles.append("margin-top:0pt")
        elif attribute == "space_after":
            styles.append("margin-bottom:0pt")

    line_spacing = _valor_formatacao_paragrafo(paragraph, "line_spacing")
    if isinstance(line_spacing, (int, float)):
        styles.append(f"line-height:{line_spacing:g}")
    elif line_spacing is not None:
        styles.append(f"line-height:{line_spacing.pt:g}pt")

    if _valor_formatacao_paragrafo(paragraph, "page_break_before"):
        styles.append("page-break-before:always")
    if _valor_formatacao_paragrafo(paragraph, "keep_together"):
        styles.append("page-break-inside:avoid")

    style_attribute = ' style="' + ";".join(styles) + '"' if styles else ""
    return f"<{tag}{style_attribute}>{contents}</{tag}>"


def _formatar_tabela_word(table: WordTable) -> str:
    rows = []
    for row in table.rows:
        cells = []
        seen_cells = set()
        for cell in row.cells:
            cell_identity = id(cell._tc)
            if cell_identity in seen_cells:
                continue
            seen_cells.add(cell_identity)
            content = "".join(
                _formatar_paragrafo_word(paragraph)
                for paragraph in cell.paragraphs
            )
            content += "".join(
                _formatar_tabela_word(nested_table)
                for nested_table in cell.tables
            )
            cells.append("<td>" + (content or "<p>&nbsp;</p>") + "</td>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return '<table style="border-collapse:collapse;width:100%" border="1"><tbody>' + "".join(rows) + "</tbody></table>"


def _formatar_conteudo_aviso(content: bytes) -> str:
    try:
        document = WordDocument(io.BytesIO(content))
        body = []
        for block in document.iter_inner_content():
            if isinstance(block, WordParagraph):
                body.append(_formatar_paragrafo_word(block))
            elif isinstance(block, WordTable):
                body.append(_formatar_tabela_word(block))
        formatted_body = "".join(body)
    except Exception as exc:
        raise ValueError(
            "Não foi possível ler o AVISO DE LICITAÇÃO. Envie um arquivo Word (.docx) válido e não corrompido."
        ) from exc

    visible_text = html.unescape(re.sub(r"<[^>]+>", "", formatted_body)).strip()
    if not visible_text:
        raise ValueError(
            "O AVISO DE LICITAÇÃO não contém texto editável. Preencha o documento Word e tente novamente."
        )
    return (
        '<p style="text-align:center;font-size:12pt;font-family:\'Times New Roman\'"><strong>CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL</strong></p>'
        + formatted_body
    )


def _normalizar_texto_modalidade(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    normalized = normalized.encode("ascii", "ignore").decode("ascii").casefold()
    return re.sub(r"[ \t]+", " ", normalized)


def _detectar_tipo_licitacao(text: str, require_reference: bool = False) -> str:
    normalized = _normalizar_texto_modalidade(text)
    candidates: list[tuple[int, int, str]] = []

    for match in re.finditer(
        r"\b(chamada\s+publica|concorrencia|dispensa|inexigibilidade|"
        r"leilao|pregao)\b",
        normalized,
    ):
        start, end = match.span()
        context = normalized[max(0, start - 55):min(len(normalized), end + 220)]
        term = match.group(1)
        detected = ""

        if term.startswith("chamada"):
            detected = "Chamada Pública"
        elif term == "concorrencia":
            if re.search(r"\bconcorrencia\b.{0,80}\bpresencial\b|\bpresencial\b.{0,80}\bconcorrencia\b", context):
                detected = "Concorrência Presencial"
            elif re.search(r"\bconcorrencia\b.{0,80}\beletronica\b|\beletronica\b.{0,80}\bconcorrencia\b", context):
                detected = "Concorrência Eletrônica"
        elif term == "dispensa":
            if re.search(r"\bdispensa\b.{0,80}\beletronica\b|\beletronica\b.{0,80}\bdispensa\b", context) or re.search(r"\bbll\b", context):
                detected = "Dispensa Eletrônica"
            else:
                detected = "Dispensa"
        elif term == "inexigibilidade":
            detected = "Inexigibilidade"
        elif term == "leilao":
            if re.search(r"\bleilao\b.{0,80}\bpresencial\b|\bpresencial\b.{0,80}\bleilao\b", context):
                detected = "Leilão Presencial"
            elif re.search(r"\bleilao\b.{0,80}\beletronico\b|\beletronico\b.{0,80}\bleilao\b", context):
                detected = "Leilão Eletrônico"
        elif term == "pregao":
            if re.search(r"\bpregao\b.{0,80}\bpresencial\b|\bpresencial\b.{0,80}\bpregao\b", context):
                detected = "Pregão Presencial"
            elif re.search(r"\bpregao\b.{0,80}\beletronico\b|\beletronico\b.{0,80}\bpregao\b", context):
                detected = "Pregão Eletrônico"

        if not detected:
            continue

        following = normalized[end:end + 160]
        number_match = re.search(
            r"\b(?:n[ºo.]?\s*)?\d{1,6}\s*/\s*\d{4}\b",
            following,
        )
        has_number = bool(
            number_match
            and "\n" not in following[:number_match.start()]
        )
        if not has_number:
            following_lines = following.splitlines()
            has_number = bool(
                len(following_lines) > 1
                and re.match(
                    r"\s*(?:n[ºo.]?\s*)?\d{1,6}\s*/\s*\d{4}\b",
                    following_lines[1],
                )
            )
        before = normalized[max(0, start - 55):start]
        has_modality_label = bool(re.search(r"\bmodalidade\s*[:\-]?\s*$", before))
        score = (3 if has_number else 0) + (5 if has_modality_label else 0)
        candidates.append((-score, start, detected))

    if not candidates:
        return ""

    best_candidate = min(candidates)
    if require_reference and best_candidate[0] == 0:
        return ""
    return best_candidate[2]


def extrair_campos_pdf(
    text: str,
    filename: str,
    first_page_text: str | None = None,
) -> dict[str, str]:
    compact = re.sub(r"\n{3,}", "\n\n", text.replace("\r", "\n"))
    first_page = re.sub(
        r"\n{3,}",
        "\n\n",
        (first_page_text if first_page_text is not None else text).replace("\r", "\n"),
    )

    def last(pattern: str, source: str = compact) -> str:
        matches = list(re.finditer(pattern, source, flags=re.IGNORECASE | re.MULTILINE))
        return matches[-1].group(1).strip(" \t\r\n:.-") if matches else ""

    def normalize_number(value: str) -> str:
        return re.sub(r"\s*/\s*", "/", value)

    object_match = re.search(
        r"(?:^|\n)\s*(?:\d+(?:\.\d+)*\s*[.\-)]?\s*)?OBJETO"
        r"(?:\s+DA\s+CONTRATA[CÇ][ÃA]O)?\b\s*[:\-]?\s*(.*?)"
        r"(?=\s*VALOR\s+ESTIMADO\s+TOTAL\s+DA\s+CONTRATA[CÇ][ÃA]O\b)",
        first_page,
        flags=re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    objeto = (
        re.sub(r"\s+", " ", object_match.group(1)).strip()
        if object_match
        else ""
    )

    processo_com_ano = normalize_number(last(
        r"(?:PROCESSO\s+ADMINISTRATIVO|PROCESSO)\s*[:\-]?\s*"
        r"(?:N[º°O.]?\s*)?[:\-]?\s*(?<!\d)(\d{1,6}\s*/\s*\d{4})(?!\d)"
    ))
    modalidade_pattern = (
        r"(?:PREG[ÃA]O|DISPENSA|CONCORR[ÊE]NCIA|LEIL[ÃA]O|"
        r"CHAMADA\s+P[ÚU]BLICA|INEXIGIBILIDADE|MODALIDADE)"
        r"[^\n]{0,100}?(?:N[º°O.]?\s*)?[:\-]?\s*(?<!\d)(\d{2,3}\s*/\s*\d{4})(?!\d)"
    )
    numero_com_ano = normalize_number(last(modalidade_pattern))
    processo = processo_com_ano
    numero = numero_com_ano.split("/", 1)[0] if numero_com_ano else ""
    tipo = _detectar_tipo_licitacao(first_page, require_reference=True) or _detectar_tipo_licitacao(compact)

    valor = last(
        r"VALOR\s+(?:TOTAL\s+)?ESTIMADO(?:\s+TOTAL)?"
        r"(?:\s+DA\s+CONTRATA[CÇ][ÃA]O)?\s*[:\-]?\s*"
        r"(R?\$?\s*[\d.]+,\d{2})",
        first_page,
    )

    session_match = re.search(
        r"SESS[ÃA]O\s+P[ÚU]BLICA\s*:\s*A\s+PARTIR\s+DAS\s+"
        r"(\d{1,2})\s*H\s*(\d{2})\s*MIN\s+DO\s+DIA\s+"
        r"(\d{2}/\d{2}/\d{4})",
        compact,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    data_sessao = ""
    hora_sessao = ""
    if session_match:
        try:
            hora = int(session_match.group(1))
            minuto = int(session_match.group(2))
            data = datetime.strptime(session_match.group(3), "%d/%m/%Y")
            if 0 <= hora <= 23 and 0 <= minuto <= 59:
                data_sessao = data.strftime("%Y-%m-%d")
                hora_sessao = f"{hora:02d}:{minuto:02d}"
        except ValueError:
            pass

    tipo_titulo = "Dispensa" if tipo == "Dispensa Eletrônica" else tipo
    titulo = (
        f"Processo Administrativo nº {processo_com_ano or 'XX/XXXX'} - "
        f"{tipo_titulo or 'XX'} nº {numero_com_ano or 'XX/XXXX'}"
    )
    return {
        "titulo": titulo[:250],
        "objeto": objeto,
        "numero": numero,
        "processo": processo,
        "tipo": tipo,
        "data_sessao": data_sessao,
        "hora_sessao": hora_sessao,
        "valor_estimado": valor,
    }


async def _authorized_page(token: str | None) -> Page:
    if not session.authorized(token):
        raise HTTPException(status_code=401, detail="Sessão do Publicador inválida ou expirada.")
    if time.monotonic() - session.last_activity > SESSION_IDLE_SECONDS:
        await session.close()
        raise HTTPException(status_code=401, detail="Sessão encerrada por inatividade. Inicie outra sessão.")
    if not await session.refresh_authentication():
        raise HTTPException(status_code=401, detail="A sessão do eCrie ainda não está autenticada.")
    if not session.page:
        raise HTTPException(status_code=401, detail="Inicie a autenticação no eCrie.")
    session.touch()
    return session.page


def _session_header(x_publicador_token: str | None = Header(default=None)) -> str | None:
    return x_publicador_token


async def _options(page: Page, field_name: str) -> list[dict[str, str | bool]]:
    select = page.locator(f'select[name="{field_name}"]')
    if await select.count() == 0:
        return []
    return await select.locator("option").evaluate_all(
        "(els) => els.map((el) => ({value: el.value, label: (el.textContent || '').trim(), selected: el.selected})).filter((x) => x.value && x.label)"
    )


def _url_gerenciar(licitacao_id: str) -> str:
    identifier = str(licitacao_id).strip()
    if not identifier.isdigit():
        raise ValueError("O identificador da licitação deve conter somente números.")
    return f"{LICITACAO_URL}?id={identifier}"


def _valor_tipo_anexo_edital(options: list[dict[str, str | bool]]) -> str:
    for option in options:
        label = str(option.get("label") or "").strip().casefold()
        value = str(option.get("value") or "").strip()
        if label == "edital" and value:
            return value
    raise ValueError("O tipo de documento exato “Edital” não foi disponibilizado pelo eCrie.")


async def _options_anexo(page: Page) -> list[dict[str, str | bool]]:
    return await page.evaluate(
        """({fieldId, fieldName}) => {
            const byId = document.getElementById(fieldId);
            const select = byId && byId.tagName === "SELECT" && byId.name === fieldName
                ? byId
                : Array.from(document.querySelectorAll("select")).find(
                    (element) => element.name === fieldName
                );
            if (!select) return [];
            return Array.from(select.options)
                .map((option) => ({
                    value: String(option.value || "").trim(),
                    label: String(option.textContent || "").trim(),
                    selected: Boolean(option.selected)
                }))
                .filter((option) => option.value && option.label);
        }""",
        {"fieldId": ATTACHMENT_SELECT_ID, "fieldName": ATTACHMENT_SELECT_NAME},
    )


async def _abrir_painel_anexo(page: Page) -> None:
    current_path = urlparse(page.url).path.casefold()
    async with page.expect_response(
        lambda response: (
            response.request.method.upper() == "POST"
            and urlparse(response.url).path.casefold() == current_path
        ),
        timeout=20000,
    ) as response_info:
        result = await page.evaluate(
            r"""() => {
                const link = document.getElementById("cphConteudoPagina_lnkDivAnexo");
                if (!link) {
                    return {triggered: false, reason: "link_lnkDivAnexo_nao_encontrado"};
                }

                const href = link.getAttribute("href") || "";
                const match = href.match(
                    /__doPostBack\(['"]([^'"]+)['"]\s*,\s*['"]([^'"]*)['"]\)/
                );
                if (!match) {
                    return {
                        triggered: false,
                        reason: "href_sem_postback",
                        href,
                        hidden: !link.getClientRects().length
                    };
                }
                if (match[1] !== "ctl00$cphConteudoPagina$lnkDivAnexo") {
                    return {
                        triggered: false,
                        reason: "target_postback_inesperado",
                        target: match[1],
                        href
                    };
                }
                const form = link.closest("form") || document.forms[0];
                if (!form) {
                    return {
                        triggered: false,
                        reason: "formulario_nao_encontrado",
                        target: match[1],
                        href
                    };
                }

                const eventTarget = form.querySelector('input[name="__EVENTTARGET"]');
                const eventArgument = form.querySelector('input[name="__EVENTARGUMENT"]');
                if (!eventTarget || !eventArgument) {
                    return {
                        triggered: false,
                        reason: "campos_eventtarget_eventargument_nao_encontrados",
                        target: match[1],
                        href,
                        has_event_target: Boolean(eventTarget),
                        has_event_argument: Boolean(eventArgument)
                    };
                }

                eventTarget.value = match[1];
                eventArgument.value = match[2];
                const asyncPostback = form.querySelector('input[name="__ASYNCPOST"]');
                if (asyncPostback) asyncPostback.remove();

                window.setTimeout(() => {
                    HTMLFormElement.prototype.submit.call(form);
                }, 0);

                return {
                    triggered: true,
                    target: match[1],
                    argument: match[2],
                    href,
                    form_action: form.getAttribute("action") || location.href,
                    hidden: !link.getClientRects().length,
                    submitted_as_full_postback: true
                };
            }"""
        )
        if not result or not result.get("triggered"):
            raise RuntimeError(
                "Não foi possível acionar o postback de anexos do eCrie: "
                + json.dumps(result or {}, ensure_ascii=False)
            )

    response = await response_info.value
    await response.finished()
    print(
        "[PUBLICADOR] Postback de anexos enviado pelo formulário HTML "
        + json.dumps(
            {
                "target": result.get("target"),
                "hidden_link": result.get("hidden"),
                "status": response.status,
                "url": response.url,
                "content_type": response.headers.get("content-type", ""),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )


async def _carregar_opcoes_anexo(
    page: Page,
    licitacao_id: str,
) -> list[dict[str, str | bool]]:
    manage_url = _url_gerenciar(licitacao_id)
    select_args = {
        "fieldId": ATTACHMENT_SELECT_ID,
        "fieldName": ATTACHMENT_SELECT_NAME,
    }

    try:
        await page.goto(manage_url, wait_until="domcontentloaded", timeout=30000)
        try:
            await page.wait_for_load_state("load", timeout=10000)
        except PlaywrightTimeoutError:
            pass

        current = urlparse(page.url)
        if (
            (current.hostname or "").casefold() != "ecrie.com.br"
            or current.path.casefold().rstrip("/") != urlparse(LICITACAO_URL).path.casefold().rstrip("/")
        ):
            raise RuntimeError(
                f"O eCrie redirecionou a página de gerenciamento para {page.url}."
            )

        options = await _options_anexo(page)
        postback_triggered = False
        if not options:
            await _abrir_painel_anexo(page)
            postback_triggered = True
            await page.wait_for_function(
                """({fieldId, fieldName}) => {
                    const byId = document.getElementById(fieldId);
                    const select = byId && byId.tagName === "SELECT" && byId.name === fieldName
                        ? byId
                        : Array.from(document.querySelectorAll("select")).find(
                            (element) => element.name === fieldName
                        );
                    return select && Array.from(select.options).some((option) =>
                        String(option.value || "").trim() &&
                        String(option.textContent || "").trim()
                    );
                }""",
                arg=select_args,
                timeout=25000,
            )
            options = await _options_anexo(page)

        if not options:
            raise RuntimeError(
                "O select #cphConteudoPagina_ddlTipoLicitacaoAnexo foi encontrado, "
                "mas não apresentou opções com value e texto."
            )

        print(
            "[PUBLICADOR] OPCOES_ANEXO "
            + json.dumps(
                {
                    "licitacao_id": licitacao_id,
                    "requested_url": manage_url,
                    "final_url": page.url,
                    "page_title": await page.title(),
                    "select_id": ATTACHMENT_SELECT_ID,
                    "select_name": ATTACHMENT_SELECT_NAME,
                    "postback_triggered": postback_triggered,
                    "options_count": len(options),
                    "options": options,
                },
                ensure_ascii=False,
                default=str,
            ),
            flush=True,
        )
        return options
    except Exception as exc:
        diagnostic = {
            "licitacao_id": licitacao_id,
            "requested_url": manage_url,
            "final_url": page.url if page and not page.is_closed() else None,
            "select_id": ATTACHMENT_SELECT_ID,
            "select_name": ATTACHMENT_SELECT_NAME,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        if page and not page.is_closed():
            try:
                diagnostic["page_title"] = await page.title()
                diagnostic["target_select"] = await page.evaluate(
                    """({fieldId, fieldName}) => {
                        const byId = document.getElementById(fieldId);
                        const select = byId && byId.tagName === "SELECT" && byId.name === fieldName
                            ? byId
                            : Array.from(document.querySelectorAll("select")).find(
                                (element) => element.name === fieldName
                            );
                        return select ? {
                            id: select.id || "",
                            name: select.name || "",
                            option_count: select.options.length,
                            options: Array.from(select.options).slice(0, 30).map((option) => ({
                                value: option.value,
                                label: (option.textContent || "").trim()
                            }))
                        } : null;
                    }""",
                    select_args,
                )
                diagnostic["selects"] = await page.locator("select").evaluate_all(
                    """(elements) => elements.map((element) => ({
                        id: element.id || "",
                        name: element.name || "",
                        option_count: element.options.length
                    }))"""
                )
                diagnostic["body_excerpt"] = (await page.locator("body").inner_text())[:2500]
            except Exception:
                pass
        print(
            "[PUBLICADOR] ERRO_OPCOES_ANEXO "
            + json.dumps(diagnostic, ensure_ascii=False, default=str),
            flush=True,
        )
        return []


async def _fill_rich_text(page: Page, field_name: str, value: str) -> None:
    locator = page.locator(f'textarea[name="{field_name}"]')
    await locator.wait_for(state="attached", timeout=20000)

    for _ in range(80):
        editor_type = await page.evaluate(
            """async ({ fieldName, content }) => {
                const textarea = Array.from(document.querySelectorAll("textarea"))
                    .find((element) => element.name === fieldName);
                if (!textarea) return "missing";

                const editorId = textarea.id;
                const tiny = window.tinymce?.get?.(editorId) ||
                    Array.from(window.tinymce?.editors || [])
                        .find((editor) => editor.targetElm === textarea);
                if (tiny && !tiny.removed) {
                    tiny.setContent(content);
                    tiny.save();
                    tiny.fire("change");
                    return "tinymce";
                }

                const ckeditor = Object.values(window.CKEDITOR?.instances || {})
                    .find((editor) =>
                        editor.name === editorId ||
                        editor.element?.$ === textarea ||
                        editor.element?.$?.id === editorId
                    );
                if (ckeditor) {
                    await new Promise((resolve) => {
                        ckeditor.setData(content, () => {
                            ckeditor.updateElement();
                            ckeditor.fire("change");
                            resolve();
                        });
                    });
                    return "ckeditor";
                }

                if (window.jQuery?.fn?.summernote) {
                    const wrapped = window.jQuery(textarea);
                    if (wrapped.next(".note-editor").length || wrapped.data("summernote")) {
                        wrapped.summernote("code", content);
                        textarea.value = content;
                        return "summernote";
                    }
                }

                const iframe = document.getElementById(editorId + "_ifr") ||
                    textarea.parentElement?.querySelector("iframe") ||
                    textarea.parentElement?.parentElement?.querySelector("iframe");
                const iframeBody = iframe?.contentDocument?.body;
                if (iframeBody &&
                    (iframeBody.isContentEditable || iframeBody.getAttribute("contenteditable") === "true")) {
                    iframeBody.innerHTML = content;
                    iframeBody.dispatchEvent(new InputEvent("input", {
                        bubbles: true,
                        inputType: "insertText"
                    }));
                    textarea.value = content;
                    textarea.dispatchEvent(new Event("change", { bubbles: true }));
                    return "iframe";
                }

                const wrapper = textarea.closest(".mce-tinymce, .cke, .note-editor") ||
                    textarea.parentElement?.parentElement ||
                    textarea.parentElement;
                const editable = wrapper?.querySelector('[contenteditable="true"]');
                if (editable) {
                    editable.innerHTML = content;
                    editable.dispatchEvent(new InputEvent("input", {
                        bubbles: true,
                        inputType: "insertText"
                    }));
                    textarea.value = content;
                    textarea.dispatchEvent(new Event("change", { bubbles: true }));
                    return "contenteditable";
                }

                const style = window.getComputedStyle(textarea);
                if (textarea.getClientRects().length && style.display !== "none" &&
                    style.visibility !== "hidden" && !textarea.disabled) {
                    return "textarea";
                }
                return "pending";
            }""",
            {"fieldName": field_name, "content": value},
        )

        if editor_type == "missing":
            raise ValueError(f"O campo de conteúdo {field_name} não foi encontrado no eCrie.")
        if editor_type == "textarea":
            await locator.fill(value)
            return
        if editor_type in {"tinymce", "ckeditor", "summernote", "iframe", "contenteditable"}:
            return
        await page.wait_for_timeout(250)

    raise ValueError(
        "O editor visual do campo de conteúdo não foi inicializado ou não ficou disponível no eCrie."
    )


async def _fill(page: Page, field_name: str, value: str) -> None:
    if value == "":
        return
    if field_name.endswith("txtConteudo"):
        await _fill_rich_text(page, field_name, value)
        return
    locator = page.locator(f'[name="{field_name}"]')
    if await locator.count():
        await locator.first.fill(value)


async def _select(page: Page, field_name: str, value: str, required: bool = False) -> None:
    locator = page.locator(f'select[name="{field_name}"]')
    if await locator.count() == 0:
        if required:
            raise ValueError(f"O campo {field_name} não foi encontrado no formulário do eCrie.")
        return
    if not value:
        if required:
            raise ValueError(f"Selecione uma opção para {field_name}.")
        return
    try:
        await locator.first.select_option(value=value)
    except Exception as exc:
        raise ValueError(
            f"A opção selecionada para {field_name} não existe mais no eCrie. Atualize as opções."
        ) from exc


async def _submit(page: Page, button_name: str) -> dict[str, object]:
    button = page.locator(f'[name="{button_name}"]')
    if await button.count() == 0:
        raise ValueError(f"O botão {button_name} não foi encontrado no eCrie.")

    current_path = urlparse(page.url).path.casefold()
    click_completed = False
    response = None
    response_timeout = False
    dialog_messages: list[dict[str, str]] = []

    async def capture_dialog(dialog) -> None:
        dialog_messages.append({
            "type": str(dialog.type),
            "message": str(dialog.message),
        })
        try:
            await dialog.accept()
        except Exception:
            pass

    page.on("dialog", capture_dialog)
    try:
        try:
            async with page.expect_response(
                lambda item: (
                    item.request.method == "POST"
                    and urlparse(item.url).path.casefold() == current_path
                ),
                timeout=25000,
            ) as response_info:
                await button.first.click(timeout=20000)
                click_completed = True
            response = await response_info.value
            await response.finished()
        except PlaywrightTimeoutError:
            if not click_completed:
                raise
            response_timeout = True
    finally:
        page.remove_listener("dialog", capture_dialog)

    await page.wait_for_timeout(1200)

    response_text = ""
    if response:
        try:
            response_text = await response.text()
        except Exception:
            response_text = ""

    page_text = ""
    page_title = ""
    try:
        page_text = await page.locator("body").inner_text(timeout=3000)
    except Exception:
        pass
    try:
        page_title = await page.title()
    except Exception:
        pass

    def excerpt(value: str) -> str:
        value = re.sub(
            r"(?is)<(script|style)\b[^>]*>.*?</\1>",
            " ",
            value,
        )
        value = re.sub(r"<[^>]+>", " ", value)
        return re.sub(r"\s+", " ", html.unescape(value)).strip()[:1600]

    details = {
        "button": button_name,
        "dialogs": dialog_messages,
        "save_confirmed": _confirmacao_gravacao(page_text) or any(
            _confirmacao_gravacao(item.get("message", ""))
            for item in dialog_messages
        ),
        "response_received": response is not None,
        "response_timeout": response_timeout,
        "http_status": response.status if response else None,
        "response_url": response.url if response else None,
        "content_type": response.headers.get("content-type") if response else None,
        "redirect_location": response.headers.get("location") if response else None,
        "final_url": page.url,
        "page_title": page_title,
        "response_excerpt": excerpt(response_text),
        "page_excerpt": excerpt(page_text),
    }
    print(
        "[PUBLICADOR] Diagnóstico da resposta de envio ao eCrie: "
        + json.dumps(details, ensure_ascii=False),
        flush=True,
    )
    return details


def _confirmacao_gravacao(text: str) -> bool:
    normalized = _normalizar_texto_modalidade(text)
    return "dados gravados com sucesso" in normalized


def _avaliar_resultado_anexo(
    filename: str,
    page_text: str,
    submission_details: dict[str, object] | None = None,
) -> dict[str, bool]:
    details = submission_details or {}
    normalized_text = _normalizar_texto_modalidade(page_text)
    normalized_filename = _normalizar_texto_modalidade(filename).strip()
    filename_seen = bool(normalized_filename and normalized_filename in normalized_text)
    dialog_messages = details.get("dialogs") or []
    dialog_save_confirmed = any(
        _confirmacao_gravacao(str(item.get("message") or ""))
        for item in dialog_messages
        if isinstance(item, dict)
    )
    save_confirmed = (
        bool(details.get("save_confirmed"))
        or _confirmacao_gravacao(page_text)
        or dialog_save_confirmed
    )
    success_hint = any(
        phrase in normalized_text
        for phrase in (
            "arquivo incluido",
            "arquivo anexado",
            "anexo incluido",
            "anexo cadastrado",
            "anexo gravado",
            "documento cadastrado",
            "edital cadastrado",
            "dados gravados com sucesso",
        )
    )
    return {
        "confirmed": filename_seen or save_confirmed or success_hint,
        "filename_seen": filename_seen,
        "save_confirmed": save_confirmed,
        "success_hint": success_hint,
    }


def _id_por_titulo_em_linhas(rows: list[dict[str, str]], titulo: str) -> str | None:
    expected = _normalizar_texto_modalidade(titulo).strip()
    if len(expected) < 4:
        return None

    candidates = []
    for row in rows:
        row_title = _normalizar_texto_modalidade(row.get("title", "")).strip()
        row_text = _normalizar_texto_modalidade(row.get("rowText", "")).strip()
        if expected not in row_title and expected not in row_text:
            continue
        candidate_id = str(row.get("id") or "").strip()
        if candidate_id.isdigit():
            candidates.append(int(candidate_id))

    return str(max(candidates)) if candidates else None


async def _pesquisar_lista_licitacoes(
    page: Page,
    titulo: str,
    tentativa: int = 1,
) -> dict[str, object]:
    before_url = page.url
    try:
        await page.goto(LISTAGEM_URL, wait_until="domcontentloaded")
        await page.wait_for_timeout(700)
        page_title = await page.title()
        current = urlparse(page.url)
        opened = (
            (current.hostname or "").casefold() == "ecrie.com.br"
            and current.path.casefold().endswith("/licitacoes/listagem.aspx")
        )
        if not opened:
            result = {
                "tentativa": tentativa,
                "requested_url": LISTAGEM_URL,
                "before_url": before_url,
                "after_url": page.url,
                "page_title": page_title,
                "opened": False,
                "searched": False,
                "reason": "redirecionamento_ou_falha_ao_abrir_listagem",
                "body_excerpt": (await page.locator("body").inner_text())[:2500],
            }
            print(
                "[PUBLICADOR] CONSULTA_LISTAGEM "
                + json.dumps(result, ensure_ascii=False, default=str),
                flush=True,
            )
            return result

        fields = await page.locator('input:not([type="hidden"]), textarea').evaluate_all(
            """(els) => els.map((el, index) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                const labels = Array.from(el.labels || []).map(label =>
                    (label.innerText || label.textContent || "").trim()
                );
                const container = el.closest(
                    "tr, .form-group, .form-field, .row, fieldset, .input-group"
                );
                return {
                    index,
                    tag: el.tagName.toLowerCase(),
                    type: el.type || "",
                    id: el.id || "",
                    name: el.name || "",
                    placeholder: el.getAttribute("placeholder") || "",
                    title: el.getAttribute("title") || "",
                    ariaLabel: el.getAttribute("aria-label") || "",
                    labels,
                    context: (container?.innerText || "").trim().slice(0, 180),
                    visible: rect.width > 0 && rect.height > 0 &&
                        style.display !== "none" && style.visibility !== "hidden",
                    disabled: !!el.disabled,
                    readOnly: !!el.readOnly
                };
            })"""
        )

        candidates = []
        for field in fields:
            if not field.get("visible") or field.get("disabled") or field.get("readOnly"):
                continue
            if field.get("type", "").casefold() in {
                "password", "hidden", "checkbox", "radio", "file", "submit", "button"
            }:
                continue
            direct = " ".join(
                [
                    field.get("id", ""),
                    field.get("name", ""),
                    field.get("placeholder", ""),
                    field.get("title", ""),
                    field.get("ariaLabel", ""),
                    " ".join(field.get("labels") or []),
                ]
            )
            normalized_direct = _normalizar_texto_modalidade(direct)
            normalized_context = _normalizar_texto_modalidade(field.get("context", ""))
            score = 0
            if "titulo" in normalized_direct:
                score += 150
            elif "titulo" in normalized_context and re.search(
                r"pesquis|buscar|consulta|filtro|titulo", normalized_direct
            ):
                score += 70
            if "id" in normalized_direct and "titulo" not in normalized_direct:
                score -= 80
            if re.search(r"pesquis|buscar|consulta|filtro", normalized_direct):
                score += 15
            if "licitacao" in normalized_direct:
                score += 10
            if field.get("type", "").casefold() == "search":
                score += 10
            if score > 0:
                candidates.append((score, field))

        if not candidates:
            result = {
                "tentativa": tentativa,
                "requested_url": LISTAGEM_URL,
                "before_url": before_url,
                "after_url": page.url,
                "page_title": page_title,
                "opened": True,
                "searched": False,
                "reason": "campo_de_pesquisa_por_titulo_nao_encontrado",
                "fields": fields[:50],
                "body_excerpt": (await page.locator("body").inner_text())[:3500],
            }
            print(
                "[PUBLICADOR] CONSULTA_LISTAGEM "
                + json.dumps(result, ensure_ascii=False, default=str),
                flush=True,
            )
            return result

        _, selected = max(candidates, key=lambda item: item[0])
        field_locator = page.locator('input:not([type="hidden"]), textarea').nth(
            int(selected["index"])
        )
        await field_locator.fill(titulo)

        button_selector = (
            'input[type="submit"], input[type="button"], button, [role="button"], a'
        )
        buttons = await page.locator(button_selector).evaluate_all(
            """(els) => els.map((el, index) => {
                const rect = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                return {
                    index,
                    text: (el.innerText || el.textContent || el.value || "").trim(),
                    id: el.id || "",
                    name: el.name || "",
                    title: el.getAttribute("title") || "",
                    ariaLabel: el.getAttribute("aria-label") || "",
                    visible: rect.width > 0 && rect.height > 0 &&
                        style.display !== "none" && style.visibility !== "hidden"
                };
            })"""
        )
        search_buttons = []
        for button in buttons:
            if not button.get("visible"):
                continue
            label = _normalizar_texto_modalidade(
                " ".join(
                    (
                        button.get("text", ""),
                        button.get("id", ""),
                        button.get("name", ""),
                        button.get("title", ""),
                        button.get("ariaLabel", ""),
                    )
                )
            )
            if re.search(
                r"pesquis|buscar|consultar|filtrar|localizar|procurar", label
            ):
                search_buttons.append(button)

        if search_buttons:
            selected_button = search_buttons[0]
            await page.locator(button_selector).nth(
                int(selected_button["index"])
            ).click(timeout=10000)
            action = {"type": "click", "button": selected_button}
        else:
            await field_locator.press("Enter")
            action = {"type": "enter"}

        try:
            await page.wait_for_load_state("domcontentloaded", timeout=5000)
        except PlaywrightTimeoutError:
            pass
        await page.wait_for_timeout(1300)

        rows = await page.locator("tr, [role='row']").evaluate_all(
            """(elements) => {
                const normalize = (value) => (value || "")
                    .normalize("NFD")
                    .replace(/[\\u0300-\\u036f]/g, "")
                    .toLowerCase()
                    .replace(/\\s+/g, " ")
                    .trim();
                const output = [];
                for (const row of elements) {
                    const cells = Array.from(row.querySelectorAll(
                        ":scope > td, :scope > th, :scope > [role='gridcell'], :scope > [role='columnheader']"
                    ));
                    if (!cells.length) continue;
                    const table = row.closest("table");
                    const tableRows = table ? Array.from(table.querySelectorAll("tr")) : [];
                    const headerRow = tableRows.find(candidate =>
                        Array.from(candidate.querySelectorAll(":scope > th")).length > 0
                    ) || tableRows.find(candidate => {
                        const value = normalize(candidate.innerText);
                        return value.includes("titulo") &&
                            /(^|\\s)(id|codigo|identificador)(\\s|$)/.test(value);
                    });
                    const headers = headerRow
                        ? Array.from(headerRow.querySelectorAll(":scope > th, :scope > td"))
                            .map(cell => normalize(cell.innerText))
                        : [];
                    const titleIndex = headers.findIndex(header =>
                        header.includes("titulo") || header.includes("nome da licitacao")
                    );
                    const idIndex = headers.findIndex(header =>
                        /^(id|codigo|identificador)$/.test(header) ||
                        header.includes("codigo da licitacao") ||
                        header.includes("id da licitacao") ||
                        header.includes("id licitacao")
                    );
                    const rowText = (row.innerText || "").trim();
                    const cellTexts = cells.map(cell =>
                        (cell.innerText || cell.textContent || "").trim()
                    );
                    const title = titleIndex >= 0 && cellTexts[titleIndex]
                        ? cellTexts[titleIndex]
                        : rowText;
                    let id = "";
                    let idSource = "";
                    const directId = row.getAttribute("data-licitacao-id") ||
                        row.getAttribute("data-id") ||
                        row.querySelector("[data-licitacao-id]")?.getAttribute("data-licitacao-id") ||
                        row.querySelector("[data-id]")?.getAttribute("data-id") || "";
                    if (/^\\d+$/.test(directId)) {
                        id = directId;
                        idSource = "data_attribute";
                    }
                    if (!id && idIndex >= 0 && /^\\d+$/.test(cellTexts[idIndex] || "")) {
                        id = cellTexts[idIndex];
                        idSource = "id_column";
                    }
                    if (!id) {
                        const hidden = Array.from(row.querySelectorAll('input[type="hidden"]'))
                            .find(element =>
                                /licit|(^|[_$])id([_$]|$)/i.test((element.name || "") + " " + (element.id || "")) &&
                                /^\\d+$/.test(element.value || "")
                            );
                        if (hidden) {
                            id = hidden.value;
                            idSource = "hidden_identifier_field";
                        }
                    }
                    const links = Array.from(row.querySelectorAll("a[href]")).map(anchor => {
                        let href = anchor.getAttribute("href") || "";
                        try {
                            const url = new URL(anchor.href, location.href);
                            for (const [key, value] of url.searchParams.entries()) {
                                if (/^(id|idlicitacao|licitacaoid|id_licitacao)$/i.test(key) &&
                                    /^\\d+$/.test(value) && !id) {
                                    id = value;
                                    idSource = "link_query:" + key;
                                }
                            }
                            href = url.pathname + url.search;
                        } catch {}
                        return {
                            text: (anchor.innerText || anchor.textContent || "").trim(),
                            href,
                            onclick: anchor.getAttribute("onclick") || ""
                        };
                    });
                    const actions = [
                        row.getAttribute("onclick") || "",
                        ...Array.from(row.querySelectorAll("[onclick]"))
                            .map(element => element.getAttribute("onclick") || "")
                    ].join(" ");
                    if (!id) {
                        const match = actions.match(
                            /(?:idlicitacao|licitacaoid|id_licitacao|\\bid)\\D{0,16}(\\d+)/i
                        );
                        if (match) {
                            id = match[1];
                            idSource = "row_action";
                        }
                    }
                    if (!id && /^\\d+$/.test(cellTexts[0] || "")) {
                        id = cellTexts[0];
                        idSource = "first_cell_fallback";
                    }
                    output.push({
                        title,
                        rowText,
                        id,
                        idSource,
                        headers,
                        cells: cellTexts,
                        rowOnclick: row.getAttribute("onclick") || "",
                        actionHandlers: actions,
                        links
                    });
                }
                return output;
            }"""
        )
        result_tables = await page.locator("table").evaluate_all(
            """(tables) => tables.slice(0, 10).map(table => {
                const rows = Array.from(table.querySelectorAll("tr"));
                const header = rows.find(row =>
                    Array.from(row.querySelectorAll(":scope > th")).length > 0
                ) || rows[0];
                return {
                    headers: Array.from(header?.querySelectorAll(":scope > th, :scope > td") || [])
                        .map(cell => (cell.innerText || cell.textContent || "").trim()),
                    rows: rows.slice(header ? 1 : 0, 31).map(row =>
                        (row.innerText || "").trim().slice(0, 500)
                    )
                };
            })"""
        )
        body_text = await page.locator("body").inner_text()
        matched_id = _id_por_titulo_em_linhas(rows, titulo)
        matched_rows = [
            row for row in rows
            if _normalizar_texto_modalidade(titulo).strip()
            in _normalizar_texto_modalidade(row.get("title", "") + " " + row.get("rowText", "")).strip()
        ]
        result = {
            "tentativa": tentativa,
            "requested_url": LISTAGEM_URL,
            "before_url": before_url,
            "after_url": page.url,
            "page_title": page_title,
            "opened": True,
            "searched": True,
            "search_title": titulo,
            "selected_field": selected,
            "available_fields": fields[:50],
            "search_action": action,
            "available_buttons": buttons[:60],
            "result_row_count": len(rows),
            "result_rows": rows[:100],
            "matched_rows": matched_rows[:20],
            "matched_id": matched_id,
            "result_tables": result_tables,
            "body_excerpt": body_text[:5000],
        }
        print(
            "[PUBLICADOR] CONSULTA_LISTAGEM "
            + json.dumps(result, ensure_ascii=False, default=str),
            flush=True,
        )
        return result
    except Exception as exc:
        diagnostic = {
            "tentativa": tentativa,
            "requested_url": LISTAGEM_URL,
            "before_url": before_url,
            "after_url": page.url if page and not page.is_closed() else None,
            "search_title": titulo,
            "error_type": type(exc).__name__,
            "error": str(exc),
        }
        print(
            "[PUBLICADOR] ERRO_CONSULTA_LISTAGEM "
            + json.dumps(diagnostic, ensure_ascii=False, default=str),
            flush=True,
        )
        raise


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "publicador-editais", "sandbox": windows.enabled(),
            "commit": DEPLOYED_COMMIT}


@app.post("/api/iniciar")
async def iniciar(origin: str | None = Header(default=None), x_publicador_acesso: str | None = Header(default=None)):
    global last_login_attempt
    if origin != ALLOWED_ORIGIN:
        raise HTTPException(status_code=403, detail="Acesso permitido somente pela interface oficial do Publicador.")
    if windows.enabled():
        key = os.environ.get("PUBLICADOR_SANDBOX_KEY", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{24,256}", key):
            raise HTTPException(status_code=503, detail="A chave da Área Restrita precisa ser configurada no servidor.")
        access = x_publicador_acesso or ""
        if not access:
            raise HTTPException(status_code=401, detail="Informe a senha da equipe ou a chave do Publicador.")
        if not secrets.compare_digest(key.encode(), access.encode()):
            try:
                valid = await team_password.verify(access)
            except TooManyAttempts:
                raise HTTPException(
                    status_code=429,
                    detail="Aguarde um minuto para tentar a senha novamente ou use a chave do Publicador.",
                    headers={"Retry-After": "60"},
                ) from None
            if not valid:
                raise HTTPException(status_code=401, detail="Senha ou chave do Publicador inválida.")
    async with session.lock:
        now = time.monotonic()
        if session.token and now - session.last_activity <= SESSION_IDLE_SECONDS:
            raise HTTPException(status_code=409, detail="O Publicador está em uso. Aguarde o encerramento da sessão atual.")
        if now - last_login_attempt < 30:
            raise HTTPException(status_code=429, detail="Aguarde alguns segundos antes de iniciar outra sessão.")
        last_login_attempt = now
        try:
            token = await session.start_login()
            return {
                "token": token,
                "message": session.status_message,
                "viewer": "sandbox" if session.sandbox else "remote",
                "focus": session.login_focus,
            }
        except Exception as exc:
            await session.close()
            print(f"[PUBLICADOR] Falha ao iniciar: {type(exc).__name__}", flush=True)
            raise HTTPException(status_code=502, detail="Não foi possível iniciar o acesso ao eCrie.") from exc


@app.get("/api/status")
async def status(x_publicador_token: str | None = Header(default=None)):
    async with session.lock:
        if session.startup_error and secrets.compare_digest(
            session.startup_error[0].encode(), (x_publicador_token or "").encode()
        ):
            message = session.startup_error[1]
            session.startup_error = None
            raise HTTPException(status_code=410, detail=message)
        if not session.authorized(x_publicador_token):
            raise HTTPException(status_code=401, detail="Sessão do Publicador inválida ou expirada.")
        if time.monotonic() - session.last_activity > SESSION_IDLE_SECONDS:
            await session.close()
            raise HTTPException(status_code=401, detail="Sessão encerrada por inatividade.")
        was_authenticated = session.authenticated
        authenticated = await session.refresh_authentication()
        if session.sandbox and not session.starting and not authenticated:
            if (session.sandbox.done.is_set() or was_authenticated
                    or not session.page or session.page.is_closed() or not session.browser
                    or not session.browser.is_connected() or not login_url(session.page.url)):
                message = "A sessão do Edge foi encerrada ou expirou. Inicie outro acesso."
                await session.close()
                raise HTTPException(status_code=410, detail=message)
        return {
            "authenticated": authenticated,
            "starting": session.starting,
            "challenge": session.challenge,
            "verification_number": session.verification_number if session.challenge else 0,
            "verification_error": session.turnstile_code if session.challenge else None,
            "show_viewer": session.challenge or (not session.automatic and not session.starting and not authenticated),
            "message": session.status_message,
            "licitacao_id": session.licitacao_id,
        }


@app.websocket("/api/sandbox/edge")
async def edge_agent(websocket: WebSocket):
    sandbox = session.sandbox
    if sandbox is None:
        await windows.close_socket(websocket, code=1008)
        return
    await sandbox.accept(websocket)


@app.websocket("/api/sandbox/login")
async def edge_login(websocket: WebSocket):
    await login_view(websocket, session, ALLOWED_ORIGIN)


@app.get("/api/foco-login")
async def foco_login(x_publicador_token: str | None = Header(default=None)):
    if not session.authorized(x_publicador_token):
        raise HTTPException(status_code=401, detail="Sessão do Publicador inválida ou expirada.")
    async with session.lock:
        if session.sandbox or not session.authorized(x_publicador_token):
            raise HTTPException(status_code=403, detail="Enquadramento indisponível.")
        focus = await session._measure_login_focus()
        if focus:
            session.login_focus = focus
            session.touch()
        return {"focus": focus}


@app.websocket("/api/remote/{token}")
async def remote_view(websocket: WebSocket, token: str):
    origin = websocket.headers.get("origin")
    if origin != ALLOWED_ORIGIN or not session.authorized(token) or not session.vnc_port:
        await windows.close_socket(websocket, code=1008)
        return
    await websocket.accept()
    session.touch()
    reader = None
    writer = None
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", session.vnc_port)

        async def browser_to_vnc():
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    return
                data = message.get("bytes")
                if data:
                    session.touch()
                    writer.write(data)
                    await writer.drain()

        async def vnc_to_browser():
            while True:
                data = await reader.read(65536)
                if not data:
                    return
                await websocket.send_bytes(data)

        tasks = {
            asyncio.create_task(browser_to_vnc()),
            asyncio.create_task(vnc_to_browser()),
        }
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in done:
            if not task.cancelled():
                task.result()
    except (WebSocketDisconnect, ConnectionError, OSError, RuntimeError):
        pass
    finally:
        if writer:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
        await windows.close_socket(websocket)


@app.post("/api/analisar-pdf")
async def analisar_pdf(
    file: UploadFile = File(...),
    x_publicador_token: str | None = Header(default=None),
):
    if not session.authorized(x_publicador_token):
        raise HTTPException(status_code=401, detail="Sessão do Publicador inválida ou expirada.")
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Selecione um arquivo PDF.")
    content = await file.read()
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="O PDF excede o limite de 40 MB.")
    try:
        reader = PdfReader(io.BytesIO(content))
        page_texts = [page.extract_text() or "" for page in reader.pages]
        text = "\n".join(page_texts)
        first_page_text = page_texts[0] if page_texts else ""
        result = extrair_campos_pdf(
            text,
            file.filename or "edital.pdf",
            first_page_text=first_page_text,
        )
        result["paginas_lidas"] = str(len(reader.pages))
        result["tem_texto"] = str(bool(text.strip())).lower()
        session.touch()
        return result
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail="Não foi possível ler o PDF. Verifique se ele não está protegido por senha ou corrompido.",
        ) from exc


@app.get("/api/opcoes")
async def opcoes(x_publicador_token: str | None = Header(default=None)):
    async with session.lock:
        page = await _authorized_page(x_publicador_token)
        await page.goto(LICITACAO_URL, wait_until="domcontentloaded")
        if not await session.refresh_authentication():
            raise HTTPException(status_code=401, detail="A sessão expirou. Entre novamente.")
        prefix = "ctl00$cphConteudoPagina$"
        fields = {
            "setor": prefix + "ddlSetor",
            "tipo": prefix + "ddlTipo",
            "status": prefix + "ddlStatus2",
            "ano": prefix + "ddlAno",
        }
        return {key: await _options(page, name) for key, name in fields.items()}


@app.post("/api/cadastrar")
async def cadastrar(
    metadata_json: str = Form(...),
    aviso: UploadFile = File(...),
    x_publicador_token: str | None = Header(default=None),
):
    async with session.lock:
        page = await _authorized_page(x_publicador_token)
        if session.licitacao_id:
            raise HTTPException(
                status_code=409,
                detail=f"A licitação {session.licitacao_id} já foi cadastrada nesta sessão. Anexe o PDF sem cadastrar novamente.",
            )
        if session.creation_pending:
            raise HTTPException(
                status_code=409,
                detail="O cadastro anterior foi enviado, mas o identificador não foi confirmado. Confira o navegador antes de tentar novamente.",
            )
        try:
            if not (aviso.filename or "").lower().endswith(".docx"):
                raise HTTPException(status_code=400, detail="Selecione o AVISO DE LICITAÇÃO em Word (.docx).")
            aviso_content = await aviso.read()
            if len(aviso_content) > MAX_DOCX_BYTES:
                raise HTTPException(status_code=413, detail="O arquivo Word do AVISO DE LICITAÇÃO excede o limite de 40 MB.")
            try:
                conteudo_aviso = _formatar_conteudo_aviso(aviso_content)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc

            data = LicitacaoData.model_validate_json(metadata_json)
            publication_date = _formatar_data(data.data)
            publication_hour = _formatar_hora(data.hora)
            session_date = _formatar_data(data.data_sessao) if data.data_sessao else ""
            session_hour = _formatar_hora(data.hora_sessao)
            await page.goto(LICITACAO_URL, wait_until="domcontentloaded")
            if not await session.refresh_authentication():
                raise HTTPException(status_code=401, detail="A sessão expirou. Entre novamente.")

            prefix = "ctl00$cphConteudoPagina$"
            await _fill(page, prefix + "txtData", publication_date)
            await _fill(page, prefix + "txtHora", publication_hour)
            await _fill(page, prefix + "txtDataSessao", session_date)
            await _fill(page, prefix + "txtHoraSessao", session_hour)
            await _fill(page, prefix + "txtTitulo", data.titulo)
            await _fill(page, prefix + "txtObjeto", data.objeto)
            await _fill(page, prefix + "txtNumero", data.numero)
            await _fill(page, prefix + "txtProcesso", data.processo)
            await _fill(page, prefix + "txtDotacaoOrcamentaria", data.dotacao)
            await _fill(page, prefix + "txtValorEstimado", data.valor_estimado)
            await _fill(page, prefix + "txtConteudo", conteudo_aviso)
            await _select(page, prefix + "ddlSetor", data.setor, required=True)
            await _select(page, prefix + "ddlTipo", data.tipo, required=True)
            await _select(page, prefix + "ddlStatus2", data.status, required=True)
            await _select(page, prefix + "ddlAno", data.ano, required=True)
            await _select(page, prefix + "ddlPrioridadePesquisa", "N")
            session.creation_pending = True
            await _submit(page, prefix + "btnAcao")
            confirmation_text = await page.locator("body").inner_text()
            if not _confirmacao_gravacao(confirmation_text):
                session.status_message = (
                    "O formulário foi enviado, mas a confirmação de gravação do eCrie não foi identificada. "
                    "O sistema não repetirá o cadastro automaticamente. Confira a resposta do portal e os logs."
                )
                print(
                    "[PUBLICADOR] CADASTRO_SEM_CONFIRMACAO "
                    + json.dumps(
                        {
                            "url": page.url,
                            "titulo": data.titulo,
                            "body_excerpt": confirmation_text[:3500],
                        },
                        ensure_ascii=False,
                    ),
                    flush=True,
                )
                return {
                    "status": "pending_id",
                    "message": session.status_message,
                    "licitacao_id": None,
                    "attachment_options": [],
                }

            licitacao_id = None
            for tentativa in range(1, 5):
                try:
                    consulta = await _pesquisar_lista_licitacoes(
                        page,
                        data.titulo,
                        tentativa=tentativa,
                    )
                    candidate_id = consulta.get("matched_id")
                    if candidate_id and str(candidate_id).isdigit():
                        licitacao_id = str(candidate_id)
                        break
                except Exception:
                    pass
                if tentativa < 4:
                    await page.wait_for_timeout(1200)

            if not licitacao_id:
                session.status_message = (
                    "O eCrie confirmou a gravação do cadastro, mas o identificador ainda não pôde "
                    "ser localizado automaticamente. O registro não será enviado novamente. "
                    "Confira a listagem de licitações antes de qualquer nova tentativa."
                )
                return {
                    "status": "pending_id",
                    "message": session.status_message,
                    "licitacao_id": None,
                    "attachment_options": [],
                }

            session.licitacao_id = licitacao_id
            session.creation_pending = False
            manage_url = _url_gerenciar(licitacao_id)
            return {
                "status": "created",
                "licitacao_id": licitacao_id,
                "gerenciar_url": manage_url,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Falha ao cadastrar a licitação: {exc}") from exc


@app.post("/api/opcoes-anexo")
async def recarregar_opcoes_anexo(
    x_publicador_token: str | None = Header(default=None),
):
    async with session.lock:
        page = await _authorized_page(x_publicador_token)
        if not session.licitacao_id:
            raise HTTPException(
                status_code=409,
                detail="Não há uma licitação cadastrada nesta sessão para carregar os anexos.",
            )

        licitacao_id = session.licitacao_id
        manage_url = _url_gerenciar(licitacao_id)
        options = await _carregar_opcoes_anexo(page, licitacao_id)
        return {
            "status": "options_loaded" if options else "options_pending",
            "licitacao_id": licitacao_id,
            "gerenciar_url": manage_url,
            "attachment_options": options,
            "message": (
                ""
                if options
                else (
                    f"A licitação {licitacao_id} permanece cadastrada, mas o eCrie ainda não "
                    "carregou as opções de anexo. Abra o gerenciamento pelo link e tente novamente."
                )
            ),
        }


@app.post("/api/anexar")
async def anexar(
    metadata_json: str = Form(...),
    file: UploadFile = File(...),
    x_publicador_token: str | None = Header(default=None),
):
    async with session.lock:
        page = await _authorized_page(x_publicador_token)
        if not session.licitacao_id:
            raise HTTPException(status_code=409, detail="Cadastre a licitação antes de anexar o PDF.")
        if session.attachment_pending:
            raise HTTPException(
                status_code=409,
                detail="O envio anterior do PDF foi submetido, mas precisa ser conferido na janela do eCrie antes de qualquer nova tentativa.",
            )
        if not (file.filename or "").lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Selecione um arquivo PDF.")
        content = await file.read()
        if len(content) > MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail="O PDF excede o limite de 40 MB.")
        attachment_stage = "validar_metadados"
        try:
            attachment = AttachmentData.model_validate_json(metadata_json)
            attachment_date = _formatar_data(attachment.data_anexo)
            attachment_hour = _formatar_hora(attachment.hora_anexo)
            attachment_stage = "abrir_painel_anexo"
            await page.goto(
                f"{LICITACAO_URL}?id={session.licitacao_id}",
                wait_until="domcontentloaded",
            )
            await _abrir_painel_anexo(page)
            await page.wait_for_function(
                """({fieldId, fieldName}) => {
                    const byId = document.getElementById(fieldId);
                    const select = byId && byId.tagName === "SELECT" && byId.name === fieldName
                        ? byId
                        : Array.from(document.querySelectorAll("select")).find(
                            (element) => element.name === fieldName
                        );
                    return select && select.options.length > 1;
                }""",
                arg={
                    "fieldId": ATTACHMENT_SELECT_ID,
                    "fieldName": ATTACHMENT_SELECT_NAME,
                },
                timeout=25000,
            )
            attachment_options = await _options_anexo(page)
            edital_value = _valor_tipo_anexo_edital(attachment_options)
            prefix = "ctl00$cphConteudoPagina$"
            await _fill(page, prefix + "txtDataAnexo", attachment_date)
            await _fill(page, prefix + "txtHoraAnexo", attachment_hour)
            await _fill(page, prefix + "txtTituloAnexo", attachment.titulo_anexo)
            await _fill(page, prefix + "txtObservacaoAnexo", attachment.observacao)
            await _select(page, prefix + "ddlTipoLicitacaoAnexo", edital_value, required=True)
            visible = page.locator(f'input[name="{prefix}chkVisivelAnexo"]')
            if await visible.count() and not await visible.is_checked():
                await visible.check()
            file_input = page.locator(f'input[name="{prefix}fupArquivo"]')
            if await file_input.count() == 0:
                raise ValueError("O campo de arquivo não foi encontrado no formulário do eCrie.")
            await file_input.set_input_files({
                "name": file.filename or "edital.pdf",
                "mimeType": "application/pdf",
                "buffer": content,
            })

            form_state = await page.evaluate(
                """({prefix}) => {
                    const field = (suffix) => document.querySelector(
                        '[name="' + prefix + suffix + '"]'
                    );
                    const type = field("ddlTipoLicitacaoAnexo");
                    const selectedType = type?.selectedOptions?.[0];
                    const upload = field("fupArquivo");
                    const file = upload?.files?.[0];
                    return {
                        title: field("txtTituloAnexo")?.value || "",
                        date: field("txtDataAnexo")?.value || "",
                        time: field("txtHoraAnexo")?.value || "",
                        document_type_value: type?.value || "",
                        document_type_label: selectedType?.textContent?.trim() || "",
                        visible: Boolean(field("chkVisivelAnexo")?.checked),
                        file_input_present: Boolean(upload),
                        file_name: file?.name || "",
                        file_size_bytes: file?.size || 0,
                        file_mime_type: file?.type || ""
                    };
                }""",
                {"prefix": prefix},
            )
            print(
                "[PUBLICADOR] PREPARACAO_INSERCAO_EDITAL "
                + json.dumps(
                    {
                        "licitacao_id": session.licitacao_id,
                        "filename": file.filename,
                        "file_size_bytes": len(content),
                        "form": form_state,
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )

            session.attachment_pending = True
            attachment_stage = "enviar_formulario_anexo"
            submission_details = await _submit(page, prefix + "btnAcaoAnexo")
            attachment_stage = "verificar_resposta_e_lista"
            try:
                body_text = await page.locator("body").inner_text(timeout=5000)
            except Exception:
                body_text = ""
            verification = _avaliar_resultado_anexo(
                file.filename or "edital.pdf",
                body_text,
                submission_details,
            )
            try:
                page_diagnostics = await page.evaluate(
                """({filename}) => {
                    const normalize = (value) => String(value || "")
                        .normalize("NFD")
                        .replace(/[\\u0300-\\u036f]/g, "")
                        .toLocaleLowerCase("pt-BR");
                    const target = normalize(filename);
                    const body = document.body?.innerText || "";
                    const matches = (value) => target && normalize(value).includes(target);
                    const rows = Array.from(document.querySelectorAll("tr"))
                        .map((row) => (row.innerText || "").trim())
                        .filter((value) => matches(value))
                        .slice(0, 10);
                    const links = Array.from(document.querySelectorAll("a"))
                        .map((link) => ({
                            text: (link.innerText || link.textContent || "").trim(),
                            href: link.getAttribute("href") || ""
                        }))
                        .filter((link) => matches(link.text) || matches(link.href))
                        .slice(0, 10);
                    const alerts = Array.from(document.querySelectorAll(
                        '[role="alert"], .alert, .mensagem, .msg, .validation-summary-errors, .swal2-popup'
                    ))
                        .map((element) => (element.innerText || "").trim())
                        .filter(Boolean)
                        .slice(0, 12);
                    return {
                        final_url: location.href,
                        page_title: document.title,
                        body_contains_filename: matches(body),
                        body_excerpt: body.slice(0, 2200),
                        matching_table_rows: rows,
                        matching_links: links,
                        alert_messages: alerts,
                        tables_count: document.querySelectorAll("table").length,
                        attachment_select_present: Boolean(document.querySelector(
                            'select[name="ctl00$cphConteudoPagina$ddlTipoLicitacaoAnexo"]'
                        )),
                        upload_form_present: Boolean(document.querySelector(
                            'input[name="ctl00$cphConteudoPagina$fupArquivo"]'
                        ))
                    };
                }""",
                    {"filename": file.filename or "edital.pdf"},
                )
            except Exception as diagnostic_error:
                page_diagnostics = {
                    "diagnostic_error": f"{type(diagnostic_error).__name__}: {diagnostic_error}",
                    "final_url": page.url,
                }
            diagnostic = {
                "licitacao_id": session.licitacao_id,
                "filename": file.filename,
                "file_size_bytes": len(content),
                "verification": verification,
                "submission": {
                    "response_received": submission_details.get("response_received"),
                    "response_timeout": submission_details.get("response_timeout"),
                    "http_status": submission_details.get("http_status"),
                    "response_url": submission_details.get("response_url"),
                    "content_type": submission_details.get("content_type"),
                    "redirect_location": submission_details.get("redirect_location"),
                    "save_confirmed": submission_details.get("save_confirmed"),
                    "dialogs": submission_details.get("dialogs"),
                    "response_excerpt": submission_details.get("response_excerpt"),
                    "page_excerpt": submission_details.get("page_excerpt"),
                },
                "page": page_diagnostics,
            }
            print(
                "[PUBLICADOR] RESULTADO_INSERCAO_EDITAL "
                + json.dumps(diagnostic, ensure_ascii=False, default=str),
                flush=True,
            )

            if not verification["confirmed"]:
                return {
                    "status": "check",
                    "licitacao_id": session.licitacao_id,
                    "message": "Não foi possível confirmar automaticamente a inclusão do Edital. O resultado detalhado foi registrado no log do Publicador; verifique a lista de anexos antes de qualquer novo envio.",
                }
            session.attachment_pending = False
            return {
                "status": "attached",
                "licitacao_id": session.licitacao_id,
                "filename": file.filename,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        except HTTPException:
            raise
        except Exception as exc:
            diagnostic = {
                "licitacao_id": session.licitacao_id,
                "filename": file.filename,
                "attachment_stage": attachment_stage,
                "error_type": type(exc).__name__,
                "error": str(exc),
                "final_url": page.url if page and not page.is_closed() else None,
            }
            if page and not page.is_closed():
                try:
                    diagnostic["page_excerpt"] = (
                        await page.locator("body").inner_text(timeout=2000)
                    )[:1800]
                except Exception:
                    pass
            print(
                "[PUBLICADOR] ERRO_INSERCAO_EDITAL "
                + json.dumps(diagnostic, ensure_ascii=False, default=str),
                flush=True,
            )
            raise HTTPException(status_code=502, detail=f"Falha ao anexar o PDF: {exc}") from exc


@app.post("/api/encerrar")
async def encerrar(x_publicador_token: str | None = Header(default=None)):
    if not session.authorized(x_publicador_token):
        raise HTTPException(status_code=401, detail="Sessão do Publicador inválida ou expirada.")
    async with session.lock:
        if session.authorized(x_publicador_token):
            await session.close()
    return {"status": "closed"}


@app.on_event("shutdown")
async def shutdown():
    await session.close()
