from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import fila_pipeline_unificado as pipeline
import pipeline_prompts
from fila_pipeline import ErroPermanente, _substituir_contextos

JOB_ID = "d" * 32


class TestValidacaoDoPipelineVindoDoCliente(unittest.TestCase):
    def test_tipo_de_etapa_desconhecido_e_rejeitado(self):
        with self.assertRaisesRegex(ErroPermanente, "não permitido"):
            pipeline._validar_etapas([{"id": "X", "tipo": "executar_qualquer_coisa", "prompt": "p"}])

    def test_quantidade_excessiva_de_etapas_e_rejeitada(self):
        etapas = [{"id": f"E{i}", "tipo": "geracao_json", "prompt": "p"} for i in range(pipeline.MAX_ETAPAS + 1)]
        with self.assertRaises(ErroPermanente):
            pipeline._validar_etapas(etapas)

    def test_identificador_invalido_e_rejeitado(self):
        with self.assertRaises(ErroPermanente):
            pipeline._validar_etapas([{"id": "../etc/passwd", "tipo": "geracao_json", "prompt": "p"}])

    def test_etapas_geradas_pelo_front_sao_aceitas(self):
        pipeline._validar_etapas([
            {"id": "AUDITORIA_MARCAS", "tipo": "auditoria_marcas"},
            {"id": "CONSULTA_HABILITACAO", "tipo": "consulta_habilitacao"},
            {"id": "GERACAO_DFD", "tipo": "geracao_dfd"},
            {"id": "GERACAO_ETP", "tipo": "geracao_etp"},
            {"id": "GERACAO_TR", "tipo": "geracao_tr"},
            {"id": "REVISAO_DFD", "tipo": "geracao_dfd"},
            {"id": "REVISAO_ETP", "tipo": "geracao_etp"},
            {"id": "REVISAO_TR", "tipo": "geracao_tr"},
        ])

    def test_pagamento_integrado_preserva_jobs_antigos_com_etapa_separada(self):
        dados_pagamento = {"PAGAMENTO_TIPO": "POR_ETAPAS"}
        self.assertTrue(
            pipeline._incluir_pagamento_no_tr(
                dados_pagamento,
                [{"id": "GERACAO_TR"}, {"id": "REVISAO_TR"}],
            )
        )
        self.assertFalse(
            pipeline._incluir_pagamento_no_tr(
                dados_pagamento,
                [{"id": "PAGAMENTO_ETAPAS"}, {"id": "GERACAO_TR"}],
            )
        )
        self.assertFalse(
            pipeline._incluir_pagamento_no_tr(
                {"PAGAMENTO_TIPO": "CONFORME_ENTREGAS"},
                [{"id": "GERACAO_TR"}],
            )
        )

    def test_etapa_legada_de_contratacao_direta_e_rejeitada(self):
        with self.assertRaisesRegex(ErroPermanente, "não permitido"):
            pipeline._validar_etapas([
                {"id": "CONTRATACAO_DIRETA", "tipo": "geracao_contratacao_direta"}
            ])

    def test_temperatura_e_limitada_e_tolera_valores_invalidos(self):
        self.assertEqual(pipeline._temperatura_valida(99, 0.3), 1.5)
        self.assertEqual(pipeline._temperatura_valida(-3, 0.3), 0.0)
        self.assertEqual(pipeline._temperatura_valida(None, 0.3), 0.3)
        self.assertEqual(pipeline._temperatura_valida("abc", 0.3), 0.3)
        self.assertEqual(pipeline._temperatura_valida(float("nan"), 0.3), 0.3)
        self.assertEqual(pipeline._temperatura_valida(0, 0.3), 0.0)


