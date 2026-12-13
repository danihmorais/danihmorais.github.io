from __future__ import annotations

import sys
import unittest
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
