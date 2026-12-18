import json
import unittest

from fila_pipeline import _dados_para_prompt, _substituir_contextos
from fila_pipeline_unificado import _validar_pesquisa_habilitacao
from pipeline_prompts import montar_pipeline
from schemas_pipeline import _FASE_PREPARATORIA_CAMPOS


class TestContextoLicitacao(unittest.TestCase):
    def test_lotes_preservam_todos_os_vinculos_sem_reintroduzir_descricoes_anteriores(self):
        itens = [{"numero": i, "descricao": "Papel A4"} for i in range(1, 301)]
        lotes = [
            {"nome": f"Grupo {i}", "itens": [
                {"numero": item["numero"], "descricao": "Marca antiga"}
                for item in itens[i::30]
            ]}
            for i in range(30)
        ]
        dados = {"{{ITENS}}": json.dumps(itens), "LOTES_DADOS": json.dumps(lotes)}
        contexto = _dados_para_prompt(dados)
        grupos = contexto["LOTES_RESUMO"]["lotes"]
        self.assertEqual(len(grupos), 30)
        for grupo, lote in zip(grupos, lotes):
            self.assertEqual(grupo["nome"], lote["nome"])
            self.assertEqual(grupo["numeros_itens"], [str(i["numero"]) for i in lote["itens"]])
        self.assertNotIn("Marca antiga", json.dumps(contexto))

    def test_etp_extenso_preserva_decisoes_no_contexto_do_tr(self):
        etp = {campo: campo + " detalhamento" * 600 for campo in _FASE_PREPARATORIA_CAMPOS["ETP"]}
        resumo = json.loads(_substituir_contextos("__LICITA_PIPE_ETP_RESUMO__", {}, {"ETP": etp}))
        self.assertLessEqual(sum(map(len, resumo.values())), 28_000)
        for campo in set(etp) - {"JUSTIFICATIVA_PAC", "CORRELATAS_INTER"}:
            self.assertTrue(resumo[campo].startswith(campo))

    def test_descricao_truncada_e_sinalizada_na_geracao_e_revisao(self):
        dados = {"{{ITENS}}": json.dumps([{"descricao": "A" * n} for n in (160, 161)])}
        curto, longo = _dados_para_prompt(dados)["RESUMO_ITENS"]["itens"]
        self.assertFalse(curto.get("descricao_truncada"))
        self.assertTrue(longo["descricao_truncada"])
        self.assertEqual(len(longo["descricao"]), 160)
        for etapa in montar_pipeline(dados)["__LICITA_PIPELINE__"]["etapas"]:
            if etapa["tipo"] != "auditoria_marcas":
                self.assertIn("descricao_truncada", etapa["prompt"])
                self.assertIn("numeros_itens", etapa["prompt"])

    def test_item_invalido_nao_desaparece_silenciosamente(self):
        with self.assertRaisesRegex(ValueError, "Cada item"):
            montar_pipeline({"{{ITENS}}": '[null, {"numero": 2}]'})

    def test_fontes_na_mesma_linha_respeitam_limite(self):
        texto = "Análise inicial.\nFONTES OFICIAIS CONSULTADAS: " + "Fonte. " * 2000 + "https://exemplo.invalid/final"
        pesquisa = _validar_pesquisa_habilitacao({"PESQUISA": texto})["PESQUISA"]
        self.assertLessEqual(len(pesquisa), 12000)
        self.assertIn("Análise inicial.", pesquisa)
        self.assertTrue(pesquisa.endswith("https://exemplo.invalid/final"))
