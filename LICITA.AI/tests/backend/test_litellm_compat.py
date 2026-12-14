import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import fila_pipeline
import main


class TestLiteLLMFila(unittest.TestCase):
    def _resposta(self):
        resposta = MagicMock()
        resposta.status_code = 200
        resposta.json.return_value = {
            "choices": [{"message": {"content": '{"ok": true}'}}],
            "model": "modelo-teste",
        }
        resposta.text = ""
        return resposta

    def test_chamada_usa_endpoint_e_chave_litellm_sem_parametros_proprietarios(self):
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {
                "LICITA_UNSLOTH_RAG_KB_ID": "kb-legada",
                "LICITA_UNSLOTH_RAG_TOP_K": "9",
            }),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = self._resposta()
            fila_pipeline._chamar_ia("prompt de teste", "modelo-virtual")

        chamada = cliente.post.call_args
        self.assertEqual(chamada.args[0], "https://servidor.test/litellm/v1/chat/completions")
        self.assertEqual(chamada.kwargs["headers"]["Authorization"], "Bearer chave-virtual")
        payload = chamada.kwargs["json"]
        self.assertEqual(payload["model"], "modelo-virtual")
        self.assertEqual(payload["messages"][1]["content"], "prompt de teste")
        self.assertNotIn("rag_scope", payload)
        self.assertNotIn("enable_tools", payload)
        self.assertNotIn("enable_thinking", payload)

    def test_reenvia_com_temperature_1_quando_litellm_exige_raciocinio(self):
        erro = MagicMock()
        erro.status_code = 400
        erro.text = (
            '{"error":{"message":"litellm.UnsupportedParamsError: gpt-6-luna não suporta '
            'temperature=0.0 enquanto o raciocínio estiver ativo. Somente temperature=1 '
            'é suportado, a menos que reasoning_effort seja none."}}'
        )
        with patch.object(fila_pipeline.httpx, "Client") as cliente_http:
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.side_effect = [erro, self._resposta()]
            resposta = fila_pipeline._post_ia(
                cliente,
                "https://servidor.test/litellm/v1/chat/completions",
                headers={"Authorization": "Bearer chave-virtual"},
                json={
                    "model": "gpt-6-luna",
                    "temperature": 0.0,
                    "reasoning_effort": "high",
                    "messages": [{"role": "user", "content": "prompt de teste"}],
                },
            )

        chamadas = cliente.post.call_args_list
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(chamadas[0].kwargs["json"]["temperature"], 0.0)
        self.assertEqual(chamadas[1].kwargs["json"]["temperature"], 1.0)
        self.assertEqual(chamadas[1].kwargs["json"]["reasoning_effort"], "high")
        self.assertEqual(chamadas[1].kwargs["json"]["model"], "gpt-6-luna")
        self.assertEqual(resposta.status_code, 200)

    def test_nao_repete_http_400_sem_erro_de_temperature_e_raciocinio(self):
        resposta = MagicMock()
        resposta.status_code = 400
        resposta.text = '{"error":{"message":"Parâmetro inválido."}}'
        with (
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
            self.assertRaisesRegex(fila_pipeline.ErroPermanente, "IA HTTP 400"),
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = resposta
            fila_pipeline._chamar_ia("prompt de teste", "modelo-configurado")

        self.assertEqual(cliente.post.call_count, 1)

    def test_unsloth_usa_mcp_com_json_schema_na_geracao_documental(self):
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "documento_dfd",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"DFD": {"type": "object"}},
                    "required": ["DFD"],
                    "additionalProperties": False,
                },
            },
        }
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = self._resposta()
            fila_pipeline._chamar_ia(
                "Gere o DFD em JSON conforme o schema.",
                "gemma-4-12B-it-GGUF:Q8_0",
                response_format=response_format,
                reasoning_effort="high",
                mcp_knowledge_base=True,
                system_prompt="Consulte a knowledge base legislativa quando pertinente.",
            )

        chamada = cliente.post.call_args
        self.assertEqual(
            chamada.args[0],
            "https://servidor.test/litellm/v1/chat/completions",
        )
        payload = chamada.kwargs["json"]
        self.assertEqual(payload["response_format"], response_format)
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertEqual(payload["tools"], [{
            "type": "mcp",
            "server_label": "unsloth_kb",
            "server_url": "litellm_proxy/mcp/unsloth_kb",
            "require_approval": "never",
        }])
        self.assertNotIn("enable_tools", payload)
        self.assertNotIn("enabled_tools", payload)

    def test_pesquisa_unsloth_usa_somente_ferramenta_nativa_web_search(self):
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.return_value = [
            'data: {"type":"tool_start","name":"web_search"}',
            'data: {"choices":[{"delta":{"content":"Pesquisa concluída com fontes."},"finish_reason":"stop"}]}',
            'data: {"type":"tool_end","name":"web_search","result":"fontes consultadas"}',
            "data: [DONE]",
        ]
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.stream.return_value.__enter__.return_value = resposta_stream
            resultado, modelo = fila_pipeline._chamar_ia(
                "pesquise a legislação aplicável",
                "gemma-4-12B-it-GGUF:Q8_0",
                reasoning_effort="high",
                web_search=True,
                mcp_knowledge_base=True,
                retornar_texto=True,
            )

        chamada = cliente.stream.call_args
        self.assertEqual(chamada.args[0], "POST")
        self.assertEqual(chamada.args[1], "https://servidor.test/litellm/v1/chat/completions")
        payload = chamada.kwargs["json"]
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertTrue(payload["enable_tools"])
        self.assertEqual(payload["enabled_tools"], ["web_search"])
        self.assertEqual(payload["tools"], [{
            "type": "mcp",
            "server_label": "unsloth_kb",
            "server_url": "litellm_proxy/mcp/unsloth_kb",
            "require_approval": "never",
        }])
        self.assertNotIn("tool_choice", payload)
        self.assertNotIn("web_search_options", payload)
        self.assertEqual(resultado["PESQUISA"], "Pesquisa concluída com fontes.")
        self.assertEqual(modelo, "gemma-4-12B-it-GGUF:Q8_0")

    def test_unsloth_rejeita_stream_sem_resposta_final(self):
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.return_value = [
            'data: {"type":"tool_start","name":"web_search"}',
            "data: [DONE]",
        ]
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
            self.assertRaisesRegex(RuntimeError, "finish_reason"),
        ):
            cliente_http.return_value.__enter__.return_value.stream.return_value.__enter__.return_value = resposta_stream
            fila_pipeline._chamar_ia(
                "pesquise a legislação aplicável",
                "gemma-4-12B-it-GGUF:Q8_0",
                web_search=True,
                retornar_texto=True,
            )

    def test_provedores_com_busca_nativa_chat_usam_web_search_options(self):
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = self._resposta()
            fila_pipeline._chamar_ia(
                "pesquise a legislação aplicável",
                "anthropic/claude-sonnet-5",
                reasoning_effort="high",
                web_search=True,
                mcp_knowledge_base=True,
                retornar_texto=True,
            )

        chamada = cliente.post.call_args
        self.assertTrue(chamada.args[0].endswith("/chat/completions"))
        payload = chamada.kwargs["json"]
        self.assertEqual(payload["web_search_options"], {})
        self.assertEqual(payload["reasoning_effort"], "high")
        self.assertEqual(payload["tools"], [{
            "type": "mcp",
            "server_label": "unsloth_kb",
            "server_url": "litellm_proxy/mcp/unsloth_kb",
            "require_approval": "never",
        }])

    def test_openai_modelo_comum_usa_responses_api_e_busca_nativa(self):
        resposta = MagicMock()
        resposta.status_code = 200
        resposta.text = ""
        resposta.json.return_value = {
            "model": "gpt-6.2-astra",
            "status": "completed",
            "output": [{
                "type": "message",
                "content": [{
                    "type": "output_text",
                    "text": "Análise jurídica consultada.",
                    "annotations": [{
                        "type": "url_citation",
                        "title": "Lei de Licitações",
                        "url": "https://www.planalto.gov.br/lei",
                    }],
                }],
            }],
            "usage": {"input_tokens": 20, "output_tokens": 30, "total_tokens": 50},
        }
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = resposta
            resultado, modelo = fila_pipeline._chamar_ia(
                "pesquise a legislação aplicável",
                "gpt-6.2-astra",
                reasoning_effort="high",
                web_search=True,
                mcp_knowledge_base=False,
                retornar_texto=True,
            )

        chamada = cliente.post.call_args
        self.assertEqual(chamada.args[0], "https://servidor.test/litellm/v1/responses")
        payload = chamada.kwargs["json"]
        self.assertEqual(payload["tools"], [{"type": "web_search"}])
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(payload["input"], "pesquise a legislação aplicável")
        self.assertIn("Lei de Licitações", resultado["PESQUISA"])
        self.assertIn("https://www.planalto.gov.br/lei", resultado["PESQUISA"])
        self.assertEqual(modelo, "gpt-6.2-astra")

    def test_chatgpt_usa_responses_stream_mcp_e_json_schema_na_geracao_documental(self):
        schema = {
            "type": "json_schema",
            "json_schema": {
                "name": "documento_dfd",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"DFD": {"type": "object"}},
                    "required": ["DFD"],
                    "additionalProperties": False,
                },
            },
        }
        json_final = json.dumps({"DFD": {"OBJETO": "Aquisição de materiais"}}, ensure_ascii=False)
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        eventos = [
            {"type": "response.output_item.done", "item": {"type": "mcp_call", "name": "list_unsloth_knowledge_bases"}},
            {"type": "response.output_item.done", "item": {"type": "mcp_call", "name": "search_unsloth_kb"}},
            {
                "type": "response.completed",
                "response": {
                    "model": "chatgpt/gpt-6-luna",
                    "status": "completed",
                    "output": [{
                        "type": "message",
                        "content": [{"type": "output_text", "text": json_final, "annotations": []}],
                    }],
                    "usage": {"input_tokens": 1200, "output_tokens": 400, "total_tokens": 1600},
                },
            },
        ]
        resposta_stream.iter_lines.return_value = [
            "data: " + json.dumps(evento, ensure_ascii=False) for evento in eventos
        ] + ["data: [DONE]"]

        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.stream.return_value.__enter__.return_value = resposta_stream
            resultado, modelo = fila_pipeline._chamar_ia(
                "Gere o DFD em JSON conforme o schema.",
                "chatgpt/gpt-6-luna",
                response_format=schema,
                reasoning_effort="high",
                mcp_knowledge_base=True,
                system_prompt="Consulte a knowledge base legislativa quando pertinente.",
            )

        chamada = cliente.stream.call_args
        self.assertEqual(chamada.args[0], "POST")
        self.assertEqual(chamada.args[1], "https://servidor.test/litellm/v1/responses")
        payload = chamada.kwargs["json"]
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["model"], "chatgpt/gpt-6-luna")
        self.assertEqual(payload["instructions"], "Consulte a knowledge base legislativa quando pertinente.")
        self.assertEqual(payload["input"], "Gere o DFD em JSON conforme o schema.")
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(payload["tools"], [{
            "type": "mcp",
            "server_label": "unsloth_kb",
            "server_url": "litellm_proxy/mcp/unsloth_kb",
            "require_approval": "never",
        }])
        self.assertEqual(payload["text"], {
            "format": {
                "type": "json_schema",
                "name": "documento_dfd",
                "strict": True,
                "schema": schema["json_schema"]["schema"],
            }
        })
        self.assertNotIn("response_format", payload)
        self.assertEqual(resultado, {"DFD": {"OBJETO": "Aquisição de materiais"}})
        self.assertEqual(modelo, "chatgpt/gpt-6-luna")

    def test_chatgpt_usa_web_search_e_mcp_na_mesma_responses_stream(self):
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.return_value = [
            "data: " + json.dumps({
                "type": "response.completed",
                "response": {
                    "model": "chatgpt/gpt-6-luna",
                    "status": "completed",
                    "output": [{
                        "type": "message",
                        "content": [{
                            "type": "output_text",
                            "text": "A análise jurídica foi confrontada com fontes oficiais.",
                            "annotations": [{
                                "type": "url_citation",
                                "title": "Lei nº 14.133/2021",
                                "url": "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm",
                            }],
                        }],
                    }],
                    "usage": {"input_tokens": 1200, "output_tokens": 300, "total_tokens": 1500},
                },
            }, ensure_ascii=False),
            "data: [DONE]",
        ]
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "chat"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.stream.return_value.__enter__.return_value = resposta_stream
            resultado, modelo = fila_pipeline._chamar_ia(
                "Pesquise a habilitação para o objeto informado.",
                "chatgpt/gpt-6-luna",
                reasoning_effort="high",
                web_search=True,
                mcp_knowledge_base=True,
                retornar_texto=True,
            )

        chamada = cliente.stream.call_args
        self.assertEqual(chamada.args[0], "POST")
        self.assertEqual(chamada.args[1], "https://servidor.test/litellm/v1/responses")
        payload = chamada.kwargs["json"]
        self.assertTrue(payload["stream"])
        self.assertEqual(payload["tools"], [
            {"type": "web_search"},
            {
                "type": "mcp",
                "server_label": "unsloth_kb",
                "server_url": "litellm_proxy/mcp/unsloth_kb",
                "require_approval": "never",
            },
        ])
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(payload["input"], "Pesquise a habilitação para o objeto informado.")
        self.assertEqual(
            resultado["PESQUISA"],
            "A análise jurídica foi confrontada com fontes oficiais.\n\nFontes consultadas:\n"
            "- [Lei nº 14.133/2021](https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2021/lei/l14133.htm)",
        )
        self.assertEqual(modelo, "chatgpt/gpt-6-luna")


    def test_responses_stream_sem_evento_terminal_retorna_erro_retentavel(self):
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.return_value = [
            'data: {"type":"response.output_text.delta","delta":"trecho parcial"}',
            "data: [DONE]",
        ]
        cliente = MagicMock()
        cliente.stream.return_value.__enter__.return_value = resposta_stream

        with self.assertRaisesRegex(fila_pipeline.ErroRetentavel, "response.completed/response.incomplete"):
            fila_pipeline._post_ia_responses_stream(
                cliente,
                "https://servidor.test/litellm/v1/responses",
                headers={"Authorization": "Bearer chave-virtual"},
                payload={"model": "chatgpt/gpt-6-luna", "input": "prompt"},
            )

    def test_responses_stream_consume_rodadas_mcp_ate_resposta_textual_final(self):
        chamada_ferramenta = {
            "id": "fc_1",
            "type": "function_call",
            "name": "unsloth_kb-list_unsloth_knowledge_bases",
            "arguments": "{}",
            "call_id": "call_1",
            "status": "completed",
        }
        chamada_mcp = {
            "id": "mcp_1",
            "type": "mcp_call",
            "name": "unsloth_kb-list_unsloth_knowledge_bases",
            "output": "Bases disponíveis",
            "status": "completed",
        }
        mensagem_final = {
            "id": "msg_2",
            "type": "message",
            "role": "assistant",
            "status": "completed",
            "content": [{
                "type": "output_text",
                "text": "Pesquisa concluída com sucesso.",
                "annotations": [],
            }],
        }
        eventos = [
            {"type": "response.output_item.done", "item": chamada_ferramenta},
            {
                "type": "response.completed",
                "response": {
                    "id": "resp_1",
                    "status": "completed",
                    "output": [chamada_ferramenta],
                },
            },
            {"type": "response.output_item.done", "item": chamada_mcp},
            {"type": "response.output_text.delta", "delta": "Pesquisa concluída com sucesso."},
            {"type": "response.output_item.done", "item": mensagem_final},
            {
                "type": "response.completed",
                "response": {
                    "id": "resp_2",
                    "status": "completed",
                    "output": [mensagem_final],
                },
            },
        ]
        linhas_consumidas = []

        def iterar_linhas():
            for evento in eventos:
                linha = "data: " + json.dumps(evento)
                linhas_consumidas.append(linha)
                yield linha
            linhas_consumidas.append("data: [DONE]")
            yield "data: [DONE]"

        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.side_effect = iterar_linhas
        cliente = MagicMock()
        cliente.stream.return_value.__enter__.return_value = resposta_stream

        resultado = fila_pipeline._post_ia_responses_stream(
            cliente,
            "https://servidor.test/litellm/v1/responses",
            headers={"Authorization": "Bearer chave-virtual"},
            payload={"model": "chatgpt/gpt-6-luna", "input": "prompt"},
        )

        self.assertEqual(resultado["id"], "resp_2")
        self.assertEqual(
            fila_pipeline._extrair_texto_responses(resultado),
            "Pesquisa concluída com sucesso.",
        )
        self.assertEqual(len(linhas_consumidas), len(eventos) + 1)

    def test_modelo_sem_busca_nativa_nao_chama_servico_externo(self):
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.dict("os.environ", {"LICITA_LITELLM_WEB_SEARCH_MODE": "auto"}),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
            self.assertRaisesRegex(fila_pipeline.ErroPermanente, "não foi identificado com pesquisa web nativa"),
        ):
            fila_pipeline._chamar_ia(
                "pesquise a legislação aplicável",
                "modelo-sem-capacidade",
                web_search=True,
                retornar_texto=True,
            )
        cliente_http.return_value.__enter__.return_value.post.assert_not_called()

    def test_modelo_explicito_nao_consulta_listagem(self):
        with (
            patch.object(fila_pipeline, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(fila_pipeline, "API_LITELLM_KEY", "chave-virtual"),
            patch.object(fila_pipeline.httpx, "Client") as cliente_http,
        ):
            cliente = cliente_http.return_value.__enter__.return_value
            cliente.post.return_value = self._resposta()
            fila_pipeline._chamar_ia("prompt de teste", "modelo-configurado")
        cliente.get.assert_not_called()
        self.assertEqual(cliente.post.call_args.kwargs["json"]["model"], "modelo-configurado")


class TestLiteLLMApi(unittest.IsolatedAsyncioTestCase):
    async def test_api_reenvia_com_temperature_1_quando_litellm_exige_raciocinio(self):
        erro = MagicMock()
        erro.status_code = 400
        erro.text = (
            '{"error":{"message":"litellm.UnsupportedParamsError: gpt-6-luna does not support '
            'temperature=0.0 while reasoning is active. Only temperature=1 is supported."}}'
        )
        sucesso = MagicMock()
        sucesso.status_code = 200
        sucesso.json.return_value = {"choices": [{"message": {"content": '{"ok": true}'}}]}
        payload = {
            "model": "gpt-6-luna",
            "temperature": 0.0,
            "messages": [{"role": "user", "content": "prompt de teste"}],
        }

        with patch.object(main.httpx, "AsyncClient") as cliente_http:
            cliente = cliente_http.return_value.__aenter__.return_value
            cliente.post = AsyncMock(side_effect=[erro, sucesso])
            resposta, status = await main._upstream_chat(
                "https://servidor.test/litellm/v1",
                "chave-virtual",
                payload,
            )

        chamadas = cliente.post.call_args_list
        self.assertEqual(status, 200)
        self.assertEqual(len(chamadas), 2)
        self.assertEqual(chamadas[0].kwargs["json"]["temperature"], 0.0)
        self.assertEqual(chamadas[1].kwargs["json"]["temperature"], 1.0)
        self.assertEqual(chamadas[1].kwargs["json"]["model"], "gpt-6-luna")

    async def test_api_pontual_resolve_auto_e_envia_payload_openai_compativel(self):
        captura = {}

        async def upstream(base_url, api_key, payload):
            captura.update({
                "base_url": base_url,
                "api_key": api_key,
                "payload": dict(payload),
            })
            return {
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "model": "modelo-virtual",
            }, 200

        with (
            patch.object(main, "API_LITELLM_URL", "https://servidor.test/litellm/v1"),
            patch.object(main, "API_LITELLM_KEY", "chave-virtual"),
            patch.object(main, "_listar_modelo_disponivel", return_value="modelo-virtual"),
            patch.object(main, "_upstream_chat", side_effect=upstream),
            patch.dict("os.environ", {
                "LICITA_UNSLOTH_RAG_KB_ID": "kb-legada",
                "LICITA_UNSLOTH_RAG_TOP_K": "9",
            }),
        ):
            resposta = await main._gerar_ia(main.IAChatRequest(model="auto", prompt="prompt de teste"))

        self.assertEqual(resposta["provider"], "litellm")
        self.assertEqual(captura["base_url"], "https://servidor.test/litellm/v1")
        self.assertEqual(captura["api_key"], "chave-virtual")
        self.assertEqual(captura["payload"]["model"], "modelo-virtual")
        self.assertNotIn("rag_scope", captura["payload"])
        self.assertNotIn("enable_tools", captura["payload"])
        self.assertNotIn("enable_thinking", captura["payload"])


if __name__ == "__main__":
    unittest.main()
