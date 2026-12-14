from __future__ import annotations

import tempfile
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from docx import Document

from verificador_documental import verificar_documentos_gerados


def _docx(texto: str) -> bytes:
    documento = Document()
    documento.add_paragraph(texto)
    buffer = BytesIO()
    documento.save(buffer)
    return buffer.getvalue()


def _zip_documentos(conteudos: dict[str, str]) -> Path:
    temporario = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    temporario.close()
    caminho = Path(temporario.name)
    with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as arquivo:
        for tipo, texto in conteudos.items():
            arquivo.writestr(f"Pronto_{tipo} - BASE.docx", _docx(texto))
    return caminho


class TestVerificadorDocumental(unittest.TestCase):
    def setUp(self):
        self.dados = {
            "{{ITENS}}": '[{"numero":1,"descricao":"Computador","qtd":1,"valor":79000}]',
            "{{VIGENCIA}}": "12 Meses",
            "{{PRAZO REFAZIMENTO}}": "5 dias úteis",
            "RAW_EXECUCAO": "Entrega parcelada conforme solicitação da Secretaria.",
            "{{LOCAL_ENTREGA}}": "Rua das Flores, 123",
        }

    def test_impede_envio_quando_etp_nao_contem_valor_estimado(self):
        caminho = _zip_documentos({
            "DFD": "Aquisição de computadores para a Secretaria Municipal.",
            "ETP": "A solução foi considerada viável após análise técnica.",
            "TR": "Vigência: 12 Meses. Prazo para refazimento: 5 dias úteis.",
        })
        try:
            resultado = verificar_documentos_gerados(caminho, self.dados)
        finally:
            caminho.unlink(missing_ok=True)

        self.assertFalse(resultado["ok"])
        self.assertTrue(any("ETP não contém o valor estimado" in item for item in resultado["falhas"]))

    def test_aprova_etp_com_valor_e_retorna_alertas_de_campos_nao_localizados(self):
        caminho = _zip_documentos({
            "DFD": "Documento de Formalização da Demanda.",
            "ETP": "Valor estimado total da contratação: R$ 79.000,00.",
            "TR": "Vigência: 12 Meses. Prazo para refazimento: 5 dias úteis.",
        })
        try:
            with patch("verificador_documental.config.MUNICIPIO_NOME", "São Francisco"):
                resultado = verificar_documentos_gerados(caminho, self.dados)
        finally:
            caminho.unlink(missing_ok=True)

        self.assertTrue(resultado["ok"], resultado["falhas"])
        self.assertTrue(any("valor estimado de R$ 79.000,00" in item for item in resultado["verificacoes"]))
        self.assertTrue(any("condições de execução" in item for item in resultado["avisos"]))
        self.assertTrue(any("local informado no formulário" in item for item in resultado["avisos"]))
        self.assertTrue(any("município" in item for item in resultado["avisos"]))

    def test_alerta_marcadores_pendentes_e_extensao_total_baixa(self):
        caminho = _zip_documentos({
            "DFD": "Documento de Formalização da Demanda. " + ("texto curto " * 20) + " {{JUSTIFICATIVA}}",
            "ETP": "Estudo Técnico Preliminar. " + ("análise técnica " * 100),
            "TR": "Termo de Referência. " + ("execução contratual " * 100),
        })
        try:
            resultado = verificar_documentos_gerados(
                caminho,
                {**self.dados, "{{ITENS}}": "[]"},
            )
        finally:
            caminho.unlink(missing_ok=True)

        self.assertTrue(resultado["ok"], resultado["falhas"])
        self.assertTrue(any("marcador(es) de modelo sem substituição" in item for item in resultado["avisos"]))
        self.assertTrue(any("DFD: extensão total abaixo" in item for item in resultado["avisos"]))
        self.assertTrue(any("palavras no documento" in item for item in resultado["verificacoes"]))

    def test_inclui_alertas_de_densidade_persistidos_no_job(self):
        caminho = _zip_documentos({
            "DFD": "Documento de Formalização da Demanda.",
            "ETP": "Estudo Técnico Preliminar.",
            "TR": "Termo de Referência.",
        })
        alertas = [{
            "documento": "ETP",
            "tentativas_expansao": 2,
            "campos": {
                "MERCADO": {
                    "motivos": ["2 parágrafos; mínimo 7", "parágrafo(s) abaixo de 100 palavras: 1"]
                }
            },
        }]
        try:
            resultado = verificar_documentos_gerados(caminho, {**self.dados, "{{ITENS}}": "[]"}, alertas)
        finally:
            caminho.unlink(missing_ok=True)

        self.assertTrue(resultado["ok"], resultado["falhas"])
        self.assertTrue(any("MERCADO" in item and "2 tentativa(s)" in item for item in resultado["avisos"]))

    def test_rejeita_zip_sem_um_dos_documentos_obrigatorios(self):
        caminho = _zip_documentos({
            "DFD": "Documento de Formalização da Demanda.",
            "ETP": "Valor estimado: R$ 79.000,00.",
        })
        try:
            resultado = verificar_documentos_gerados(caminho, self.dados)
        finally:
            caminho.unlink(missing_ok=True)

        self.assertFalse(resultado["ok"])
        self.assertTrue(any("documento TR" in item for item in resultado["falhas"]))

    def test_sem_itens_valorizados_nao_inventa_valor_a_conferir(self):
        dados = {**self.dados, "{{ITENS}}": "[]"}
        caminho = _zip_documentos({
            "DFD": "Documento de Formalização da Demanda.",
            "ETP": "Estudo Técnico Preliminar.",
            "TR": "Termo de Referência.",
        })
        try:
            resultado = verificar_documentos_gerados(caminho, dados)
        finally:
            caminho.unlink(missing_ok=True)

        self.assertTrue(resultado["ok"], resultado["falhas"])
        self.assertFalse(any("valor estimado" in item for item in resultado["verificacoes"]))


if __name__ == "__main__":
    unittest.main()
