import unittest
from unittest.mock import patch

import requests
from fastapi.testclient import TestClient

import main
from main import SogoError, SogoSession, find_institutional_email, sanitize_email_html


class FakeResponse:
    def __init__(self, payload=None, url="https://webmail.saofrancisco.sp.gov.br/SOGo/test", status=200):
        self.status_code = status
        self._payload = payload or {}
        self.url = url
        self.headers = {"Content-Type": "application/json"}

    def json(self):
        return self._payload


class FakeSogoHttp:
    def __init__(self, cookies=True):
        self.cookies = requests.cookies.RequestsCookieJar()
        if cookies:
            self.cookies.set("0xHIGHFLYxSOGo", "fake-session", domain="webmail.saofrancisco.sp.gov.br", path="/SOGo/")
            self.cookies.set("XSRF-TOKEN", "fake-xsrf", domain="webmail.saofrancisco.sp.gov.br", path="/SOGo/")
        self.posts = []
        self.gets = []
        self.closed = False

    def post(self, url, **kwargs):
        self.posts.append((url, kwargs))
        if url.endswith("/SOGo/connect"):
            return FakeResponse(url=url)
        if url.endswith("/save"):
            return FakeResponse({"uid": 123}, url)
        if url.endswith("/send"):
            return FakeResponse({"status": "success"}, url)
        raise AssertionError(url)

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        return FakeResponse({
            "accountId": "0", "mailboxPath": "Drafts", "draftId": "newDraft123-1"
        }, url, status=201)

    def close(self):
        self.closed = True


class EmailBackendTests(unittest.TestCase):
    def test_html_sanitization_removes_scripts_and_attributes(self):
        html, plain = sanitize_email_html('<p onclick="x">Aviso <strong>importante</strong><script>x</script></p>')
        self.assertEqual(html, "<p>Aviso <strong>importante</strong></p>")
        self.assertEqual(plain, "Aviso importante")

    def test_second_institutional_email_is_selected_and_blocked_email_is_rejected(self):
        text = "E-mail institucional compras@saofrancisco.sp.gov.br E-mail institucional contratos@saofrancisco.sp.gov.br"
        self.assertEqual(find_institutional_email(text), "contratos@saofrancisco.sp.gov.br")
        blocked = "E-mail institucional compras@saofrancisco.sp.gov.br E-mail institucional prefeitura@saofrancisco.sp.gov.br"
        self.assertIsNone(find_institutional_email(blocked))

    def test_sogo_login_compose_attachment_and_send_sequence(self):
        http = FakeSogoHttp()
        session = SogoSession("licitacao@saofrancisco.sp.gov.br", "not-a-real-password")
        session.http = http
        session.connect()
        session.send_one("CONTRATO 60.pdf", "fornecedor@example.com", b"%PDF-fake", "TESTE", "<p>TESTE</p>")
        self.assertTrue(http.posts[0][0].endswith("/SOGo/connect"))
        self.assertEqual(http.posts[0][1]["json"]["rememberLogin"], 0)
        self.assertTrue(http.gets[0][0].endswith("/Mail/0/compose"))
        save_url, save_args = http.posts[1]
        self.assertTrue(save_url.endswith("/Mail/0/folderDrafts/newDraft123-1/save"))
        self.assertIn("attachments", save_args["files"])
        self.assertEqual(save_args["headers"]["X-XSRF-TOKEN"], "fake-xsrf")
        send_url, send_args = http.posts[2]
        self.assertTrue(send_url.endswith("/Mail/0/folderDrafts/newDraft123-1/send"))
        self.assertEqual(send_args["json"]["to"], ["fornecedor@example.com"])
        self.assertEqual(send_args["json"]["cc"], [])
        self.assertEqual(send_args["json"]["bcc"], [])
        self.assertEqual(send_args["json"]["text"], "<p>TESTE</p>")

    def test_sogo_login_requires_both_session_cookies(self):
        http = FakeSogoHttp(cookies=False)
        session = SogoSession("licitacao@saofrancisco.sp.gov.br", "not-a-real-password")
        session.http = http
        with self.assertRaisesRegex(SogoError, "cookies necessários"):
            session.connect()

    def test_connect_rejects_missing_origin_and_wrong_app_password(self):
        with patch.object(main, "EMAIL_APP_PASSWORD", "expected-code"), TestClient(main.app) as client:
            self.assertEqual(client.post("/api/connect").status_code, 403)
            response = client.post("/api/connect", headers={
                "Origin": "https://danihmorais.github.io",
                "X-Email-App-Password": "wrong-code",
            })
            self.assertEqual(response.status_code, 401)

    def test_connect_returns_only_temporary_app_token(self):
        fake = FakeSogoHttp()
        with patch.object(main, "SOGO_PASSWORD", "test-password"), patch.object(
            main, "EMAIL_APP_PASSWORD", "app-code"
        ), patch("main.requests.Session", return_value=fake), TestClient(main.app) as client:
            response = client.post("/api/connect", headers={
                "Origin": "https://danihmorais.github.io",
                "X-Email-App-Password": "app-code",
            })
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertTrue(data["token"])
            self.assertNotIn("password", data)
            self.assertNotIn("cookies", data)
            self.assertNotIn("xsrf", data)
            status = client.get("/api/status", headers={"X-Email-Token": data["token"]})
            self.assertTrue(status.json()["connected"])
            disconnected = client.post("/api/disconnect", headers={
                "Origin": "https://danihmorais.github.io",
                "X-Email-Token": data["token"],
            })
            self.assertEqual(disconnected.status_code, 200)
            self.assertTrue(fake.closed)


if __name__ == "__main__":
    unittest.main()
