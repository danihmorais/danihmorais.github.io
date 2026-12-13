import json
import unittest

from fila_pipeline import ErroRetentavel, _aplicar_auditoria_marcas, _dados_para_prompt, _extrair_json, _resumir_documento_para_prompt, _substituir_contextos, _validar_json_geracao
from fila_pipeline_unificado import (
    _adicionar_documentos_de_referencia,
    _FASE_PREPARATORIA_CAMPOS,
    _json_schema_fase_preparatoria,
    _json_schema_itens_tr,
    _opcoes_chamada_ia_etapa,
    _montar_dados_ia_final,
    _validar_json_documento,
    _validar_json_unificado,
    _validar_pesquisa_habilitacao,
)


class TestFilaPipeline(unittest.TestCase):
    def test_metricas_ia_acumulam_tokens_e_duracao(self):
        from fila_pipeline import _registrar_metricas_ia, obter_metricas_ia

        antes = obter_metricas_ia()
        _registrar_metricas_ia(
            {"usage": {"prompt_tokens": 101, "completion_tokens": 23, "total_tokens": 124}},
            1.25,
            "modelo-teste",
        )
        depois = obter_metricas_ia()
        self.assertEqual(depois["calls"] - antes["calls"], 1)
        self.assertEqual(depois["prompt_tokens"] - antes["prompt_tokens"], 101)
        self.assertEqual(depois["completion_tokens"] - antes["completion_tokens"], 23)
        self.assertEqual(depois["total_tokens"] - antes["total_tokens"], 124)
        self.assertGreaterEqual(depois["duration_seconds"] - antes["duration_seconds"], 1.24)

    def test_documentos_de_referencia_entram_no_prompt_com_prioridade(self):
        prompt = _adicionar_documentos_de_referencia(
            "PROMPT BASE",
            [
                {
                    "tipo": "DFD",
                    "origem": "documento_anterior",
                    "nome": "DFD anterior.docx",
                    "texto": "Objeto anterior e justificativa relevante.",
                },
                {
                    "tipo": "TR",
                    "origem": "anexo_do_edital",
                    "nome": "Edital — ANEXO III - TERMO DE REFERÊNCIA",
                    "texto": "Condição operacional do TR anterior.",
                },
            ],
        )
        self.assertIn("DOCUMENTOS DE REFERÊNCIA PRIORITÁRIA", prompt)
        self.assertIn("principal referência factual e estrutural", prompt)
        self.assertIn("Objeto anterior e justificativa relevante.", prompt)
        self.assertIn("Condição operacional do TR anterior.", prompt)
        self.assertIn("dados atuais do usuário e as instruções atuais prevalecem", prompt)


    def test_documentos_de_referencia_entram_antes_das_instrucoes_atuais(self):
        prompt = (
            "CABEÇALHO\n\nDADOS DA CONTRATAÇÃO (JSON):\n__DADOS__\n\n"
            "INSTRUÇÕES DO USUÁRIO: considere somente orientações pertinentes.\n\n"
            "ETAPA: DOCUMENTO DE FORMALIZAÇÃO DE DEMANDA."
        )
        resultado = _adicionar_documentos_de_referencia(
            prompt,
            [{"tipo": "DFD", "nome": "DFD anterior", "texto": "Necessidade comprovada."}],
        )
        self.assertLess(
            resultado.index("DOCUMENTOS DE REFERÊNCIA PRIORITÁRIA"),
            resultado.index("INSTRUÇÕES DO USUÁRIO:"),
        )
        self.assertIn("Necessidade comprovada.", resultado)
        self.assertTrue(resultado.endswith("ETAPA: DOCUMENTO DE FORMALIZAÇÃO DE DEMANDA."))

    def test_documentos_de_referencia_usam_dados_como_fallback_sem_marcador_de_instrucoes(self):
        prompt = "TAREFA: revisar pagamento.\n\nDADOS:\n__LICITA_PIPE_DADOS_USUARIO__"
        resultado = _adicionar_documentos_de_referencia(
            prompt,
            [{"tipo": "TR", "nome": "TR anterior", "texto": "Pagamento por etapas."}],
        )
        self.assertLess(resultado.index("DOCUMENTOS DE REFERÊNCIA PRIORITÁRIA"), resultado.index("DADOS:"))
        self.assertIn("Pagamento por etapas.", resultado)

    def test_substitui_contextos(self):
        texto = "DFD={{DFD}} ET={{ETP}} CONSULTA={{CONSULTA}} DADOS={{DADOS}} STAGES={{STAGES}}"
        resultado = _substituir_contextos(
            texto.replace("{{DFD}}", "__LICITA_PIPE_DFD__")
            .replace("{{ETP}}", "__LICITA_PIPE_ETP__")
            .replace("{{CONSULTA}}", "__LICITA_PIPE_CONSULTA_HABILITACAO__")
            .replace("{{DADOS}}", "__LICITA_PIPE_DADOS_USUARIO__")
            .replace("{{STAGES}}", "__LICITA_PIPE_ETAPAS__"),
            {"{{OBJETO}}": "Aquisição de bens"},
            {
                "DFD": {"OBJETO": "Aquisição"},
                "ETP": {"MERCADO": "Análise"},
                "CONSULTA_HABILITACAO": {"DOCUMENTOS_ADICIONAIS_HABILITACAO": [], "CONCLUSAO": "Requisitos gerais suficientes."},
            },
        )
        self.assertIn('"OBJETO": "Aquisição"', resultado)
        self.assertIn('"MERCADO": "Análise"', resultado)
        self.assertIn('"DOCUMENTOS_ADICIONAIS_HABILITACAO": []', resultado)
        self.assertIn('"{{OBJETO}}": "Aquisição de bens"', resultado)

    def test_saneia_base64_antes_de_inserir_dados_no_prompt(self):
        segredo = "QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo="
        dados = {
            "{{DOTACAO}}": "__IMG__" + segredo + chr(10) + "Fonte 123.456.789/0001-00",
            "{{CAMINHO_IMAGEM_DOTACAO}}": "data:image/png;base64," + segredo,
            "RAW_PAC": "campo interno",
        }
        saneado = _dados_para_prompt(dados)
        self.assertNotIn(segredo, json.dumps(saneado))
        self.assertIn("2 imagem(ns)", saneado["{{DOTACAO}}"])
        self.assertIn("Fonte 123.456.789/0001-00", saneado["{{DOTACAO}}"])
        self.assertNotIn("{{CAMINHO_IMAGEM_DOTACAO}}", saneado)
        self.assertEqual(saneado["RAW_PAC"], "campo interno")

        prompt = _substituir_contextos("__LICITA_PIPE_DADOS_USUARIO__", dados, {})
        self.assertNotIn(segredo, prompt)
        self.assertIn("Fonte 123.456.789/0001-00", prompt)

    def test_resumo_de_itens_e_lotes_limita_o_contexto_sem_alterar_dados_originais(self):
        itens = [
            {
                "numero": indice + 1,
                "descricao": f"Material de teste {indice + 1} " + ("descrição técnica extensa " * 8),
                "un": "UN" if indice % 2 == 0 else "CX",
                "qtd": 2,
                "valor": 1234.56,
            }
            for indice in range(250)
        ]
        lotes = [
            {
                "nome": f"Lote {indice + 1}",
                "itens": itens[indice * 10:(indice + 1) * 10],
            }
            for indice in range(25)
        ]
        dados = {
            "{{ITENS}}": json.dumps(itens, ensure_ascii=False),
            "LOTES_DADOS": json.dumps(lotes, ensure_ascii=False),
        }

        resumo = _dados_para_prompt(dados)
        serializado = json.dumps(resumo, ensure_ascii=False)

        self.assertNotIn("{{ITENS}}", resumo)
        self.assertNotIn("LOTES_DADOS", resumo)
        self.assertEqual(resumo["RESUMO_ITENS"]["quantidade_total_de_itens"], 250)
        self.assertEqual(len(resumo["RESUMO_ITENS"]["itens_exemplificativos"]), 30)
        self.assertEqual(resumo["RESUMO_ITENS"]["itens_exemplificativos"][-1]["numero"], "250")
        self.assertEqual(resumo["RESUMO_ITENS"]["distribuicao_por_unidade"]["UN"]["itens"], 125)
        self.assertEqual(resumo["LOTES_RESUMO"]["quantidade_total_de_lotes"], 25)
        self.assertNotIn('"valor":', serializado)
        self.assertNotIn("descrição técnica extensa " * 8, serializado)
        self.assertEqual(len(json.loads(dados["{{ITENS}}"])), 250)

    def test_substitui_contextos_resumidos_de_dfd_e_etp(self):
        resultado = _substituir_contextos(
            "__LICITA_PIPE_DFD_RESUMO__\\n__LICITA_PIPE_ETP_RESUMO__",
            {},
            {
                "DFD": {
                    "OBJETO": "Aquisição de materiais",
                    "JUSTIFICATIVA": "Reposição de estoque",
                    "CAMPO_LONGO": "Não deve entrar no resumo.",
                },
                "ETP": {
                    "REQUISITOS_ETP": "Qualificação proporcional.",
                    "GARANTIAS_ETP": "Garantia de 12 meses.",
                    "CAMPO_LONGO": "Não deve entrar no resumo.",
                },
            },
        )
        self.assertIn("Aquisição de materiais", resultado)
        self.assertIn("Qualificação proporcional.", resultado)
        self.assertNotIn("Não deve entrar no resumo.", resultado)


    def test_extrair_json(self):
        resultado = _extrair_json('texto antes {"ok": "sim",} texto depois')
        self.assertEqual(resultado, {"ok": "sim"})

    def test_extrair_json_corrige_barras_invalidas_sem_alterar_escapes_validos(self):
        bruto = r'{"caminho": "C:\Licita\edital.docx", "expressao": "x\q + y", "quebra": "linha\nseguinte", "unicode": "\u00e7"}'
        resultado = _extrair_json(bruto)
        self.assertEqual(resultado["caminho"], r"C:\Licita\edital.docx")
        self.assertEqual(resultado["expressao"], r"x\q + y")
        self.assertEqual(resultado["quebra"], "linha\nseguinte")
        self.assertEqual(resultado["unicode"], "ç")

    def test_extrair_json_corrige_quebras_de_linha_cruas_em_strings(self):
        bruto = """{"texto":"linha
seguinte"}"""
        resultado = _extrair_json(bruto)
        self.assertEqual(resultado["texto"], "linha\nseguinte")

    def test_valida_json(self):
        self.assertEqual(_validar_json_geracao({"A": "texto"}), {"A": "texto"})
        with self.assertRaises(RuntimeError):
            _validar_json_geracao({"A": ""})

    def test_json_unificado_exige_exatamente_dfd_etp_tr_com_campos_textuais(self):
        campos = {
            "DFD": ["OBJETO", "TIPO_OBJ", "JUSTIFICATIVA", "ESTIMATIVA_QUANTIDADES", "RESULTADOS_ESPERADOS"],
            "ETP": [
                "REQUISITOS_ETP", "SUBCONTRATACAO_ETP", "ME_EPP_ETP", "JUSTIFICATIVA_PAC", "MERCADO",
                "SOLUCAO", "CRITERIOS_SUSTENTABILIDADE",
                "PROVIDENCIAS_CONT", "CORRELATAS_INTER",
                "JUSTIFICATIVA_ESTIMATIVA", "GARANTIAS_ETP", "VISTORIA_ETP", "AMOSTRA_ETP",
                "PARCELAMENTO", "CONCLUSAO",
            ],
            "TR": [
                "REQUISITOS_TR", "OBRIGACOES_CONTRATADA",
                "GARANTIAS_TR", "EXECUCAO", "PRAZO_EXEC", "LOCAL", "AMOSTRA_TR",
            ],
        }
        valido = {bloco: {campo: "Texto válido." for campo in nomes} for bloco, nomes in campos.items()}
        valido["TR"]["REQUISITOS_TR"] = []
        self.assertEqual(_validar_json_unificado(valido), valido)
        with self.assertRaisesRegex(RuntimeError, "exatamente DFD, ETP e TR"):
            _validar_json_unificado({"DFD": {}, "ETP": {}, "OUTRO": {}})
        incompleto = {bloco: dict(conteudo) for bloco, conteudo in valido.items()}
        incompleto["DFD"].pop("TIPO_OBJ")
        with self.assertRaisesRegex(RuntimeError, "campos ausentes"):
            _validar_json_unificado(incompleto)
        vazio = {bloco: dict(conteudo) for bloco, conteudo in valido.items()}
        vazio["ETP"]["REQUISITOS_ETP"] = ""
        with self.assertRaisesRegex(RuntimeError, "vazios"):
            _validar_json_unificado(vazio)

    def test_auditoria_apenas_remove_marca_explicitamente_identificada(self):
        dados = {"{{ITENS}}": json.dumps([{"numero": 1, "descricao": "Pneu Michelin aro 15"}])}
        resposta = {"itens": [{
            "numero": 1,
            "marca_identificada": "Michelin",
            "nome_revisado": "Pneu aro 15",
            "motivo": "Marca identificada sem justificativa técnica.",
        }]}
        novos_dados, auditoria = _aplicar_auditoria_marcas(dados, resposta)
        itens = json.loads(novos_dados["{{ITENS}}"])
        self.assertEqual(itens[0]["descricao"], "Pneu aro 15")
        self.assertTrue(auditoria["itens"][0]["alterado"])
        self.assertEqual(auditoria["itens"][0]["marca_identificada"], "Michelin")

    def test_auditoria_nao_remove_especificacoes_nem_inverte_negacao(self):
        descricoes = [
            "LUVA DE PROCEDIMENTO NITRÍLICA SEM LÁTEX TAMANHO M",
            "Cadeira Giratória Sem Braços",
            "PAPEL SULFITE A4 ALCALINO",
            "Notebook 16 GB RAM SSD 512 GB tela 15,6 não recondicionado",
        ]
        dados = {"{{ITENS}}": json.dumps([
            {"numero": indice + 1, "descricao": descricao}
            for indice, descricao in enumerate(descricoes)
        ], ensure_ascii=False)}
        respostas = [
            ("LUVA DE PROCEDIMENTO LÁTEX TAMANHO M", "NITRÍLICA SEM"),
            ("Cadeira Braços", "Giratória Sem"),
            ("PAPEL A4", "SULFITE ALCALINO"),
            ("Notebook SSD 512 GB tela recondicionado", "não recondicionado"),
        ]
        resposta = {"itens": [
            {
                "numero": indice + 1,
                "marca_identificada": marca,
                "nome_revisado": revisado,
                "motivo": "Remoção proposta.",
            }
            for indice, (revisado, marca) in enumerate(respostas)
        ]}
        novos_dados, auditoria = _aplicar_auditoria_marcas(dados, resposta)
        itens = json.loads(novos_dados["{{ITENS}}"])
        self.assertEqual([item["descricao"] for item in itens], descricoes)
        self.assertTrue(all(not item["alterado"] for item in auditoria["itens"]))

    def test_auditoria_remove_marca_em_minusculas_ou_na_primeira_palavra_quando_identificada(self):
        descricoes = ["chamex papel sulfite A4", "HP toner preto"]
        dados = {"{{ITENS}}": json.dumps([
            {"numero": indice + 1, "descricao": descricao}
            for indice, descricao in enumerate(descricoes)
        ], ensure_ascii=False)}
        resposta = {"itens": [
            {"numero": "1", "marca_identificada": "chamex", "nome_revisado": "papel sulfite A4", "motivo": "Marca confirmada."},
            {"numero": "2", "marca_identificada": "HP", "nome_revisado": "toner preto", "motivo": "Marca confirmada."},
        ]}
        novos_dados, auditoria = _aplicar_auditoria_marcas(dados, resposta)
        itens = json.loads(novos_dados["{{ITENS}}"])
        self.assertEqual([item["descricao"] for item in itens], ["papel sulfite A4", "toner preto"])
        self.assertTrue(all(item["alterado"] for item in auditoria["itens"]))

    def test_auditoria_nao_remove_palavra_sem_identificacao_explicita(self):
        descricao = "PAPEL SULFITE A4 ALCALINO"
        dados = {"{{ITENS}}": json.dumps([{"numero": 1, "descricao": descricao}])}
        resposta = {"itens": [{
            "numero": 1,
            "marca_identificada": "",
            "nome_revisado": "PAPEL A4",
            "motivo": "Parece marca por estar em maiúsculas.",
        }]}
        novos_dados, auditoria = _aplicar_auditoria_marcas(dados, resposta)
        self.assertEqual(json.loads(novos_dados["{{ITENS}}"])[0]["descricao"], descricao)
        self.assertFalse(auditoria["itens"][0]["alterado"])


