import unittest

from pathlib import Path

from main import (
    BrowserSession,
    ECRIE_CITY_VALUE,
    ECRIE_STATE_VALUE,
    _formatar_data,
    extrair_campos_pdf,
)


class PublicadorParsingTests(unittest.TestCase):
    def test_extracts_basic_licitacao_fields(self):
        text = """
PREGÃO ELETRÔNICO Nº 12/2026
PROCESSO ADMINISTRATIVO Nº 44/2026

OBJETO: Contratação de empresa para fornecimento de materiais de expediente
para atender às necessidades das unidades municipais.

JUSTIFICATIVA: A contratação é necessária para o funcionamento dos setores.
VALOR ESTIMADO: R$ 607.820,99
"""
        result = extrair_campos_pdf(text, "Pregao-12-2026.pdf")
        self.assertEqual(result["titulo"], "Pregao-12-2026")
        self.assertEqual(result["numero"], "12/2026")
        self.assertEqual(result["processo"], "44/2026")
        self.assertIn("Contratação de empresa", result["objeto"])
        self.assertEqual(result["valor_estimado"], "R$ 607.820,99")

    def test_uses_filename_when_pdf_has_no_metadata_text(self):
        result = extrair_campos_pdf("", "edital_final.pdf")
        self.assertEqual(result["titulo"], "edital final")
        self.assertEqual(result["objeto"], "")
        self.assertEqual(result["numero"], "")

    def test_formats_iso_date_for_ecrie(self):
        self.assertEqual(_formatar_data("2026-12-10"), "10/12/2026")

    def test_keeps_brazilian_date_format(self):
        self.assertEqual(_formatar_data("10/12/2026"), "10/12/2026")

    def test_rejects_invalid_date(self):
        with self.assertRaises(ValueError):
            _formatar_data("2026-99-99")

    def test_only_authenticated_ecrie_paths_trigger_automation_attach(self):
        self.assertTrue(
            BrowserSession._is_authenticated_url(
                "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx"
            )
        )
        self.assertTrue(
            BrowserSession._is_authenticated_url(
                "https://portal.ecrie.com.br/Sistema/Autenticado/Inicio.aspx"
            )
        )
        self.assertFalse(
            BrowserSession._is_authenticated_url("https://ecrie.com.br/Sistema/Default.aspx")
        )
        self.assertFalse(
            BrowserSession._is_authenticated_url("https://example.com/Sistema/Autenticado/")
        )

    def test_ecrie_location_values_are_configured(self):
        self.assertEqual(ECRIE_STATE_VALUE, "25")
        self.assertEqual(ECRIE_CITY_VALUE, "saofrancisco")

    def test_system_chromium_uses_local_debugging_and_temporary_profile(self):
        profile = Path("/tmp/publicador-test-profile")
        command = BrowserSession._build_chromium_command(
            "/usr/bin/chromium",
            profile,
            9234,
        )
        self.assertEqual(command[0], "/usr/bin/chromium")
        self.assertIn(f"--user-data-dir={profile}", command)
        self.assertIn("--remote-debugging-address=127.0.0.1", command)
        self.assertIn("--remote-debugging-port=9234", command)
        self.assertEqual(command[-1], "https://ecrie.com.br/Sistema/Default.aspx")
        self.assertFalse(any("enable-automation" in item for item in command))
        self.assertFalse(any(item.startswith("--headless") for item in command))


if __name__ == "__main__":
    unittest.main()
