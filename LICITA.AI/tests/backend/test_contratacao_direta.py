from io import BytesIO
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from docx import Document

import config
import fila


class DispensaFasePreparatoriaTest(unittest.TestCase):

    def test_modelos_da_fase_preparatoria_estao_disponiveis(self):
        self.assertEqual(
            config.BASE_FILES,
            ["DFD - BASE.docx", "ETP - BASE.docx", "TR - BASE.docx"],
        )
        self.assertTrue(
            all((Path(config.PASTA_MODELOS) / nome).is_file() for nome in config.BASE_FILES)
        )

    def test_dfd_preenche_estimativa_das_quantidades_e_resultados_esperados(self):
        estimativa = (
            "As quantidades foram estimadas a partir do levantamento das necessidades "
            "das unidades requisitantes e da consolidação das demandas informadas."
        )
        resultados = (
            "Espera-se assegurar a continuidade do serviço, melhorar a eficiência "
            "administrativa e atender adequadamente ao interesse público."
        )

        caminho_zip, _ = fila.gerar_zip(
            {},
            {
                "ESTIMATIVA_QUANTIDADES": estimativa,
                "RESULTADOS_ESPERADOS": resultados,
            },
            "dfd-campos",
        )

        try:
            with ZipFile(caminho_zip) as arquivo:
                documento = Document(BytesIO(arquivo.read("Pronto_DFD - BASE.docx")))

            paragrafos = [paragrafo.text for paragrafo in documento.paragraphs]
            texto_documento = "\n".join(paragrafos)

            self.assertIn("ESTIMATIVA DAS QUANTIDADES", paragrafos)
            self.assertIn(estimativa, paragrafos)
            self.assertIn("RESULTADOS ESPERADOS", paragrafos)
            self.assertIn(resultados, paragrafos)
            self.assertNotIn("{{ESTIMATIVA_QUANTIDADES}}", texto_documento)
            self.assertNotIn("{{RESULTADOS}}", texto_documento)
        finally:
            shutil.rmtree(caminho_zip.parent, ignore_errors=True)

    def test_dispensas_por_email_e_bll_geram_somente_documentos_da_fase_preparatoria(self):
        for modalidade in ("DISPENSA_EMAIL", "DISPENSA_BLL"):
            with self.subTest(modalidade=modalidade), tempfile.TemporaryDirectory() as modelos:
                for nome in config.BASE_FILES:
                    (Path(modelos) / nome).write_bytes(b"modelo de teste")

                def modificar_falso(_origem, destino, _modificacoes):
                    Path(destino).write_bytes(b"documento de teste")

                with (
                    patch.object(fila.config, "PASTA_MODELOS", modelos),
                    patch.object(fila.config, "BASE_FILES", list(config.BASE_FILES)),
                    patch.object(fila, "modificar_documento", side_effect=modificar_falso),
                ):
                    caminho_zip, nome_zip = fila.gerar_zip(
                        {"{{MODALIDADE}}": modalidade}, {}, "dispensa"
                    )

                try:
                    with ZipFile(caminho_zip) as arquivo:
                        nomes = set(arquivo.namelist())
                    self.assertTrue(nome_zip.startswith("FasePreparatoria_"))
                    self.assertEqual(
                        nomes,
                        {f"Pronto_{nome}" for nome in config.BASE_FILES},
                    )
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