class TestAutomaticModelResolution(unittest.TestCase):
    def test_json_syntax_error_triggers_one_repair_attempt(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta_invalida = MagicMock()
        resposta_invalida.status_code = 200
        resposta_invalida.json.return_value = {
            "choices": [{
                "message": {"content": '{"primeiro":"texto" "segundo":"texto"}'},
                "finish_reason": "stop",
            }],
            "model": "modelo-teste",
        }
        resposta_corrigida = MagicMock()
        resposta_corrigida.status_code = 200
        resposta_corrigida.json.return_value = {
            "choices": [{
                "message": {"content": '{"primeiro":"texto","segundo":"texto"}'},
                "finish_reason": "stop",
            }],
            "model": "modelo-teste",
        }

        with (
            patch.object(pipeline, "API_LITELLM_URL", "http://litellm.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.side_effect = [resposta_invalida, resposta_corrigida]
            resultado, modelo = pipeline._chamar_ia("prompt de teste", "modelo-teste")

        self.assertEqual(resultado, {"primeiro": "texto", "segundo": "texto"})
        self.assertEqual(modelo, "modelo-teste")
        self.assertEqual(cliente.post.call_count, 2)
        payload_correcao = cliente.post.call_args.kwargs["json"]
        self.assertNotIn("enable_tools", payload_correcao)
        self.assertNotIn("enable_thinking", payload_correcao)
        self.assertNotIn("max_tokens", payload_correcao)
        self.assertNotIn("max_completion_tokens", payload_correcao)
        self.assertIn("JSON_MALFORMADO", payload_correcao["messages"][1]["content"])

    def test_resposta_truncada_e_identificada_sem_tentar_reparar(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 200
        resposta.json.return_value = {
            "choices": [{
                "message": {"content": '{"incompleto":'},
                "finish_reason": "length",
            }],
            "model": "modelo-teste",
        }

        with (
            patch.object(pipeline, "API_LITELLM_URL", "http://litellm.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente_http.return_value.__enter__.return_value.post.return_value = resposta
            with self.assertRaisesRegex(pipeline.ErroPermanente, "geração já foi dividida por documento"):
                pipeline._chamar_ia("prompt de teste", "modelo-teste")

        cliente_http.return_value.__enter__.return_value.post.assert_called_once()

    def test_erro_400_do_provedor_e_permanente(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 400
        resposta.text = '{"error":"invalid schema"}'

        with (
            patch.object(pipeline, "API_LITELLM_URL", "http://litellm.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente_http.return_value.__enter__.return_value.post.return_value = resposta
            with self.assertRaises(pipeline.ErroPermanente):
                pipeline._chamar_ia("prompt de teste", "modelo-teste")

    def test_erro_503_do_provedor_permanece_retentavel(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 503
        resposta.text = '{"error":"temporarily unavailable"}'

        with (
            patch.object(pipeline, "API_LITELLM_URL", "http://litellm.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente_http.return_value.__enter__.return_value.post.return_value = resposta
            with self.assertRaises(RuntimeError) as contexto:
                pipeline._chamar_ia("prompt de teste", "modelo-teste")
        self.assertNotIsInstance(contexto.exception, pipeline.ErroPermanente)

    def test_schema_estrito_nao_dispara_reparo_json_automatico(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 200
        resposta.json.return_value = {
            "choices": [{"message": {"content": "{json incompleto"}}],
            "model": "modelo-teste",
        }
        with patch.object(pipeline, "_post_ia", return_value=resposta) as chamada:
            with self.assertRaises(pipeline.JSONCorrompidoError):
                pipeline._chamar_ia(
                    "prompt",
                    "modelo-teste",
                    response_format={"type": "json_schema", "json_schema": {"strict": True}},
                )
        chamada.assert_called_once()

    def test_stream_unsloth_preserva_finish_reason_de_truncamento(self):
        from unittest.mock import MagicMock
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 200
        resposta.iter_lines.return_value = [
            'data: {"choices":[{"delta":{"content":"resultado"},"finish_reason":null}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"length"}]}',
            "data: [DONE]",
        ]
        cliente = MagicMock()
        cliente.stream.return_value.__enter__.return_value = resposta

        resultado = pipeline._post_ia_unsloth_stream(
            cliente,
            "http://unsloth.test/v1/chat/completions",
            headers={},
            payload={},
            modelo="modelo-teste",
        )

        self.assertEqual(resultado["choices"][0]["message"]["content"], "resultado")
        self.assertEqual(resultado["choices"][0]["finish_reason"], "length")

    def test_stream_unsloth_sem_finish_reason_nao_e_considerado_completo(self):
        from unittest.mock import MagicMock
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 200
        resposta.iter_lines.return_value = [
            'data: {"choices":[{"delta":{"content":"resultado"},"finish_reason":null}]}',
            "data: [DONE]",
        ]
        cliente = MagicMock()
        cliente.stream.return_value.__enter__.return_value = resposta

        with self.assertRaisesRegex(ErroRetentavel, "sem informar finish_reason"):
            pipeline._post_ia_unsloth_stream(
                cliente,
                "http://unsloth.test/v1/chat/completions",
                headers={},
                payload={},
                modelo="modelo-teste",
            )

    def test_modelo_automatico_consulta_litellm_antes_da_completion(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        model_list = MagicMock()
        model_list.status_code = 200
        model_list.json.return_value = {"data": [{"id": "modelo-virtual-principal"}]}

        completion = MagicMock()
        completion.status_code = 200
        completion.json.return_value = {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "model": "modelo-virtual-principal",
        }

        with (
            patch.object(pipeline, "API_LITELLM_URL", "https://gateway.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.get.return_value = model_list
            cliente.post.return_value = completion
            resultado, modelo = pipeline._chamar_ia("prompt de teste", "auto")

        self.assertEqual(resultado, {"ok": True})
        self.assertEqual(modelo, "modelo-virtual-principal")
        cliente.get.assert_called_once_with(
            "https://gateway.test/litellm/v1/models",
            headers={"Content-Type": "application/json", "Authorization": "Bearer chave-de-teste"},
        )
        cliente.post.assert_called_once()
        self.assertEqual(cliente.post.call_args.args[0], "https://gateway.test/litellm/v1/chat/completions")
        self.assertEqual(cliente.post.call_args.kwargs["json"]["model"], "modelo-virtual-principal")

    def test_modelo_auto_e_resolvido_antes_de_enviar_ao_litellm(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        model_list = MagicMock()
        model_list.status_code = 200
        model_list.json.return_value = {"data": [{"id": "modelo-virtual-principal"}]}
        completion = MagicMock()
        completion.status_code = 200
        completion.json.return_value = {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "model": "modelo-virtual-principal",
        }

        with (
            patch.object(pipeline, "API_LITELLM_URL", "https://gateway.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.get.return_value = model_list
            cliente.post.return_value = completion
            resultado, modelo = pipeline._chamar_ia("prompt de teste", "auto")

        self.assertEqual(resultado, {"ok": True})
        self.assertEqual(modelo, "modelo-virtual-principal")
        self.assertEqual(cliente.post.call_args.kwargs["json"]["model"], "modelo-virtual-principal")


class TestStaleQueueCancellation(unittest.TestCase):
    def test_cancel_finishes_abandoned_processing_job_instead_of_leaving_cancelling_forever(self):
        import json
        import tempfile
        from datetime import datetime, timedelta, timezone
        from pathlib import Path
        from unittest.mock import patch
        import fila

        job_id = "d" * 32
        with tempfile.TemporaryDirectory() as directorio:
            raiz = Path(directorio)
            antigo = (datetime.now(timezone.utc) - timedelta(hours=614)).isoformat()
            job = {
                "job_id": job_id,
                "status": "processing",
                "created_at": antigo,
                "started_at": antigo,
                "last_attempt_started_at": antigo,
                "current_stage_started_at": antigo,
                "email": "teste@example.com",
            }
            with patch.object(fila, "QUEUE_DIR", raiz):
                fila._write_json(fila._job_path(job_id, ".processing"), job)
                estado = fila.cancel_job(job_id, "admin")
                self.assertEqual(estado, "cancelled")
                cancelado = json.loads(fila._job_path(job_id, ".cancelled").read_text(encoding="utf-8"))
                self.assertEqual(cancelado["status"], "cancelled")
                self.assertEqual(cancelado["cancelled_by"], "admin")
                self.assertTrue((raiz / f"{job_id}.cancel").exists())
                self.assertFalse(fila._job_path(job_id, ".processing").exists())

    def test_fase_preparatoria_configura_json_schema_estrito_com_raciocinio(self):
        opcoes = _opcoes_chamada_ia_etapa("geracao_unificada")
        self.assertNotIn("enable_tools", opcoes)
        self.assertEqual(opcoes["reasoning_effort"], "high")
        self.assertNotIn("web_search", opcoes)
        self.assertEqual(opcoes["response_format"], _json_schema_fase_preparatoria())
        self.assertEqual(opcoes["response_format"]["type"], "json_schema")
        self.assertEqual(opcoes["response_format"]["json_schema"]["name"], "fase_preparatoria")
        self.assertTrue(opcoes["response_format"]["json_schema"]["strict"])

        schema = opcoes["response_format"]["json_schema"]["schema"]
        self.assertEqual(set(schema["properties"]), {"DFD", "ETP", "TR"})
        self.assertEqual(set(schema["required"]), {"DFD", "ETP", "TR"})
        self.assertFalse(schema["additionalProperties"])

        for nome, campos in {
            "DFD": {"OBJETO", "TIPO_OBJ", "JUSTIFICATIVA", "ESTIMATIVA_QUANTIDADES", "RESULTADOS_ESPERADOS"},
            "ETP": {
                "REQUISITOS_ETP", "SUBCONTRATACAO_ETP", "ME_EPP_ETP", "JUSTIFICATIVA_PAC", "MERCADO",
                "SOLUCAO", "CRITERIOS_SUSTENTABILIDADE",
                "PROVIDENCIAS_CONT", "CORRELATAS_INTER",
                "JUSTIFICATIVA_ESTIMATIVA", "GARANTIAS_ETP", "VISTORIA_ETP", "AMOSTRA_ETP",
                "PARCELAMENTO", "CONCLUSAO",
            },
            "TR": {
                "REQUISITOS_TR", "OBRIGACOES_CONTRATADA",
                "GARANTIAS_TR", "EXECUCAO", "PRAZO_EXEC", "LOCAL", "AMOSTRA_TR",
            },
        }.items():
            bloco = schema["properties"][nome]
            self.assertEqual(set(bloco["properties"]), campos)
            self.assertEqual(set(bloco["required"]), campos)
            self.assertFalse(bloco["additionalProperties"])
            if nome == "TR":
                requisitos = bloco["properties"]["REQUISITOS_TR"]
                self.assertEqual(requisitos["type"], "array")
                self.assertEqual(set(requisitos["items"]["properties"]), {"nome", "justificativa"})
                self.assertEqual(requisitos["items"]["required"], ["nome", "justificativa"])
                self.assertFalse(requisitos["items"]["additionalProperties"])
                demais = {campo: schema_campo for campo, schema_campo in bloco["properties"].items() if campo != "REQUISITOS_TR"}
                self.assertTrue(all(item == {"type": "string"} for item in demais.values()))
            else:
                self.assertTrue(all(item == {"type": "string"} for item in bloco["properties"].values()))

    def test_amostra_tr_sai_do_schema_e_da_validacao_quando_nao_ha_amostra(self):
        com_amostra = _json_schema_fase_preparatoria()["json_schema"]["schema"]["properties"]["TR"]
        sem_amostra = _json_schema_fase_preparatoria(exigir_amostra_tr=False)["json_schema"]["schema"]["properties"]["TR"]

        self.assertIn("AMOSTRA_TR", com_amostra["properties"])
        self.assertIn("AMOSTRA_TR", com_amostra["required"])
        self.assertNotIn("AMOSTRA_TR", sem_amostra["properties"])
        self.assertNotIn("AMOSTRA_TR", sem_amostra["required"])
        self.assertEqual(set(com_amostra["properties"]) - set(sem_amostra["properties"]), {"AMOSTRA_TR"})
        # Somente o campo do TR muda: o ETP continua com AMOSTRA_ETP.
        etp = _json_schema_fase_preparatoria(exigir_amostra_tr=False)["json_schema"]["schema"]["properties"]["ETP"]
        self.assertIn("AMOSTRA_ETP", etp["required"])

        opcoes = _opcoes_chamada_ia_etapa("geracao_unificada", "FASE_PREPARATORIA", exigir_amostra_tr=False)
        self.assertEqual(
            opcoes["response_format"],
            _json_schema_fase_preparatoria(exigir_amostra_tr=False),
        )

    def test_validacao_sem_amostra_nao_exige_amostra_tr_e_descarta_o_que_vier(self):
        sem_amostra = _json_schema_fase_preparatoria(exigir_amostra_tr=False)["json_schema"]["schema"]["properties"]
        valido = {
            bloco: {campo: "Texto válido." for campo in definicao["properties"]}
            for bloco, definicao in sem_amostra.items()
        }
        valido["TR"]["REQUISITOS_TR"] = []

        self.assertEqual(_validar_json_unificado(valido, exigir_amostra_tr=False), valido)
        # Por padrão (amostra exigida) o campo continua obrigatório.
        with self.assertRaisesRegex(RuntimeError, "campos ausentes: AMOSTRA_TR"):
            _validar_json_unificado(valido)

        com_extra = {bloco: dict(conteudo) for bloco, conteudo in valido.items()}
        com_extra["TR"]["AMOSTRA_TR"] = "Redação da IA que não deve ser aproveitada."
        resultado = _validar_json_unificado(com_extra, exigir_amostra_tr=False)
        self.assertNotIn("AMOSTRA_TR", resultado["TR"])

    def test_schema_do_tr_inclui_pagamento_somente_quando_marcado(self):
        normal = _opcoes_chamada_ia_etapa("geracao_tr", "GERACAO_TR")
        por_etapas = _opcoes_chamada_ia_etapa(
            "geracao_tr",
            "GERACAO_TR",
            incluir_pagamento_etapas=True,
        )
        normal_tr = normal["response_format"]["json_schema"]["schema"]["properties"]["TR"]
        por_etapas_tr = por_etapas["response_format"]["json_schema"]["schema"]["properties"]["TR"]

        self.assertNotIn("PAGAMENTO", normal_tr["properties"])
        self.assertIn("PAGAMENTO", por_etapas_tr["properties"])
        self.assertIn("PAGAMENTO", por_etapas_tr["required"])
        self.assertEqual(por_etapas_tr["properties"]["PAGAMENTO"], {"type": "string", "minLength": 1})

        fase_por_etapas = _opcoes_chamada_ia_etapa(
            "geracao_unificada",
            "FASE_PREPARATORIA",
            incluir_pagamento_etapas=True,
        )["response_format"]["json_schema"]["schema"]["properties"]["TR"]
        self.assertIn("PAGAMENTO", fase_por_etapas["required"])

        resposta = {
            nome: {
                campo: ([] if campo == "REQUISITOS_TR" else "Texto válido.")
                for campo in definicao["properties"]
            }
            for nome, definicao in _json_schema_fase_preparatoria(incluir_pagamento_etapas=True)["json_schema"]["schema"]["properties"].items()
        }
        self.assertEqual(
            _validar_json_unificado(resposta, incluir_pagamento_etapas=True),
            resposta,
        )

    def test_validador_tr_exige_pagamento_apenas_quando_modalidade_for_por_etapas(self):
        campos = list(_FASE_PREPARATORIA_CAMPOS["TR"])
        dados = {
            "TR": {
                campo: ([] if campo == "REQUISITOS_TR" else "Conteúdo válido.")
                for campo in campos
            }
        }
        self.assertEqual(_validar_json_documento(dados, "TR"), dados)

        dados_com_pagamento = {"TR": {**dados["TR"], "PAGAMENTO": "40% na etapa 1 e 60% na etapa 2."}}
        self.assertEqual(
            _validar_json_documento(dados_com_pagamento, "TR", incluir_pagamento_etapas=True),
            dados_com_pagamento,
        )
        with self.assertRaisesRegex(RuntimeError, "campos extras: PAGAMENTO"):
            _validar_json_documento(dados_com_pagamento, "TR")

    def test_montagem_final_usa_pagamento_do_tr_e_preserva_fallback_legado(self):
        novo = _montar_dados_ia_final({
            "TR": {"EXECUCAO": "Execução conforme o TR.", "PAGAMENTO": "Cláusula revisada no TR."}
        })
        self.assertEqual(novo["PAGAMENTO"], "Cláusula revisada no TR.")

        legado = _montar_dados_ia_final({
            "TR": {"EXECUCAO": "Execução conforme o TR."},
            "PAGAMENTO_ETAPAS": {"PAGAMENTO": "Cláusula da etapa legada."},
        })
        self.assertEqual(legado["PAGAMENTO"], "Cláusula da etapa legada.")

        conflito = _montar_dados_ia_final({
            "TR": {"PAGAMENTO": "Cláusula integrada ao TR."},
            "PAGAMENTO_ETAPAS": {"PAGAMENTO": "Cláusula legada."},
        })
        self.assertEqual(conflito["PAGAMENTO"], "Cláusula integrada ao TR.")

    def test_consulta_habilitacao_ativa_web_search_e_raciocinio_sem_schema(self):
        consulta = _opcoes_chamada_ia_etapa("consulta_habilitacao")
        self.assertTrue(consulta["web_search"])
        self.assertTrue(consulta["mcp_knowledge_base"])
        self.assertEqual(consulta["reasoning_effort"], "high")
        self.assertNotIn("response_format", consulta)
        self.assertTrue(consulta["retornar_texto"])
        pagamento = _opcoes_chamada_ia_etapa("geracao_json", "PAGAMENTO_ETAPAS")
        self.assertNotIn("enable_tools", pagamento)
        self.assertTrue(pagamento["response_format"]["json_schema"]["strict"])
        legado = _opcoes_chamada_ia_etapa("geracao_json", "OUTRA_ETAPA")
        self.assertNotIn("enable_tools", legado)
        self.assertNotIn("response_format", legado)

    def test_pagamento_por_etapas_usa_json_schema_estrito_sem_ferramentas(self):
        opcoes = _opcoes_chamada_ia_etapa("geracao_json", "PAGAMENTO_ETAPAS")
        self.assertNotIn("enable_tools", opcoes)
        self.assertTrue(opcoes["system_prompt"])
        formato = opcoes["response_format"]
        self.assertEqual(formato["type"], "json_schema")
        self.assertEqual(formato["json_schema"]["name"], "pagamento_etapas")
        self.assertTrue(formato["json_schema"]["strict"])
        schema = formato["json_schema"]["schema"]
        self.assertEqual(schema["properties"], {"PAGAMENTO": {"type": "string"}})
        self.assertEqual(schema["required"], ["PAGAMENTO"])
        self.assertFalse(schema["additionalProperties"])

    def test_extracao_de_itens_do_tr_tem_schema_estrito(self):
        formato = _json_schema_itens_tr()
        self.assertEqual(formato["type"], "json_schema")
        self.assertTrue(formato["json_schema"]["strict"])
        schema = formato["json_schema"]["schema"]
        self.assertEqual(set(schema["required"]), {"todos_itens_identificados", "itens"})
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["todos_itens_identificados"], {"type": "boolean"})
        item = schema["properties"]["itens"]["items"]
        campos = {"numero", "descricao", "quantidade", "valor_unitario", "valor_total"}
        self.assertEqual(set(item["properties"]), campos)
        self.assertEqual(set(item["required"]), campos)
        self.assertFalse(item["additionalProperties"])


if __name__ == "__main__":
    unittest.main()


class TestPagamentoPipeline(unittest.TestCase):
    def test_pagamento_por_etapas_e_extraido_do_bloco_tr(self):
        dados_ia_final = _montar_dados_ia_final({
            "TR": {
                "EXECUCAO": "Condições de execução.",
                "PAGAMENTO": "Pagamento revisado junto com o TR.",
            },
        })
        self.assertEqual(dados_ia_final["PAGAMENTO"], "Pagamento revisado junto com o TR.")


class TestPipelineUnificado(unittest.TestCase):
    def test_calcula_valor_estimado_com_soma_exata_dos_itens(self):
        import fila_pipeline_unificado as pipeline

        dados = {
            "{{ITENS}}": json.dumps([
                {"numero": 1, "qtd": 2, "valor": 1234.56},
            ]),
            "{{VALOR_ESTIMADO}}": "R$ 2.469,12",
        }
        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado(dados),
            "R$ 2.469,12",
        )

    def test_valor_aproximado_vazio_quando_nao_ha_total_positivo(self):
        import fila_pipeline_unificado as pipeline

        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado({"{{ITENS}}": "[]"}),
            "",
        )

    def test_valor_estimado_ignora_soma_de_tr_anterior(self):
        import fila_pipeline_unificado as pipeline

        dados_atuais = {
            "{{ITENS}}": json.dumps([
                {"numero": 1, "qtd": 2, "valor": 1234.56},
            ]),
        }
        documentos = [
            {
                "tipo": "ETP",
                "texto": "Valor total estimado: R$ 999.999,00",
            },
            {
                "tipo": "TR",
                "nome": "Termo de Referência anterior",
                "texto": (
                    "ANEXO III - TERMO DE REFERÊNCIA\n"
                    "ITEM | DESCRIÇÃO | UN | QTD | VLR UNIT. | VLR TOTAL\n"
                    "1 | Papel A4 | RESMA | 10 | R$ 25,00 | R$ 250,00\n"
                    "2 | Caneta azul | CX | 20 | R$ 2,00 | R$ 40,00\n"
                    "VALOR TOTAL DOS ITENS: R$ 290,00"
                ),
            },
        ]

        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado(dados_atuais, documentos),
            "R$ 2.469,12",
        )

    def test_valor_estimado_ignora_total_explicito_do_tr_anterior(self):
        import fila_pipeline_unificado as pipeline

        dados_atuais = {"{{ITENS}}": json.dumps([{"qtd": 1, "valor": 100}])}
        documentos = [
            {"tipo": "TR", "texto": "Valor total estimado da contratação: R$ 3.450,00"},
        ]

        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado(dados_atuais, documentos),
            "R$ 100,00",
        )

    def test_pesquisa_habilitacao_preserva_secao_de_fontes_ao_truncar(self):
        texto = (
            "Resumo da pesquisa.\n"
            + ("Fundamentação e análise. " * 500)
            + "\nFONTES OFICIAIS CONSULTADAS:\n"
            + ("Fonte oficial consultada. " * 160)
            + "\nhttps://fonte-oficial-final.gov.br/lei"
        )
        resultado = _validar_pesquisa_habilitacao({"PESQUISA": texto})["PESQUISA"]

        self.assertLessEqual(len(resultado), 12_000)
        self.assertIn("FONTES OFICIAIS CONSULTADAS:", resultado)
        self.assertIn("https://fonte-oficial-final.gov.br/lei", resultado)
        self.assertIn("Resumo da pesquisa.", resultado)

    def test_valor_estimado_ignora_total_de_etp_e_dfd_anteriores(self):
        import fila_pipeline_unificado as pipeline

        dados_atuais = {"{{ITENS}}": json.dumps([{"qtd": 1, "valor": 100}])}
        documentos = [
            {"tipo": "ETP", "texto": "Valor total estimado: R$ 999.999,00"},
            {"tipo": "DFD", "texto": "Valor total estimado: R$ 777.777,00"},
        ]

        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado(dados_atuais, documentos),
            "R$ 100,00",
        )

    def test_resumo_etp_preserva_campos_finais_com_cotas_por_campo(self):
        documento = {
            "REQUISITOS_ETP": "R" * 7000,
            "SUBCONTRATACAO_ETP": "S" * 2500,
            "GARANTIAS_ETP": "G" * 3500,
            "SOLUCAO": "L" * 3000,
            "AMOSTRA_ETP": "A" * 2000,
            "VISTORIA_ETP": "V" * 2000,
            "PARCELAMENTO": "P" * 4000,
            "CONCLUSAO": "Conclusão da viabilidade e providências pendentes.",
        }
        resumo = _resumir_documento_para_prompt(
            documento,
            tuple(documento),
            limite_total=20_000,
            limites_campos={
                "REQUISITOS_ETP": 5_000,
                "SUBCONTRATACAO_ETP": 1_500,
                "GARANTIAS_ETP": 2_500,
                "SOLUCAO": 2_000,
                "AMOSTRA_ETP": 1_500,
                "VISTORIA_ETP": 1_500,
                "PARCELAMENTO": 3_000,
                "CONCLUSAO": 1_500,
            },
        )
        self.assertIn("PARCELAMENTO", resumo)
        self.assertIn("CONCLUSAO", resumo)
        self.assertIn("Conclusão da viabilidade", resumo["CONCLUSAO"])

    def test_reutiliza_modelo_resolvido_nas_etapas_seguintes(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        chamadas_modelo = []
        job_id = "a" * 32

        def chamar_ia(prompt, model, temperature=0.3, **opcoes):
            chamadas_modelo.append(model)
            return {"CAMPO": f"resultado de {prompt}"}, "modelo-resolvido"

        with tempfile.TemporaryDirectory() as diretorio:
            raiz = Path(diretorio)

            def caminho_job(_job_id, suffix=""):
                return raiz / f"{_job_id}{suffix}.json"

            def caminho_artifact(_job_id):
                return raiz / f"{_job_id}.artifact.zip"

            def gerar_zip(_dados_usuario, _dados_ia, _session_id):
                pasta_gerada = raiz / "gerados"
                pasta_gerada.mkdir()
                arquivo = pasta_gerada / "documentos.zip"
                arquivo.write_bytes(b"zip de teste")
                return arquivo, "documentos.zip"

            job = {
                "job_id": job_id,
                "email": "teste@example.com",
                "status": "processing",
                "attempts": 1,
                "dados_usuario": {
                    "{{OBJETO}}": "Objeto de teste",
                    "{{ITENS}}": json.dumps([{"numero": 1, "qtd": 2, "valor": 1234.56}]),
                    "{{VALOR_ESTIMADO}}": "R$ 2.469,12",
                },
                "dados_ia": {
                    "__LICITA_PIPELINE__": {
                        "model": "auto",
                        "temperature": 0.3,
                        "documentos_anteriores": [
                            {
                                "tipo": "TR",
                                "nome": "TR anterior",
                                "texto": (
                                    "ANEXO III - TERMO DE REFERÊNCIA\n"
                                    "ITEM | DESCRIÇÃO | UN | QTD | VLR UNIT. | VLR TOTAL\n"
                                    "1 | Papel A4 | RESMA | 10 | R$ 25,00 | R$ 250,00\n"
                                    "2 | Caneta azul | CX | 20 | R$ 2,00 | R$ 40,00"
                                ),
                            }
                        ],
                        "etapas": [
                            {"id": "ETAPA_1", "tipo": "geracao_json", "prompt": "PROMPT_1"},
                            {"id": "ETAPA_2", "tipo": "geracao_json", "prompt": "PROMPT_2"},
                        ],
                    }
                },
            }

            with (
                patch.object(pipeline, "_job_path", side_effect=caminho_job),
                patch.object(pipeline, "_artifact_path", side_effect=caminho_artifact),
                patch.object(pipeline, "_write_json"),
                patch.object(pipeline, "_chamar_ia", side_effect=chamar_ia),
                patch.object(pipeline, "gerar_zip", side_effect=gerar_zip),
                patch.object(pipeline, "_enviar_email") as enviar_email,
            ):
                pipeline._process_pipeline(job)

        self.assertEqual(chamadas_modelo, ["auto", "modelo-resolvido"])
        self.assertEqual(job["status"], "sent")
        self.assertEqual(job["dados_ia"]["VALOR_ESTIMADO_APROXIMADO"], "R$ 2.469,12")
        enviar_email.assert_called_once()


    def _rodar_pipeline_unificado(self, dados_usuario, resposta_ia):
        """Executa a etapa unificada com IA falsa e devolve (opções enviadas à IA, dados_ia gerados)."""
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        opcoes_recebidas = {}
        dados_ia_gerados = {}
        job_id = "b" * 32

        def chamar_ia(prompt, model, temperature=0.3, **opcoes):
            opcoes_recebidas.update(opcoes)
            return resposta_ia, "modelo-resolvido"

        with tempfile.TemporaryDirectory() as diretorio:
            raiz = Path(diretorio)

            def gerar_zip(_dados_usuario, dados_ia, _session_id):
                dados_ia_gerados.update(dados_ia)
                pasta = raiz / "gerados"
                pasta.mkdir()
                arquivo = pasta / "documentos.zip"
                arquivo.write_bytes(b"zip de teste")
                return arquivo, "documentos.zip"

            job = {
                "job_id": job_id,
                "email": "teste@example.com",
                "status": "processing",
                "attempts": 1,
                "dados_usuario": dados_usuario,
                "dados_ia": {
                    "__LICITA_PIPELINE__": {
                        "model": "auto",
                        "temperature": 0.3,
                        "etapas": [{"id": "FASE_PREPARATORIA", "tipo": "geracao_unificada", "prompt": "PROMPT"}],
                    }
                },
            }
            with (
                patch.object(pipeline, "_job_path", side_effect=lambda _id, suffix="": raiz / f"{_id}{suffix}.json"),
                patch.object(pipeline, "_artifact_path", side_effect=lambda _id: raiz / f"{_id}.artifact.zip"),
                patch.object(pipeline, "_write_json"),
                patch.object(pipeline, "_chamar_ia", side_effect=chamar_ia),
                patch.object(pipeline, "gerar_zip", side_effect=gerar_zip),
                patch.object(pipeline, "_enviar_email"),
            ):
                pipeline._process_pipeline(job)
        return opcoes_recebidas, dados_ia_gerados

    def _resposta_unificada(self, com_amostra_tr):
        schema = _json_schema_fase_preparatoria(exigir_amostra_tr=com_amostra_tr)["json_schema"]["schema"]["properties"]
        resposta = {
            bloco: {campo: f"Texto de {campo}." for campo in definicao["properties"]}
            for bloco, definicao in schema.items()
        }
        resposta["TR"]["REQUISITOS_TR"] = []
        return resposta

    def test_pipeline_sem_amostra_nao_pede_amostra_tr_a_ia(self):
        opcoes, dados_ia = self._rodar_pipeline_unificado(
            {"{{OBJETO}}": "Objeto de teste", "{{AMOST}}": "nao"},
            self._resposta_unificada(com_amostra_tr=False),
        )

        tr = opcoes["response_format"]["json_schema"]["schema"]["properties"]["TR"]
        self.assertNotIn("AMOSTRA_TR", tr["properties"])
        self.assertNotIn("AMOSTRA_TR", dados_ia)
        self.assertIn("AMOSTRA_ETP", dados_ia)

    def test_pipeline_com_amostra_continua_pedindo_amostra_tr_a_ia(self):
        opcoes, dados_ia = self._rodar_pipeline_unificado(
            {"{{OBJETO}}": "Objeto de teste", "{{AMOST}}": "sim"},
            self._resposta_unificada(com_amostra_tr=True),
        )

        tr = opcoes["response_format"]["json_schema"]["schema"]["properties"]["TR"]
        self.assertIn("AMOSTRA_TR", tr["required"])
        self.assertEqual(dados_ia["AMOSTRA_TR"], "Texto de AMOSTRA_TR.")


class TestConfiguracaoThinking(unittest.TestCase):
    def test_chamada_sem_opcoes_nao_envia_reasoning_ou_tools(self):
        from unittest.mock import MagicMock, patch
        import fila_pipeline as pipeline

        resposta = MagicMock()
        resposta.status_code = 200
        resposta.json.return_value = {
                "choices": [{"message": {"content": json.dumps({"ok": True})}}],
            "model": "qwen-modelo-de-teste",
        }
        with (
            patch.object(pipeline, "API_LITELLM_URL", "http://litellm.test/litellm/v1"),
            patch.object(pipeline, "API_LITELLM_KEY", "chave-de-teste"),
            patch.object(pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = resposta
            resultado, modelo = pipeline._chamar_ia("prompt de teste", "qwen-modelo-de-teste")

        payload = cliente.post.call_args.kwargs["json"]
        self.assertNotIn("enable_thinking", payload)
        self.assertNotIn("enable_tools", payload)
        self.assertNotIn("max_tokens", payload)
        self.assertNotIn("max_completion_tokens", payload)
        self.assertNotIn("response_format", payload)
        self.assertEqual(payload["messages"][0]["role"], "system")
        self.assertIn("1200 segundos", payload["messages"][0]["content"])
        self.assertIn("pesquisa na web", payload["messages"][0]["content"])
        self.assertEqual(payload["model"], "qwen-modelo-de-teste")
        self.assertEqual(resultado, {"ok": True})
        self.assertEqual(modelo, "qwen-modelo-de-teste")


class TestNotificacaoFalhaFila(unittest.TestCase):
    def test_notifica_apenas_apos_esgotar_tentativas(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        job_id = "c" * 32

        for tentativas, deve_notificar in ((1, False), (3, True)):
            with self.subTest(tentativas=tentativas), tempfile.TemporaryDirectory() as diretorio:
                raiz = Path(diretorio)
                processamento = raiz / f"{job_id}.processing.json"
                processamento.write_text("{}", encoding="utf-8")
                job = {
                    "job_id": job_id,
                    "status": "processing",
                    "attempts": tentativas,
                    "email": "destinatario@example.com",
                    "current_stage": "ENVIO_EMAIL",
                    "dados_usuario": {},
                }

                def caminho_job(_job_id, suffix=""):
                    return raiz / f"{_job_id}{suffix}.json"

                with (
                    patch.object(pipeline, "MAX_ATTEMPTS", 3),
                    patch.object(pipeline, "SMTP_FROM", "licitacao@example.gov.br"),
                    patch.object(pipeline, "SMTP_USERNAME", "smtp@example.gov.br"),
                    patch.object(pipeline, "_claim_next_job", return_value=(processamento, job)),
                    patch.object(pipeline, "_process_pipeline", side_effect=ConnectionError("falha simulada")),
                    patch.object(pipeline, "_job_path", side_effect=caminho_job),
                    patch.object(pipeline, "_artifact_path", side_effect=lambda _job_id: raiz / f"{_job_id}.artifact.zip"),
                    patch.object(pipeline, "_write_json"),
                    patch.object(pipeline, "_enviar_email_alerta_falha") as alertar,
                ):
                    pipeline._process_one_job()

                if deve_notificar:
                    alertar.assert_called_once_with(job, "falha simulada")
                    self.assertEqual(job["status"], "failed")
                    self.assertEqual(job["failure_notification"]["status"], "sent")
                    self.assertEqual(job["failure_notification"]["recipient"], "licitacao@example.gov.br")
                else:
                    alertar.assert_not_called()
                    self.assertEqual(job["status"], "queued")

class TestIAExtracaoTotalTR(unittest.TestCase):
    def test_ia_identifica_tabela_irregular_e_python_soma_item_por_item(self):
        from decimal import Decimal
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        texto_tr = (
            "TERMO DE REFERÊNCIA — quadro de materiais\n"
            "Cod. / descrição resumida / necessidade / custo por unidade\n"
            "A1 / Papel A4 / 10 resmas / R$ 25,00\n"
            "A2 / Caneta azul / 20 caixas / R$ 2,00"
        )
        resposta_ia = {
            "todos_itens_identificados": True,
            "itens": [
                {"numero": "A1", "descricao": "Papel A4", "quantidade": "10", "valor_unitario": "25,00", "valor_total": None},
                {"numero": "A2", "descricao": "Caneta azul", "quantidade": "20", "valor_unitario": "2,00", "valor_total": None},
            ],
        }
        documentos = [{"tipo": "TR", "nome": "TR anterior.pdf", "texto": texto_tr}]

        with patch.object(pipeline, "_chamar_ia", return_value=(resposta_ia, "modelo-resolvido")) as chamar:
            total, modelo = pipeline._total_itens_tr_por_ia(documentos, "auto", 0.3)

        self.assertEqual(total, Decimal("290.00"))
        self.assertEqual(modelo, "modelo-resolvido")
        self.assertIn(texto_tr, chamar.call_args.args[0])
        self.assertIn("Não some os valores mentalmente", chamar.call_args.args[0])

        valor_aproximado = pipeline._calcular_valor_estimado_aproximado(
            {"{{ITENS}}": "[]"}, documentos, total_anterior_ia=total
        )
        self.assertEqual(valor_aproximado, "")

    def test_ia_nao_usa_soma_parcial_quando_nao_confirma_todos_os_itens(self):
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        documentos = [{
            "tipo": "TR",
            "texto": "Quadro de itens sem cabeçalhos claros e com parte dos preços ilegível.",
        }]
        resposta_ia = {
            "todos_itens_identificados": False,
            "itens": [],
        }
        with patch.object(pipeline, "_chamar_ia", return_value=(resposta_ia, "modelo-resolvido")):
            total, _ = pipeline._total_itens_tr_por_ia(documentos, "modelo-teste")

        self.assertIsNone(total)

    def test_total_declarado_em_tr_anterior_nao_define_estimativa_atual(self):
        from decimal import Decimal
        import fila_pipeline_unificado as pipeline

        documentos = [{
            "tipo": "TR",
            "texto": (
                "ITEM | DESCRIÇÃO | QTD | VALOR UNITÁRIO | VALOR TOTAL\n"
                "1 | Papel A4 | 10 | R$ 2,00 | R$ 20,00\n"
                "Valor total estimado da contratação: R$ 200,00"
            ),
        }]

        self.assertIsNone(pipeline._extrair_total_itens_tr_anterior(documentos))
        self.assertEqual(
            pipeline._calcular_valor_estimado_aproximado(
                {"{{ITENS}}": "[]"}, documentos, total_anterior_ia=Decimal("190.00")
            ),
            "",
        )




class TestMontagemDiretaWorker(unittest.TestCase):
    def test_worker_gera_documentos_e_envia_direto_sem_pausa_para_revisao(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        import fila_pipeline_unificado as pipeline

        job_id = "a" * 32
        with tempfile.TemporaryDirectory() as diretorio:
            raiz = Path(diretorio)
            resposta = {
                nome: {campo: f"Conteúdo de {campo}." for campo in campos}
                for nome, campos in pipeline._FASE_PREPARATORIA_CAMPOS.items()
            }
            resposta["DFD"]["OBJETO"] = "Objeto original"
            resposta["TR"]["REQUISITOS_TR"] = []
            chamadas_ia = []

            def chamar_ia(*args, **kwargs):
                chamadas_ia.append((args, kwargs))
                return resposta, "modelo-teste"

            def gravar_json(caminho, dados):
                caminho = Path(caminho)
                caminho.parent.mkdir(parents=True, exist_ok=True)
                caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")

            def gerar_zip(dados_usuario, dados_ia, _job_id):
                pasta = raiz / "gerados"
                pasta.mkdir(exist_ok=True)
                arquivo = pasta / "documentos.zip"
                arquivo.write_bytes(b"zip de teste")
                dados_gerados.append(dict(dados_ia))
                return arquivo, "documentos.zip"

            dados_gerados = []
            job = {
                "job_id": job_id,
                "email": "teste@example.com",
                "status": "processing",
                "attempts": 1,
                "dados_usuario": {"{{OBJETO}}": "Objeto de teste", "{{AMOST}}": "sim"},
                "dados_ia": {
                    "__LICITA_PIPELINE__": {
                        "model": "auto",
                        "temperature": 0.3,
                        "etapas": [
                            {"id": "FASE_PREPARATORIA", "tipo": "geracao_unificada", "prompt": "PROMPT"}
                        ],
                    }
                },
            }

            with (
                patch.object(pipeline, "QUEUE_DIR", raiz),
                patch.object(pipeline, "_job_path", side_effect=lambda _id, suffix="": raiz / f"{_id}{suffix}.json"),
                patch.object(pipeline, "_artifact_path", side_effect=lambda _id: raiz / f"{_id}.artifact.zip"),
                patch.object(pipeline, "_write_json", side_effect=gravar_json),
                patch.object(pipeline, "_chamar_ia", side_effect=chamar_ia) as chamar,
                patch.object(pipeline, "gerar_zip", side_effect=gerar_zip) as montar,
                patch.object(pipeline, "_enviar_email") as enviar,
            ):
                pipeline._process_pipeline(job)

                self.assertFalse((raiz / f"{job_id}.review.json").exists())
                chamar.assert_called_once()
                montar.assert_called_once()
                enviar.assert_called_once()
                self.assertEqual(dados_gerados[0]["OBJETO"], "Objeto original")
                self.assertEqual(job["status"], "sent")
                self.assertTrue((raiz / f"{job_id}.done.json").is_file())



class TestMontagemDadosIaFinal(unittest.TestCase):
    def test_documentos_revisados_sao_usados_no_resultado_final(self):
        from fila_pipeline_unificado import _montar_dados_ia_final

        resultados = {
            "GERACAO_DFD": {"DFD": {"OBJETO": "GERADO"}},
            "GERACAO_ETP": {"ETP": {"SOLUCAO": "GERADA"}},
            "GERACAO_TR": {"TR": {"EXECUCAO": "GERADA"}},
            "DFD": {"OBJETO": "REVISADO"},
            "ETP": {"SOLUCAO": "REVISADA"},
            "TR": {"EXECUCAO": "REVISADA"},
            "PAGAMENTO_ETAPAS": {"PAGAMENTO": "Pagamento revisado por etapas."},
        }

        resultado_final = _montar_dados_ia_final(resultados)

        self.assertEqual(resultado_final["OBJETO"], "REVISADO")
        self.assertEqual(resultado_final["SOLUCAO"], "REVISADA")
        self.assertEqual(resultado_final["EXECUCAO"], "REVISADA")
        self.assertEqual(resultado_final["PAGAMENTO"], "Pagamento revisado por etapas.")
