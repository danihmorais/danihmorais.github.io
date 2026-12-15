"""Backend do enviador de atas e contratos usando a sessão autenticada do SOGo."""
from __future__ import annotations

import asyncio
import io
import json
import os
import re
import secrets
import threading
import time
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

import requests
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pypdf import PdfReader
from starlette.concurrency import run_in_threadpool

SOGO_BASE_URL = os.getenv("SOGO_BASE_URL", "https://webmail.saofrancisco.sp.gov.br").rstrip("/")
SOGO_USERNAME = os.getenv("SOGO_USERNAME", "licitacao@saofrancisco.sp.gov.br").strip()
SOGO_PASSWORD = os.getenv("SOGO_PASSWORD", "")
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD", "")
SESSION_IDLE_SECONDS = 30 * 60
MAX_PDF_BYTES = 40 * 1024 * 1024
EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.I)
BLOCKED_RECIPIENT_EMAILS = {"prefeitura@saofrancisco.sp.gov.br"}
ALLOWED_EMAIL_TAGS = {"p", "br", "strong", "b", "em", "i", "ul", "ol", "li"}
ALLOWED_ORIGINS = {
    "https://danihmorais.github.io",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
}

app = FastAPI(title="Enviador de Atas e Contratos")
app.add_middleware(
    CORSMiddleware,
    allow_origins=sorted(ALLOWED_ORIGINS),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "X-Email-Token", "X-Email-App-Password"],
)


class SogoError(RuntimeError):
    pass


class SogoSessionExpired(SogoError):
    pass


class SogoDeliveryUncertain(SogoError):
    pass


class _EmailHtmlSanitizer(HTMLParser):
    def __init__(self):
        super().__init__()
        self.html_parts: list[str] = []
        self.text_parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(self, tag: str, attrs):
        tag = tag.lower()
        if tag in {"script", "style"}:
            self.ignored_depth += 1
            return
        if self.ignored_depth or tag not in ALLOWED_EMAIL_TAGS:
            return
        self.html_parts.append(f"<{tag}>")
        if tag == "br" or (tag in {"p", "li"} and self.text_parts):
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str):
        tag = tag.lower()
        if tag in {"script", "style"}:
            self.ignored_depth = max(0, self.ignored_depth - 1)
            return
        if not self.ignored_depth and tag in ALLOWED_EMAIL_TAGS and tag != "br":
            self.html_parts.append(f"</{tag}>")
            if tag in {"p", "li"}:
                self.text_parts.append("\n")

    def handle_data(self, data: str):
        if not self.ignored_depth:
            self.html_parts.append(escape(data))
            self.text_parts.append(data)


def sanitize_email_html(value: str) -> tuple[str, str]:
    parser = _EmailHtmlSanitizer()
    parser.feed(value)
    parser.close()
    html = "".join(parser.html_parts).strip() or "<p></p>"
    plain = re.sub(r"\n{3,}", "\n\n", "".join(parser.text_parts)).strip()
    return html, plain


def is_blocked_recipient(email: str) -> bool:
    return email.strip().casefold() in BLOCKED_RECIPIENT_EMAILS


def find_institutional_email(text: str) -> str | None:
    matches = list(re.finditer(r"e[\-\s]*mail\s+institucional", text, re.I))
    if len(matches) < 2:
        return None
    match = EMAIL_RE.search(text[matches[1].end():matches[1].end() + 350])
    candidate = match.group(0).rstrip(".,;:") if match else None
    return None if candidate and is_blocked_recipient(candidate) else candidate


