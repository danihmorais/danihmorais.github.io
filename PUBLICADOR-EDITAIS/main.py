from __future__ import annotations

import asyncio
import html
import io
import re
import tempfile
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, ValidationError
from pypdf import PdfReader
from playwright.async_api import Browser, BrowserContext, Page, Playwright, TimeoutError as PlaywrightTimeoutError, async_playwright

BASE_DIR = Path(__file__).resolve().parent
LOGIN_URL = "https://ecrie.com.br/Sistema/Default.aspx"
LICITACAO_URL = "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx"
MAX_PDF_BYTES = 40 * 1024 * 1024
LOCAL_ORIGINS = {"http://127.0.0.1:8765", "http://localhost:8765"}

app = FastAPI(title="Publicador de Editais", docs_url=None, redoc_url=None)


@app.middleware("http")
async def restrict_to_local_browser(request, call_next):
    host = request.headers.get("host", "").split(":", 1)[0].casefold()
    origin = request.headers.get("origin")
    if host not in {"127.0.0.1", "localhost"}:
        return JSONResponse(status_code=403, content={"detail": "Aplicação disponível somente neste computador."})
    if origin and origin not in LOCAL_ORIGINS:
        return JSONResponse(status_code=403, content={"detail": "Origem não autorizada."})
    return await call_next(request)


class BrowserSession:
    def __init__(self) -> None:
        self.playwright: Playwright | None = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None
        self.authenticated = False
        self.licitacao_id: str | None = None
        self.status_message = "Aguardando autenticação."
        self.lock = asyncio.Lock()

    async def close(self) -> None:
        if self.browser:
            await self.browser.close()
        if self.playwright:
            await self.playwright.stop()
        self.playwright = None
        self.browser = None
        self.context = None
        self.page = None
        self.authenticated = False
        self.licitacao_id = None

    async def start_login(self, username: str, password: str) -> None:
        await self.close()
        self.playwright = await async_playwright().start()
        try:
            self.browser = await self.playwright.chromium.launch(
                channel="chrome", headless=False, args=["--start-maximized"]
            )
        except Exception:
            self.browser = await self.playwright.chromium.launch(
                headless=False, args=["--start-maximized"]
            )
        self.context = await self.browser.new_context(no_viewport=True)
        self.page = await self.context.new_page()
        self.page.set_default_timeout(15000)
        await self.page.goto(LOGIN_URL, wait_until="domcontentloaded")
        await self.page.locator('input[name="txtUsuario"]').fill(username)
        await self.page.locator('input[name="txtPalavra"]').fill(password)
        self.status_message = (
            "Credenciais preenchidas. Conclua a verificação do Cloudflare, se aparecer, "
            "e clique em Acessar na janela do eCrie."
        )
        self.authenticated = False
        self.licitacao_id = None

    async def refresh_authentication(self) -> bool:
        if not self.page or self.page.is_closed():
            self.authenticated = False
            self.status_message = "A janela do eCrie foi fechada. Entre novamente."
            return False
        path = urlparse(self.page.url).path.casefold()
        self.authenticated = "/sistema/autenticado/" in path
        if self.authenticated:
            self.status_message = "Sessão autenticada no eCrie."
        elif self.status_message.startswith("Sessão autenticada"):
            self.status_message = "A sessão do eCrie não está mais ativa."
        return self.authenticated


session = BrowserSession()


class Credentials(BaseModel):
    usuario: str = Field(min_length=3, max_length=200)
    senha: str = Field(min_length=1, max_length=300)


class LicitacaoData(BaseModel):
    titulo: str = Field(min_length=1, max_length=250)
    objeto: str = Field(min_length=1, max_length=10000)
    numero: str = Field(min_length=1, max_length=80)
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
    tipo_anexo: str = Field(min_length=1, max_length=80)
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


