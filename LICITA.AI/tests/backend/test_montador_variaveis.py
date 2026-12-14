from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

TEST_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(TEST_ROOT))

from montador_variaveis import (
    TEXTO_AMOSTRA_TR_NAO_EXIGIDA,
    TEXTO_VISTORIA_TR_NAO_EXIGIDA,
    amostra_exigida,
    filtrar_chaves_docx,
    montar_variaveis_fixas,
)
import config


class MontadorVariaveisTests(unittest.TestCase):
    def test_exclusividade_meepp_considera_todos_os_itens_e_o_total_da_contratacao(self):
        limite = {
            "{{ME_EPP}}": "SIM",
            "{{ITENS}}": json.dumps([
                {"numero": 1, "qtd": 1, "valor": 40000},
                {"numero": 2, "qtd": 1, "valor": 40000},
            ]),
        }
        acima = {
            "{{ME_EPP}}": "SIM",
            "{{ITENS}}": json.dumps([
                {"numero": 1, "lote": "A", "qtd": 1, "valor": 40000},
                {"numero": 2, "lote": "B", "qtd": 1, "valor": 40000.01},
            ]),
        }

        resultado = montar_variaveis_fixas(limite)
        self.assertIn("todos os itens", resultado["{{ME_EPP_TR}}"])
        for criterio in ("ITEM", "LOTE", "GLOBAL"):
            dados = {**acima, "{{CRITERIOS}}": criterio}
            with self.subTest(criterio=criterio):
                with self.assertRaisesRegex(ValueError, "valor estimado total da contratação"):
                    montar_variaveis_fixas(dados)

    def test_nao_exclusivo_meepp_aceita_total_acima_do_limite(self):
        dados = {
            "{{ME_EPP}}": "NAO",
            "{{ITENS}}": json.dumps([
                {"numero": 1, "qtd": 1, "valor": 50000},
                {"numero": 2, "qtd": 1, "valor": 50000},
            ]),
        }

        resultado = montar_variaveis_fixas(dados)
        self.assertEqual(resultado["{{ME_EPP}}"], "Não exclusiva para ME/EPP")
        self.assertIn("não haverá exclusividade", resultado["{{ME_EPP_TR}}"])

    def test_referencia_de_decreto_e_obtida_da_configuracao_municipal(self):
        import config

        resultado = montar_variaveis_fixas({
            "{{INSTRUMENTO}}": "CONTRATO",
            "{{PRORROGA}}": "SIM",
        })
        if config.DECRETO_MUNICIPAL:
            self.assertIn(config.DECRETO_MUNICIPAL, resultado["{{PRORROGA}}"])
        self.assertNotIn("2056/24", resultado["{{PRORROGA}}"])

    def test_ata_usa_clausula_especifica_e_nao_clausula_de_contrato(self):
        resultado = montar_variaveis_fixas({
            "{{INSTRUMENTO}}": "ATA",
            "{{PRORROGA}}": "SIM",
        })

        clausula = resultado["{{PRORROGA_CLAUS}}"]
        self.assertIn("Ata de Registro de Preços", clausula)
        self.assertIn("art. 84", clausula)
        self.assertNotIn("art. 68", clausula)
        self.assertNotIn("vigência contratual", clausula)

    def test_filtrar_chaves_docx_normaliza_chaves_sem_chaves(self):
        resultado = filtrar_chaves_docx({
            "OBJETO": "Aquisição de materiais",
            "{{NOME}}": "Teste",
            "  CAMPO_EXTRA  ": "Valor",
        })

        self.assertEqual(resultado["{{OBJETO}}"], "Aquisição de materiais")
        self.assertEqual(resultado["{{NOME}}"], "Teste")
        self.assertEqual(resultado["{{CAMPO_EXTRA}}"], "Valor")

    def test_amostra_tr_sem_exigencia_e_texto_fixo(self):
        frase = "Não há exigência de amostra para esta contratação."
        for dados in ({}, {"{{AMOST}}": "nao"}, {"{{AMOST}}": "não"}):
            with self.subTest(dados=dados):
                resultado = montar_variaveis_fixas(dados)
                self.assertEqual(resultado["{{AMOSTRA_TR}}"], frase)
                self.assertEqual(resultado["{{AMOSTRA}}"], "")

    def test_amostra_tr_com_exigencia_usa_texto_base_e_ia_redige_o_detalhe(self):
        resultado = montar_variaveis_fixas({"{{AMOST}}": "sim"})

        self.assertNotIn("Não há exigência", resultado["{{AMOSTRA_TR}}"])
        self.assertIn("Será exigida amostra", resultado["{{AMOSTRA_TR}}"])
        self.assertTrue(amostra_exigida({"{{AMOST}}": "sim"}))
        self.assertFalse(amostra_exigida({"{{AMOST}}": "nao"}))
        self.assertFalse(amostra_exigida({}))


    def test_vistoria_e_amostra_sao_independentes_e_sempre_preenchem_o_tr(self):
        for amostra in ("nao", "sim"):
            for vistoria in ("nao", "sim"):
                with self.subTest(amostra=amostra, vistoria=vistoria):
                    resultado = montar_variaveis_fixas({
                        "{{AMOST}}": amostra,
                        "{{VIST}}": vistoria,
                    })
                    texto_amostra = (
                        config.TEXTOS["amostra_tr"]
                        if amostra == "sim"
                        else TEXTO_AMOSTRA_TR_NAO_EXIGIDA
                    )
                    texto_vistoria = (
                        config.TEXTOS["vistoria_tr"]
                        if vistoria == "sim"
                        else TEXTO_VISTORIA_TR_NAO_EXIGIDA
                    )
                    self.assertEqual(resultado["{{AMOSTRA_TR}}"], texto_amostra)
                    self.assertEqual(resultado["{{VISTORIA_TR}}"], texto_vistoria)
                    self.assertTrue(resultado["{{AMOSTRA_TR}}"].strip())
                    self.assertTrue(resultado["{{VISTORIA_TR}}"].strip())

if __name__ == "__main__":
    unittest.main()
