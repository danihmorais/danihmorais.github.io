import os
import tempfile
import unittest
from datetime import datetime

from docx import Document

from montador_variaveis import _valor_por_extenso, montar_variaveis_fixas
from processador_docx import (
    _aplicar_formatacao_markdown_avancado,
    _substituir_termo_referencia,
    preencher_documento,
)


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

    def test_termo_de_referencia_is_replaced_across_runs_case_insensitively(self):
        paragraph = Document().add_paragraph()
        paragraph.add_run("Data do Termo de ")
        paragraph.add_run("Referência e termo de referência.")

        _substituir_termo_referencia(paragraph)

        self.assertEqual(
            paragraph.text,
            "Data do Acervo de Projetos de Engenharia e Acervo de Projetos de Engenharia."
        )

    def test_tr_placeholder_uses_project_notice_instead_of_minuta_default(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            modelo = os.path.join(temp_dir, "modelo.docx")
            saida = os.path.join(temp_dir, "saida.docx")
            documento = Document()
            documento.add_paragraph("Termo de Referência")
            documento.add_paragraph("{{TR}}")
            tabela = documento.add_table(rows=1, cols=1)
            tabela.cell(0, 0).text = "{{TR}}"
            documento.save(modelo)

            preencher_documento(
                modelo,
                saida,
                {
                    "__SUBSTITUIR_TERMO_REFERENCIA__": True,
                    "__MINUTA_DOCUMENTOS_NAO_INSERIDOS__": True,
                    "{{TR}}": "arquivo-tr.docx",
                },
            )

            gerado = Document(saida)
            texto = "\n".join(paragrafo.text for paragrafo in gerado.paragraphs)
            texto += "\n" + "\n".join(
                celula.text for tabela in gerado.tables for linha in tabela.rows for celula in linha.cells
            )
            frase = (
                "Visando a adequada visualização, os arquivos de projetos e demais documentos "
                "de engenharia estão disponibilizados separadamente junto ao Edital no sítio "
                "eletrônico da Prefeitura e no PNCP."
            )
            self.assertEqual(texto.count(frase), 2)
            self.assertNotIn("Termo de Referência", texto)
            self.assertNotIn("Em virtude do princípio da economicidade", texto)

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