class TestRevisaoDocumentalPorCorrecoes(unittest.TestCase):
    def test_revisoes_usa_schema_de_correcoes_e_desativa_raciocinio(self):
        for etapa_id, tipo, documento in (
            ("REVISAO_DFD", "geracao_dfd", "DFD"),
            ("REVISAO_ETP", "geracao_etp", "ETP"),
            ("REVISAO_TR", "geracao_tr", "TR"),
        ):
            with self.subTest(etapa=etapa_id):
                opcoes = pipeline._opcoes_chamada_ia_etapa(tipo, etapa_id)
                self.assertNotIn("reasoning_effort", opcoes)
                self.assertNotIn("web_search", opcoes)
                formato = opcoes["response_format"]["json_schema"]
                self.assertTrue(formato["strict"])
                esquema = formato["schema"]
                self.assertEqual(esquema["required"], ["correcoes"])
                self.assertEqual(set(esquema["properties"]), {"correcoes"})
                correcoes = esquema["properties"]["correcoes"]
                self.assertEqual(correcoes["type"], "object")
                self.assertEqual(
                    set(correcoes["properties"]),
                    set(pipeline._campos_documento(documento)),
                )
                self.assertEqual(
                    correcoes["required"],
                    list(pipeline._campos_documento(documento)),
                )
                self.assertFalse(correcoes["additionalProperties"])
                for campo, definicao in correcoes["properties"].items():
                    if campo == "REQUISITOS_TR":
                        self.assertEqual(definicao["type"], ["array", "null"])
                        self.assertEqual(set(definicao["items"]["properties"]), {"nome", "justificativa"})
                        self.assertEqual(definicao["items"]["required"], ["nome", "justificativa"])
                    else:
                        self.assertEqual(definicao["type"], ["string", "null"])
                        self.assertEqual(definicao["minLength"], 1)

        opcoes_tr = pipeline._opcoes_chamada_ia_etapa(
            "geracao_tr",
            "REVISAO_TR",
            incluir_pagamento_etapas=True,
        )
        campos_tr = opcoes_tr["response_format"]["json_schema"]["schema"]["properties"]["correcoes"]["properties"]
        self.assertIn("PAGAMENTO", campos_tr)
        self.assertEqual(campos_tr["PAGAMENTO"]["type"], ["string", "null"])

    def test_validador_aceita_mapa_de_campos_com_null_para_campos_sem_alteracao(self):
        campos = {campo: None for campo in pipeline._campos_documento("DFD")}
        self.assertEqual(
            pipeline._validar_json_correcao_documento({"correcoes": campos}, "DFD"),
            {},
        )
        campos["JUSTIFICATIVA"] = "Texto corrigido."
        self.assertEqual(
            pipeline._validar_json_correcao_documento({"correcoes": campos}, "DFD"),
            {"JUSTIFICATIVA": "Texto corrigido."},
        )

    def test_validador_rejeita_campos_nao_permitidos_ausentes_ou_valores_invalidos(self):
        campos = {campo: None for campo in pipeline._campos_documento("DFD")}
        casos = []

        desconhecido = dict(campos)
        desconhecido["ADMIN_PASSWORD"] = "x"
        casos.append({"correcoes": desconhecido})

        ausente = dict(campos)
        ausente.pop("OBJETO")
        casos.append({"correcoes": ausente})

        vazio = dict(campos)
        vazio["JUSTIFICATIVA"] = "  "
        casos.append({"correcoes": vazio})

        nao_textual = dict(campos)
        nao_textual["JUSTIFICATIVA"] = 123
        casos.append({"correcoes": nao_textual})

        casos.append({"correcoes": []})

        for resposta in casos:
            with self.subTest(resposta=resposta), self.assertRaises(RuntimeError):
                pipeline._validar_json_correcao_documento(resposta, "DFD")

    def test_aplicacao_preserva_todos_os_campos_nao_corrigidos(self):
        original = {
            "OBJETO": "Objeto original.",
            "JUSTIFICATIVA": "Justificativa original.",
            "ESTIMATIVA_QUANTIDADES": "Memória de cálculo original.",
        }
        campos = {campo: None for campo in pipeline._campos_documento("DFD")}
        campos["JUSTIFICATIVA"] = "Justificativa corrigida."
        correcoes = pipeline._validar_json_correcao_documento(
            {"correcoes": campos},
            "DFD",
        )
        revisado = pipeline._aplicar_correcoes_documento(original, correcoes)
        self.assertEqual(revisado["JUSTIFICATIVA"], "Justificativa corrigida.")
        self.assertEqual(revisado["OBJETO"], original["OBJETO"])
        self.assertEqual(revisado["ESTIMATIVA_QUANTIDADES"], original["ESTIMATIVA_QUANTIDADES"])
        self.assertIsNot(revisado, original)

    def test_revisao_nao_serializa_documentos_que_nao_estao_no_prompt(self):
        resultados = {
            "DFD": {"OBJETO": "Objeto atual."},
            "ETP": object(),
            "TR": object(),
        }
        prompt = "Documento para revisão: __LICITA_PIPE_DFD__"
        resultado = _substituir_contextos(prompt, {}, resultados)
        self.assertIn('"OBJETO": "Objeto atual."', resultado)
        self.assertNotIn("__LICITA_PIPE_DFD__", resultado)


