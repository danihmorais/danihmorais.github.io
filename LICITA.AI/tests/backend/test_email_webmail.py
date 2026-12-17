import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import requests

import email_webmail


class Response:
    status_code = 200
    headers = {"Content-Type": "application/json"}

    def __init__(self, payload=None):
        self.payload = payload or {}

    def json(self):
        return self.payload


class HttpFake:
    def __init__(self, lost_send=False):
        self.cookies = [
            SimpleNamespace(name="XSRF-TOKEN", value="xsrf"),
            SimpleNamespace(name="0xHIGHFLYxSOGo", value="auth"),
        ]
        self.calls = []
        self.closed = False
        self.lost_send = lost_send

    def post(self, url, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if url.endswith("/send") and self.lost_send:
            raise requests.ConnectionError("response lost")
        if url.endswith("/send"):
            return Response({"status": "success"})
        return Response()

    def get(self, url, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return Response({"accountId": "0", "mailboxPath": "Drafts", "draftId": "draft123"})

    def close(self):
        self.closed = True


class EmailWebmailTests(unittest.TestCase):
    def test_uses_sogo_compose_save_send_and_institutional_copy(self):
        fake = HttpFake()
        with tempfile.TemporaryDirectory() as directory:
            attachment = Path(directory) / "docs.zip"
            attachment.write_bytes(b"zip bytes")
            with (
                patch.object(email_webmail, "SOGO_USERNAME", "licitacao@example.gov.br"),
                patch.object(email_webmail, "SOGO_PASSWORD", "unit-test"),
                patch.object(email_webmail.requests, "Session", return_value=fake),
            ):
                email_webmail.enviar_email_webmail(
                    "destino@example.com", "Assunto", "<p>Mensagem</p>",
                    attachment, "docs.zip", ["licitacao@example.gov.br"],
                )
        self.assertEqual([call[0] for call in fake.calls], ["POST", "GET", "POST", "POST"])
        self.assertTrue(fake.calls[0][1].endswith("/SOGo/connect"))
        self.assertTrue(fake.calls[1][1].endswith("/compose"))
        self.assertTrue(fake.calls[2][1].endswith("/save"))
        self.assertTrue(fake.calls[3][1].endswith("/send"))
        self.assertEqual(fake.calls[2][2]["files"]["attachments"][1], b"zip bytes")
        payload = fake.calls[3][2]["json"]
        self.assertEqual(payload["to"], ["destino@example.com"])
        self.assertEqual(payload["bcc"], ["licitacao@example.gov.br"])
        self.assertEqual(payload["text"], "<p>Mensagem</p>")
        self.assertTrue(fake.closed)

    def test_send_connection_loss_is_uncertain_and_not_a_transport_retry(self):
        fake = HttpFake(lost_send=True)
        with (
            patch.object(email_webmail, "SOGO_USERNAME", "licitacao@example.gov.br"),
            patch.object(email_webmail, "SOGO_PASSWORD", "unit-test"),
            patch.object(email_webmail.requests, "Session", return_value=fake),
        ):
            with self.assertRaises(email_webmail.SogoDeliveryUncertain):
                email_webmail.enviar_email_webmail("destino@example.com", "Assunto", "<p>Mensagem</p>")
        self.assertTrue(fake.closed)

    def test_missing_server_credential_fails_before_network_call(self):
        fake = HttpFake()
        with (
            patch.object(email_webmail, "SOGO_USERNAME", "licitacao@example.gov.br"),
            patch.object(email_webmail, "SOGO_PASSWORD", ""),
            patch.object(email_webmail.requests, "Session", return_value=fake),
        ):
            with self.assertRaises(email_webmail.SogoError):
                email_webmail.enviar_email_webmail("destino@example.com", "Assunto", "<p>Mensagem</p>")
        self.assertEqual(fake.calls, [])
        self.assertTrue(fake.closed)


if __name__ == "__main__":
    unittest.main()
