import io
import unittest

from docx import Document as WordDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH

from pathlib import Path
from unittest.mock import Mock, patch

from main import (
    BrowserSession,
    ECRIE_CITY_VALUE,
    ECRIE_STATE_VALUE,
    _extrair_id_licitacao_url,
    _id_por_correspondencia,
    _is_gerenciar_path,
    _id_por_titulo_em_linhas,
    _confirmacao_gravacao,
    _formatar_conteudo_aviso,
    _formatar_data,
    extrair_campos_pdf,
)


class PublicadorParsingTests(unittest.TestCase):
    def test_extracts_title_object_value_and_session_from_edital(self):
        footer_text = """
PREGÃO ELETRÔNICO Nº 12/2026
PROCESSO ADMINISTRATIVO Nº 44/2026
SESSÃO PÚBLICA: a partir das 09h30min do dia 23/12/2026.
"""
        first_page = """
1. OBJETO:
Contratação de empresa para fornecimento de materiais de expediente
para atender às necessidades das unidades municipais.
O fornecimento deverá ocorrer de forma parcelada, conforme solicitações
da Administração, observadas todas as condições técnicas do edital.
VALOR ESTIMADO TOTAL DA CONTRATAÇÃO: R$ 607.820,99
"""
        result = extrair_campos_pdf(
            footer_text,
            "Pregao-12-2026.pdf",
            first_page_text=first_page,
        )
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
        )
        self.assertEqual(result["numero"], "12/2026")
        self.assertEqual(result["processo"], "44/2026")
        self.assertEqual(result["tipo"], "Pregão Eletrônico")
        self.assertIn("Contratação de empresa", result["objeto"])
        self.assertIn("fornecimento deverá ocorrer de forma parcelada", result["objeto"])
        self.assertNotIn("VALOR ESTIMADO TOTAL", result["objeto"])
        self.assertEqual(result["valor_estimado"], "R$ 607.820,99")
        self.assertEqual(result["data_sessao"], "2026-12-23")
        self.assertEqual(result["hora_sessao"], "09:30")

    def test_extracts_numbers_from_modalidade_label_and_long_process_number(self):
        text = """
MODALIDADE: DISPENSA ELETRÔNICA Nº 12345/2026
PROCESSO ADMINISTRATIVO: Nº 10000/2026
"""
        result = extrair_campos_pdf(text, "edital.pdf")
        self.assertEqual(result["numero"], "12345/2026")
        self.assertEqual(result["tipo"], "Dispensa Eletrônica")
        self.assertEqual(result["processo"], "10000/2026")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº 10000/2026 - Dispensa nº 12345/2026",
        )

    def test_uses_required_title_template_when_pdf_has_no_metadata_text(self):
        result = extrair_campos_pdf("", "edital_final.pdf")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº XX/XXXX - XX nº XX/XXXX",
        )
        self.assertEqual(result["objeto"], "")
        self.assertEqual(result["numero"], "")
        self.assertEqual(result["processo"], "")
        self.assertEqual(result["data_sessao"], "")
        self.assertEqual(result["hora_sessao"], "")

    def test_classifies_only_the_ten_supported_portal_types(self):
        supported_types = [
            "Chamada Pública",
            "Concorrência Eletrônica",
            "Concorrência Presencial",
            "Dispensa",
            "Dispensa Eletrônica",
            "Inexigibilidade",
            "Leilão Eletrônico",
            "Leilão Presencial",
            "Pregão Eletrônico",
            "Pregão Presencial",
        ]
        for tipo in supported_types:
            with self.subTest(tipo=tipo):
                result = extrair_campos_pdf(f"{tipo} nº 12/2026", "edital.pdf")
                self.assertEqual(result["tipo"], tipo)
                tipo_titulo = "Dispensa" if tipo == "Dispensa Eletrônica" else tipo
                self.assertEqual(
                    result["titulo"],
                    f"Processo Administrativo nº XX/XXXX - {tipo_titulo} nº 12/2026",
                )

    def test_dispensa_with_bll_reference_is_electronic(self):
        result = extrair_campos_pdf(
            "DISPENSA DE LICITAÇÃO Nº 12/2026. A disputa ocorrerá na plataforma BLL.",
            "edital.pdf",
        )
        self.assertEqual(result["tipo"], "Dispensa Eletrônica")
        self.assertEqual(result["numero"], "12/2026")

    def test_dispensa_without_bll_or_electronic_reference_remains_dispensa(self):
        result = extrair_campos_pdf("DISPENSA Nº 12/2026", "edital.pdf")
        self.assertEqual(result["tipo"], "Dispensa")


    def test_prefers_the_primary_electronic_bidding_modality_over_dispensa_mentions(self):
        text = """
PREGÃO ELETRÔNICO Nº 18/2026
PROCESSO ADMINISTRATIVO Nº 51/2026
As referências legais à dispensa de licitação não alteram a modalidade deste certame.
"""
        result = extrair_campos_pdf(text, "edital.pdf")
        self.assertEqual(result["tipo"], "Pregão Eletrônico")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº 51/2026 - Pregão Eletrônico nº 18/2026",
        )

    def test_first_page_modality_overrides_later_boilerplate_mentions(self):
        first_page = "PREGÃO ELETRÔNICO Nº 18/2026"
        full_text = (
            first_page
            + "\nEste edital contém referências gerais à dispensa de licitação."
        )
        result = extrair_campos_pdf(full_text, "edital.pdf", first_page_text=first_page)
        self.assertEqual(result["tipo"], "Pregão Eletrônico")


    def test_ignores_generic_first_page_dispensa_reference_when_the_modality_is_later(self):
        first_page = "As regras gerais sobre dispensa de licitação são aplicáveis quando cabível."
        full_text = (
            first_page
            + "\nPREGÃO ELETRÔNICO Nº 18/2026\nPROCESSO ADMINISTRATIVO Nº 51/2026"
        )
        result = extrair_campos_pdf(full_text, "edital.pdf", first_page_text=first_page)
        self.assertEqual(result["tipo"], "Pregão Eletrônico")

    def test_dispensa_eletronica_title_uses_only_dispensa(self):
        result = extrair_campos_pdf(
            "MODALIDADE: DISPENSA ELETRÔNICA Nº 12/2026",
            "edital.pdf",
        )
        self.assertEqual(result["tipo"], "Dispensa Eletrônica")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº XX/XXXX - Dispensa nº 12/2026",
        )

    def test_extracts_licitacao_id_from_case_insensitive_query_parameters(self):
        self.assertEqual(
            _extrair_id_licitacao_url(
                "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?ID=12345"
            ),
            "12345",
        )
        self.assertEqual(
            _extrair_id_licitacao_url(
                "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?IdLicitacao=9876"
            ),
            "9876",
        )

    def test_gerenciar_path_is_detected_with_python_string_suffix(self):
        self.assertTrue(
            _is_gerenciar_path(
                "/Sistema/Autenticado/Licitacoes/Gerenciar.aspx"
            )
        )
        self.assertTrue(
            _is_gerenciar_path(
                "/Sistema/Autenticado/Licitacoes/GERENCIAR.aspx"
            )
        )
        self.assertFalse(
            _is_gerenciar_path(
                "/Sistema/Autenticado/Licitacoes/Listagem.aspx"
            )
        )

    def test_confirms_ecrie_save_message_accent_insensitively(self):
        self.assertTrue(_confirmacao_gravacao("Sucesso Dados gravados com sucesso."))
        self.assertTrue(_confirmacao_gravacao("DADOS GRAVADOS COM SUCESSO!"))
        self.assertFalse(_confirmacao_gravacao("Erro ao gravar os dados."))

    def test_id_lookup_requires_a_matching_licitacao_row(self):
        links = [
            {
                "href": "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=321",
                "text": "Editar",
                "rowText": "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
            },
            {
                "href": "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=654",
                "text": "Editar",
                "rowText": "Processo Administrativo nº 45/2026 - Pregão Eletrônico nº 13/2026",
            },
        ]
        self.assertEqual(
            _id_por_correspondencia(
                links,
                "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
                "12/2026",
                "44/2026",
            ),
            "321",
        )

    def test_id_lookup_does_not_choose_an_unrelated_latest_link(self):
        links = [
            {
                "href": "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=321",
                "text": "Editar",
                "rowText": "Outro processo 99/2026",
            }
        ]
        self.assertIsNone(
            _id_por_correspondencia(links, "Processo Administrativo nº 44/2026", "12/2026", "44/2026")
        )

    def test_id_lookup_chooses_highest_id_when_duplicate_rows_match(self):
        links = [
            {
                "href": "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=654",
                "text": "Editar",
                "rowText": "Pregão Eletrônico nº 12/2026",
            },
            {
                "href": "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=321",
                "text": "Editar",
                "rowText": "Pregão Eletrônico nº 12/2026",
            },
        ]
        self.assertEqual(
            _id_por_correspondencia(links, numero="12/2026"),
            "654",
        )

    def test_listagem_id_lookup_searches_title_and_chooses_highest_matching_id(self):
        rows = [
            {
                "title": "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
                "rowText": "321 Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
                "id": "321",
            },
            {
                "title": "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
                "rowText": "654 Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
                "id": "654",
            },
            {
                "title": "Processo Administrativo nº 45/2026 - Pregão Eletrônico nº 13/2026",
                "rowText": "999 Processo Administrativo nº 45/2026 - Pregão Eletrônico nº 13/2026",
                "id": "999",
            },
        ]

        self.assertEqual(
            _id_por_titulo_em_linhas(
                rows,
                "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
            ),
            "654",
        )

    def test_listagem_id_lookup_does_not_return_id_for_different_title(self):
        rows = [
            {
                "title": "Processo Administrativo nº 45/2026 - Pregão Eletrônico nº 13/2026",
                "rowText": "999 Processo Administrativo nº 45/2026 - Pregão Eletrônico nº 13/2026",
                "id": "999",
            }
        ]

        self.assertIsNone(
            _id_por_titulo_em_linhas(
                rows,
                "Processo Administrativo nº 44/2026 - Pregão Eletrônico nº 12/2026",
            )
        )

    def test_listagem_id_lookup_ignores_non_numeric_ids(self):
        rows = [
            {
                "title": "Pregão Eletrônico nº 12/2026",
                "rowText": "ABC Pregão Eletrônico nº 12/2026",
                "id": "ABC",
            }
        ]

        self.assertIsNone(_id_por_titulo_em_linhas(rows, "Pregão Eletrônico nº 12/2026"))

    def test_formats_aviso_word_preserving_inline_styles_and_tables(self):
        document = WordDocument()
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.add_run("AVISO DE LICITAÇÃO").bold = True
        paragraph.add_run(" Nº 12/2026").underline = True
        paragraph.add_run(" Pregão Eletrônico").italic = True
        table = document.add_table(rows=1, cols=2)
        table.cell(0, 0).text = "Item"
        table.cell(0, 1).text = "Descrição"
        buffer = io.BytesIO()
        document.save(buffer)

        result = _formatar_conteudo_aviso(buffer.getvalue())

        self.assertIn(
            "<p><strong>CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL</strong></p>",
            result,
        )
        self.assertIn("<p style=\"text-align:center\">", result)
        self.assertIn("<strong>AVISO DE LICITAÇÃO</strong>", result)
        self.assertIn("<u> Nº 12/2026</u>", result)
        self.assertIn("<em> Pregão Eletrônico</em>", result)
        self.assertIn("<table", result)
        self.assertIn("<td><p>Item</p></td>", result)
        self.assertIn("<td><p>Descrição</p></td>", result)

    def test_rejects_invalid_aviso_word_document(self):
        with self.assertRaisesRegex(ValueError, "Word"):
            _formatar_conteudo_aviso("arquivo inválido".encode("utf-8"))

    def test_rejects_aviso_word_without_editable_text(self):
        document = WordDocument()
        buffer = io.BytesIO()
        document.save(buffer)

        with self.assertRaisesRegex(ValueError, "não contém texto editável"):
            _formatar_conteudo_aviso(buffer.getvalue())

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