class TestChavesPermitidasDaIA(unittest.TestCase):
    def test_pagamento_por_etapas_mantem_somente_o_campo_pagamento(self):
        self.assertEqual(
            pipeline._validar_json_pagamento_etapas({"PAGAMENTO": "30% na entrega", "OBJETO": "adulterado"}),
            {"PAGAMENTO": "30% na entrega"},
        )
        with self.assertRaises(RuntimeError):
            pipeline._validar_json_pagamento_etapas({"OUTRO": "x"})


class TestFerramentasEmEtapasMecanicas(unittest.TestCase):
    def test_pipeline_define_temperature_1_para_geracao_dfd_etp_tr(self):
        dados = pipeline_prompts.montar_pipeline({})["__LICITA_PIPELINE__"]
        etapas = {etapa["id"]: etapa for etapa in dados["etapas"]}

        for etapa_id in ("GERACAO_DFD", "GERACAO_ETP", "GERACAO_TR"):
            with self.subTest(etapa=etapa_id):
                self.assertEqual(etapas[etapa_id]["temperature"], 1.0)

        for etapa_id in ("REVISAO_DFD", "REVISAO_ETP", "REVISAO_TR"):
            with self.subTest(etapa=etapa_id):
                self.assertEqual(etapas[etapa_id]["temperature"], 1.0)

    def test_falha_usa_a_ultima_etapa_realmente_em_execucao(self):
        job = {
            "current_stage": "GERACAO_DFD",
            "stage_history": [
                {"stage": "GERACAO_DFD", "status": "completed", "ended_at": "2026-12-14T10:00:00+00:00"},
                {"stage": "REVISAO_DFD", "status": "processing"},
            ],
        }
        self.assertEqual(pipeline._identificar_etapa_em_execucao(job), "REVISAO_DFD")

    def test_auditoria_de_marcas_usa_schema_estrito_sem_pesquisa_ou_raciocinio(self):
        opcoes = pipeline._opcoes_chamada_ia_etapa("auditoria_marcas")
        self.assertNotIn("reasoning_effort", opcoes)
        self.assertNotIn("web_search", opcoes)
        self.assertTrue(opcoes["response_format"]["json_schema"]["strict"])
        self.assertEqual(
            set(opcoes["response_format"]["json_schema"]["schema"]["properties"]),
            {"itens"},
        )
        item = opcoes["response_format"]["json_schema"]["schema"]["properties"]["itens"]["items"]
        self.assertIn("marca_identificada", item["required"])
        self.assertEqual(item["properties"]["marca_identificada"], {"type": "string"})

    def test_consulta_de_habilitacao_usa_web_search_reasoning_e_retorna_texto_contextual(self):
        opcoes = pipeline._opcoes_chamada_ia_etapa("consulta_habilitacao")
        self.assertEqual(opcoes["reasoning_effort"], "high")
        self.assertTrue(opcoes["web_search"])
        self.assertNotIn("response_format", opcoes)
        self.assertTrue(opcoes["retornar_texto"])
        self.assertIn("somente como contexto", opcoes["system_prompt"])

    def test_geracao_dfd_etp_tr_usa_schema_estrito_e_pensamento_juridico(self):
        opcoes = pipeline._opcoes_chamada_ia_etapa("geracao_unificada")
        self.assertEqual(opcoes["reasoning_effort"], "high")
        self.assertNotIn("web_search", opcoes)
        self.assertTrue(opcoes["response_format"]["json_schema"]["strict"])

    def test_revisao_final_usa_reasoning_effort_e_schema_estrito_sem_tools(self):
        opcoes = pipeline._opcoes_chamada_ia_etapa("geracao_unificada", "REVISAO_FINAL")
        self.assertEqual(opcoes["reasoning_effort"], "high")
        self.assertNotIn("web_search", opcoes)
        self.assertTrue(opcoes["response_format"]["json_schema"]["strict"])

    def test_schemas_por_documento_sao_estritos_e_exigem_campos_nao_vazios(self):
        for tipo, nome in (("geracao_dfd", "DFD"), ("geracao_etp", "ETP"), ("geracao_tr", "TR")):
            with self.subTest(documento=nome):
                opcoes = pipeline._opcoes_chamada_ia_etapa(tipo)
                self.assertEqual(opcoes["reasoning_effort"], "high")
                self.assertNotIn("web_search", opcoes)
                formato = opcoes["response_format"]
                self.assertTrue(formato["json_schema"]["strict"])
                bloco = formato["json_schema"]["schema"]["properties"][nome]
                self.assertTrue(bloco["required"])
                for campo, definicao in bloco["properties"].items():
                    if campo == "REQUISITOS_TR":
                        self.assertEqual(definicao["type"], "array")
                        self.assertEqual(set(definicao["items"]["properties"]), {"nome", "justificativa"})
                        self.assertEqual(definicao["items"]["required"], ["nome", "justificativa"])
                    else:
                        self.assertEqual(definicao["minLength"], 1)

    def test_validador_rejeita_campo_vazio_em_documento_individual(self):
        campos = pipeline._FASE_PREPARATORIA_CAMPOS["DFD"]
        resultado = {"DFD": {campo: "Conteúdo suficiente." for campo in campos}}
        self.assertEqual(pipeline._validar_json_documento(resultado, "DFD"), resultado)
        resultado["DFD"]["JUSTIFICATIVA"] = "  "
        with self.assertRaisesRegex(RuntimeError, "vazios"):
            pipeline._validar_json_documento(resultado, "DFD")

    def test_consulta_de_habilitacao_preserva_pesquisa_textual_para_contexto(self):
        resposta = {"PESQUISA": "Legislação aplicável, requisitos proporcionais e fontes oficiais."}
        self.assertEqual(pipeline._validar_pesquisa_habilitacao(resposta), resposta)

    def test_consulta_de_habilitacao_rejeita_pesquisa_textual_vazia(self):
        with self.assertRaisesRegex(RuntimeError, "conteúdo textual"):
            pipeline._validar_pesquisa_habilitacao({"PESQUISA": "  "})


