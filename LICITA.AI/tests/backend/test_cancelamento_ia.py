from __future__ import annotations

import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
from pathlib import Path

TEST_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TEST_ROOT))

from cancelamento_ia import cancelar_chamadas_ativas, cliente_ia_ativo, contexto_job


class ClienteFalso:
    def __init__(self):
        self.fechado = False

    def close(self):
        self.fechado = True


class CancelamentoIATests(unittest.TestCase):
    def test_cancelamento_fecha_cliente_ativo_do_job(self):
        cliente = ClienteFalso()
        with contexto_job("job-123"):
            with cliente_ia_ativo(cliente):
                self.assertEqual(cancelar_chamadas_ativas("job-123"), 1)
                self.assertTrue(cliente.fechado)
        self.assertEqual(cancelar_chamadas_ativas("job-123"), 0)

    def test_cancelamento_interrompe_requisicao_http_bloqueada_no_corpo(self):
        requisicao_iniciada = threading.Event()
        liberar_servidor = threading.Event()

        class ServidorLento(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                requisicao_iniciada.set()
                liberar_servidor.wait(10)
                try:
                    self.wfile.write(b"{}")
                except OSError:
                    pass

            def log_message(self, *_args):
                pass

        servidor = ThreadingHTTPServer(("127.0.0.1", 0), ServidorLento)
        servidor_thread = threading.Thread(target=servidor.serve_forever, daemon=True)
        servidor_thread.start()
        cliente = httpx.Client(timeout=15, trust_env=False)
        resultado = {}

        def chamar_provedor():
            inicio = time.monotonic()
            try:
                with contexto_job("job-http-lento"):
                    with cliente_ia_ativo(cliente):
                        cliente.post(f"http://127.0.0.1:{servidor.server_port}/", json={})
            except Exception as exc:
                resultado["erro"] = exc
            resultado["duracao"] = time.monotonic() - inicio

        chamada = threading.Thread(target=chamar_provedor)
        try:
            chamada.start()
            self.assertTrue(requisicao_iniciada.wait(3), "A requisição não chegou ao servidor de teste.")
            self.assertEqual(cancelar_chamadas_ativas("job-http-lento"), 1)
            chamada.join(3)
            self.assertFalse(chamada.is_alive(), "O cancelamento não interrompeu a leitura HTTP bloqueada.")
            self.assertIsInstance(resultado.get("erro"), httpx.RequestError)
            self.assertLess(resultado.get("duracao", 99), 3)
        finally:
            liberar_servidor.set()
            cliente.close()
            servidor.shutdown()
            servidor.server_close()
            servidor_thread.join(timeout=2)

    def test_cancelamento_de_um_job_nao_fecha_cliente_de_outro(self):
        cliente_a = ClienteFalso()
        cliente_b = ClienteFalso()
        with contexto_job("job-a"):
            with cliente_ia_ativo(cliente_a):
                with contexto_job("job-b"):
                    with cliente_ia_ativo(cliente_b):
                        self.assertEqual(cancelar_chamadas_ativas("job-a"), 1)
                        self.assertTrue(cliente_a.fechado)
                        self.assertFalse(cliente_b.fechado)

    def test_cliente_sem_contexto_nao_fica_registrado(self):
        cliente = ClienteFalso()
        with cliente_ia_ativo(cliente):
            self.assertEqual(cancelar_chamadas_ativas("job-qualquer"), 0)
            self.assertFalse(cliente.fechado)


if __name__ == "__main__":
    unittest.main()
