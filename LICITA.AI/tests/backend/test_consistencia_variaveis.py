import unittest

import config
import montador_variaveis


class ConsistenciaVariaveisTests(unittest.TestCase):
    def test_fiscais_sao_agregados_com_nome_e_cargo(self):
        dados = {
            "{{GESTOR}}": "Gestor A, Gestor B",
            "{{GESTOR_CARGO}}": "Cargo A, Cargo B",
            "{{FISCAL}}": "Fiscal A, Fiscal B",
            "{{FISCAL_CARGO}}": "Cargo F A, Cargo F B",
            "{{AMOST}}": "nao",
            "{{VIST}}": "nao",
            "{{PRORROGA}}": "nao",
            "{{ME_EPP}}": "NAO",
            "{{MODALIDADE}}": "PREGAO_ELETRONICO",
            "{{CRITERIOS}}": "ITEM",
            "{{INSTRUMENTO}}": "CONTRATO",
        }
        resultado = montador_variaveis.montar_variaveis_fixas(dados)
        self.assertEqual(resultado["{{GESTORES}}"], "Gestor A (Cargo A); Gestor B (Cargo B)")
        self.assertEqual(resultado["{{FISCAIS}}"], "Fiscal A (Cargo F A); Fiscal B (Cargo F B)")

    def test_modalidade_e_criterio_nao_inserem_justificativas_juridicas_genericas(self):
        casos = (
            ("PREGAO_ELETRONICO", "Pregão Eletrônico", "ITEM", "Menor Preço por Item"),
            ("PREGAO_PRESENCIAL", "Pregão Presencial", "GLOBAL", "Menor Preço Global"),
            ("DISPENSA_EMAIL", "Dispensa Eletrônica por E-mail", "LOTE", "Menor Preço por Lote"),
            ("DISPENSA_BLL", "Dispensa Eletrônica com Lances (BLL)", "ITEM", "Menor Preço por Item"),
        )
        for modalidade, modalidade_texto, criterio, criterio_texto in casos:
            with self.subTest(modalidade=modalidade, criterio=criterio):
                resultado = montador_variaveis.montar_variaveis_fixas({
                    "{{MODALIDADE}}": modalidade,
                    "{{CRITERIOS}}": criterio,
                })
                self.assertEqual(resultado["{{MODALIDADE}}"], modalidade_texto)
                self.assertEqual(resultado["{{CRITERIOS}}"], criterio_texto)
                self.assertNotIn("obrigatória", resultado["{{MODALIDADE}}"].casefold())
                self.assertNotIn("menor vulto", resultado["{{MODALIDADE}}"].casefold())
                self.assertNotIn("indissociável", resultado["{{CRITERIOS}}"].casefold())
                self.assertNotIn("economia de escala", resultado["{{CRITERIOS}}"].casefold())

    def test_alias_parcelamento_nao_herda_criterios_genericos(self):
        self.assertNotIn(("{{PARCELAMENTO}}", "{{CRITERIOS_JUSTIFICATIVA_ETP}}"), config.ALIASES)

    def test_alias_solucao_obsoleto_removido(self):
        self.assertNotIn(("{{SOLUCAO}}", "{{ESPECIFICACAO_TECNICA}}"), config.ALIASES)


if __name__ == "__main__":
    unittest.main()