def extrair_campos_pdf(text: str, filename: str) -> dict[str, str]:
    normalized = text.replace("\r", "\n")
    compact = re.sub(r"\n{3,}", "\n\n", normalized)

    def first(pattern: str) -> str:
        match = re.search(pattern, compact, flags=re.IGNORECASE | re.MULTILINE)
        return match.group(1).strip(" \t\r\n:.-") if match else ""

    objeto = first(
        r"(?:^|\n)\s*(?:1\s*[\.\-)]\s*)?OBJETO\s*[:\-]\s*(.{20,2000}?)(?=\n\s*(?:1?\.\s*)?(?:JUSTIFICATIVA|FUNDAMENTAÇÃO|CONDIÇÕES|DATA|VALOR|PRAZO|$))"
    )
    if not objeto:
        objeto = first(r"(?:^|\n)\s*OBJETO\s*[:\-]\s*([^\n]{20,1000})")

    numero = first(
        r"(?:preg[aã]o|dispensa|concorr[eê]ncia|leil[aã]o)[^\n]{0,70}?(?:n[º°o.]?\s*)?(\d{1,4}/\d{4})"
    )
    processo = first(
        r"PROCESSO(?:\s+ADMINISTRATIVO)?\s*(?:N[º°o.]?\s*)?[:\-]?\s*([\d./-]{3,30})"
    )
    valor = first(
        r"VALOR\s+(?:TOTAL\s+)?ESTIMADO\s*[:\-]?\s*(R?\$?\s*[\d.]+,\d{2})"
    )

    title = Path(filename or "edital.pdf").stem.replace("_", " ").strip()
    title = re.sub(r"\s+", " ", title)
    return {
        "titulo": title[:250],
        "objeto": re.sub(r"\s+", " ", objeto)[:10000],
        "numero": numero,
        "processo": processo,
        "valor_estimado": valor,
    }


async def _require_session() -> Page:
    if not await session.refresh_authentication() or not session.page:
        raise HTTPException(status_code=401, detail="Entre no eCrie antes de continuar.")
    return session.page


async def _options(page: Page, field_name: str) -> list[dict[str, str]]:
    select = page.locator(f'select[name="{field_name}"]')
    if await select.count() == 0:
        return []
    return await select.locator("option").evaluate_all(
        "(els) => els.map((el) => ({value: el.value, label: (el.textContent || '').trim(), selected: el.selected})).filter((x) => x.value && x.label)"
    )


async def _fill(page: Page, field_name: str, value: str) -> None:
    locator = page.locator(f'[name="{field_name}"]')
    if await locator.count() and value != "":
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


async def _submit(page: Page, button_name: str) -> None:
    button = page.locator(f'[name="{button_name}"]')
    if await button.count() == 0:
        raise ValueError(f"O botão {button_name} não foi encontrado no eCrie.")
    try:
        async with page.expect_navigation(wait_until="domcontentloaded", timeout=12000):
            await button.first.click()
    except PlaywrightTimeoutError:
        # O clique já foi executado. Não repetir o POST: isso poderia criar um
        # segundo cadastro ou enviar o mesmo anexo duas vezes.
        pass


async def _find_licitacao_id(page: Page) -> str | None:
    query_id = parse_qs(urlparse(page.url).query).get("id", [])
    if query_id and query_id[0].isdigit():
        return query_id[0]
    links = await page.locator('a[href*="Gerenciar.aspx?id="]').evaluate_all(
        "(els) => els.map((el) => el.href)"
    )
    for href in reversed(links):
        value = parse_qs(urlparse(href).query).get("id", [])
        if value and value[0].isdigit():
            return value[0]
    match = re.search(r"Gerenciar\.aspx\?id=(\d+)", await page.content(), re.IGNORECASE)
    return match.group(1) if match else None


@app.get("/")
async def index():
    return FileResponse(BASE_DIR / "index.html")


@app.get("/styles.css")
async def styles():
    return FileResponse(BASE_DIR / "styles.css", media_type="text/css")


@app.get("/app.js")
async def script():
    return FileResponse(BASE_DIR / "app.js", media_type="text/javascript")


@app.get("/api/health")
async def health():
    return {"status": "ok", "local_only": True}