class SogoSession:
    def __init__(self, username: str, password: str, base_url: str = SOGO_BASE_URL):
        self.username = username
        self.password = password
        self.base_url = base_url.rstrip("/")
        self.account_path = quote(username, safe="@")
        self.http = requests.Session()
        self.xsrf_token: str | None = None
        self.token = secrets.token_urlsafe(32)
        self.last_activity = time.monotonic()
        self.lock = threading.RLock()
        self.connected = False

    def touch(self):
        self.last_activity = time.monotonic()

    def connect(self):
        if not self.password:
            raise SogoError("A senha do webmail não está configurada no servidor (SOGO_PASSWORD).")
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": self.base_url,
            "Referer": f"{self.base_url}/SOGo/so/",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        }
        try:
            response = self.http.post(
                f"{self.base_url}/SOGo/connect",
                json={"userName": self.username, "password": self.password, "domain": None, "rememberLogin": 0},
                headers=headers,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise SogoError("Não foi possível conectar ao webmail institucional.") from exc
        if response.status_code != 200:
            raise SogoError(f"O webmail recusou a autenticação (HTTP {response.status_code}).")
        cookies = list(self.http.cookies)
        self.xsrf_token = next((c.value for c in cookies if c.name == "XSRF-TOKEN"), None)
        auth_cookie = next((c.value for c in cookies if c.name == "0xHIGHFLYxSOGo"), None)
        if not self.xsrf_token or not auth_cookie:
            raise SogoError("O webmail não criou os cookies necessários para a sessão.")
        self.connected = True
        self.touch()

    def headers(self):
        if not self.connected or not self.xsrf_token:
            raise SogoSessionExpired("A sessão do webmail expirou. Conecte-se novamente.")
        return {
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base_url,
            "X-XSRF-TOKEN": self.xsrf_token,
            "Referer": f"{self.base_url}/SOGo/so/{self.account_path}/Mail/view",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        }

    def check_response(self, response, operation: str):
        if response.status_code in (401, 403):
            self.connected = False
            raise SogoSessionExpired("A sessão do webmail expirou. Conecte-se novamente.")
        if response.status_code >= 400:
            try:
                data = response.json()
                detail = data.get("message") or data.get("error") or ""
            except (ValueError, AttributeError):
                detail = ""
            raise SogoError(str(detail) or f"Falha ao {operation} no webmail (HTTP {response.status_code}).")
        if "text/html" in response.headers.get("Content-Type", "").lower():
            self.connected = False
            raise SogoSessionExpired("A sessão do webmail expirou. Conecte-se novamente.")

    def safe_json(self, response, operation: str):
        if "json" not in response.headers.get("Content-Type", "").lower():
            raise SogoError(f"O webmail retornou uma resposta inesperada ao {operation}.")
        try:
            data = response.json()
        except ValueError as exc:
            raise SogoError(f"O webmail retornou JSON inválido ao {operation}.") from exc
        if not isinstance(data, dict):
            raise SogoError(f"O webmail retornou dados inválidos ao {operation}.")
        return data

    def new_draft(self) -> str:
        url = f"{self.base_url}/SOGo/so/{self.account_path}/Mail/0/compose"
        try:
            response = self.http.get(url, headers=self.headers(), timeout=30)
        except requests.RequestException as exc:
            raise SogoError("Não foi possível criar o rascunho no webmail.") from exc
        self.check_response(response, "criar o rascunho")
        data = self.safe_json(response, "criar o rascunho")
        account_id = str(data.get("accountId") or "0")
        mailbox = str(data.get("mailboxPath") or "").strip("/")
        draft_id = str(data.get("draftId") or "")
        if not re.fullmatch(r"\d+", account_id) or not re.fullmatch(r"[A-Za-z0-9_.-]+", draft_id):
            raise SogoError("O webmail retornou identificadores inválidos para o rascunho.")
        segments = mailbox.split("/") if mailbox else []
        if not segments or "draft" not in mailbox.casefold():
            raise SogoError("O webmail não retornou a pasta de rascunhos esperada.")
        folders = []
        for segment in segments:
            if not re.fullmatch(r"[A-Za-z0-9_. -]+", segment):
                raise SogoError("O webmail retornou um caminho inválido para o rascunho.")
            folder = segment if segment.startswith("folder") else "folder" + segment.replace(" ", "_")
            folders.append(quote(folder, safe=""))
        path = "/".join([account_id, *folders, quote(draft_id, safe="")])
        return f"{self.base_url}/SOGo/so/{self.account_path}/Mail/{path}"

    def send_one(self, filename: str, recipient: str, content: bytes, subject: str, body_html: str):
        with self.lock:
            draft = self.new_draft()
            headers = self.headers()
            try:
                uploaded = self.http.post(
                    f"{draft}/save",
                    files={"attachments": (filename, content, "application/pdf")},
                    headers=headers,
                    timeout=120,
                )
            except requests.RequestException as exc:
                raise SogoError(f"Não foi possível anexar {filename}; nenhum envio foi solicitado.") from exc
            self.check_response(uploaded, "anexar o PDF")
            sender = self.username.split("@", 1)[0]
            payload = {
                "to": [recipient], "cc": [], "bcc": [],
                "from": f"{sender} <{self.username}>",
                "isHTML": 1, "locale": "pt-BR", "subject": subject, "text": body_html,
            }
            try:
                response = self.http.post(
                    f"{draft}/send",
                    json=payload,
                    headers={**headers, "Content-Type": "application/json;charset=UTF-8"},
                    timeout=30,
                )
            except requests.RequestException as exc:
                raise SogoDeliveryUncertain(
                    f"{filename}: o webmail não confirmou a resposta. Confira Itens Enviados antes de tentar novamente."
                ) from exc
            self.check_response(response, "enviar a mensagem")
            result = self.safe_json(response, "enviar a mensagem")
            if result.get("status") != "success":
                raise SogoError(str(result.get("message") or "O webmail não confirmou o envio."))
            self.touch()

    def deliver(self, documents, subject: str, body_html: str):
        sent, failures = [], []
        expired = False
        for index, (filename, recipient, content) in enumerate(documents):
            try:
                self.send_one(filename, recipient, content, subject, body_html)
                sent.append({"filename": filename, "recipient": recipient})
            except SogoSessionExpired as exc:
                expired = True
                failures.append({"filename": filename, "error": str(exc)})
                for pending, _, _ in documents[index + 1:]:
                    failures.append({"filename": pending, "error": "Sessão expirada. Conecte-se novamente e confira Itens Enviados antes de reenviar."})
                break
            except SogoDeliveryUncertain as exc:
                failures.append({"filename": filename, "error": str(exc), "uncertain": True})
            except Exception as exc:
                failures.append({"filename": filename, "error": str(exc)})
        self.touch()
        return {"sent": sent, "failures": failures, "session_expired": expired}

    def close(self):
        self.connected = False
        self.xsrf_token = None
        self.http.close()


_SESSIONS: dict[str, SogoSession] = {}
_SESSIONS_LOCK = threading.RLock()


def cleanup_sessions():
    now = time.monotonic()
    with _SESSIONS_LOCK:
        expired = [key for key, value in _SESSIONS.items() if now - value.last_activity >= SESSION_IDLE_SECONDS]
        sessions = [_SESSIONS.pop(key) for key in expired]
    for session in sessions:
        session.close()


def get_session(token: str | None):
    if not token:
        return None
    cleanup_sessions()
    with _SESSIONS_LOCK:
        session = _SESSIONS.get(token)
        if not session or not secrets.compare_digest(session.token, token) or not session.connected:
            return None
        session.touch()
        return session


def remove_session(token: str | None):
    if token:
        with _SESSIONS_LOCK:
            session = _SESSIONS.pop(token, None)
        if session:
            session.close()


def check_origin(origin: str | None):
    if not origin or origin.rstrip("/") not in ALLOWED_ORIGINS:
        raise HTTPException(status_code=403, detail="Origem não autorizada.")


def require_session(token: str | None):
    session = get_session(token)
    if not session:
        raise HTTPException(status_code=401, detail="Sessão ausente ou expirada. Conecte-se novamente.")
    return session


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "email-atas-contratos"}


