import unittest

from main import _formatar_data, extrair_campos_pdf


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


if __name__ == "__main__":
    unittest.main()