class TestDensidadeDaFasePreparatória(unittest.TestCase):
    @staticmethod
    def _paragrafo(palavras: int) -> str:
        return " ".join(["fundamentação"] * palavras)

    def test_detecta_justificativa_com_paragrafo_unico_e_curto(self):
        bloco = {"JUSTIFICATIVA": self._paragrafo(75)}
        abaixo = pipeline._campos_abaixo_da_meta("DFD", bloco)
        self.assertIn("JUSTIFICATIVA", abaixo)
        self.assertTrue(any("parágrafo" in motivo for motivo in abaixo["JUSTIFICATIVA"]["motivos"]))
        self.assertEqual(abaixo["JUSTIFICATIVA"]["palavras_por_paragrafo"], [75])

    def test_aceita_justificativa_com_seis_paragrafos_no_piso(self):
        bloco = {"JUSTIFICATIVA": "\n\n".join(self._paragrafo(90) for _ in range(6))}
        self.assertEqual(pipeline._campos_abaixo_da_meta("DFD", bloco), {})

    def test_detecta_obrigacoes_curta_e_aceita_itens_completos(self):
        curtas = {"OBRIGACOES_CONTRATADA": "\n".join(self._paragrafo(18) for _ in range(10))}
        abaixo = pipeline._campos_abaixo_da_meta("TR", curtas)
        self.assertIn("OBRIGACOES_CONTRATADA", abaixo)
        completas = {"OBRIGACOES_CONTRATADA": "\n".join(self._paragrafo(30) for _ in range(10))}
        self.assertEqual(pipeline._campos_abaixo_da_meta("TR", completas), {})

    def test_schema_de_expansao_contem_apenas_os_campos_solicitados(self):
        schema = pipeline._json_schema_expansao_documento("DFD", ["JUSTIFICATIVA"])
        formato = schema["json_schema"]
        self.assertTrue(formato["strict"])
        self.assertEqual(formato["schema"]["required"], ["JUSTIFICATIVA"])
        self.assertEqual(set(formato["schema"]["properties"]), {"JUSTIFICATIVA"})

    def test_modelo_auto_exige_identificador_configurado(self):
        with patch.dict(os.environ, {"LICITA_MODELO_GERACAO": ""}, clear=False):
            with self.assertRaisesRegex(ErroPermanente, "LICITA_MODELO_GERACAO"):
                pipeline._resolver_modelo_geracao({}, {"model": "auto"})
        with patch.dict(os.environ, {"LICITA_MODELO_GERACAO": "modelo-documental"}, clear=False):
            self.assertEqual(
                pipeline._resolver_modelo_geracao({}, {"model": "auto"}),
                "modelo-documental",
            )


