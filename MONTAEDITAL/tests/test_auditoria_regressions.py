import unittest
from datetime import datetime

from docx import Document

from montador_variaveis import _valor_por_extenso, montar_variaveis_fixas
from processador_docx import _aplicar_formatacao_markdown_avancado


class AuditoriaRegressionsTest(unittest.TestCase):
    def test_unclosed_double_asterisks_preserve_original_text(self):
        paragraph = Document().add_paragraph()
        paragraph.add_run("Valor estimado: **R$ 5.000,00")

        _aplicar_formatacao_markdown_avancado(paragraph)

        self.assertEqual(paragraph.text, "Valor estimado: **R$ 5.000,00")

    def test_unclosed_triple_asterisks_preserve_original_text(self):
        paragraph = Document().add_paragraph()
        paragraph.add_run("Texto: ***destaque sem fechamento")

        _aplicar_formatacao_markdown_avancado(paragraph)

        self.assertEqual(paragraph.text, "Texto: ***destaque sem fechamento")

    def test_closed_markdown_still_formats_and_preserves_text(self):
        paragraph = Document().add_paragraph()
        paragraph.add_run("Valor: **R$ 5.000,00**")

        _aplicar_formatacao_markdown_avancado(paragraph)

        self.assertEqual(paragraph.text, "Valor: R$ 5.000,00")
        self.assertTrue(any(run.bold for run in paragraph.runs))

    def test_year_placeholder_uses_current_year(self):
        result = montar_variaveis_fixas({"{{ANO}}": "1900"})
        self.assertEqual(result["{{ANO}}"], str(datetime.now().year))

    def test_electronic_modalities_do_not_insert_in_person_justification(self):
        for modality in ("PREGAO_ELETRONICO", "LEILAO_ELETRONICO"):
            with self.subTest(modality=modality):
                result = montar_variaveis_fixas({"{{MODALIDADE}}": modality})
                self.assertEqual(result["{{PRESENCIAL}}"], "")

    def test_in_person_justification_remains_for_in_person_modality(self):
        result = montar_variaveis_fixas({"{{MODALIDADE}}": "PREGAO_PRESENCIAL"})
        self.assertIn("art. 17", result["{{PRESENCIAL}}"])

    def test_currency_rounding_carries_cents_into_integer_part(self):
        self.assertEqual(_valor_por_extenso(10.996), "onze reais")


if __name__ == "__main__":
    unittest.main()