@app.post("/api/connect")
async def connect_webmail(
    origin: str | None = Header(default=None),
    app_password: str | None = Header(default=None, alias="X-Email-App-Password"),
):
    check_origin(origin)
    if not EMAIL_APP_PASSWORD:
        raise HTTPException(status_code=503, detail="O código de acesso da aplicação não foi configurado no servidor.")
    if not app_password or not secrets.compare_digest(app_password, EMAIL_APP_PASSWORD):
        raise HTTPException(status_code=401, detail="Código de acesso da aplicação incorreto.")
    if not SOGO_PASSWORD:
        raise HTTPException(status_code=503, detail="A senha do webmail não foi configurada no servidor.")
    session = SogoSession(SOGO_USERNAME, SOGO_PASSWORD)
    try:
        await run_in_threadpool(session.connect)
    except SogoError as exc:
        session.close()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    cleanup_sessions()
    with _SESSIONS_LOCK:
        _SESSIONS[session.token] = session
    return {"token": session.token, "username": SOGO_USERNAME, "connected": True}


@app.get("/api/status")
async def webmail_status(email_token: str | None = Header(default=None, alias="X-Email-Token")):
    session = get_session(email_token)
    return {"connected": bool(session), "username": SOGO_USERNAME if session else None}


@app.post("/api/disconnect")
async def disconnect_webmail(
    origin: str | None = Header(default=None),
    email_token: str | None = Header(default=None, alias="X-Email-Token"),
):
    check_origin(origin)
    remove_session(email_token)
    return {"connected": False}