@app.post("/api/login")
async def login(credentials: Credentials):
    async with session.lock:
        try:
            await session.start_login(credentials.usuario.strip(), credentials.senha)
            credentials.senha = ""
            return {
                "status": "awaiting_login",
                "message": session.status_message,
            }
        except Exception as exc:
            await session.close()
            raise HTTPException(
                status_code=502,
                detail=f"Não foi possível abrir o eCrie no Chrome. {exc}",
            ) from exc


@app.get("/api/status")
async def status():
    authenticated = await session.refresh_authentication()
    return {
        "authenticated": authenticated,
        "message": session.status_message,
        "licitacao_id": session.licitacao_id,
    }


@app.post("/api/analisar-pdf")
async def analisar_pdf(file: UploadFile = File(...)):
    if not (file.filename or "").lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Selecione um arquivo PDF.")
    content = await file.read()
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="O PDF excede o limite de 40 MB.")
    try:
        reader = PdfReader(io.BytesIO(content))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:8])
        extracted = extrair_campos_pdf(text, file.filename or "edital.pdf")
        extracted["paginas_lidas"] = str(min(len(reader.pages), 8))
        extracted["tem_texto"] = str(bool(text.strip())).lower()
        return extracted
    except Exception as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Não foi possível ler o PDF. Verifique se ele não está protegido por senha ou corrompido. {exc}",
        ) from exc


@app.get("/api/opcoes")
async def opcoes():
    async with session.lock:
        page = await _require_session()
        await page.goto(LICITACAO_URL, wait_until="domcontentloaded")
        if not await session.refresh_authentication():
            raise HTTPException(status_code=401, detail="A sessão expirou. Entre novamente.")
        fields = {
            "setor": "ctl00$cphConteudoPagina$ddlSetor",
            "tipo": "ctl00$cphConteudoPagina$ddlTipo",
            "status": "ctl00$cphConteudoPagina$ddlStatus2",
            "ano": "ctl00$cphConteudoPagina$ddlAno",
        }
        result = {key: await _options(page, name) for key, name in fields.items()}
        return result


@app.post("/api/cadastrar")
async def cadastrar(metadata_json: str = Form(...)):
    async with session.lock:
        page = await _require_session()
        try:
            data = LicitacaoData.model_validate_json(metadata_json)
            publication_date = _formatar_data(data.data)
            session_date = _formatar_data(data.data_sessao) if data.data_sessao else ""
            await page.goto(LICITACAO_URL, wait_until="domcontentloaded")
            if not await session.refresh_authentication():
                raise HTTPException(status_code=401, detail="A sessão expirou. Entre novamente.")

            prefix = "ctl00$cphConteudoPagina$"
            await _fill(page, prefix + "txtData", publication_date)
            await _fill(page, prefix + "txtHora", data.hora)
            await _fill(page, prefix + "txtDataSessao", session_date)
            await _fill(page, prefix + "txtHoraSessao", data.hora_sessao)
            await _fill(page, prefix + "txtTitulo", data.titulo)
            await _fill(page, prefix + "txtObjeto", data.objeto)
            await _fill(page, prefix + "txtNumero", data.numero)
            await _fill(page, prefix + "txtProcesso", data.processo)
            await _fill(page, prefix + "txtDotacaoOrcamentaria", data.dotacao)
            await _fill(page, prefix + "txtValorEstimado", data.valor_estimado)
            await _fill(
                page,
                prefix + "txtConteudo",
                "<p>" + html.escape(data.objeto) + "</p>",
            )
            await _select(page, prefix + "ddlSetor", data.setor, required=True)
            await _select(page, prefix + "ddlTipo", data.tipo, required=True)
            await _select(page, prefix + "ddlStatus2", data.status, required=True)
            await _select(page, prefix + "ddlAno", data.ano, required=True)
            await _select(page, prefix + "ddlPrioridadePesquisa", "N")
            await _submit(page, prefix + "btnAcao")
            licitacao_id = await _find_licitacao_id(page)
            if not licitacao_id:
                session.status_message = (
                    "O formulário foi enviado, mas o eCrie não retornou o identificador da licitação. "
                    "Confira a tela do navegador antes de tentar cadastrar novamente."
                )
                raise HTTPException(status_code=502, detail=session.status_message)
            session.licitacao_id = licitacao_id
            await page.goto(f"{LICITACAO_URL}?id={licitacao_id}", wait_until="domcontentloaded")
            attachment_options = await _options(
                page, "ctl00$cphConteudoPagina$ddlTipoLicitacaoAnexo"
            )
            if not attachment_options:
                raise HTTPException(
                    status_code=502,
                    detail=(
                        f"A licitação {licitacao_id} foi cadastrada, mas não consegui carregar "
                        "os tipos de anexo. Ela não será cadastrada novamente."
                    ),
                )
            return {
                "status": "created",
                "licitacao_id": licitacao_id,
                "attachment_options": attachment_options,
            }
        except ValidationError as exc:
            raise HTTPException(status_code=422, detail=exc.errors()) from exc
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Falha ao cadastrar a licitação: {exc}") from exc


