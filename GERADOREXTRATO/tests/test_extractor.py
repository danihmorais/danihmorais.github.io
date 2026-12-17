import unittest

from extractor import (
    cnpj_after_contractor,
    contractor,
    instrument_info,
    modality,
    modality_number,
    months,
    normalize_text,
    obj,
    number,
    process,
    value,
)


CONTRATO_59_ASUS = """PREFEITURA MUNICIPAL DE SÃO FRANCISCO
CONTRATO

CONTRATO nº 59/2026

PROCESSO Nº 53/2026
DISPENSA Nº 15/2026
ADESÃO Nº 03/2026

REFERÊNCIA:
ATA REGISTRO DE PREÇOS 04/2026, GERIDA POR MINISTERIO DO DESENVOLVIMENTO REGIONAL
PROCESSO Nº 59000.007460/2025-78
PREGÃO ELETRÔNICO Nº 90010/2025

CONTRATANTE: Prefeitura Municipal de São Francisco
CNPJ: 46.603.395/0001-18

CONTRATADA: ASUS - INDUSTRIA DE MAQUINAS AGRICOLAS LTDA
A RODOVIA ALTINO ARANTES, KM 55, S/N - AREA RURAL DE BATATAIS
CEP: 14.319-899 - BATATAIS (SP)
CNPJ: 10.303.297/0001-18

1. DO OBJETO

OBJETO: Aquisição de equipamentos e implementos agrícolas destinados ao atendimento das
demandas operacionais do Município de São Francisco/SP, com recursos oriundos do Convênio
Federal nº 999515/2026, formalizado por meio da plataforma Transferegov.br, conforme Termo
de Referência.

1.1. As informações contidas no Termo de Referência são partes integrantes do objeto acima
descrito.
1.2. Este Contrato vincula-se ao Proc. 53/2026 - Dispensa 15/2026 - Adesão 03/2026.

2. DO VALOR
VALOR TOTAL R$ 8.800,00

3. DA VIGÊNCIA
3.1. A validade do instrumento contratual será de 12 meses, contado a partir do primeiro dia
útil subsequente à data de divulgação no diário oficial.
"""


class ExtractorTests(unittest.TestCase):
    def test_instrument_after_process_and_modality(self):
        text = """Processo nº 76/2025 – Pregão Presencial nº 46/2025
ATA DE REGISTRO DE PREÇOS
ATA nº 01/2026
"""
        self.assertEqual(instrument_info(text), ("Ata", "01/2026"))
        self.assertEqual(process(text), "76/2025")
        self.assertEqual(modality(text), ("Pregão Presencial", "46/2025"))

    def test_instrument_same_line(self):
        self.assertEqual(instrument_info("CONTRATO ADMINISTRATIVO nº 12/2026"), ("Contrato", "12/2026"))

    def test_contract_not_process(self):
        text = """Processo 76/2025
CONTRATO ADMINISTRATIVO
Número: 08/2026
"""
        self.assertEqual(instrument_info(text), ("Contrato", "08/2026"))

    def test_split_pdf_number(self):
        self.assertIn("01/2026", normalize_text("ATA nº 01 /202 6"))

    def test_does_not_guess_instrument_number(self):
        self.assertEqual(instrument_info("Processo nº 76/2025\nATA DE REGISTRO DE PREÇOS"), ("Ata", None))

    def test_legal_reference_is_not_number(self):
        self.assertIsNone(number("Lei 14.133/2021"))
        self.assertIsNone(number("art. 124 da Lei 14.133/2021"))

    def test_legal_reference_cannot_win_over_instrument(self):
        text = """ATA DE REGISTRO DE PREÇOS
ATA nº 04/2026
3. DA VIGÊNCIA DA ATA
observado o art. 84 da Lei 14.133/2021.
"""
        self.assertEqual(instrument_info(text), ("Ata", "04/2026"))

    def test_real_contract_keeps_all_identifiers_in_their_own_fields(self):
        self.assertEqual(instrument_info(CONTRATO_59_ASUS), ("Contrato", "59/2026"))
        self.assertEqual(process(CONTRATO_59_ASUS), "53/2026")
        self.assertEqual(modality(CONTRATO_59_ASUS), ("Dispensa", "15/2026"))
        self.assertEqual(modality_number(CONTRATO_59_ASUS, "Dispensa"), "15/2026")

    def test_real_contract_object_does_not_absorb_following_clauses(self):
        self.assertEqual(
            obj(CONTRATO_59_ASUS),
            "Aquisição de equipamentos e implementos agrícolas destinados ao atendimento das "
            "demandas operacionais do Município de São Francisco/SP, com recursos oriundos do "
            "Convênio Federal nº 999515/2026, formalizado por meio da plataforma Transferegov.br, "
            "conforme Termo de Referência",
        )

    def test_real_contract_supplier_cnpj_is_selected_by_role(self):
        self.assertEqual(contractor(CONTRATO_59_ASUS), "ASUS - INDUSTRIA DE MAQUINAS AGRICOLAS LTDA")
        self.assertEqual(cnpj_after_contractor(CONTRATO_59_ASUS), "10.303.297/0001-18")

    def test_real_contract_total_and_term(self):
        self.assertEqual(value(CONTRATO_59_ASUS), "R$ 8.800,00")
        self.assertEqual(months(CONTRATO_59_ASUS), 12)


if __name__ == "__main__":
    unittest.main()