@app.post("/api/extract-recipients")
async def extract_recipients(
    files: list[UploadFile] = File(...),
    origin: str | None = Header(default=None),
    email_token: str | None = Header(default=None, alias="X-Email-Token"),
):
    check_origin(origin)
    require_session(email_token)
    results = []
    for upload in files:
        filename = Path(upload.filename or "documento.pdf").name
        if Path(filename).suffix.lower() != ".pdf":
            results.append({"filename": filename, "recipient": None, "error": "Envie apenas arquivos PDF."})
            continue
        try:
            content = await upload.read()
            if len(content) > MAX_PDF_BYTES:
                raise ValueError("O PDF excede o limite de 40 MB.")
            reader = PdfReader(io.BytesIO(content))
            text = "\n".join(page.extract_text() or "" for page in reader.pages)
            recipient = find_institutional_email(text)
            results.append({
                "filename": filename,
                "recipient": recipient,
                "error": None if recipient else "Segundo e-mail institucional não localizado ou endereço bloqueado.",
            })
        except Exception as exc:
            results.append({"filename": filename, "recipient": None, "error": str(exc)})
    return results


@app.post("/api/send")
async def send_documents(
    files: list[UploadFile] = File(...),
    recipients: str = Form(...),
    subject: str = Form(...),
    body_html: str = Form(...),
    origin: str | None = Header(default=None),
    email_token: str | None = Header(default=None, alias="X-Email-Token"),
):
    check_origin(origin)
    session = require_session(email_token)
    try:
        recipient_list = json.loads(recipients)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Lista de destinatários inválida.") from exc
    if not isinstance(recipient_list, list) or len(files) != len(recipient_list) or not files:
        raise HTTPException(status_code=400, detail="A lista de destinatários não corresponde aos PDFs.")
    clean_html, _ = sanitize_email_html(body_html)
    prepared, failures = [], []
    for upload, recipient in zip(files, recipient_list):
        filename = Path(upload.filename or "documento.pdf").name
        if Path(filename).suffix.lower() != ".pdf":
            failures.append({"filename": filename, "error": "Envie apenas arquivos PDF."})
            continue
        if not isinstance(recipient, str) or not EMAIL_RE.fullmatch(recipient.strip()):
            failures.append({"filename": filename, "error": "Destinatário inválido ou não localizado."})
            continue
        if is_blocked_recipient(recipient):
            failures.append({"filename": filename, "error": "Este endereço está bloqueado como destinatário."})
            continue
        content = await upload.read()
        if len(content) > MAX_PDF_BYTES:
            failures.append({"filename": filename, "error": "O PDF excede o limite de 40 MB."})
            continue
        prepared.append((filename, recipient.strip(), content))
    result = await run_in_threadpool(session.deliver, prepared, subject, clean_html)
    result["failures"] = failures + result["failures"]
    if result["session_expired"]:
        remove_session(email_token)
    return result