@app.post("/api/anexar")
async def anexar(
    metadata_json: str = Form(...),
    file: UploadFile = File(...),
):
    async with session.lock:
        page = await _require_session()
        if not session.licitacao_id:
            raise HTTPException(status_code=409, detail="Cadastre a licitação antes de anexar o PDF.")
        if not (file.filename or "").lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Selecione um arquivo PDF.")
        content = await file.read()
        if len(content) > MAX_PDF_BYTES:
            raise HTTPException(status_code=413, detail="O PDF excede o limite de 40 MB.")
        temp_path: Path | None = None
        try:
            attachment = AttachmentData.model_validate_json(metadata_json)
            with tempfile.NamedTemporaryFile(prefix="publicador_", suffix=".pdf", delete=False) as temp:
                temp.write(content)
                temp_path = Path(temp.name)
            await page.goto(
                f"{LICITACAO_URL}?id={session.licitacao_id}",
                wait_until="domcontentloaded",
            )
            prefix = "ctl00$cphConteudoPagina$"
            await _fill(page, prefix + "txtDataAnexo", _formatar_data(attachment.data_anexo))
            await _fill(page, prefix + "txtHoraAnexo", attachment.hora_anexo)
            await _fill(page, prefix + "txtTituloAnexo", attachment.titulo_anexo)
            await _fill(page, prefix + "txtObservacaoAnexo", attachment.observacao)
            await _select(
                page,
                prefix + "ddlTipoLicitacaoAnexo",
                attachment.tipo_anexo,
                required=True,
            )
            visible = page.locator(f'input[name="{prefix}chkVisivelAnexo"]')
            if await visible.count() and not await visible.is_checked():
                await visible.check()
            file_input = page.locator(f'input[name="{prefix}fupArquivo"]')
            if await file_input.count() == 0:
                raise ValueError("O campo de arquivo não foi encontrado no formulário de anexos.")
            await file_input.set_input_files(str(temp_path))
            await _submit(page, prefix + "btnAcaoAnexo")
            body_text = (await page.locator("body").inner_text()).casefold()
            filename_seen = (file.filename or "").casefold() in body_text
            success_hint = any(word in body_text for word in ("gravado com sucesso", "arquivo incluído", "anexo incluído"))
            if not filename_seen and not success_hint:
                return {
                    "status": "check",
                    "licitacao_id": session.licitacao_id,
                    "message": (
                        "O formulário foi enviado, mas não consegui confirmar o anexo pela resposta do portal. "
                        "Confira a lista de anexos na janela do eCrie."
                    ),
                }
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
            raise HTTPException(status_code=502, detail=f"Falha ao anexar o PDF: {exc}") from exc
        finally:
            if temp_path:
                temp_path.unlink(missing_ok=True)


@app.on_event("shutdown")
async def shutdown():
    await session.close()
