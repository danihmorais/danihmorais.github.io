from __future__ import annotations

import re
import unicodedata
import zipfile
from io import BytesIO
from pathlib import Path

from docx import Document

import config
from montador_variaveis import calcular_valor_estimado_decimal, formatar_moeda


def _normalizar_texto(valor) -> str:
    texto = unicodedata.normalize("NFKC", str(valor or "")).casefold()
    return re.sub(r"\s+", " ", texto).strip()


def _iterar_paragrafos(container):
    for paragrafo in getattr(container, "paragraphs", []):
        yield paragrafo
    for tabela in getattr(container, "tables", []):
        for linha in tabela.rows:
            for celula in linha.cells:
                yield from _iterar_paragrafos(celula)


def _extrair_texto_documento(conteudo: bytes) -> str:
    documento = Document(BytesIO(conteudo))
    partes = [paragrafo.text for paragrafo in _iterar_paragrafos(documento)]
    for secao in documento.sections:
        partes.extend(paragrafo.text for paragrafo in _iterar_paragrafos(secao.header))
        partes.extend(paragrafo.text for paragrafo in _iterar_paragrafos(secao.footer))
    return "\n".join(parte for parte in partes if parte)


def _tipo_documento(nome: str, texto: str = "") -> str | None:
    base = Path(nome).stem.casefold()
    correspondencias = {
        "DFD": r"(^|[^a-z])dfd([^a-z]|$)",
        "ETP": r"(^|[^a-z])etp([^a-z]|$)",
        "TR": r"(^|[^a-z])tr([^a-z]|$)",
    }
    for tipo, padrao in correspondencias.items():
        if re.search(padrao, base):
            return tipo

    inicio = unicodedata.normalize("NFKD", str(texto or "")[:5000])
    inicio = "".join(caractere for caractere in inicio if not unicodedata.combining(caractere)).casefold()
    inicio = re.sub(r"\s+", " ", inicio)
    titulos = (
        ("DFD", "documento de formalizacao da demanda"),
        ("ETP", "estudo tecnico preliminar"),
        ("TR", "termo de referencia"),
    )
    for tipo, titulo in titulos:
        if titulo in inicio:
            return tipo
    return None


def _contem(texto: str, valor: str) -> bool:
    esperado = _normalizar_texto(valor)
    atual = _normalizar_texto(texto)
    if not esperado:
        return True
    return esperado in atual