class TestAuditoriaMarcasEmLotes(unittest.TestCase):
    def test_auditoria_de_250_itens_e_dividida_em_chamadas_limitadas(self):
        itens = [
            {"numero": indice + 1, "descricao": f"Item de teste {indice + 1} " + ("descrição longa " * 10), "valor": 9999}
            for indice in range(250)
        ]
        dados = {
            "{{ITENS}}": json.dumps(itens, ensure_ascii=False),
            "INSTRUCOES_USUARIO": "Preservar a descrição técnica.",
        }
        lotes_recebidos = []

        def chamar_ia(prompt, model, temperature=1.0, **opcoes):
            bloco = prompt.split("DADOS DA CONTRATAÇÃO:\n", 1)[1]
            dados_prompt = json.loads(bloco)
            lote = json.loads(dados_prompt["{{ITENS}}"])
            lotes_recebidos.append(lote)
            return {
                "itens": [
                    {
                        "numero": item["numero"],
                        "marca_identificada": "",
                        "nome_revisado": item["descricao"],
                        "motivo": "Nenhuma marca sem justificativa identificada.",
                    }
                    for item in lote
                ]
            }, "modelo-lote"

        with patch.object(pipeline, "_chamar_ia", side_effect=chamar_ia):
            resultado, modelo = pipeline._auditar_marcas_em_lotes(
                "DADOS DA CONTRATAÇÃO:\n__LICITA_PIPE_DADOS_USUARIO__",
                dados,
                "auto",
                0.0,
                {},
            )

        self.assertEqual(len(lotes_recebidos), 8)
        self.assertTrue(all(0 < len(lote) <= pipeline.TAMANHO_LOTE_AUDITORIA_MARCAS for lote in lotes_recebidos))
        numeros = [item["numero"] for lote in lotes_recebidos for item in lote]
        self.assertEqual(numeros, [str(indice + 1) for indice in range(250)])
        self.assertEqual(len(resultado["itens"]), 250)
        self.assertEqual(modelo, "modelo-lote")
        self.assertNotIn('"valor":', json.dumps(lotes_recebidos, ensure_ascii=False))


class TestClassificacaoDeFalhasDeTransporte(unittest.TestCase):
    def test_stream_sem_finish_reason_e_retentavel(self):
        from fila_pipeline import ErroRetentavel

        self.assertFalse(pipeline._classificar_erro_permanente(
            ErroRetentavel("stream terminou sem informar finish_reason")
        ))


class TestErroPermanenteNaoRepete(unittest.TestCase):
    def _executar(self, erro, tentativas=1):
        with tempfile.TemporaryDirectory() as diretorio:
            raiz = Path(diretorio)
            processamento = raiz / f"{JOB_ID}.processing.json"
            processamento.write_text("{}", encoding="utf-8")
            job = {"job_id": JOB_ID, "status": "processing", "attempts": tentativas,
                   "email": "a@example.com", "current_stage": "FASE_PREPARATORIA", "dados_usuario": {}}
            with (
                patch.object(pipeline, "MAX_ATTEMPTS", 3),
                patch.object(pipeline, "SOGO_USERNAME", "licitacao@example.gov.br"),
                patch.object(pipeline, "_claim_next_job", return_value=(processamento, job)),
                patch.object(pipeline, "_process_pipeline", side_effect=erro),
                patch.object(pipeline, "_job_path", side_effect=lambda i, suffix="": raiz / f"{i}{suffix}.json"),
                patch.object(pipeline, "_artifact_path", side_effect=lambda i: raiz / f"{i}.artifact.zip"),
                patch.object(pipeline, "_write_json"),
                patch.object(pipeline, "_enviar_email_alerta_falha") as alertar,
            ):
                pipeline._process_one_job()
        return job, alertar

    def test_erro_permanente_falha_na_primeira_tentativa_e_alerta(self):
        job, alertar = self._executar(ErroPermanente("prompt grande demais"), tentativas=1)
        self.assertEqual(job["status"], "failed")
        alertar.assert_called_once()

    def test_erro_transitorio_continua_sendo_repetido(self):
        job, alertar = self._executar(RuntimeError("IA fora do ar"), tentativas=1)
        self.assertEqual(job["status"], "queued")
        alertar.assert_not_called()

    def test_excecao_com_texto_vazio_registra_o_tipo(self):
        job, _ = self._executar(TimeoutError(), tentativas=1)
        self.assertEqual(job["last_error"], "TimeoutError")


