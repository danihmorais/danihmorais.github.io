from __future__ import annotations

import unittest
from decimal import Decimal

from montador_variaveis import (
    calcular_valor_estimado,
    calcular_valor_estimado_decimal,
    formatar_moeda,
    montar_variaveis_fixas,
    total_linha_item,
)


class TestArredondamentoDecimal(unittest.TestCase):
    def test_meio_centavo_arredonda_para_cima_sem_ruido_de_float(self):
        # float: 2.675 -> "2.67"; em Decimal ROUND_HALF_UP: 2,68
        self.assertEqual(total_linha_item({"qtd": 1, "valor": 2.675}), Decimal("2.68"))
        self.assertEqual(formatar_moeda(Decimal("2.675")), "R$ 2,68")

    def test_soma_das_linhas_fecha_com_a_tabela(self):
        dados = {"{{ITENS}}": '[{"qtd": 3, "valor": 0.1}, {"qtd": 1.5, "valor": 3.33}]'}
        # 0,30 + 4,995 -> 5,00 (linha arredondada) = 5,30
        self.assertEqual(calcular_valor_estimado_decimal(dados), Decimal("5.30"))
        self.assertEqual(calcular_valor_estimado(dados), 5.3)

    def test_valores_invalidos_valem_zero(self):
        dados = {"{{ITENS}}": '[{"qtd": "abc", "valor": 2}, {"qtd": 2, "valor": "nan"}, {"qtd": 2, "valor": 5}]'}
        self.assertEqual(calcular_valor_estimado_decimal(dados), Decimal("10.00"))

    def test_valor_estimado_do_documento_vem_dos_itens(self):
        dados = {
            "{{ITENS}}": '[{"qtd": 1000, "valor": 2.125}]',
            "{{VALOR_ESTIMADO}}": "R$ 1,00",  # valor enviado pelo navegador (float) é substituído
            "{{AMOST}}": "nao", "{{VIST}}": "nao", "{{PRORROGA}}": "nao", "{{ME_EPP}}": "NAO",
        }
        self.assertEqual(montar_variaveis_fixas(dados)["{{VALOR_ESTIMADO}}"], "R$ 2.125,00")

    def test_sem_itens_valorizados_preserva_valor_informado(self):
        dados = {"{{ITENS}}": "[]", "{{VALOR_ESTIMADO}}": "R$ 99,00", "{{AMOST}}": "nao", "{{VIST}}": "nao",
                 "{{PRORROGA}}": "nao", "{{ME_EPP}}": "NAO"}
        self.assertEqual(montar_variaveis_fixas(dados)["{{VALOR_ESTIMADO}}"], "R$ 99,00")


if __name__ == "__main__":
    unittest.main()