def verificar_documentos_gerados(
    caminho_zip: str | Path,
    dados_usuario: dict,
    avisos_densidade: list | None = None,
) -> dict:
    """
    Verifica integridade básica, marcadores pendentes e extensão total dos documentos.
    Métricas de densidade são alertas, não bloqueios automáticos de envio.
    """
    falhas = []
    avisos = []
    verificacoes = []
    documentos = {}

    try:
        with zipfile.ZipFile(caminho_zip, "r") as arquivo:
            nomes = [
                nome for nome in arquivo.namelist()
                if nome.casefold().endswith(".docx")
            ]
            for nome in nomes:
                tipo_nome = _tipo_documento(nome)
                try:
                    texto = _extrair_texto_documento(arquivo.read(nome))
                except Exception as exc:
                    if tipo_nome is not None:
                        falhas.append(
                            f"Não foi possível ler o documento {tipo_nome} ({Path(nome).name}): {type(exc).__name__}."
                        )
                    continue
                tipo = tipo_nome or _tipo_documento(nome, texto)
                if tipo is None:
                    continue
                if tipo in documentos:
                    falhas.append(f"Há mais de um arquivo identificado como {tipo} no ZIP.")
                    continue
                documentos[tipo] = texto
    except (OSError, zipfile.BadZipFile) as exc:
        return {
            "ok": False,
            "falhas": [f"O arquivo ZIP dos documentos não pôde ser validado: {type(exc).__name__}."],
            "avisos": [],
            "verificacoes": [],
        }

    for tipo in ("DFD", "ETP", "TR"):
        if tipo not in documentos:
            falhas.append(f"O documento {tipo} não foi localizado no arquivo gerado.")
        else:
            verificacoes.append(f"{tipo}: documento localizado e legível.")

    metas_palavras = {"DFD": 900, "ETP": 3_000, "TR": 3_000}
    for tipo, texto in documentos.items():
        marcadores_pendentes = sorted(set(re.findall(r"\\{\\{[^{}\\r\\n]{1,100}\\}\\}", texto)))
        if marcadores_pendentes:
            exemplos = ", ".join(marcadores_pendentes[:8])
            sufixo = " ..." if len(marcadores_pendentes) > 8 else ""
            avisos.append(f"{tipo}: há marcador(es) de modelo sem substituição: {exemplos}{sufixo}.")
        palavras = len(re.findall(r"\\b[\\wÀ-ÿ]+(?:[-'][\\wÀ-ÿ]+)*\\b", texto))
        minimo = metas_palavras.get(tipo)
        if minimo is not None:
            verificacoes.append(f"{tipo}: {palavras} palavras no documento (referência mínima: {minimo}).")
            if palavras < minimo:
                avisos.append(
                    f"{tipo}: extensão total abaixo da referência ({palavras} palavras; mínimo indicativo {minimo})."
                )

    for alerta in avisos_densidade or []:
        if not isinstance(alerta, dict):
            continue
        tipo = str(alerta.get("documento") or "Documento").strip().upper()
        campos = alerta.get("campos") if isinstance(alerta.get("campos"), dict) else {}
        detalhes = []
        for campo, dados in campos.items():
            motivos = dados.get("motivos", []) if isinstance(dados, dict) else []
            detalhes.append(f"{campo}: " + "; ".join(str(motivo) for motivo in motivos))
        if detalhes:
            tentativas = int(alerta.get("tentativas_expansao") or 0)
            avisos.append(
                f"{tipo}: campos abaixo das metas de densidade após {tentativas} tentativa(s) de expansão: "
                + " | ".join(detalhes)
            )

    try:
        estimativa = calcular_valor_estimado_decimal(dados_usuario)
    except (ArithmeticError, TypeError, ValueError):
        estimativa = None

    if estimativa is not None and estimativa > 0 and "ETP" in documentos:
        valor_formatado = formatar_moeda(estimativa)
        if _contem(documentos["ETP"], valor_formatado):
            verificacoes.append(f"ETP: valor estimado de {valor_formatado} localizado.")
        else:
            falhas.append(
                f"O ETP não contém o valor estimado calculado a partir dos itens ({valor_formatado})."
            )

    vigencia = str(dados_usuario.get("{{VIGENCIA}}") or "").strip()
    if vigencia and "TR" in documentos:
        if _contem(documentos["TR"], vigencia):
            verificacoes.append("TR: vigência informada no formulário localizada.")
        else:
            avisos.append("TR: não foi possível localizar literalmente a vigência informada no formulário.")

    prazo_refazimento = str(dados_usuario.get("{{PRAZO REFAZIMENTO}}") or "").strip()
    if prazo_refazimento and "TR" in documentos:
        if _contem(documentos["TR"], prazo_refazimento):
            verificacoes.append("TR: prazo de refazimento informado no formulário localizado.")
        else:
            avisos.append("TR: não foi possível localizar literalmente o prazo de refazimento informado no formulário.")

    execucao = str(dados_usuario.get("RAW_EXECUCAO") or dados_usuario.get("{{EXECUCAO}}") or "").strip()
    if execucao and "TR" in documentos:
        if _contem(documentos["TR"], execucao):
            verificacoes.append("TR: condições de execução do formulário localizadas.")
        else:
            avisos.append("TR: as condições de execução foram reformuladas ou não foram localizadas literalmente; confira a correspondência.")

    campos_locais = []
    for chave, valor in (dados_usuario or {}).items():
        chave_normalizada = str(chave).casefold()
        if not any(termo in chave_normalizada for termo in ("local", "endereco", "endereço", "entrega")):
            continue
        if not isinstance(valor, str):
            continue
        valor = valor.strip()
        if len(valor) >= 4 and valor not in campos_locais:
            campos_locais.append(valor)
    for local in campos_locais:
        if not any(_contem(texto, local) for texto in documentos.values()):
            avisos.append(f"Nenhum dos documentos contém literalmente o local informado no formulário ({local}).")

    secretarias = str(dados_usuario.get("{{SECRETARIAS}}") or "").strip()
    if secretarias:
        unidades = [unidade.strip() for unidade in re.split(r"[;,\n]+", secretarias) if unidade.strip()]
        for unidade in unidades:
            documentos_com_unidade = [
                tipo for tipo in ("DFD", "ETP", "TR")
                if tipo in documentos and _contem(documentos[tipo], unidade)
            ]
            if not documentos_com_unidade:
                avisos.append(
                    f"Nenhum dos documentos contém literalmente a unidade demandante informada ({unidade})."
                )

    municipio = str(getattr(config, "MUNICIPIO_NOME", "") or "").strip()
    for tipo in ("DFD", "ETP", "TR"):
        if municipio and tipo in documentos and not _contem(documentos[tipo], municipio):
            avisos.append(f"{tipo}: o nome do município ({municipio}) não foi localizado literalmente no texto.")

    return {
        "ok": not falhas,
        "falhas": falhas,
        "avisos": avisos,
        "verificacoes": verificacoes,
    }
