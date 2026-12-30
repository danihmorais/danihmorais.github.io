import io
import unittest

from docx import Document as WordDocument
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT

from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from main import (
    BrowserSession,
    LOGIN_URL,
    _id_por_titulo_em_linhas,
    _confirmacao_gravacao,
    _avaliar_resultado_anexo,
    _formatar_conteudo_aviso,
    _formatar_paragrafo_word,
    _formatar_data,
    _abrir_painel_anexo,
    _options_anexo,
    ATTACHMENT_SELECT_ID,
    ATTACHMENT_SELECT_NAME,
    _url_gerenciar,
    AttachmentData,
    _formatar_hora,
    _valor_tipo_anexo_edital,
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
        self.assertEqual(result["numero"], "12")
        self.assertEqual(result["processo"], "44/2026")
        self.assertEqual(result["tipo"], "Pregão Eletrônico")
        self.assertIn("Contratação de empresa", result["objeto"])
        self.assertIn("fornecimento deverá ocorrer de forma parcelada", result["objeto"])
        self.assertNotIn("VALOR ESTIMADO TOTAL", result["objeto"])
        self.assertEqual(result["valor_estimado"], "R$ 607.820,99")
        self.assertEqual(result["data_sessao"], "2026-12-23")
        self.assertEqual(result["hora_sessao"], "09:30")

    def test_extracts_two_or_three_digit_numbers_without_the_year_in_fields(self):
        text = """
MODALIDADE: DISPENSA ELETRÔNICA Nº 123/2026
PROCESSO ADMINISTRATIVO: Nº 100/2026
"""
        result = extrair_campos_pdf(text, "edital.pdf")
        self.assertEqual(result["numero"], "123")
        self.assertEqual(result["tipo"], "Dispensa Eletrônica")
        self.assertEqual(result["processo"], "100/2026")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº 100/2026 - Dispensa nº 123/2026",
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
        self.assertEqual(result["numero"], "12")

    def test_dispensa_without_bll_or_electronic_reference_remains_dispensa(self):
        result = extrair_campos_pdf("DISPENSA Nº 12/2026", "edital.pdf")
        self.assertEqual(result["tipo"], "Dispensa")


    def test_ignores_long_modality_number_but_keeps_process_year(self):
        result = extrair_campos_pdf(
            """
PREGÃO ELETRÔNICO Nº 12345/2026
PROCESSO ADMINISTRATIVO Nº 1234/2026
""",
            "edital.pdf",
        )
        self.assertEqual(result["numero"], "")
        self.assertEqual(result["processo"], "1234/2026")
        self.assertEqual(
            result["titulo"],
            "Processo Administrativo nº 1234/2026 - Pregão Eletrônico nº XX/XXXX",
        )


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

    def test_confirms_ecrie_save_message_accent_insensitively(self):
        self.assertTrue(_confirmacao_gravacao("Sucesso Dados gravados com sucesso."))
        self.assertTrue(_confirmacao_gravacao("DADOS GRAVADOS COM SUCESSO!"))
        self.assertFalse(_confirmacao_gravacao("Erro ao gravar os dados."))

    def test_attachment_result_uses_the_ecrie_save_confirmation(self):
        result = _avaliar_resultado_anexo(
            "edital.pdf",
            "Dados gravados com sucesso.",
            {"save_confirmed": True},
        )
        self.assertTrue(result["confirmed"])
        self.assertTrue(result["save_confirmed"])
        self.assertFalse(result["filename_seen"])

    def test_attachment_result_accepts_success_dialog_from_ecrie(self):
        result = _avaliar_resultado_anexo(
            "edital.pdf",
            "Gerenciamento da licitação",
            {
                "dialogs": [{"type": "alert", "message": "Dados gravados com sucesso."}],
            },
        )
        self.assertTrue(result["confirmed"])
        self.assertTrue(result["save_confirmed"])

    def test_attachment_result_accepts_filename_in_the_attachment_list(self):
        result = _avaliar_resultado_anexo(
            "Edital-Pregao.pdf",
            "Arquivos anexados\nEdital-Pregao.pdf",
            {},
        )
        self.assertTrue(result["confirmed"])
        self.assertTrue(result["filename_seen"])

    def test_attachment_result_remains_pending_without_evidence(self):
        result = _avaliar_resultado_anexo(
            "edital.pdf",
            "Página de gerenciamento da licitação",
            {"response_received": True, "http_status": 200},
        )
        self.assertFalse(result["confirmed"])
        self.assertFalse(result["save_confirmed"])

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
            '<p style="text-align:center;font-size:12pt;font-family:\'Times New Roman\'"><strong>CLIQUE EM ARQUIVOS PARA BAIXAR O EDITAL</strong></p>',
            result,
        )
        self.assertIn("text-align:center", result)
        self.assertIn("<strong>AVISO DE LICITAÇÃO</strong>", result)
        self.assertIn("<u> Nº 12/2026</u>", result)
        self.assertIn("<em> Pregão Eletrônico</em>", result)
        self.assertIn("<table", result)
        self.assertIn('<td><p style="margin-top:0pt;margin-bottom:0pt">Item</p></td>', result)
        self.assertIn('<td><p style="margin-top:0pt;margin-bottom:0pt">Descrição</p></td>', result)

    def test_word_conversion_preserves_inherited_paragraph_styles_and_character_spacing(self):
        document = WordDocument()
        heading_style = document.styles["Heading 1"]
        heading_style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
        heading_style.paragraph_format.left_indent = 20 * 12700
        heading = document.add_paragraph()
        heading.style = heading_style
        run = heading.add_run("PREFEITURA MUNICIPAL")
        spacing = OxmlElement("w:spacing")
        spacing.set(qn("w:val"), "-10")
        run._r.get_or_add_rPr().append(spacing)

        result = _formatar_paragrafo_word(heading)

        self.assertIn("<h1", result)
        self.assertIn("text-align:center", result)
        self.assertIn("margin-left:20pt", result)
        self.assertIn("letter-spacing:-0.5pt", result)
        self.assertIn("<strong>", result)

    def test_word_conversion_preserves_clickable_hyperlinks(self):
        document = WordDocument()
        paragraph = document.add_paragraph("Consulte o ")
        relationship_id = paragraph.part.relate_to(
            "https://example.com/licitacao",
            RT.HYPERLINK,
            is_external=True,
        )
        hyperlink = OxmlElement("w:hyperlink")
        hyperlink.set(qn("r:id"), relationship_id)
        run = OxmlElement("w:r")
        run_properties = OxmlElement("w:rPr")
        underline = OxmlElement("w:u")
        underline.set(qn("w:val"), "single")
        run_properties.append(underline)
        run.append(run_properties)
        text_node = OxmlElement("w:t")
        text_node.text = "portal"
        run.append(text_node)
        hyperlink.append(run)
        paragraph._p.append(hyperlink)

        result = _formatar_paragrafo_word(paragraph)

        self.assertIn('<a href="https://example.com/licitacao">', result)
        self.assertIn("<u>", result)
        self.assertIn("portal", result)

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

    def test_accepts_and_rejects_24_hour_times(self):
        self.assertEqual(_formatar_hora("09:30"), "09:30")
        self.assertEqual(_formatar_hora("23:59"), "23:59")
        self.assertEqual(_formatar_hora(""), "")
        for value in ("12:30 PM", "24:00", "09:60", "9:30"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _formatar_hora(value)

    def test_attachment_type_is_the_exact_edital_option(self):
        options = [
            {"value": "1473", "label": "Anexos do Edital"},
            {"value": "883", "label": "EDITAL - RERRATIFICAÇÃO 01"},
            {"value": "760", "label": "Edital"},
        ]
        self.assertEqual(_valor_tipo_anexo_edital(options), "760")
        with self.assertRaisesRegex(ValueError, "exato"):
            _valor_tipo_anexo_edital(options[:2])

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

        self.assertFalse(
            BrowserSession._is_authenticated_url("http://ecrie.com.br/Sistema/Autenticado/")
        )

    def test_management_url_uses_the_created_ecrie_id(self):
        self.assertEqual(
            _url_gerenciar("69571"),
            "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=69571",
        )
        with self.assertRaises(ValueError):
            _url_gerenciar("69571/2026")

    def test_attachment_preserves_the_document_name_as_title(self):
        attachment = AttachmentData(
            titulo_anexo="edital-proteses-dentarias",
            data_anexo="11/12/2026",
        )
        self.assertEqual(attachment.titulo_anexo, "edital-proteses-dentarias")


    def test_publicador_uses_logo_png_for_brand_and_favicon(self):
        app_dir = Path(__file__).resolve().parents[1]
        page = (app_dir / "index.html").read_text(encoding="utf-8")

        logo = app_dir.parent / "assets" / "logo.png"
        workflow = (app_dir.parent / ".github" / "workflows" / "static.yml").read_text(encoding="utf-8")
        self.assertIn('href="/PUBLICADOR-EDITAIS/assets/logo.png?v=20261212-1"', page)
        self.assertIn('src="/PUBLICADOR-EDITAIS/assets/logo.png?v=20261212-1"', page)
        self.assertTrue(logo.is_file())
        self.assertTrue(logo.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertIn("cp assets/logo.png site/PUBLICADOR-EDITAIS/assets/logo.png", workflow)

    def test_object_field_resizes_and_success_message_links_to_municipal_portal(self):
        app_dir = Path(__file__).resolve().parents[1]
        page = (app_dir / "index.html").read_text(encoding="utf-8")
        script = (app_dir / "app.js").read_text(encoding="utf-8")
        styles = (app_dir / "styles.css").read_text(encoding="utf-8")

        self.assertIn('id="objeto" rows="3"', page)
        self.assertIn("resizeObjectField", script)
        self.assertIn('id="success-notice"', page)
        self.assertIn("Edital cadastrado com sucesso. Verifique em:", page)
        self.assertIn('href="https://saofrancisco.sp.gov.br/licitacao"', page)
        self.assertNotIn("created-summary", page)
        self.assertNotIn("manage-link", page)
        self.assertNotIn("Cadastro confirmado. Enviando automaticamente", script)
        self.assertIn(".form-grid textarea#objeto", styles)
        self.assertIn("showCompletionMessage()", script)

    def test_frontend_automatically_attaches_edital_and_uses_24_hour_fields(self):
        app_dir = Path(__file__).resolve().parents[1]
        page = (app_dir / "index.html").read_text(encoding="utf-8")
        script = (app_dir / "app.js").read_text(encoding="utf-8")

        self.assertNotIn('id="attachment-card"', page)
        self.assertIn('id="attachment-notice"', page)
        for field_id in ("hora", "hora-sessao"):
            self.assertIn(f'id="{field_id}" type="text"', page)
            self.assertIn("Informe a hora no formato 24 horas (HH:MM)", page)
        self.assertIn('api("/api/anexar"', script)
        self.assertIn("state.creationCompleted = true", script)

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


class PublicadorAsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_reads_attachment_options_from_the_exact_ecrie_select(self):
        options = [
            {"value": "973", "label": "Anexo", "selected": False},
            {"value": "1473", "label": "Anexos do Edital", "selected": False},
            {"value": "1001", "label": "ARQUIVO MAGNÉTICO.rar", "selected": False},
            {"value": "761", "label": "Ata", "selected": False},
            {"value": "762", "label": "Aviso", "selected": False},
            {"value": "849", "label": "Aviso de Dispensa", "selected": False},
            {"value": "855", "label": "Aviso de Dispensa - RERRATIFICAÇÃO 01", "selected": False},
            {"value": "763", "label": "Contrato", "selected": False},
            {"value": "760", "label": "Edital", "selected": False},
            {"value": "883", "label": "EDITAL - RERRATIFICAÇÃO 01", "selected": False},
            {"value": "884", "label": "Edital - RERRATIFICAÇÃO 01", "selected": False},
            {"value": "850", "label": "Esclarecimento", "selected": False},
            {"value": "851", "label": "Impugnação", "selected": False},
        ]
        page = Mock()
        page.evaluate = AsyncMock(return_value=options)

        result = await _options_anexo(page)

        self.assertEqual(result, options)
        script, args = page.evaluate.await_args.args
        self.assertIn("document.getElementById(fieldId)", script)
        self.assertIn('element.name === fieldName', script)
        self.assertEqual(args, {
            "fieldId": ATTACHMENT_SELECT_ID,
            "fieldName": ATTACHMENT_SELECT_NAME,
        })
        self.assertEqual(ATTACHMENT_SELECT_ID, "cphConteudoPagina_ddlTipoLicitacaoAnexo")
        self.assertEqual(
            ATTACHMENT_SELECT_NAME,
            "ctl00$cphConteudoPagina$ddlTipoLicitacaoAnexo",
        )

    async def test_triggers_hidden_attachment_link_through_aspnet_postback(self):
        import asyncio

        page = Mock()
        page.url = "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=69585"
        page.evaluate = AsyncMock(return_value={
            "triggered": True,
            "target": "ctl00$cphConteudoPagina$lnkDivAnexo",
            "argument": "",
            "href": "javascript:__doPostBack('ctl00$cphConteudoPagina$lnkDivAnexo','')",
            "hidden": True,
        })
        response = Mock(
            status=200,
            url=page.url,
        )
        response.headers = {"content-type": "text/html; charset=utf-8"}
        response.finished = AsyncMock()
        response_info = Mock()
        response_info.value = asyncio.sleep(0, result=response)

        class ExpectResponse:
            async def __aenter__(self):
                return response_info

            async def __aexit__(self, exc_type, exc, traceback):
                return False

        page.expect_response.return_value = ExpectResponse()

        await _abrir_painel_anexo(page)

        script = page.evaluate.await_args.args[0]
        self.assertIn('document.getElementById("cphConteudoPagina_lnkDivAnexo")', script)
        self.assertIn('form.querySelector(\'input[name="__EVENTTARGET"]\')', script)
        self.assertIn('form.querySelector(\'input[name="__EVENTARGUMENT"]\')', script)
        self.assertIn("HTMLFormElement.prototype.submit.call(form)", script)
        self.assertNotIn("window.__doPostBack(match[1], match[2])", script)
        self.assertNotIn("wait_for(state=\"visible\"", script)
        page.expect_response.assert_called_once()
        response.finished.assert_awaited_once()

    async def test_rejects_hidden_attachment_link_without_postback_target(self):
        page = Mock()
        page.url = "https://ecrie.com.br/Sistema/Autenticado/Licitacoes/Gerenciar.aspx?id=69585"
        page.evaluate = AsyncMock(return_value={
            "triggered": False,
            "reason": "href_sem_postback",
            "hidden": True,
        })

        class ExpectResponse:
            async def __aenter__(self):
                return Mock()

            async def __aexit__(self, exc_type, exc, traceback):
                return False

        page.expect_response.return_value = ExpectResponse()

        with self.assertRaisesRegex(RuntimeError, "postback de anexos"):
            await _abrir_painel_anexo(page)

    async def test_manual_login_starts_without_playwright(self):
        session = BrowserSession()
        session._wait_for_process = AsyncMock()
        session._wait_for_tcp = AsyncMock()
        session._read_cdp_targets = AsyncMock(return_value=[{"type": "page", "url": LOGIN_URL}])
        with (
            patch("main.shutil.which", return_value="/usr/bin/chromium"),
            patch("main.subprocess.Popen") as process,
            patch("main.async_playwright") as playwright,
        ):
            process.return_value.poll.return_value = None
            try:
                self.assertTrue(await session.start_login())
                self.assertFalse(await session.refresh_authentication())
                playwright.assert_not_called()
                self.assertIsNone(session.page)
            finally:
                process.return_value.poll.return_value = 0
                await session.close()

    async def test_attach_once_only_after_authenticated_page(self):
        session = BrowserSession()
        session.chromium_process = Mock()
        session.chromium_process.poll.return_value = None
        session.cdp_port = 9222
        url = "https://ecrie.com.br/Sistema/Autenticado/Inicio.aspx"
        session._read_cdp_targets = AsyncMock(side_effect=[
            [{"type": "iframe", "url": url}, {"type": "page", "url": LOGIN_URL}],
            [{"type": "page", "url": url}],
        ])
        page = Mock(url=url)
        page.is_closed.return_value = False
        browser = Mock(contexts=[Mock(pages=[Mock(url=LOGIN_URL), page])])
        with patch("main.async_playwright") as factory:
            driver = Mock()
            driver.chromium.connect_over_cdp = AsyncMock(return_value=browser)
            factory.return_value.start = AsyncMock(return_value=driver)
            self.assertFalse(await session.refresh_authentication())
            factory.assert_not_called()
            self.assertTrue(await session.refresh_authentication())
            self.assertIs(session.page, page)
            self.assertTrue(await session.refresh_authentication())
            driver.chromium.connect_over_cdp.assert_awaited_once()

    async def test_reject_login_page_if_authenticated_tab_disappears(self):
        session = BrowserSession()
        session.cdp_port = 9222
        browser = Mock(contexts=[Mock(pages=[Mock(url=LOGIN_URL)])])
        with patch("main.async_playwright") as factory:
            driver = Mock(stop=AsyncMock())
            driver.chromium.connect_over_cdp = AsyncMock(return_value=browser)
            factory.return_value.start = AsyncMock(return_value=driver)
            with self.assertRaisesRegex(RuntimeError, "aba autenticada"):
                await session._connect_automation()
            driver.stop.assert_awaited_once()
            self.assertIsNone(session.page)


if __name__ == "__main__":
    unittest.main()
