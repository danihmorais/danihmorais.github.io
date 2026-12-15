from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

TEST_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TEST_ROOT))

import fila


class FilaTests(unittest.TestCase):
    def test_email_lista_marcas_removidas_e_alertas_de_verificacao_documental(self):
        import tempfile
        from unittest.mock import MagicMock, patch

        with tempfile.TemporaryDirectory() as diretorio:
            arquivo = Path(diretorio) / "documentos.zip"
            arquivo.write_bytes(b"zip de teste")
            smtp = MagicMock()
            smtp.__enter__.return_value = smtp
            auditoria = [{
                "numero": 2,
                "nome_original": "Pneu Michelin aro 15",
                "nome_revisado": "Pneu aro 15",
                "marca_identificada": "Michelin",
                "alterado": True,
                "motivo": "Marca explicitamente identificada.",
            }]
            verificacao = {
                "verificacoes": ["ETP: valor estimado de R$ 79.000,00 localizado."],
                "avisos": ["TR: vigência não localizada literalmente."],
            }
            with (
                patch.object(fila, "_smtp_client", return_value=smtp),
                patch.object(fila, "SMTP_FROM", "licitacao@example.gov.br"),
                patch.object(fila, "SMTP_USERNAME", "smtp@example.gov.br"),
                patch.object(fila, "SMTP_PASSWORD", "senha-de-teste"),
            ):
                fila._enviar_email(
                    "destinatario@example.com",
                    arquivo,
                    "documentos.zip",
                    "a" * 32,
                    auditoria,
                    verificacao,
                )

        mensagem = smtp.send_message.call_args.args[0]
        parte_texto = mensagem.get_body(preferencelist=("plain",))
        self.assertIsNotNone(parte_texto)
        corpo = parte_texto.get_content()
        self.assertIn("Pneu Michelin aro 15 -> Pneu aro 15", corpo)
        self.assertIn("Marca removida: Michelin", corpo)
        self.assertIn("ETP: valor estimado de R$ 79.000,00 localizado.", corpo)
        self.assertIn("ALERTA: TR: vigência não localizada literalmente.", corpo)

    def test_gerar_zip_corrige_escapes_de_quebra_nos_campos_ia(self):
        import shutil
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as diretorio_modelos:
            modelo = Path(diretorio_modelos) / "modelo.docx"
            modelo.write_bytes(b"modelo de teste")
            modificacoes_capturadas = {}

            def modificar_falso(_origem, destino, modificacoes):
                modificacoes_capturadas.update(modificacoes)
                Path(destino).write_bytes(b"documento de teste")

            with (
                patch.object(fila.config, "PASTA_MODELOS", diretorio_modelos),
                patch.object(fila.config, "BASE_FILES", ["modelo.docx"]),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip(
                    {},
                    {"CAMPO": "Primeiro parágrafo.\\nSegundo parágrafo.\\r\\nTerceiro parágrafo."},
                    "teste123",
                )
                try:
                    self.assertEqual(
                        modificacoes_capturadas["{{CAMPO}}"],
                        "Primeiro parágrafo.\nSegundo parágrafo.\nTerceiro parágrafo.",
                    )
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)

    def _modificacoes_de_gerar_zip(self, dados_usuario, dados_ia):
        import shutil
        import tempfile
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as diretorio_modelos:
            modelo = Path(diretorio_modelos) / "modelo.docx"
            modelo.write_bytes(b"modelo de teste")
            capturadas = {}

            def modificar_falso(_origem, destino, modificacoes):
                capturadas.update(modificacoes)
                Path(destino).write_bytes(b"documento de teste")

            with (
                patch.object(fila.config, "PASTA_MODELOS", diretorio_modelos),
                patch.object(fila.config, "BASE_FILES", ["modelo.docx"]),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip(dados_usuario, dados_ia, "teste123")
                shutil.rmtree(caminho_zip.parent, ignore_errors=True)
        return capturadas

    def test_gerar_zip_numera_documentos_adicionais_e_define_o_proximo_numero(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {},
            {
                "REQUISITOS_TR": (
                    "Atestado de capacidade técnica\n"
                    "(Documento 98) Certidão de regularidade fiscal estadual\n"
                    "2. Licença ambiental\n"
                    "Registro no conselho profissional"
                )
            },
        )
        self.assertEqual(
            modificacoes["{{REQUISITOS_TR}}"],
            "([[LICITA_BOLD]]Documento 11[[/LICITA_BOLD]]) Atestado de capacidade técnica\n"
            "([[LICITA_BOLD]]Documento 12[[/LICITA_BOLD]]) Certidão de regularidade fiscal estadual\n"
            "([[LICITA_BOLD]]Documento 13[[/LICITA_BOLD]]) Licença ambiental\n"
            "([[LICITA_BOLD]]Documento 14[[/LICITA_BOLD]]) Registro no conselho profissional",
        )
        self.assertEqual(
            modificacoes["{{XX}}"],
            "[[LICITA_BOLD]]15[[/LICITA_BOLD]]",
        )

    def test_gerar_zip_sem_documentos_adicionais_define_documento_11_como_proximo(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {},
            {"REQUISITOS_TR": "Não há documentos adicionais"},
        )
        self.assertEqual(modificacoes["{{REQUISITOS_TR}}"], fila.REMOVER_PARAGRAFO)
        self.assertEqual(
            modificacoes["{{XX}}"],
            "[[LICITA_BOLD]]11[[/LICITA_BOLD]]",
        )

    def test_requisitos_tr_estruturados_numera_somente_nomes_e_ignora_justificativas(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {},
            {
                "REQUISITOS_TR": [
                    {
                        "nome": "Licença ambiental",
                        "justificativa": "Necessária porque o objeto envolve atividade potencialmente poluidora.",
                    },
                    {
                        "nome": "Registro no conselho profissional",
                        "justificativa": "A atividade exige responsável técnico habilitado.",
                    },
                ]
            },
        )
        texto = modificacoes["{{REQUISITOS_TR}}"]
        self.assertIn("Documento 11", texto)
        self.assertIn("Licença ambiental", texto)
        self.assertIn("Documento 12", texto)
        self.assertIn("Registro no conselho profissional", texto)
        self.assertNotIn("Necessária porque", texto)
        self.assertNotIn("responsável técnico habilitado", texto)

    def test_requisitos_tr_com_frase_de_ausencia_nao_cria_documento(self):
        for frase in (
            "Não há documentos adicionais para esta contratação.",
            "Não foram identificados documentos complementares.",
            "Nenhuma exigência adicional para a contratação.",
        ):
            with self.subTest(frase=frase):
                modificacoes = self._modificacoes_de_gerar_zip({}, {"REQUISITOS_TR": frase})
                self.assertEqual(modificacoes["{{REQUISITOS_TR}}"], fila.REMOVER_PARAGRAFO)
                self.assertEqual(modificacoes["{{XX}}"], "[[LICITA_BOLD]]11[[/LICITA_BOLD]]")

    def test_gerar_zip_remove_requisitos_tr_quando_ia_omite_o_campo(self):
        modificacoes = self._modificacoes_de_gerar_zip({}, {})
        self.assertEqual(modificacoes["{{REQUISITOS_TR}}"], fila.REMOVER_PARAGRAFO)
        self.assertEqual(modificacoes["{{XX}}"], "[[LICITA_BOLD]]11[[/LICITA_BOLD]]")

    def test_placeholder_literal_na_saida_da_ia_nao_e_expandido(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {"{{GESTORES}}": "Nome do gestor cadastrado"},
            {"JUSTIFICATIVA": "A fiscalização será feita por {{GESTORES}}."},
        )
        self.assertEqual(
            modificacoes["{{JUSTIFICATIVA}}"],
            "A fiscalização será feita por {{GESTORES}}.",
        )

    def test_gerar_zip_aplica_justificativas_geradas_pela_ia_no_etp_e_no_tr(self):
        import shutil
        import tempfile
        from unittest.mock import patch

        dados_usuario = {
            "{{MODALIDADE}}": "DISPENSA_BLL",
            "{{CRITERIOS}}": "LOTE",
        }
        dados_ia = {
            "JUSTIFICATIVA_MODALIDADE": "A dispensa com disputa eletrônica na BLL permite registrar propostas e lances em ambiente eletrônico.",
            "JUSTIFICATIVA_CRITERIOS": "O menor preço por lote favorece a coordenação integrada dos itens agrupados.",
        }
        nomes_modelos = ["DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"]
        modificacoes_por_documento = {}

        with tempfile.TemporaryDirectory() as diretorio_modelos:
            for nome in nomes_modelos:
                (Path(diretorio_modelos) / nome).write_bytes(b"modelo de teste")

            def modificar_falso(_origem, destino, modificacoes):
                nome = Path(destino).name.removeprefix("Pronto_")
                modificacoes_por_documento[nome] = dict(modificacoes)
                Path(destino).write_bytes(b"documento de teste")

            with (
                patch.object(fila.config, "PASTA_MODELOS", diretorio_modelos),
                patch.object(fila.config, "BASE_FILES", nomes_modelos),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip(dados_usuario, dados_ia, "justificativas")
                try:
                    dfd = modificacoes_por_documento["DFD - BASE.docx"]
                    etp = modificacoes_por_documento["ETP - BASE.docx"]
                    tr = modificacoes_por_documento["TR - BASE.docx"]

                    self.assertEqual(etp["{{MODALIDADE}}"], dados_ia["JUSTIFICATIVA_MODALIDADE"])
                    self.assertEqual(etp["{{CRITERIOS}}"], dados_ia["JUSTIFICATIVA_CRITERIOS"])
                    self.assertEqual(etp["{{MODALIDADE_NOME}}"], "Dispensa Eletrônica com Lances (BLL)")
                    self.assertEqual(etp["{{CRITERIOS_NOME}}"], "Menor Preço por Lote")
                    self.assertEqual(dfd["{{MODALIDADE}}"], "Dispensa Eletrônica com Lances (BLL)")
                    self.assertEqual(dfd["{{CRITERIOS}}"], "Menor Preço por Lote")
                    self.assertEqual(tr["{{MODALIDADE}}"], dados_ia["JUSTIFICATIVA_MODALIDADE"])
                    self.assertEqual(tr["{{CRITERIOS}}"], dados_ia["JUSTIFICATIVA_CRITERIOS"])
                    self.assertEqual(tr["{{MODALIDADE_NOME}}"], "Dispensa Eletrônica com Lances (BLL)")
                    self.assertEqual(tr["{{CRITERIOS_NOME}}"], "Menor Preço por Lote")
                    for documento in (dfd, etp, tr):
                        self.assertNotIn("{{JUSTIFICATIVA_MODALIDADE}}", documento)
                        self.assertNotIn("{{JUSTIFICATIVA_CRITERIOS}}", documento)
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)

    def test_gerar_zip_aplica_regras_de_tabela_e_valor_exato_no_etp(self):
        import json
        import shutil
        import tempfile
        from unittest.mock import patch

        dados_usuario = {
            "{{ITENS}}": json.dumps([{
                "numero": 1,
                "descricao": "Papel A4",
                "un": "RESMA",
                "qtd": 10,
                "valor": 123.45,
            }], ensure_ascii=False),
            "PESQUISA_PRECOS_ORIGEM": "FORNECEDORES",
            "VALOR_ESTIMATIVO_PREVIO": "1200.00",
            "RAW_JUSTIFICATIVA_ESTIMATIVA_VALOR": "Estimativa a partir do consumo dos últimos exercícios.",
        }
        dados_ia = {
            "VALOR_ESTIMADO_APROXIMADO": "R$ 1.300,00",
            "JUSTIFICATIVA_ESTIMATIVA": "A estimativa global inicial foi fundamentada no consumo histórico e na previsão de atendimento da demanda.",
        }
        nomes_modelos = ["DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"]
        modificacoes_por_documento = {}

        with tempfile.TemporaryDirectory() as diretorio_modelos:
            for nome in nomes_modelos:
                (Path(diretorio_modelos) / nome).write_bytes(b"modelo de teste")

            def modificar_falso(_origem, destino, modificacoes):
                nome = Path(destino).name.removeprefix("Pronto_")
                modificacoes_por_documento[nome] = dict(modificacoes)
                Path(destino).write_bytes(b"documento de teste")

            with (
                patch.object(fila.config, "PASTA_MODELOS", diretorio_modelos),
                patch.object(fila.config, "BASE_FILES", nomes_modelos),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip(dados_usuario, dados_ia, "teste123")
                try:
                    dfd = modificacoes_por_documento["DFD - BASE.docx"]
                    etp = modificacoes_por_documento["ETP - BASE.docx"]
                    tr = modificacoes_por_documento["TR - BASE.docx"]

                    marcador = "__TABLE_CENTER_JUSTIFY__"
                    self.assertTrue(dfd["{{ITENS}}"].startswith(marcador))
                    dados_dfd = json.loads(dfd["{{ITENS}}"][len(marcador):])
                    self.assertIn("Vlr Unit.", dados_dfd[0])
                    self.assertIn("Total", dados_dfd[0])

                    self.assertTrue(etp["{{ITENS}}"].startswith(marcador))
                    dados_etp = json.loads(etp["{{ITENS}}"][len(marcador):])
                    self.assertEqual(list(dados_etp[0]), ["Item", "Descrição", "UN", "Qtd"])
                    self.assertEqual(dfd["{{VALOR_ESTIMADO}}"], "R$ 1.234,50")
                    self.assertEqual(etp["{{VALOR_ESTIMADO}}"], "R$ 1.234,50")
                    self.assertEqual(tr["{{VALOR_ESTIMADO}}"], "R$ 1.234,50")
                    self.assertEqual(etp["{{VALOR_ESTIMADO_APROXIMADO}}"], "R$ 1.200,00")
                    self.assertEqual(etp["{{VALOR_ESTIMATIVO_APROXIMADO}}"], "R$ 1.200,00")
                    self.assertEqual(
                        etp["{{JUSTIFICATIVA_ESTIMATIVA_VALOR}}"],
                        "A estimativa global inicial foi fundamentada no consumo histórico e na previsão de atendimento da demanda.",
                    )

                    self.assertTrue(tr["{{ITENS}}"].startswith("__TABLE__"))
                    dados_tr = json.loads(tr["{{ITENS}}"].replace("__TABLE__", "", 1))
                    self.assertIn("Vlr Unit.", dados_tr[0])
                    self.assertIn("Total", dados_tr[0])
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)

    def test_gerar_zip_pesquisa_exclusiva_pncp_usa_tabela_com_precos_e_justificativa_em_branco(self):
        import json
        import shutil
        import tempfile
        from unittest.mock import patch

        dados_usuario = {
            "{{ITENS}}": json.dumps([{
                "numero": 1,
                "descricao": "Papel A4",
                "un": "RESMA",
                "qtd": 10,
                "valor": 123.45,
            }], ensure_ascii=False),
            "PESQUISA_PRECOS_ORIGEM": "PNCP",
        }
        dados_ia = {
            "JUSTIFICATIVA_ESTIMATIVA": "Texto de justificativa que não deve aparecer no ETP.",
        }
        nomes_modelos = ["DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"]
        modificacoes_por_documento = {}

        with tempfile.TemporaryDirectory() as diretorio_modelos:
            for nome in nomes_modelos:
                (Path(diretorio_modelos) / nome).write_bytes(b"modelo de teste")

            def modificar_falso(_origem, destino, modificacoes):
                nome = Path(destino).name.removeprefix("Pronto_")
                modificacoes_por_documento[nome] = dict(modificacoes)
                Path(destino).write_bytes(b"documento de teste")

            with (
                patch.object(fila.config, "PASTA_MODELOS", diretorio_modelos),
                patch.object(fila.config, "BASE_FILES", nomes_modelos),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip(dados_usuario, dados_ia, "teste456")
                try:
                    etp = modificacoes_por_documento["ETP - BASE.docx"]
                    tr = modificacoes_por_documento["TR - BASE.docx"]
                    marcador = "__TABLE_CENTER_JUSTIFY__"
                    self.assertTrue(etp["{{ITENS}}"].startswith(marcador))
                    self.assertTrue(tr["{{ITENS}}"].startswith("__TABLE__"))
                    itens_etp = json.loads(etp["{{ITENS}}"][len(marcador):])
                    itens_tr = json.loads(tr["{{ITENS}}"].replace("__TABLE__", "", 1))
                    self.assertEqual(itens_etp, itens_tr)
                    self.assertEqual(itens_etp[0]["Vlr Unit."], "R$ 123,45")
                    self.assertEqual(itens_etp[0]["Total"], "R$ 1.234,50")
                    self.assertEqual(etp["{{VALOR_ESTIMADO_APROXIMADO}}"], "R$ 1.234,50")
                    self.assertEqual(etp["{{VALOR_ESTIMATIVO_APROXIMADO}}"], "R$ 1.234,50")
                    self.assertEqual(etp["{{JUSTIFICATIVA_ESTIMATIVA_VALOR}}"], "")
                    self.assertEqual(etp["{{JUSTIFICATIVA_ESTIMATIVA}}"], "")
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)

    def test_gerar_zip_sem_amostra_mantem_texto_fixo_mesmo_se_a_ia_devolver_amostra_tr(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {"{{AMOST}}": "nao"},
            {"AMOSTRA_TR": "Texto inventado pela IA sobre amostras."},
        )

        self.assertEqual(
            modificacoes["{{AMOSTRA_TR}}"],
            "Não há exigência de amostra para esta contratação.",
        )

    def test_gerar_zip_com_amostra_usa_a_redacao_detalhada_da_ia(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {"{{AMOST}}": "sim"},
            {"AMOSTRA_TR": "Os licitantes deverão entregar amostras em até 7 dias úteis."},
        )

        self.assertEqual(
            modificacoes["{{AMOSTRA_TR}}"],
            "Os licitantes deverão entregar amostras em até 7 dias úteis.",
        )


    def test_gerar_zip_remove_numeracao_escrita_pela_ia_nas_obrigacoes(self):
        modificacoes = self._modificacoes_de_gerar_zip(
            {},
            {
                "OBRIGACOES_CONTRATADA": (
                    "1. Entregar os materiais conforme as especificações aprovadas.\n"
                    "2) Comunicar imediatamente qualquer ocorrência relevante.\n"
                    "(3) Corrigir falhas identificadas pela fiscalização.\n"
                    "IV - Manter os registros necessários à comprovação da execução.\n"
                    "Item 5: Apresentar os documentos de recebimento.\n"
                    "**6.** Cumprir as condições estabelecidas no Termo de Referência."
                )
            },
        )
        esperado = (
            "Entregar os materiais conforme as especificações aprovadas.\n"
            "Comunicar imediatamente qualquer ocorrência relevante.\n"
            "Corrigir falhas identificadas pela fiscalização.\n"
            "Manter os registros necessários à comprovação da execução.\n"
            "Apresentar os documentos de recebimento.\n"
            "Cumprir as condições estabelecidas no Termo de Referência."
        )
        self.assertEqual(modificacoes["{{OBRIGACOES_CONTRATADA}}"], esperado)
        self.assertEqual(modificacoes["{{OBRIG_CONTRATADA}}"], esperado)

    def test_remove_barras_soltas_no_fim_dos_paragrafos_sem_alterar_barras_legitimas(self):
        texto = (
            "Primeiro parágrafo. /\n"
            "Segundo parágrafo/\n"
            "Uso de e/ou e referência 14/2026.\n"
            "https://exemplo.gov.br/\n"
        )

        self.assertEqual(
            fila._normalizar_texto_gerado(texto),
            "Primeiro parágrafo.\n"
            "Segundo parágrafo\n"
            "Uso de e/ou e referência 14/2026.\n"
            "https://exemplo.gov.br/\n",
        )

    def test_remove_barra_invertida_solta_no_fim_dos_paragrafos(self):
        texto = (
            "Primeiro parágrafo.\\\n"
            "Segundo parágrafo. \\ \n"
            "Terceiro parágrafo.\\/\n"
            "Caminho C:\\Pasta\\arquivo.docx e Lei 14.133/2021.\\"
        )

        self.assertEqual(
            fila._normalizar_texto_gerado(texto),
            "Primeiro parágrafo.\n"
            "Segundo parágrafo.\n"
            "Terceiro parágrafo.\n"
            "Caminho C:\\Pasta\\arquivo.docx e Lei 14.133/2021.",
        )

    def test_url_terminada_em_barra_continua_preservada_com_barra_invertida_junto(self):
        self.assertEqual(
            fila._normalizar_texto_gerado("Veja https://exemplo.gov.br/\n"),
            "Veja https://exemplo.gov.br/\n",
        )

    def test_resolve_placeholders_suporta_cadeias_maiores_que_tres_niveis(self):
        modificacoes = {
            "{{A}}": "{{B}}",
            "{{B}}": "{{C}}",
            "{{C}}": "{{D}}",
            "{{D}}": "{{E}}",
            "{{E}}": "valor final",
        }

        fila._resolver_placeholders(modificacoes)

        self.assertEqual(modificacoes["{{A}}"], "valor final")
        self.assertEqual(modificacoes["{{B}}"], "valor final")

    def test_resolve_placeholders_preserva_ciclos_sem_loop_infinito(self):
        modificacoes = {
            "{{A}}": "{{B}}",
            "{{B}}": "{{A}}",
        }

        fila._resolver_placeholders(modificacoes)

        self.assertIn("{{", modificacoes["{{A}}"])
        self.assertIn("{{", modificacoes["{{B}}"])

    def test_retry_tem_backoff_exponencial_e_respeita_retry_at(self):
        self.assertEqual(fila._retry_delay_seconds(1), 5)
        self.assertEqual(fila._retry_delay_seconds(2), 10)
        self.assertEqual(fila._retry_delay_seconds(3), 20)

        futuro = (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()
        passado = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        self.assertFalse(fila._retry_is_ready({"retry_at": futuro}))
        self.assertTrue(fila._retry_is_ready({"retry_at": passado}))
        self.assertTrue(fila._retry_is_ready({}))


    def test_alerta_de_falha_identifica_envio_e_destinatario(self):
        from unittest.mock import MagicMock, patch

        cliente = MagicMock()
        cliente.__enter__.return_value = cliente
        job = {
            "job_id": "a" * 32,
            "attempts": 3,
            "email": "destinatario@example.com",
            "current_stage": "ENVIO_EMAIL",
            "dados_usuario": {"{{OBJETO}}": "Aquisição de materiais"},
        }

        with (
            patch.object(fila, "SMTP_FROM", "licitacao@example.gov.br"),
            patch.object(fila, "SMTP_USERNAME", "smtp@example.gov.br"),
            patch.object(fila, "SMTP_PASSWORD", "senha-de-teste"),
            patch.object(fila, "_smtp_client", return_value=cliente),
        ):
            fila._enviar_email_alerta_falha(job, "Falha SMTP simulada")

        mensagem = cliente.send_message.call_args.args[0]
        self.assertEqual(mensagem["To"], "licitacao@example.gov.br")
        self.assertIn("LICITA.AI", mensagem["Subject"])
        texto = mensagem.get_content()
        self.assertIn("envio do e-mail ao destinatário", texto)
        self.assertIn("destinatario@example.com", texto)
        self.assertIn("Falha SMTP simulada", texto)
        cliente.login.assert_called_once_with("smtp@example.gov.br", "senha-de-teste")

    def test_alerta_de_falha_identifica_erro_de_geracao(self):
        from unittest.mock import MagicMock, patch

        cliente = MagicMock()
        cliente.__enter__.return_value = cliente
        job = {
            "job_id": "b" * 32,
            "attempts": 3,
            "email": "destinatario@example.com",
            "current_stage": "FASE_PREPARATORIA",
            "dados_usuario": {},
        }

        with (
            patch.object(fila, "SMTP_FROM", "licitacao@example.gov.br"),
            patch.object(fila, "_smtp_client", return_value=cliente),
        ):
            fila._enviar_email_alerta_falha(job, "Erro ao gerar DOCX")

        texto = cliente.send_message.call_args.args[0].get_content()
        self.assertIn("geração/processamento dos documentos", texto)
        self.assertIn("Erro ao gerar DOCX", texto)



    def test_gerar_zip_contem_apenas_documentos_da_fase_preparatoria(self):
        import shutil
        import tempfile
        import zipfile
        from unittest.mock import patch

        documentos = {
            "OBJETO": "Aquisição de materiais",
            "TIPO_OBJ": "Aquisição",
            "JUSTIFICATIVA": "Justificativa",
            "ESTIMATIVA_QUANTIDADES": "Estimativa",
            "RESULTADOS_ESPERADOS": "Resultados",
            "REQUISITOS_ETP": "Não há documentos adicionais",
            "SUBCONTRATACAO_ETP": "Vedada",
            "ME_EPP_ETP": "Aplicável",
            "JUSTIFICATIVA_PAC": "PAC",
            "JUSTIFICATIVA_MODALIDADE": "Justificativa da modalidade.",
            "MERCADO": "Mercado",
            "SOLUCAO": "Solução",
            "JUSTIFICATIVA_CRITERIOS": "Justificativa do critério.",
            "CRITERIOS_SUSTENTABILIDADE": "Sustentabilidade",
            "PROVIDENCIAS_CONT": "Providências",
            "CORRELATAS_INTER": "Correlatas",
            "JUSTIFICATIVA_ESTIMATIVA": "Estimativa",
            "GARANTIAS_ETP": "Garantias",
            "VISTORIA_ETP": "Vistoria dispensada",
            "AMOSTRA_ETP": "Amostra dispensada",
            "PARCELAMENTO": "Parcelamento",
            "CONCLUSAO": "Viável",
            "REQUISITOS_TR": "Não há documentos adicionais",
            "OBRIGACOES_CONTRATADA": "Obrigações",
            "GARANTIAS_TR": "Garantias",
            "EXECUCAO": "Execução",
            "PRAZO_EXEC": "Prazo",
            "LOCAL": "Local",
            "AMOSTRA_TR": "Amostra dispensada",
        }

        with tempfile.TemporaryDirectory() as modelos:
            for nome in ("DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"):
                (Path(modelos) / nome).write_bytes(b"modelo")

            def modificar_falso(_origem, destino, _modificacoes):
                Path(destino).write_bytes(b"docx")

            with (
                patch.object(fila.config, "PASTA_MODELOS", modelos),
                patch.object(fila.config, "BASE_FILES", ["DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"]),
                patch.object(fila, "modificar_documento", side_effect=modificar_falso),
            ):
                caminho_zip, _ = fila.gerar_zip({"{{AMOST}}": "nao"}, documentos, "revisao")
                try:
                    with zipfile.ZipFile(caminho_zip) as arquivo:
                        nomes = set(arquivo.namelist())
                    self.assertEqual(nomes, {
                        "Pronto_DFD - BASE.docx",
                        "Pronto_ETP - BASE.docx",
                        "Pronto_TR - BASE.docx",
                    })
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)



if __name__ == "__main__":
    unittest.main()
