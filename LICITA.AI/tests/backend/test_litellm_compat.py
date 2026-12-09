import unittest
from unittest.mock import MagicMock, patch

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

    def test_pesquisa_unsloth_usa_somente_ferramenta_nativa_web_search(self):
        resposta_stream = MagicMock()
        resposta_stream.status_code = 200
        resposta_stream.iter_lines.return_value = [
            'data: {"type":"tool_start","name":"web_search"}',
            'data: {"choices":[{"delta":{"content":"Pesquisa concluída com fontes."}}]}',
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
            self.assertRaisesRegex(RuntimeError, "conteúdo vazio"),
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
                mcp_knowledge_base=True,
                retornar_texto=True,
            )

        chamada = cliente.post.call_args
        self.assertEqual(chamada.args[0], "https://servidor.test/litellm/v1/responses")
        payload = chamada.kwargs["json"]
        self.assertEqual(payload["tools"], [
            {"type": "web_search_preview"},
            {
                "type": "mcp",
                "server_label": "unsloth_kb",
                "server_url": "litellm_proxy/mcp/unsloth_kb",
                "require_approval": "never",
            },
        ])
        self.assertEqual(payload["tool_choice"], "auto")
        self.assertEqual(payload["reasoning"], {"effort": "high"})
        self.assertEqual(payload["input"], "pesquise a legislação aplicável")
        self.assertIn("Lei de Licitações", resultado["PESQUISA"])
        self.assertIn("https://www.planalto.gov.br/lei", resultado["PESQUISA"])
        self.assertEqual(modelo, "gpt-6.2-astra")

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
