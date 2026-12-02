from pathlib import Path
import unittest

import config
from fila import _eh_contratacao_direta


class ContratacaoDiretaTest(unittest.TestCase):

    def test_apenas_dispensa_eh_contratacao_direta(self):
        self.assertTrue(_eh_contratacao_direta({"{{MODALIDADE}}": "DISPENSA_EMAIL"}))
        self.assertTrue(_eh_contratacao_direta({"{{MODALIDADE}}": "DISPENSA_BLL"}))
        self.assertFalse(_eh_contratacao_direta({"{{MODALIDADE}}": "PREGAO_ELETRONICO"}))

if __name__ == "__main__":
    unittest.main()
