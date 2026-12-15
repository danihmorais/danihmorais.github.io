import asyncio
import unittest
from unittest.mock import patch

import requests

import main
from main import SogoError, SogoSession, find_institutional_email, sanitize_email_html


class FakeResponse:
    def __init__(self, payload=None, url="https://webmail.saofrancisco.sp.gov.br/SOGo/test", status=200, content_type="application/json"):
        self.status_code = status
        self._payload = payload or {}
        self.url = url
        self.headers = {"Content-Type": content_type}

    def json(self):
        return self._payload


class FakeSogoHttp:
    def __init__(self, cookies=True, compose_content_type="application/json"):
        self.compose_content_type = compose_content_type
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
        }, url, status=201, content_type=self.compose_content_type)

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

    def test_sogo_compose_accepts_json_with_text_plain_content_type(self):
        http = FakeSogoHttp(compose_content_type="text/plain; charset=utf-8")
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
        with patch.object(main, "EMAIL_APP_PASSWORD", "expected-code"):
            with self.assertRaises(main.HTTPException) as missing_origin:
                asyncio.run(main.connect_webmail(origin=None, app_password="expected-code"))
            self.assertEqual(missing_origin.exception.status_code, 403)
            with self.assertRaises(main.HTTPException) as wrong_code:
                asyncio.run(main.connect_webmail(
                    origin="https://danihmorais.github.io",
                    app_password="wrong-code",
                ))
            self.assertEqual(wrong_code.exception.status_code, 401)

    def test_connect_returns_only_temporary_app_token(self):
        fake = FakeSogoHttp()
        with patch.object(main, "SOGO_PASSWORD", "test-password"), patch.object(
            main, "EMAIL_APP_PASSWORD", "app-code"
        ), patch("main.requests.Session", return_value=fake):
            data = asyncio.run(main.connect_webmail(
                origin="https://danihmorais.github.io",
                app_password="app-code",
            ))
            self.assertTrue(data["token"])
            self.assertNotIn("password", data)
            self.assertNotIn("cookies", data)
            self.assertNotIn("xsrf", data)
            status = asyncio.run(main.webmail_status(email_token=data["token"]))
            self.assertTrue(status["connected"])
            disconnected = asyncio.run(main.disconnect_webmail(
                origin="https://danihmorais.github.io",
                email_token=data["token"],
            ))
            self.assertFalse(disconnected["connected"])
            self.assertTrue(fake.closed)


if __name__ == "__main__":
    unittest.main()
