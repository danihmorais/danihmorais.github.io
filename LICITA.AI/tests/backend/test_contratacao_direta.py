from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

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

    def test_dispensas_por_email_e_bll_geram_fase_preparatoria_e_relatorios(self):
        relatorios = {
            "RELATORIO_CONFORMIDADE.json",
            "RELATORIO_CONFORMIDADE.txt",
            "RELATORIO_REFERENCIAS_LEGAIS.txt",
        }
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
                    patch.object(fila, "avaliar_conformidade", return_value={"ok": True}),
                    patch.object(fila, "formatar_relatorio_conformidade", return_value="Conforme"),
                    patch.object(fila, "formatar_relatorio_referencias", return_value="Referências"),
                ):
                    caminho_zip, nome_zip = fila.gerar_zip(
                        {"{{MODALIDADE}}": modalidade}, {}, "dispensa"
                    )

                try:
                    with ZipFile(caminho_zip) as arquivo:
                        nomes = set(arquivo.namelist())
                    self.assertTrue(nome_zip.startswith("FasePreparatoria_"))
                    self.assertTrue(
                        {f"Pronto_{nome}" for nome in config.BASE_FILES}.issubset(nomes)
                    )
                    self.assertTrue(relatorios.issubset(nomes))
                finally:
                    shutil.rmtree(caminho_zip.parent, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
