import io
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from subprocess import CalledProcessError, CompletedProcess

import fitz
from docx import Document

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from documentos_contexto import _extrair_docx, _ocr_imagem, _ocr_pdf


class OcrImagensTests(unittest.TestCase):
    @patch("documentos_contexto.subprocess.run")
    def test_repete_em_ingles_quando_idioma_falta(self, executar):
        executar.side_effect = [
            CalledProcessError(1, "tesseract"),
            CompletedProcess([], 0, stdout=b"Texto"),
        ]
        self.assertEqual(_ocr_imagem(b"png"), "Texto")
        self.assertEqual([c.args[0][-1] for c in executar.call_args_list], ["por+eng", "eng"])

    @unittest.skipUnless(shutil.which("tesseract"), "Requer Tesseract")
    def test_ocr_de_imagem_em_docx_e_pdf(self):
        with fitz.open() as origem:
            pagina = origem.new_page(width=420, height=130)
            pagina.insert_text((30, 80), "DOCUMENTO TESTE", fontsize=30)
            png = pagina.get_pixmap(dpi=150).tobytes("png")
        doc = Document()
        doc.add_picture(io.BytesIO(png))
        arquivo = io.BytesIO()
        doc.save(arquivo)
        self.assertIn("DOCUMENTO", _extrair_docx(arquivo.getvalue()))
        with fitz.open() as pdf:
            pagina = pdf.new_page(width=420, height=130)
            pagina.insert_image(pagina.rect, stream=png)
            self.assertIn("DOCUMENTO", _ocr_pdf(pdf.tobytes()))
