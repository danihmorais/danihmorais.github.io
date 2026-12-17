import unittest

from email_webmail import SogoDeliveryUncertain, SogoTransientError
from fila_pipeline import ErroPermanente, JSONCorrompidoError
from fila_pipeline_unificado import _classificar_erro_permanente


class TestRetryClassification(unittest.TestCase):
    def test_errors_de_validacao_e_documento_sao_permanentes(self):
        self.assertTrue(_classificar_erro_permanente(ErroPermanente("entrada inválida")))
        self.assertTrue(_classificar_erro_permanente(ValueError("campo inválido")))
        self.assertTrue(_classificar_erro_permanente(TypeError("tipo inválido")))
        self.assertTrue(_classificar_erro_permanente(RuntimeError("falha ao montar DOCX")))

    def test_json_estrito_corrompido_e_retentavel(self):
        self.assertFalse(
            _classificar_erro_permanente(
                JSONCorrompidoError("A resposta não respeitou o schema JSON estrito.")
            )
        )

    def test_erros_de_transporte_e_rate_limit_sao_retentaveis(self):
        self.assertFalse(_classificar_erro_permanente(TimeoutError("timeout")))
        self.assertFalse(_classificar_erro_permanente(ConnectionError("conexão interrompida")))
        self.assertFalse(_classificar_erro_permanente(RuntimeError("IA HTTP 503: servidor indisponível")))
        self.assertFalse(_classificar_erro_permanente(RuntimeError("IA HTTP 429: limite de taxa")))
        self.assertFalse(_classificar_erro_permanente(RuntimeError("IA fora do ar")))
        self.assertFalse(_classificar_erro_permanente(SogoTransientError("webmail indisponível")))

    def test_envio_com_confirmacao_ambigua_nao_e_retentavel_automaticamente(self):
        self.assertTrue(
            _classificar_erro_permanente(
                SogoDeliveryUncertain("Confira Itens Enviados antes de tentar novamente.")
            )
        )

    def test_http_4xx_sem_retry_e_http_429_retentavel(self):
        class ErroHttp(Exception):
            def __init__(self, status_code):
                self.status_code = status_code

        self.assertTrue(_classificar_erro_permanente(ErroHttp(400)))
        self.assertTrue(_classificar_erro_permanente(ErroHttp(401)))
        self.assertFalse(_classificar_erro_permanente(ErroHttp(408)))
        self.assertFalse(_classificar_erro_permanente(ErroHttp(429)))
        self.assertFalse(_classificar_erro_permanente(ErroHttp(503)))

    def test_respostas_vazias_ou_json_invalido_da_ia_sao_retentaveis(self):
        self.assertFalse(_classificar_erro_permanente(RuntimeError("A resposta JSON é inválida.")))
        self.assertFalse(_classificar_erro_permanente(RuntimeError("O bloco DFD contém campos não textuais ou vazios.")))
        self.assertFalse(_classificar_erro_permanente(RuntimeError("O LiteLLM não retornou conteúdo textual.")))


if __name__ == "__main__":
    unittest.main()