class TestRecuperacaoDeOrfaos(unittest.TestCase):
    def _preparar(self, raiz: Path, *, tentativas: int, idade: float):
        caminho = raiz / f"{JOB_ID}.processing.json"
        job = {"job_id": JOB_ID, "status": "processing", "attempts": tentativas, "current_stage": "FASE_PREPARATORIA",
               "stage_history": [{"stage": "FASE_PREPARATORIA", "started_at": "2026-01-01T00:00:00+00:00", "status": "processing"}],
               "attempt_history": [{"attempt": tentativas, "started_at": "2026-01-01T00:00:00+00:00", "status": "processing"}]}
        caminho.write_text(json.dumps(job), encoding="utf-8")
        antigo = time.time() - idade
        os.utime(caminho, (antigo, antigo))
        return caminho

    def _recuperar(self, raiz: Path):
        with (
            patch.object(pipeline, "QUEUE_DIR", raiz),
            patch.object(pipeline, "MAX_ATTEMPTS", 3),
            patch.object(pipeline, "_job_path", side_effect=lambda i, suffix="": raiz / f"{i}{suffix}.json"),
            patch.object(pipeline, "_artifact_path", side_effect=lambda i: raiz / f"{i}.artifact.zip"),
            patch.object(pipeline, "_write_json", side_effect=lambda c, d: c.write_text(json.dumps(d), encoding="utf-8")),
        ):
            return pipeline._recuperar_orfaos()

    def test_pedido_parado_e_reenfileirado(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            processamento = self._preparar(raiz, tentativas=1, idade=pipeline.STALE_PROCESSING_SECONDS + 60)
            self.assertEqual(self._recuperar(raiz), 1)
            self.assertFalse(processamento.exists())
            job = json.loads((raiz / f"{JOB_ID}.json").read_text(encoding="utf-8"))
            self.assertEqual(job["status"], "queued")
            self.assertIn("interrompido", job["last_error"])

    def test_pedido_em_execucao_recente_nao_e_tocado(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            processamento = self._preparar(raiz, tentativas=1, idade=30)
            self.assertEqual(self._recuperar(raiz), 0)
            self.assertTrue(processamento.exists())
            self.assertFalse((raiz / f"{JOB_ID}.json").exists())

    def test_pedido_sem_tentativas_restantes_vira_falha(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            self._preparar(raiz, tentativas=3, idade=pipeline.STALE_PROCESSING_SECONDS + 60)
            self.assertEqual(self._recuperar(raiz), 1)
            job = json.loads((raiz / f"{JOB_ID}.failed.json").read_text(encoding="utf-8"))
            self.assertEqual(job["status"], "failed")


class TestRecuperacaoDeOrfaosCancelados(unittest.TestCase):
    def test_orfao_com_cancelamento_pendente_e_cancelado_em_vez_de_reenfileirado(self):
        with tempfile.TemporaryDirectory() as pasta:
            raiz = Path(pasta)
            caminho = raiz / f"{JOB_ID}.processing.json"
            job = {"job_id": JOB_ID, "status": "processing", "attempts": 1, "current_stage": "FASE_PREPARATORIA"}
            caminho.write_text(json.dumps(job), encoding="utf-8")
            marcador = raiz / f"{JOB_ID}.cancel"
            marcador.write_text(json.dumps({"requested_by": "usuario"}), encoding="utf-8")
            antigo = time.time() - pipeline.STALE_PROCESSING_SECONDS - 60
            os.utime(caminho, (antigo, antigo))
            with (
                patch.object(pipeline, "QUEUE_DIR", raiz),
                patch.object(pipeline, "_job_path", side_effect=lambda i, suffix="": raiz / f"{i}{suffix}.json"),
                patch.object(pipeline, "_artifact_path", side_effect=lambda i: raiz / f"{i}.artifact.zip"),
                patch.object(pipeline, "_marcador_cancelamento", return_value=marcador),
                patch.object(pipeline, "_write_json", side_effect=lambda c, d: c.write_text(json.dumps(d), encoding="utf-8")),
            ):
                self.assertEqual(pipeline._recuperar_orfaos(), 1)
            cancelado = json.loads((raiz / f"{JOB_ID}.cancelled.json").read_text(encoding="utf-8"))
            self.assertEqual(cancelado["status"], "cancelled")
            self.assertFalse(caminho.exists())
            self.assertFalse((raiz / f"{JOB_ID}.json").exists())


class TestAnaliseDoTrPersistida(unittest.TestCase):
    def test_nova_tentativa_nao_repete_a_chamada_de_ia(self):
        with tempfile.TemporaryDirectory() as diretorio:
            raiz = Path(diretorio)

            def gerar_zip(*_):
                pasta = raiz / "gerados"
                pasta.mkdir(exist_ok=True)
                arquivo = pasta / "d.zip"
                arquivo.write_bytes(b"zip")
                return arquivo, "d.zip"

            job = {
                "job_id": JOB_ID, "email": "a@example.com", "status": "processing", "attempts": 1,
                "dados_usuario": {"{{ITENS}}": json.dumps([{"numero": 1, "qtd": 1, "valor": 10}])},
                "dados_ia": {"__LICITA_PIPELINE__": {
                    "documentos_anteriores": [{"tipo": "TR", "nome": "TR", "texto": "texto sem tabela nem total"}],
                    "etapas": [{"id": "ETAPA_1", "tipo": "geracao_json", "prompt": "P"}],
                }},
            }
            with (
                patch.dict("os.environ", {"LICITA_MODELO_GERACAO": "modelo-configurado"}),
                patch.object(pipeline, "_job_path", side_effect=lambda i, suffix="": raiz / f"{i}{suffix}.json"),
                patch.object(pipeline, "_artifact_path", side_effect=lambda i: raiz / f"{i}.artifact.zip"),
                patch.object(pipeline, "_write_json"),
                patch.object(pipeline, "_chamar_ia", return_value=({"CAMPO": "x"}, "m")),
                patch.object(pipeline, "gerar_zip", side_effect=gerar_zip),
                patch.object(pipeline, "verificar_documentos_gerados", return_value={"ok": True, "falhas": [], "avisos": [], "verificacoes": []}),
                patch.object(pipeline, "_enviar_email", side_effect=[RuntimeError("Webmail caiu"), None]),
            ):
                with self.assertRaisesRegex(RuntimeError, "Webmail caiu"):
                    pipeline._process_pipeline(job)
                self.assertNotIn("total_anterior_ia", job)
                pipeline._process_pipeline(job)

            self.assertEqual(job["status"], "sent")
            self.assertEqual(job["dados_ia"]["VALOR_ESTIMADO_APROXIMADO"], "R$ 10,00")


class TestHeartbeatEFimDeWorker(unittest.TestCase):
    def test_heartbeat_atualiza_mtime_do_job_em_processamento(self):
        with tempfile.TemporaryDirectory() as diretorio:
            caminho = Path(diretorio) / "job.processing.json"
            caminho.write_text("{}", encoding="utf-8")
            antigo = time.time() - 180
            os.utime(caminho, (antigo, antigo))
            self.assertTrue(pipeline._heartbeat_processing_file(caminho))
            self.assertGreater(caminho.stat().st_mtime, antigo)

    def test_recuperacao_de_orfaos_tem_limite_de_cinco_minutos(self):
        self.assertGreaterEqual(pipeline.STALE_PROCESSING_SECONDS, 300)
        self.assertLessEqual(pipeline.STALE_PROCESSING_SECONDS, 600)

    def test_worker_aceita_sinal_de_encerramento(self):
        pipeline._worker_stop_event.clear()
        with (
            patch.object(pipeline, "_worker_thread", None),
            patch.object(pipeline, "_worker_threads", []),
        ):
            self.assertTrue(pipeline.parar_worker(timeout=0))
        self.assertTrue(pipeline._worker_stop_event.is_set())
        pipeline._worker_stop_event.clear()

    def test_quantidade_de_workers_e_limitada_e_mantem_padrao_unitario(self):
        with patch.dict(os.environ, {"LICITA_QUEUE_WORKERS": "99"}):
            self.assertEqual(pipeline._quantidade_workers(), 4)
        with patch.dict(os.environ, {"LICITA_QUEUE_WORKERS": "2"}):
            self.assertEqual(pipeline._quantidade_workers(), 2)
        with patch.dict(os.environ, {"LICITA_QUEUE_WORKERS": "valor-invalido"}):
            self.assertEqual(pipeline._quantidade_workers(), 1)



if __name__ == "__main__":
    unittest.main()
