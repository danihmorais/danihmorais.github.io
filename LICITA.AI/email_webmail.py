from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from urllib.parse import quote

import requests


SOGO_BASE_URL = os.getenv(
    "LICITA_SOGO_BASE_URL",
    os.getenv("SOGO_BASE_URL", "https://webmail.saofrancisco.sp.gov.br"),
).rstrip("/")
SOGO_USERNAME = os.getenv(
    "LICITA_SOGO_USERNAME",
    os.getenv("SOGO_USERNAME", "licitacao@saofrancisco.sp.gov.br"),
).strip()
SOGO_PASSWORD = os.getenv("LICITA_SOGO_PASSWORD", os.getenv("SOGO_PASSWORD", ""))
EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.IGNORECASE)


class SogoError(RuntimeError):
    pass


class SogoTransientError(SogoError):
    pass


class SogoDeliveryUncertain(SogoError):
    pass


class SogoSession:
    def __init__(self):
        self.username = SOGO_USERNAME
        self.password = SOGO_PASSWORD
        self.base_url = SOGO_BASE_URL
        self.account_path = quote(self.username, safe="@")
        self.http = requests.Session()
        self.xsrf_token: str | None = None
        self.connected = False
        self.lock = threading.RLock()

    def connect(self):
        if not self.username or not self.password:
            raise SogoError(
                "Webmail institucional não configurado no servidor. "
                "Defina LICITA_SOGO_USERNAME e LICITA_SOGO_PASSWORD."
            )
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
                json={
                    "userName": self.username,
                    "password": self.password,
                    "domain": None,
                    "rememberLogin": 0,
                },
                headers=headers,
                timeout=30,
            )
        except requests.RequestException as exc:
            raise SogoTransientError(
                "Não foi possível conectar ao webmail institucional."
            ) from exc
        self._check_response(response, "autenticar no webmail")
        cookies = list(self.http.cookies)
        self.xsrf_token = next((cookie.value for cookie in cookies if cookie.name == "XSRF-TOKEN"), None)
        auth_cookie = next((cookie.value for cookie in cookies if cookie.name == "0xHIGHFLYxSOGo"), None)
        if not self.xsrf_token or not auth_cookie:
            raise SogoError("O webmail não criou os cookies necessários para a sessão.")
        self.connected = True

    def headers(self):
        if not self.connected or not self.xsrf_token:
            raise SogoError("A sessão do webmail não está autenticada.")
        return {
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base_url,
            "X-XSRF-TOKEN": self.xsrf_token,
            "Referer": f"{self.base_url}/SOGo/so/{self.account_path}/Mail/view",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        }

    @staticmethod
    def _response_detail(response) -> str:
        try:
            data = response.json()
        except (ValueError, AttributeError):
            return ""
        if isinstance(data, dict):
            return str(data.get("message") or data.get("error") or "")
        return ""

    def _check_response(self, response, operation: str, delivery: bool = False):
        status = int(response.status_code)
        detail = self._response_detail(response)
        if status in (401, 403):
            raise SogoError("A autenticação ou a sessão do webmail foi recusada.")
        if status >= 400:
            mensagem = detail or f"Falha ao {operation} no webmail (HTTP {status})."
            if delivery and status >= 500:
                raise SogoDeliveryUncertain(
                    f"{mensagem} Confira Itens Enviados antes de tentar novamente."
                )
            if status in (408, 425, 429) or status >= 500:
                raise SogoTransientError(mensagem)
            raise SogoError(mensagem)
        if "text/html" in response.headers.get("Content-Type", "").lower():
            if delivery:
                raise SogoDeliveryUncertain(
                    "O webmail não confirmou a resposta do envio. "
                    "Confira Itens Enviados antes de tentar novamente."
                )
            raise SogoError("O webmail retornou uma página HTML em vez da resposta esperada.")

    def _safe_json(self, response, operation: str, delivery: bool = False) -> dict:
        try:
            data = response.json()
        except ValueError as exc:
            erro = (
                "O webmail não confirmou a resposta do envio. "
                "Confira Itens Enviados antes de tentar novamente."
                if delivery
                else f"O webmail retornou uma resposta não JSON ao {operation}."
            )
            exception = SogoDeliveryUncertain if delivery else SogoError
            raise exception(erro) from exc
        if not isinstance(data, dict):
            erro = (
                "O webmail não confirmou a resposta do envio. "
                "Confira Itens Enviados antes de tentar novamente."
                if delivery
                else f"O webmail retornou dados inválidos ao {operation}."
            )
            exception = SogoDeliveryUncertain if delivery else SogoError
            raise exception(erro)
        return data

    def new_draft(self) -> str:
        url = f"{self.base_url}/SOGo/so/{self.account_path}/Mail/0/compose"
        try:
            response = self.http.get(url, headers=self.headers(), timeout=30)
        except requests.RequestException as exc:
            raise SogoTransientError("Não foi possível criar o rascunho no webmail.") from exc
        self._check_response(response, "criar o rascunho")
        data = self._safe_json(response, "criar o rascunho")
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

    def send_one(
        self,
        recipient: str,
        subject: str,
        body_html: str,
        attachment_content: bytes | None = None,
        attachment_filename: str | None = None,
        bcc: list[str] | None = None,
    ):
        with self.lock:
            draft = self.new_draft()
            headers = self.headers()
            if attachment_content is not None:
                if not attachment_filename:
                    raise SogoError("O nome do arquivo anexado não foi informado.")
                try:
                    uploaded = self.http.post(
                        f"{draft}/save",
                        files={"attachments": (attachment_filename, attachment_content, "application/zip")},
                        headers=headers,
                        timeout=120,
                    )
                except requests.RequestException as exc:
                    raise SogoTransientError(
                        f"Não foi possível anexar {attachment_filename}; nenhum envio foi solicitado."
                    ) from exc
                self._check_response(uploaded, "anexar o arquivo")

            sender = self.username.split("@", 1)[0]
            copies = [address.strip() for address in (bcc or []) if address and EMAIL_RE.fullmatch(address.strip())]
            payload = {
                "to": [recipient],
                "cc": [],
                "bcc": copies,
                "from": f"{sender} <{self.username}>",
                "isHTML": 1,
                "locale": "pt-BR",
                "subject": subject,
                "text": body_html,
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
                    "O webmail não confirmou a resposta do envio. "
                    "Confira Itens Enviados antes de tentar novamente."
                ) from exc
            self._check_response(response, "enviar a mensagem", delivery=True)
            result = self._safe_json(response, "enviar a mensagem", delivery=True)
            if result.get("status") != "success":
                raise SogoDeliveryUncertain(
                    str(result.get("message") or "O webmail não confirmou o envio. "
                        "Confira Itens Enviados antes de tentar novamente.")
                )

    def close(self):
        self.connected = False
        self.xsrf_token = None
        self.http.close()


def enviar_email_webmail(
    recipient: str,
    subject: str,
    body_html: str,
    attachment_path: Path | None = None,
    attachment_filename: str | None = None,
    bcc: list[str] | None = None,
) -> None:
    recipient = str(recipient or "").strip()
    if not EMAIL_RE.fullmatch(recipient):
        raise SogoError("O destinatário do e-mail é inválido.")
    content = None
    if attachment_path is not None:
        caminho = Path(attachment_path)
        try:
            content = caminho.read_bytes()
        except OSError as exc:
            raise SogoError("Não foi possível ler o arquivo que será anexado ao e-mail.") from exc
        attachment_filename = Path(attachment_filename or caminho.name).name
    session = SogoSession()
    try:
        session.connect()
        session.send_one(
            recipient,
            str(subject or "").strip(),
            str(body_html or ""),
            attachment_content=content,
            attachment_filename=attachment_filename,
            bcc=bcc,
        )
    finally:
        session.close()
