import unittest

from main import find_institutional_email, is_blocked_recipient, sanitize_email_html


class EmailBackendTests(unittest.TestCase):
    def test_institutional_prefeitura_address_is_blocked_case_insensitively(self):
        self.assertTrue(is_blocked_recipient("PREFEITURA@SAOFRANCISCO.SP.GOV.BR"))
        self.assertFalse(is_blocked_recipient("educacao@saofrancisco.sp.gov.br"))

    def test_email_html_removes_scripts_and_unsafe_attributes(self):
        html, text = sanitize_email_html(
            '<p onclick="alert(1)">Aviso <strong>importante</strong>'
            '<script>alert("x")</script><img src="x" onerror="alert(1)"></p>'
        )

        self.assertEqual(html, "<p>Aviso <strong>importante</strong></p>")
        self.assertEqual(text, "Aviso importante")

    def test_extracts_second_institutional_email_reference(self):
        content = (
            "E-mail institucional compras@saofrancisco.sp.gov.br "
            "E-mail institucional educacao@saofrancisco.sp.gov.br"
        )

        self.assertEqual(
            find_institutional_email(content),
            "educacao@saofrancisco.sp.gov.br",
        )

    def test_blocked_institutional_email_is_not_returned(self):
        content = (
            "E-mail institucional compras@saofrancisco.sp.gov.br "
            "E-mail institucional prefeitura@saofrancisco.sp.gov.br"
        )

        self.assertIsNone(find_institutional_email(content))


if __name__ == "__main__":
    unittest.main()
