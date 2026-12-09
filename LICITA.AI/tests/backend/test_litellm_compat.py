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
