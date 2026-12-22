"""Conversão em memória para DOCX e OCR."""

import os

# Limite antes da alocação dos pixels pelo decodificador.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "178956970")


def converter_para_png(dados: bytes) -> bytes:
    import cv2
    import numpy as np

    imagem = cv2.imdecode(np.frombuffer(dados, dtype=np.uint8), cv2.IMREAD_COLOR)
    if imagem is None:
        raise ValueError("Imagem inválida ou formato não suportado.")
    ok, png = cv2.imencode(".png", imagem)
    if not ok:
        raise ValueError("Não foi possível converter a imagem para PNG.")
    return png.tobytes()
