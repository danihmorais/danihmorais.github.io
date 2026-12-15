from __future__ import annotations

import sqlite3
import threading
import time

import json
import logging
import os
import re
import secrets
import shutil
import smtplib
import ssl
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path

import config
from cancelamento_ia import cancelar_chamadas_ativas
from montador_variaveis import amostra_exigida, calcular_valor_estimado_decimal, filtrar_chaves_docx, formatar_moeda, montar_variaveis_fixas, total_linha_item, valor_decimal, validar_consistencia_dados
from processador_docx import REMOVER_PARAGRAFO, extrair_placeholders_documento, modificar_documento

logger = logging.getLogger(__name__)

EMAIL_RE = re.compile(r"[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}", re.IGNORECASE)
PLACEHOLDER_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
_NUMERACAO_OBRIGACOES_RE = re.compile(
    r"^[ \t]*(?:(?:\*\*|__)?(?:\(\s*\d{1,3}\s*\)|\d{1,3}(?:\.\d{1,3})*[.)]|\d{1,3}\s*[-–—:]|"
    r"[IVXLCDM]{1,8}[.)]|[IVXLCDM]{1,8}\s*[-–—:]|"
    r"(?:item|obriga(?:ção|ções))\s+(?:n[ºo.]?\s*)?\d{1,3}[.)\-–—:]?)(?:\*\*|__)?)[ \t]+",
    re.IGNORECASE,
)
QUEUE_DIR = Path(os.getenv("LICITA_QUEUE_DIR", str(Path.home() / ".local" / "share" / "licita-ai" / "fila"))).expanduser()
POLL_INTERVAL_SECONDS = max(1, int(os.getenv("LICITA_QUEUE_POLL_SECONDS", "3")))
MAX_ATTEMPTS = max(1, int(os.getenv("LICITA_QUEUE_MAX_ATTEMPTS", "3")))
RETRY_BASE_SECONDS = max(1, int(os.getenv("LICITA_QUEUE_RETRY_BASE", "5")))
RETRY_MAX_SECONDS = max(RETRY_BASE_SECONDS, int(os.getenv("LICITA_QUEUE_RETRY_MAX", "300")))
SMTP_TIMEOUT_SECONDS = max(5, int(os.getenv("LICITA_SMTP_TIMEOUT", "30")))
SMTP_HOST = os.getenv("LICITA_SMTP_HOST", os.getenv("SMTP_HOST", "")).strip()
SMTP_PORT = int(os.getenv("LICITA_SMTP_PORT", os.getenv("SMTP_PORT", "587")))
SMTP_USERNAME = os.getenv("LICITA_SMTP_USERNAME", os.getenv("SMTP_USERNAME", "")).strip()
SMTP_PASSWORD = os.getenv("LICITA_SMTP_PASSWORD", os.getenv("SMTP_PASSWORD", ""))
SMTP_SECURITY = os.getenv("LICITA_SMTP_SECURITY", os.getenv("SMTP_SECURITY", "starttls")).strip().lower()
SMTP_FROM = os.getenv("LICITA_SMTP_FROM", os.getenv("SMTP_FROM", SMTP_USERNAME)).strip()



def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _segundos_entre(inicio, fim) -> int | None:
    try:
        a = datetime.fromisoformat(str(inicio).strip().replace("Z", "+00:00"))
        b = datetime.fromisoformat(str(fim).strip().replace("Z", "+00:00"))
        if a.tzinfo is None:
            a = a.replace(tzinfo=timezone.utc)
        if b.tzinfo is None:
            b = b.replace(tzinfo=timezone.utc)
        return max(0, int((b - a).total_seconds()))
    except (TypeError, ValueError):
        return None


def _iniciar_etapa(job: dict, etapa: str) -> None:
    inicio = _utc_now()
    historico = job.setdefault("stage_history", [])
    if not isinstance(historico, list):
        historico = []
        job["stage_history"] = historico
    historico.append({"stage": etapa, "started_at": inicio, "status": "processing"})
    job.pop("failed_stage", None)
    job["current_stage"] = etapa
    job["current_stage_started_at"] = inicio


def _finalizar_etapa(job: dict, etapa: str, status: str, erro: str | None = None) -> None:
    historico = job.get("stage_history")
    if not isinstance(historico, list):
        return
    fim = _utc_now()
    for item in reversed(historico):
        if not isinstance(item, dict) or str(item.get("stage", "")).upper() != str(etapa).upper():
            continue
        if item.get("status") != "processing" or item.get("ended_at"):
            continue
        item["ended_at"] = fim
        item["duration_seconds"] = _segundos_entre(item.get("started_at"), fim) or 0
        item["status"] = status
        if erro:
            item["error"] = str(erro)[:2500]
        return


def _finalizar_tentativa(job: dict, status: str, erro: str | None = None) -> None:
    historico = job.get("attempt_history")
    if not isinstance(historico, list):
        return
    fim = _utc_now()
    for item in reversed(historico):
        if not isinstance(item, dict) or item.get("status") != "processing" or item.get("ended_at"):
            continue
        item["ended_at"] = fim
        item["duration_seconds"] = _segundos_entre(item.get("started_at"), fim) or 0
        item["status"] = status
        if erro:
            item["error"] = str(erro)[:2500]
        return


def _ensure_queue_dir() -> None:
    QUEUE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(QUEUE_DIR, 0o700)
    except OSError:
        pass


def _write_json_arquivo(path: Path, payload: dict) -> None:
    _ensure_queue_dir()
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(QUEUE_DIR), text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def _job_path(job_id: str, suffix: str = "") -> Path:
    return QUEUE_DIR / f"{job_id}{suffix}.json"


def _artifact_path(job_id: str) -> Path:
    return QUEUE_DIR / f"{job_id}.artifact.zip"


def _find_job_path(job_id: str) -> Path | None:
    for suffix in ("", ".queued", ".processing", ".review", ".done", ".failed", ".cancelled"):
        path = _job_path(job_id, suffix)
        if path.is_file():
            return path
    return None


def _valor_vazio(valor) -> bool:
    if valor is None:
        return True
    texto_lower = str(valor).strip().lower()
    return not texto_lower or texto_lower in [
        "não informado", "nã£o informado", "n?o informado",
        "nao informado", "[não informado]", "[nao informado]", "[n?o informado]"
    ]


def _formata_moeda(v) -> str:
    return formatar_moeda(v)


_QUEBRA_ESCAPADA_RE = re.compile(r"(?<!\\)\\r\\n|(?<!\\)\\n")


def _normalizar_quebras_escapadas(texto: str) -> str:
    """
    Converte escapes literais \\n / \\r\\n (IA que duplica o escape) em quebras reais. Uma barra
    invertida sozinha antes de "r" não é tratada: "\\rua" e "\\relatório" são texto, não quebra.
    """
    return _QUEBRA_ESCAPADA_RE.sub("\n", texto)


def _remover_barras_finais_paragrafos(texto: str) -> str:
    """Remove barras ("/" ou "\\") soltas no fim das linhas, preservando URLs terminadas em barra.

    A barra invertida sobra quando a IA duplica o escape da quebra de linha (o "\\" fica antes da
    quebra real) e aparece como lixo no fim do parágrafo.
    """
    linhas = []
    for linha in texto.splitlines(keepends=True):
        if linha.endswith("\r\n"):
            conteudo, quebra = linha[:-2], "\r\n"
        elif linha.endswith(("\n", "\r")):
            conteudo, quebra = linha[:-1], linha[-1]
        else:
            conteudo, quebra = linha, ""

        conteudo = conteudo.rstrip(" \t")
        while True:
            if conteudo.endswith("\\"):
                conteudo = conteudo[:-1].rstrip(" \t")
            elif conteudo.endswith("/") and not re.search(
                r"(?i)(?:\b(?:https?|ftp)://|\bwww\.)\S+/$", conteudo
            ):
                conteudo = conteudo[:-1].rstrip(" \t")
            else:
                break
        linhas.append(conteudo + quebra)
    return "".join(linhas)


def _normalizar_texto_gerado(texto: str) -> str:
    """Normaliza quebras escapadas e remove separadores '/' espúrios no fim dos parágrafos."""
    return _remover_barras_finais_paragrafos(_normalizar_quebras_escapadas(texto))


DOCUMENTO_ADICIONAL_INICIAL = 11
MARCADOR_NEGRITO_ABRE = "[[LICITA_BOLD]]"
MARCADOR_NEGRITO_FECHA = "[[/LICITA_BOLD]]"


def _extrair_nomes_documentos_adicionais(valor) -> list[str]:
    def sem_documentos(texto: str) -> bool:
        normalizado = re.sub(r"\s+", " ", texto).strip().casefold()
        return bool(re.fullmatch(
            r"(?:(?:a|esta)\s+contrata[cç][aã]o\s+)?"
            r"(?:n[aã]o\s+(?:h[aá]|existem|existe|foi|foram(?:\s+identificad[oa]s?)?|se\s+(?:exige|exigem|identifica|identificam))|"
            r"nenhum(?:a)?|sem)\s+(?:h[aá]\s+)?"
            r"(?:documentos?|exig[eê]ncias?|documenta[cç][aã]o)\s+"
            r"(?:adicional|adicionais|complementar|complementares)"
            r"(?:\s+(?:para|nesta)\s+(?:(?:a|esta)\s+)?contrata[cç][aã]o)?[.!;]*",
            normalizado,
        ))

    nomes = []
    vistos = set()

    if isinstance(valor, list):
        entradas = [
            str(item.get("nome") or "").strip()
            for item in valor
            if isinstance(item, dict)
        ]
    else:
        texto = _normalizar_texto_gerado(valor) if isinstance(valor, str) else ""
        texto = texto.strip()
        if not texto or sem_documentos(texto):
            return []
        entradas = re.split(r"\r?\n+", texto)

    for linha in entradas:
        nome = linha.strip()
        if not nome or sem_documentos(nome) or re.fullmatch(r"(?i)documentos?\s+adicionais?\s*:?", nome):
            continue

        nome = re.split(
            r"(?i)\s*(?:—|–|-)?\s*(?:justificativa|fundamenta[cç][aã]o)\s*:\s*",
            nome,
            maxsplit=1,
        )[0]
        nome = re.sub(r"^\s*(?:[-*•▪]\s*|\d{1,3}\s*[.)\-–—:]\s*)", "", nome)
        nome = re.sub(
            r"^\s*\(?\s*documento\s*(?:n[ºo.]?\s*)?(?:\d{1,3}|xx)\s*\)?\s*(?:[-–—:.)]\s*)?",
            "",
            nome,
            flags=re.IGNORECASE,
        )
        nome = nome.strip(" \t-*•▪;–—")
        nome = re.sub(r"^\*{1,2}|\*{1,2}$", "", nome).strip()
        chave = re.sub(r"\s+", " ", nome).casefold()
        if nome and chave not in vistos:
            vistos.add(chave)
            nomes.append(nome)

    return nomes



def _remover_numeracao_obrigacoes_contratada(texto: str) -> str:
    if not isinstance(texto, str):
        return texto
    linhas = texto.splitlines()
    return "\n".join(
        _NUMERACAO_OBRIGACOES_RE.sub("", linha, count=1)
        for linha in linhas
    )


def _formatar_documentos_adicionais(valor) -> tuple[str | None, int]:
    nomes = _extrair_nomes_documentos_adicionais(valor)
    if not nomes:
        return None, DOCUMENTO_ADICIONAL_INICIAL

    linhas = []
    for indice, nome in enumerate(nomes):
        numero = DOCUMENTO_ADICIONAL_INICIAL + indice
        trecho_negrito = f"{MARCADOR_NEGRITO_ABRE}Documento {numero}{MARCADOR_NEGRITO_FECHA}"
        linhas.append(f"({trecho_negrito}) {nome}")

    return "\n".join(linhas), DOCUMENTO_ADICIONAL_INICIAL + len(nomes)


def _canonical_placeholder(chave: str) -> str:
    nome = chave.strip().strip("{}").strip()
    return f"{{{{{nome}}}}}"


def _resolver_placeholders(modificacoes: dict, chaves_protegidas: set[str] | None = None) -> None:
    protegidas = {
        _canonical_placeholder(chave)
        for chave in (chaves_protegidas or set())
        if isinstance(chave, str)
    }
    valores = {
        _canonical_placeholder(chave): valor
        for chave, valor in modificacoes.items()
        if isinstance(chave, str)
    }

    def resolver_texto(texto: str, pilha: frozenset[str]) -> str:
        def substituir(match: re.Match[str]) -> str:
            chave = _canonical_placeholder(match.group(1))
            if chave not in valores or chave in pilha or chave in protegidas:
                return match.group(0)
            valor = valores[chave]
            if not isinstance(valor, str):
                return match.group(0)
            return resolver_texto(valor, pilha | {chave})
        return PLACEHOLDER_RE.sub(substituir, texto)

    for chave, valor in list(valores.items()):
        if chave in protegidas:
            continue
        if isinstance(valor, str):
            valores[chave] = resolver_texto(valor, frozenset({chave}))
    for chave, valor in valores.items():
        modificacoes[chave] = valor


def _retry_delay_seconds(attempts: int) -> int:
    tentativa = max(1, int(attempts))
    return min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** (tentativa - 1)))


def _retry_is_ready(job: dict) -> bool:
    retry_at = job.get("retry_at")
    if not retry_at:
        return True
    try:
        texto = str(retry_at).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(texto).astimezone(timezone.utc) <= datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return True


def _avisar_placeholders_residuais(caminho: Path, session_id: str, nome_modelo: str) -> None:
    """Registra no log placeholders que continuaram no documento (diagnóstico; nunca interrompe a geração)."""
    try:
        residuais = sorted(
            extrair_placeholders_documento(str(caminho))
            - getattr(config, "PLACEHOLDERS_PREENCHIMENTO_MANUAL", set())
        )
    except Exception:
        logger.debug("Não foi possível verificar placeholders residuais de %s", nome_modelo, exc_info=True)
        return
    if residuais:
        logger.warning(
            "Solicitação %s: %s foi gerado com placeholders sem valor: %s",
            session_id, nome_modelo, ", ".join(residuais),
        )


def gerar_zip(dados_usuario: dict, dados_ia: dict, session_id: str) -> tuple[Path, str]:
    temp_dir = Path(tempfile.mkdtemp(prefix=f"fase_prep_{session_id}_"))
    try:
        modificacoes = filtrar_chaves_docx(montar_variaveis_fixas(dados_usuario))
        chaves_ia = set()
        pagamento_tipo = str(dados_usuario.get("PAGAMENTO_TIPO", "")).strip().upper()
        for chave, valor in dados_ia.items():
            chave_docx = chave if chave.startswith("{{") and chave.endswith("}}") else f"{{{{{chave}}}}}"
            if chave_docx in {"{{PRAZO REFAZIMENTO}}", "{{VALOR_ESTIMADO_APROXIMADO}}", "{{VALOR_ESTIMATIVO_APROXIMADO}}"}:
                continue
            if chave_docx == "{{PAGAMENTO}}" and pagamento_tipo != "POR_ETAPAS":
                continue
            if chave_docx == "{{AMOSTRA_TR}}" and not amostra_exigida(dados_usuario):
                # Sem amostra o item do TR é o texto fixo do montador; a IA não o reescreve.
                continue
            chaves_ia.add(chave_docx)
            modificacoes[chave_docx] = (
                _normalizar_texto_gerado(valor)
                if isinstance(valor, str) and not valor.startswith("__TABLE__")
                else valor
            )

        requisitos_tr = modificacoes.get("{{REQUISITOS_TR}}", "")
        requisitos_tr_formatados, proximo_documento = _formatar_documentos_adicionais(requisitos_tr)
        modificacoes["{{REQUISITOS_TR}}"] = (
            requisitos_tr_formatados if requisitos_tr_formatados is not None else REMOVER_PARAGRAFO
        )
        modificacoes["{{XX}}"] = (
            f"{MARCADOR_NEGRITO_ABRE}{proximo_documento}{MARCADOR_NEGRITO_FECHA}"
        )

        for chave1, chave2 in config.ALIASES:
            val1, val2 = modificacoes.get(chave1), modificacoes.get(chave2)
            vazio1, vazio2 = _valor_vazio(val1), _valor_vazio(val2)
            if not vazio1 and vazio2:
                modificacoes[chave2] = val1
            elif not vazio2 and vazio1:
                modificacoes[chave1] = val2

        for chave_obrigacoes in ("{{OBRIGACOES_CONTRATADA}}", "{{OBRIG_CONTRATADA}}"):
            valor_obrigacoes = modificacoes.get(chave_obrigacoes)
            if isinstance(valor_obrigacoes, str):
                modificacoes[chave_obrigacoes] = _remover_numeracao_obrigacoes_contratada(
                    valor_obrigacoes
                )

        if _valor_vazio(modificacoes.get("{{MES_INICIO}}")):
            modificacoes["{{MES_INICIO}}"] = [
                "janeiro", "fevereiro", "março", "abril", "maio", "junho",
                "julho", "agosto", "setembro", "outubro", "novembro", "dezembro"
            ][datetime.now().month - 1]

        _resolver_placeholders(modificacoes, chaves_protegidas=chaves_ia)

        itens_json = modificacoes.get("{{ITENS}}")
        if not _valor_vazio(itens_json):
            itens_str = str(itens_json)
            if itens_str.startswith("__TABLE__"):
                itens_str = itens_str.replace("__TABLE__", "", 1)
            try:
                itens = json.loads(itens_str) if isinstance(itens_str, str) else itens_json
                itens_formatados = []
                itens_sem_valor = []
                for item in itens:
                    valor_unit = valor_decimal(item.get("valor", 0))
                    total = total_linha_item(item)
                    itens_formatados.append({"Item": item.get("numero", ""), "Descrição": item.get("descricao", ""), "UN": item.get("un", ""), "Qtd": item.get("qtd", ""), "Vlr Unit.": _formata_moeda(valor_unit), "Total": _formata_moeda(total)})
                    itens_sem_valor.append({"Item": item.get("numero", ""), "Descrição": item.get("descricao", ""), "UN": item.get("un", ""), "Qtd": item.get("qtd", "")})
                modificacoes["{{ITENS}}"] = f"__TABLE__{json.dumps(itens_formatados, ensure_ascii=False)}"
                modificacoes["{{ITENS_SEMVALOR}}"] = f"__TABLE__{json.dumps(itens_sem_valor, ensure_ascii=False)}"
            except Exception:
                if not str(itens_json).startswith("__TABLE__"):
                    modificacoes["{{ITENS}}"] = f"__TABLE__{str(itens_json)}"

        origem_pesquisa_precos = str(dados_usuario.get("PESQUISA_PRECOS_ORIGEM") or "PNCP").strip().upper()
        if origem_pesquisa_precos not in {"PNCP", "FORNECEDORES"}:
            raise ValueError("A origem da pesquisa de preços deve ser PNCP ou FORNECEDORES.")
        total_itens_precos = calcular_valor_estimado_decimal(dados_usuario)
        valor_estimado_previo = (
            valor_decimal(dados_usuario.get("VALOR_ESTIMATIVO_PREVIO"))
            if origem_pesquisa_precos == "FORNECEDORES"
            else total_itens_precos
        )
        if origem_pesquisa_precos == "FORNECEDORES" and valor_estimado_previo <= 0:
            raise ValueError("A cotação com fornecedores exige valor global estimado prévio maior que zero.")

        arquivos_base = list(config.BASE_FILES)
        arquivos_gerados = []
        for arq in arquivos_base:
            cam_origem = os.path.join(config.PASTA_MODELOS, arq)
            cam_destino = temp_dir / f"Pronto_{arq}"
            if os.path.exists(cam_origem):
                modificacoes_documento = dict(modificacoes)
                nome_modelo = Path(arq).stem.strip().casefold()
                eh_dfd = nome_modelo.startswith("dfd")
                eh_etp = nome_modelo.startswith("etp")
                eh_tr = nome_modelo.startswith("tr")

                campos_justificativa_etp = {
                    "{{JUSTIFICATIVA_CRITERIOS}}": "{{CRITERIOS}}",
                    "{{JUSTIFICATIVA_MODALIDADE}}": "{{MODALIDADE}}",
                }
                for campo_ia, placeholder_modelo in campos_justificativa_etp.items():
                    justificativa = modificacoes_documento.pop(campo_ia, None)
                    if (eh_etp or eh_tr) and not _valor_vazio(justificativa):
                        modificacoes_documento[placeholder_modelo] = justificativa

                total_itens = calcular_valor_estimado_decimal(dados_usuario)
                valor_estimado_global = (
                    formatar_moeda(total_itens)
                    if total_itens > 0
                    else None
                )
                if not _valor_vazio(valor_estimado_global):
                    modificacoes_documento["{{VALOR_ESTIMADO}}"] = valor_estimado_global
                    modificacoes_documento["{{VALOR_ESTIMADO_APROXIMADO}}"] = valor_estimado_global
                    modificacoes_documento["{{VALOR_ESTIMATIVO_APROXIMADO}}"] = valor_estimado_global

                if eh_etp:
                    valor_aproximado_etp = formatar_moeda(valor_estimado_previo)
                    modificacoes_documento["{{VALOR_ESTIMADO}}"] = valor_aproximado_etp
                    modificacoes_documento["{{VALOR_ESTIMADO_APROXIMADO}}"] = valor_aproximado_etp
                    modificacoes_documento["{{VALOR_ESTIMATIVO_APROXIMADO}}"] = valor_aproximado_etp

                    if origem_pesquisa_precos == "PNCP":
                        modificacoes_documento["{{JUSTIFICATIVA_ESTIMATIVA}}"] = ""
                        modificacoes_documento["{{JUSTIFICATIVA_ESTIMATIVA_VALOR}}"] = ""
                    else:
                        justificativa_ia = modificacoes_documento.get("{{JUSTIFICATIVA_ESTIMATIVA}}")
                        modificacoes_documento["{{JUSTIFICATIVA_ESTIMATIVA_VALOR}}"] = (
                            justificativa_ia if isinstance(justificativa_ia, str) else ""
                        )
                        tabela_sem_valor = modificacoes_documento.get("{{ITENS_SEMVALOR}}")
                        if not _valor_vazio(tabela_sem_valor):
                            modificacoes_documento["{{ITENS}}"] = tabela_sem_valor

                if eh_dfd or eh_etp:
                    # Centraliza a tabela e justifica o conteúdo de todas as células.
                    for chave_tabela in ("{{ITENS}}", "{{ITENS_SEMVALOR}}"):
                        tabela = modificacoes_documento.get(chave_tabela)
                        if isinstance(tabela, str) and tabela.startswith("__TABLE__"):
                            modificacoes_documento[chave_tabela] = (
                                "__TABLE_CENTER_JUSTIFY__" + tabela[len("__TABLE__"):]
                            )

                modificar_documento(cam_origem, str(cam_destino), modificacoes_documento)
                arquivos_gerados.append(cam_destino)
                _avisar_placeholders_residuais(cam_destino, session_id, arq)

        if not arquivos_gerados:
            raise RuntimeError("Nenhum documento base encontrado para o fluxo selecionado.")

        nome_fluxo = "FasePreparatoria"
        zip_filename = f"{nome_fluxo}_{session_id[:6]}.zip"
        caminho_zip = temp_dir / zip_filename
        with zipfile.ZipFile(caminho_zip, "w", zipfile.ZIP_DEFLATED) as zipf:
            for arq in arquivos_gerados:
                zipf.write(arq, arq.name)
        return caminho_zip, zip_filename
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise


def _smtp_client():
    if not SMTP_HOST or not SMTP_USERNAME or not SMTP_PASSWORD:
        raise RuntimeError("SMTP do Licita.AI não está configurado. Defina LICITA_SMTP_HOST, LICITA_SMTP_USERNAME e LICITA_SMTP_PASSWORD.")
    if SMTP_SECURITY == "ssl":
        return smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS, context=ssl.create_default_context())
    client = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=SMTP_TIMEOUT_SECONDS)
    client.ehlo()
    if SMTP_SECURITY == "starttls":
        client.starttls(context=ssl.create_default_context())
        client.ehlo()
    elif SMTP_SECURITY != "none":
        client.quit()
        raise RuntimeError(f"Segurança SMTP inválida: {SMTP_SECURITY}")
    return client


def _enviar_email(
    recipient: str,
    zip_path: Path,
    filename: str,
    job_id: str,
    auditoria_marcas: list[dict] | None = None,
    verificacao_documental: dict | None = None,
) -> None:
    corpo = (
        "Prezados,\n\nA solicitação realizada pelo Licita.AI foi processada com sucesso.\n\n"
        f"Identificador da solicitação: {job_id}\n"
        "Os documentos da fase preparatória seguem anexados neste e-mail.\n"
    )
    alteracoes = [
        item for item in (auditoria_marcas or [])
        if isinstance(item, dict) and item.get("alterado")
    ]
    if auditoria_marcas is not None:
        corpo += "\nAUDITORIA DE MARCAS — CONFIRA AS ALTERAÇÕES:\n"
        if not alteracoes:
            corpo += "Nenhuma marca foi removida das descrições dos itens.\n"
        else:
            for item in alteracoes[:100]:
                numero = str(item.get("numero") or "?")[:30]
                original = str(item.get("nome_original") or "")[:400]
                revisado = str(item.get("nome_revisado") or "")[:400]
                marca = str(item.get("marca_identificada") or "")[:120]
                motivo = str(item.get("motivo") or "")[:250]
                corpo += (
                    f"- Item {numero}: {original} -> {revisado}\n"
                    f"  Marca removida: {marca}. Motivo: {motivo}\n"
                )
            if len(alteracoes) > 100:
                corpo += f"- Mais {len(alteracoes) - 100} alteração(ões) registradas no histórico do pedido.\n"
        corpo += (
            "As alterações foram limitadas à remoção das marcas explicitamente identificadas. "
            "Confira as descrições antes de utilizar os documentos.\n"
        )
    if verificacao_documental is not None:
        verificacoes = verificacao_documental.get("verificacoes") or []
        avisos = verificacao_documental.get("avisos") or []
        corpo += "\nVERIFICAÇÃO AUTOMÁTICA DOS DOCUMENTOS:\n"
        if verificacoes:
            corpo += "".join(f"- {str(item)[:400]}\n" for item in verificacoes[:30])
        if avisos:
            corpo += "".join(f"ALERTA: {str(item)[:400]}\n" for item in avisos[:30])
        if not avisos:
            corpo += "Não foram identificadas divergências textuais adicionais nos campos verificados.\n"
        corpo += "A verificação automática não substitui a conferência jurídica e administrativa antes do uso.\n"
    corpo += "\nAtenciosamente,\nLICITA.AI"
    message = EmailMessage()
    message["From"] = SMTP_FROM or SMTP_USERNAME
    message["To"] = recipient
    message["Bcc"] = SMTP_FROM or SMTP_USERNAME
    message["Subject"] = "Licita.AI - Fase Preparatória"
    message.set_content(corpo)
    with zip_path.open("rb") as handle:
        message.add_attachment(handle.read(), maintype="application", subtype="zip", filename=filename)
    with _smtp_client() as client:
        client.login(SMTP_USERNAME, SMTP_PASSWORD)
        client.send_message(message)



def _enviar_email_alerta_falha(job: dict, erro: str) -> None:
    """Avisa Licitações quando uma solicitação esgota as tentativas de processamento."""
    destinatario_alerta = SMTP_FROM or SMTP_USERNAME
    if not EMAIL_RE.fullmatch(destinatario_alerta):
        raise RuntimeError("SMTP_FROM ou SMTP_USERNAME deve conter um e-mail válido para enviar o alerta de falha.")

    job_id = str(job.get("job_id") or "não informado")
    etapa = str(job.get("current_stage") or "PROCESSAMENTO").strip()
    tipo_falha = (
        "envio do e-mail ao destinatário"
        if etapa.upper() == "ENVIO_EMAIL"
        else "geração/processamento dos documentos"
    )
    dados_usuario = job.get("dados_usuario")
    if not isinstance(dados_usuario, dict):
        dados_usuario = job.get("pipeline_dados_usuario")
    if not isinstance(dados_usuario, dict):
        dados_usuario = {}
    objeto = str(dados_usuario.get("{{OBJETO}}") or dados_usuario.get("OBJETO") or "Não informado").strip()
    objeto = objeto[:500]
    destinatario = str(job.get("email") or "Não informado")
    erro_resumido = str(erro or "Erro não informado").strip()[:2500]
    tentativas = int(job.get("attempts", 0) or 0)

    message = EmailMessage()
    message["From"] = SMTP_FROM or SMTP_USERNAME
    message["To"] = destinatario_alerta
    message["Subject"] = f"LICITA.AI — Falha na solicitação {job_id[:8]}"
    message.set_content(
        "O LICITA.AI não conseguiu concluir uma solicitação após esgotar as tentativas automáticas.\n\n"
        f"Identificador: {job_id}\n"
        f"Etapa: {etapa}\n"
        f"Ocorrência: {tipo_falha}\n"
        f"Destinatário pretendido: {destinatario}\n"
        f"Objeto: {objeto}\n"
        f"Tentativas realizadas: {tentativas}\n"
        f"Data/hora (UTC): {_utc_now()}\n\n"
        f"Erro registrado:\n{erro_resumido}\n\n"
        "A solicitação foi marcada como falha na fila. Verifique o erro e, após corrigir a causa, "
        "oriente o usuário a realizar uma nova solicitação.\n\n"
        "Mensagem automática do LICITA.AI."
    )
    with _smtp_client() as client:
        client.login(SMTP_USERNAME, SMTP_PASSWORD)
        client.send_message(message)


def enqueue_job(
    email: str,
    dados_usuario: dict,
    dados_ia: dict,
    instrucoes: str = "",
    retry_of: str | None = None,
    retry_mode: str | None = None,
    dados_usuario_processados: dict | None = None,
    request_id: str | None = None,
    job_id: str | None = None,
) -> dict:
    email = email.strip()
    if not EMAIL_RE.fullmatch(email):
        raise ValueError("Informe um e-mail válido para receber os documentos.")
    validar_consistencia_dados(dados_usuario)
    _ensure_queue_dir()
    job_id = str(job_id or uuid.uuid4().hex).lower()
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise ValueError("Identificador interno da solicitação inválido.")
    if any(candidato.exists() for candidato in (
        _job_path(job_id),
        _job_path(job_id, ".queued"),
        _job_path(job_id, ".processing"),
        _job_path(job_id, ".review"),
        _job_path(job_id, ".done"),
        _job_path(job_id, ".failed"),
        _job_path(job_id, ".cancelled"),
    )):
        raise ValueError("Já existe uma solicitação com este identificador.")
    status_token = secrets.token_urlsafe(32)
    job = {
        "request_id": request_id,
        "version": 3, "job_id": job_id, "status": "queued", "created_at": _utc_now(), "attempts": 0, "email": email, "status_token": status_token, "instrucoes": instrucoes.strip(), "dados_usuario": dados_usuario, "dados_ia": dados_ia}
    if retry_of:
        job["retry_of"] = retry_of
    if retry_mode:
        job["retry_mode"] = retry_mode
    if isinstance(dados_usuario_processados, dict):
        job["dados_usuario_processados"] = dados_usuario_processados
    _write_json(_job_path(job_id), job)
    return {"job_id": job_id, "status": "queued", "email": email, "status_token": status_token, "message": "Solicitação registrada na fila. O processamento da IA e o envio por e-mail ocorrerão em segundo plano."}


def cancel_job(job_id: str, origem: str) -> str:
    """Cancela um trabalho pendente ou sinaliza interrupção entre etapas."""
    if not re.fullmatch(r"[0-9a-f]{32}", str(job_id or ""), re.IGNORECASE):
        raise ValueError("Solicitação inválida.")
    _ensure_queue_dir()
    queued_path = _job_path(job_id)
    cancelled_path = _job_path(job_id, ".cancelled")
    try:
        # A troca atômica resolve a corrida com o worker: se ele já reivindicou,
        # os.path.replace falha e a rotina verifica o arquivo .processing.
        os.replace(queued_path, cancelled_path)
    except FileNotFoundError:
        processing_path = _job_path(job_id, ".processing")
        if not processing_path.is_file():
            raise ValueError("Só é possível cancelar pedidos na fila ou em processamento.")
        marker = QUEUE_DIR / f"{job_id}.cancel"
        try:
            with marker.open("x", encoding="utf-8") as handle:
                json.dump({"requested_at": _utc_now(), "requested_by": origem}, handle)
        except FileExistsError:
            pass

        cancelar_chamadas_ativas(job_id)

        # Se o worker caiu ou ficou abandonado, não deixe o pedido eternamente em
        # "cancelling". O marcador permanece para que um worker ainda vivo também
        # pare antes de gerar/enviar os documentos.
        try:
            job_em_execucao = json.loads(processing_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            job_em_execucao = {}
        marco = (
            job_em_execucao.get("current_stage_started_at")
            or job_em_execucao.get("last_attempt_started_at")
            or job_em_execucao.get("started_at")
        )
        idade_segundos = 0
        try:
            data_marco = datetime.fromisoformat(str(marco).strip().replace("Z", "+00:00"))
            if data_marco.tzinfo is None:
                data_marco = data_marco.replace(tzinfo=timezone.utc)
            idade_segundos = max(0, int((datetime.now(timezone.utc) - data_marco.astimezone(timezone.utc)).total_seconds()))
        except (TypeError, ValueError):
            pass
        limite_abandono = max(60, int(os.getenv("LICITA_QUEUE_STALE_CANCEL_SECONDS", "900")))
        if idade_segundos >= limite_abandono:
            try:
                os.replace(processing_path, cancelled_path)
            except FileNotFoundError:
                # O worker terminou entre a leitura e a troca atômica.
                raise ValueError("O pedido terminou antes de o cancelamento ser aplicado.")
            job_em_execucao.update({
                "status": "cancelled",
                "cancel_requested": True,
                "cancelled_at": _utc_now(),
                "cancelled_by": origem,
            })
            job_em_execucao.pop("retry_at", None)
            _write_json(cancelled_path, job_em_execucao)
            _artifact_path(job_id).unlink(missing_ok=True)
            # Não removemos o marcador aqui: caso a chamada de IA ainda esteja viva,
            # ela o encontrará ao retornar e interromperá o restante do pipeline.
            return "cancelled"
        return "cancelling"

    try:
        job = json.loads(cancelled_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("Não foi possível ler a solicitação retirada da fila.") from exc
    job.update({"status": "cancelled", "cancel_requested": True, "cancelled_at": _utc_now(), "cancelled_by": origem})
    job.pop("retry_at", None)
    _write_json(cancelled_path, job)
    return "cancelled"


def _get_job_arquivo(job_id: str) -> dict | None:
    if not re.fullmatch(r"[0-9a-f]{32}", job_id, re.IGNORECASE):
        return None
    path = _find_job_path(job_id)
    if path is None:
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"job_id": job_id, "status": "unavailable"}


def _claim_next_job() -> tuple[Path, dict] | None:
    _ensure_queue_dir()
    pending = sorted(QUEUE_DIR.glob("[0-9a-f]*.json"), key=lambda path: path.stat().st_mtime)
    for path in pending:
        if path.name.endswith((".processing.json", ".review.json", ".done.json", ".failed.json", ".cancelled.json")):
            continue
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
            if not _retry_is_ready(job):
                continue
            job_id = job.get("job_id")
            if not isinstance(job_id, str) or not re.fullmatch(r"[0-9a-f]{32}", job_id, re.IGNORECASE):
                continue
            processing_path = _job_path(job_id, ".processing")
            try:
                os.replace(path, processing_path)
            except FileNotFoundError:
                continue
            job["status"] = "processing"
            agora = _utc_now()
            job.setdefault("started_at", agora)
            job["last_attempt_started_at"] = agora
            job["attempts"] = int(job.get("attempts", 0)) + 1
            tentativas = job.setdefault("attempt_history", [])
            if not isinstance(tentativas, list):
                tentativas = []
                job["attempt_history"] = tentativas
            tentativas.append({"attempt": job["attempts"], "started_at": agora, "status": "processing"})
            job.pop("retry_at", None)
            _write_json(processing_path, job)
            return processing_path, job
        except (OSError, json.JSONDecodeError, ValueError):
            continue
    return None

_SQLITE_FILA_LOCK = threading.RLock()
_SQLITE_FILA_INICIALIZADO = False
_SQLITE_FILA_EXTENSOES = (".queued", ".processing", ".review", ".done", ".failed", ".cancelled")


def _sqlite_fila_caminho() -> Path:
    diretorio = Path(_job_path("0" * 32, ".queued")).parent
    diretorio.mkdir(parents=True, exist_ok=True)
    return diretorio / "queue.sqlite3"


def _sqlite_fila_conectar():
    conexao = sqlite3.connect(_sqlite_fila_caminho(), timeout=30)
    conexao.row_factory = sqlite3.Row
    conexao.execute("PRAGMA journal_mode=WAL")
    conexao.execute("PRAGMA synchronous=NORMAL")
    conexao.execute("PRAGMA busy_timeout=30000")
    conexao.execute("PRAGMA secure_delete=ON")
    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS queue_jobs (
            job_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            file_path TEXT NOT NULL DEFAULT '',
            payload TEXT NOT NULL,
            summary_payload TEXT NOT NULL DEFAULT '{}',
            search_text TEXT NOT NULL DEFAULT '',
            email TEXT NOT NULL DEFAULT '',
            objeto TEXT NOT NULL DEFAULT '',
            current_stage TEXT NOT NULL DEFAULT ''
        )
        """
    )
    colunas = {str(linha["name"]) for linha in conexao.execute("PRAGMA table_info(queue_jobs)")}
    for nome, definicao in (
        ("summary_payload", "TEXT NOT NULL DEFAULT '{}'"),
        ("search_text", "TEXT NOT NULL DEFAULT ''"),
        ("email", "TEXT NOT NULL DEFAULT ''"),
        ("objeto", "TEXT NOT NULL DEFAULT ''"),
        ("current_stage", "TEXT NOT NULL DEFAULT ''"),
    ):
        if nome not in colunas:
            conexao.execute(f"ALTER TABLE queue_jobs ADD COLUMN {nome} {definicao}")
    conexao.execute("CREATE INDEX IF NOT EXISTS idx_queue_jobs_status_created ON queue_jobs(status, created_at DESC, job_id)")
    conexao.execute("CREATE INDEX IF NOT EXISTS idx_queue_jobs_updated ON queue_jobs(updated_at DESC)")
    conexao.execute("CREATE INDEX IF NOT EXISTS idx_queue_jobs_email ON queue_jobs(email)")
    conexao.execute("CREATE INDEX IF NOT EXISTS idx_queue_jobs_objeto ON queue_jobs(objeto)")
    conexao.execute(
        """
        CREATE TABLE IF NOT EXISTS queue_retry_requests (
            source_job_id TEXT PRIMARY KEY,
            reserved_until REAL NOT NULL,
            retry_job_id TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL
        )
        """
    )
    return conexao


def _resumo_sqlite_job(job: dict) -> tuple[str, str, str, str, str]:
    dados = job.get("dados_usuario") if isinstance(job.get("dados_usuario"), dict) else {}
    processados = job.get("dados_usuario_processados") or job.get("pipeline_dados_usuario") or {}
    if not isinstance(processados, dict):
        processados = {}
    objeto = str(
        dados.get("{{OBJETO}}") or dados.get("OBJETO")
        or processados.get("{{OBJETO}}") or processados.get("OBJETO") or ""
    )[:500]
    email = str(job.get("email") or "")[:254]
    etapa = str(job.get("current_stage") or "")[:100]
    resumo = {
        "job_id": str(job.get("job_id") or ""),
        "status": str(job.get("status") or "unknown"),
        "email": email,
        "objeto": objeto,
        "created_at": job.get("created_at") or job.get("criado_em"),
        "started_at": job.get("started_at"),
        "last_attempt_started_at": job.get("last_attempt_started_at"),
        "completed_at": job.get("completed_at"),
        "last_error_at": job.get("last_error_at"),
        "current_stage": etapa,
        "attempts": int(job.get("attempts", 0) or 0),
        "resolved_model": job.get("resolved_model"),
        "completed_stages": job.get("completed_stages", []),
        "retry_at": job.get("retry_at"),
        "retry_of": job.get("retry_of"),
        "last_error": str(job.get("last_error") or "")[:4000],
        "result": job.get("result"),
        "failure_notification": job.get("failure_notification"),
        "attempt_history": job.get("attempt_history", []) if isinstance(job.get("attempt_history"), list) else [],
        "stage_history": job.get("stage_history", []) if isinstance(job.get("stage_history"), list) else [],
        "cancel_requested": bool(job.get("cancel_requested")),
        "cancelled_at": job.get("cancelled_at"),
        "cancelled_by": job.get("cancelled_by"),
        "dados_usuario": {"{{OBJETO}}": objeto},
        "dados_usuario_processados": {},
    }
    pesquisa = " ".join((resumo["job_id"], email, objeto, etapa, resumo["last_error"])).casefold()
    return json.dumps(resumo, ensure_ascii=False, default=str), pesquisa, email, objeto, etapa


def _sqlite_fila_gravar(job: dict, caminho: str | Path) -> None:
    if not isinstance(job, dict):
        return
    job_id = str(job.get("job_id") or "").strip()
    if not job_id:
        return
    status = str(job.get("status") or "").strip().lower() or "unknown"
    caminho_str = str(caminho)
    created_at = str(job.get("created_at") or job.get("criado_em") or "")
    updated_at = str(job.get("updated_at") or job.get("atualizado_em") or created_at)
    payload = json.dumps(job, ensure_ascii=False, default=str)
    resumo, pesquisa, email, objeto, etapa = _resumo_sqlite_job(job)
    conexao = _sqlite_fila_conectar()
    try:
        with conexao:
            conexao.execute(
                """
                INSERT INTO queue_jobs(
                    job_id, status, created_at, updated_at, file_path, payload,
                    summary_payload, search_text, email, objeto, current_stage
                )
                VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(job_id) DO UPDATE SET
                    status=excluded.status,
                    created_at=CASE WHEN excluded.created_at='' THEN queue_jobs.created_at ELSE excluded.created_at END,
                    updated_at=excluded.updated_at,
                    file_path=excluded.file_path,
                    payload=excluded.payload,
                    summary_payload=excluded.summary_payload,
                    search_text=excluded.search_text,
                    email=excluded.email,
                    objeto=excluded.objeto,
                    current_stage=excluded.current_stage
                """,
                (job_id, status, created_at, updated_at, caminho_str, payload, resumo, pesquisa, email, objeto, etapa),
            )
    finally:
        conexao.close()


def _sqlite_fila_reindexar() -> None:
    global _SQLITE_FILA_INICIALIZADO
    with _SQLITE_FILA_LOCK:
        if _SQLITE_FILA_INICIALIZADO:
            return
        conexao = _sqlite_fila_conectar()
        try:
            diretorio = _sqlite_fila_caminho().parent
            arquivos = []
            for arquivo in diretorio.iterdir():
                if not arquivo.is_file() or arquivo.name == "queue.sqlite3":
                    continue
                if not arquivo.name.endswith(".json") and not any(extensao in arquivo.name for extensao in _SQLITE_FILA_EXTENSOES):
                    continue
                try:
                    job = json.loads(arquivo.read_text(encoding="utf-8"))
                except (OSError, ValueError, UnicodeDecodeError):
                    continue
                if isinstance(job, dict) and job.get("job_id"):
                    arquivos.append((job, arquivo))
            with conexao:
                for job, arquivo in arquivos:
                    status = str(job.get("status") or "").lower() or "unknown"
                    created_at = str(job.get("created_at") or job.get("criado_em") or "")
                    updated_at = str(job.get("updated_at") or job.get("atualizado_em") or created_at)
                    resumo, pesquisa, email, objeto, etapa = _resumo_sqlite_job(job)
                    conexao.execute(
                        """
                        INSERT INTO queue_jobs(
                            job_id, status, created_at, updated_at, file_path, payload,
                            summary_payload, search_text, email, objeto, current_stage
                        )
                        VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(job_id) DO UPDATE SET
                            status=excluded.status,
                            created_at=CASE WHEN excluded.created_at='' THEN queue_jobs.created_at ELSE excluded.created_at END,
                            updated_at=excluded.updated_at,
                            file_path=excluded.file_path,
                            payload=excluded.payload,
                            summary_payload=excluded.summary_payload,
                            search_text=excluded.search_text,
                            email=excluded.email,
                            objeto=excluded.objeto,
                            current_stage=excluded.current_stage
                        """,
                        (
                            str(job["job_id"]), status, created_at, updated_at, str(arquivo),
                            json.dumps(job, ensure_ascii=False, default=str), resumo, pesquisa, email, objeto, etapa,
                        ),
                    )
            _SQLITE_FILA_INICIALIZADO = True
        finally:
            conexao.close()


def _sqlite_fila_consultar(job_id: str) -> dict | None:
    _sqlite_fila_reindexar()
    conexao = _sqlite_fila_conectar()
    try:
        registro = conexao.execute(
            "SELECT payload, file_path FROM queue_jobs WHERE job_id = ?",
            (str(job_id),),
        ).fetchone()
        if registro is None:
            return None
        caminho = Path(registro["file_path"]) if registro["file_path"] else None
        if caminho is not None and caminho.is_file():
            try:
                payload = json.loads(registro["payload"])
                if isinstance(payload, dict):
                    return payload
            except (TypeError, ValueError):
                pass
        return None
    finally:
        conexao.close()


def _write_json(caminho: str | Path, dados: dict) -> None:
    _write_json_arquivo(Path(caminho), dados)
    try:
        _sqlite_fila_reindexar()
        _sqlite_fila_gravar(dados, caminho)
    except Exception:
        logger.exception("Não foi possível atualizar o índice SQLite da fila.")


def get_job(job_id: str) -> dict | None:
    try:
        resultado = _sqlite_fila_consultar(job_id)
        if resultado is not None:
            return resultado
    except Exception:
        logger.exception("Falha ao consultar o índice SQLite da fila.")
    resultado = _get_job_arquivo(job_id)
    if resultado is not None:
        try:
            caminho = None
            for extensao in _SQLITE_FILA_EXTENSOES:
                candidato = _job_path(job_id, extensao)
                if Path(candidato).is_file():
                    caminho = candidato
                    break
            if caminho is not None:
                _sqlite_fila_gravar(resultado, caminho)
        except Exception:
            logger.exception("Não foi possível reconstruir o índice do job.")
    return resultado


def atualizar_indice_job_sqlite(job: dict, caminho: str | Path) -> None:
    _sqlite_fila_gravar(job, caminho)


def obter_posicao_fila_sqlite(job_id: str) -> tuple[int | None, int | None]:
    _sqlite_fila_reindexar()
    conexao = _sqlite_fila_conectar()
    try:
        registro = conexao.execute(
            "SELECT status, created_at FROM queue_jobs WHERE job_id = ?",
            (str(job_id),),
        ).fetchone()
        if registro is None or str(registro["status"]).lower() != "queued":
            return None, None
        a_frente = conexao.execute(
            """
            SELECT COUNT(*) AS total
            FROM queue_jobs
            WHERE status = 'queued'
              AND (
                created_at < ?
                OR (created_at = ? AND job_id < ?)
              )
            """,
            (registro["created_at"], registro["created_at"], str(job_id)),
        ).fetchone()["total"]
        return int(a_frente) + 1, int(a_frente)
    finally:
        conexao.close()


def consumir_limite_taxa_sqlite(chave: str, limite: int, janela_segundos: int, agora: float | None = None) -> int:
    instante = time.time() if agora is None else float(agora)
    janela = max(1, int(janela_segundos))
    teto = max(1, int(limite))
    conexao = _sqlite_fila_conectar()
    try:
        conexao.execute(
            """
            CREATE TABLE IF NOT EXISTS rate_limit_buckets (
                bucket_key TEXT PRIMARY KEY,
                window_started REAL NOT NULL,
                request_count INTEGER NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conexao.execute("BEGIN IMMEDIATE")
        registro = conexao.execute(
            "SELECT window_started, request_count FROM rate_limit_buckets WHERE bucket_key = ?",
            (str(chave),),
        ).fetchone()
        retry_after = 0
        if registro is None or instante - float(registro["window_started"]) >= janela:
            conexao.execute(
                """
                INSERT INTO rate_limit_buckets(bucket_key, window_started, request_count, updated_at)
                VALUES(?, ?, 1, ?)
                ON CONFLICT(bucket_key) DO UPDATE SET
                    window_started = excluded.window_started,
                    request_count = 1,
                    updated_at = excluded.updated_at
                """,
                (str(chave), instante, instante),
            )
        elif int(registro["request_count"]) >= teto:
            retry_after = max(1, int(janela - (instante - float(registro["window_started"])) + 0.999))
        else:
            conexao.execute(
                "UPDATE rate_limit_buckets SET request_count = request_count + 1, updated_at = ? WHERE bucket_key = ?",
                (instante, str(chave)),
            )
        conexao.execute("DELETE FROM rate_limit_buckets WHERE updated_at < ?", (instante - max(86400, janela * 10),))
        conexao.commit()
        return retry_after
    except Exception:
        conexao.rollback()
        raise
    finally:
        conexao.close()


def obter_metricas_fila_sqlite(limite: int = 5000) -> dict:
    _sqlite_fila_reindexar()
    conexao = _sqlite_fila_conectar()
    try:
        status_rows = conexao.execute(
            "SELECT status, COUNT(*) AS total FROM queue_jobs GROUP BY status"
        ).fetchall()
        payload_rows = conexao.execute(
            "SELECT payload FROM queue_jobs ORDER BY updated_at DESC, job_id LIMIT ?",
            (max(1, min(int(limite), 10000)),),
        ).fetchall()
    finally:
        conexao.close()

    status_counts = {str(row["status"]): int(row["total"]) for row in status_rows}
    stages: dict[str, dict[str, float]] = {}
    failures = {"ia": 0, "smtp": 0, "documentos": 0, "cancelamento": 0, "outros": 0}
    for row in payload_rows:
        try:
            job = json.loads(row["payload"])
        except (TypeError, ValueError):
            continue
        if not isinstance(job, dict):
            continue
        historico = job.get("stage_history")
        if isinstance(historico, list):
            for etapa in historico:
                if not isinstance(etapa, dict):
                    continue
                nome = str(etapa.get("stage") or "").upper()
                if not re.fullmatch(r"[A-Z0-9_]{1,64}", nome):
                    continue
                if etapa.get("status") != "completed":
                    continue
                try:
                    duracao = max(0.0, float(etapa.get("duration_seconds") or 0))
                except (TypeError, ValueError):
                    continue
                registro = stages.setdefault(nome, {"count": 0, "duration_seconds": 0.0})
                registro["count"] += 1
                registro["duration_seconds"] += duracao
        if str(job.get("status") or "").lower() != "failed":
            continue
        erro = str(job.get("last_error") or "").casefold()
        if any(chave in erro for chave in ("smtp", "email", "e-mail", "destinat")):
            categoria = "smtp"
        elif re.search(r"\b(?:ia|llm)\b", erro) or any(chave in erro for chave in ("modelo", "openai", "litellm", "unsloth", "json_schema", "response_format", "timeout")):
            categoria = "ia"
        elif any(chave in erro for chave in ("docx", "documento", "montagem", "zip", "template")):
            categoria = "documentos"
        elif "cancel" in erro:
            categoria = "cancelamento"
        else:
            categoria = "outros"
        failures[categoria] += 1

    return {
        "status": status_counts,
        "stages": stages,
        "failures": failures,
        "sampled_jobs": len(payload_rows),
    }





def remover_job_sqlite(job_id: str) -> None:
    conexao = _sqlite_fila_conectar()
    try:
        with conexao:
            conexao.execute("DELETE FROM queue_jobs WHERE job_id = ?", (str(job_id),))
            conexao.execute("DELETE FROM queue_retry_requests WHERE source_job_id = ? OR retry_job_id = ?", (str(job_id), str(job_id)))
        conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        conexao.close()


def limpar_jobs_sqlite_orfaos(preservar_job_ids: set[str]) -> int:
    _sqlite_fila_reindexar()
    conexao = _sqlite_fila_conectar()
    try:
        registros = conexao.execute("SELECT job_id FROM queue_jobs").fetchall()
        orfaos = [str(linha["job_id"]) for linha in registros if str(linha["job_id"]) not in preservar_job_ids]
        if not orfaos:
            return 0
        with conexao:
            conexao.executemany("DELETE FROM queue_jobs WHERE job_id = ?", ((job_id,) for job_id in orfaos))
            conexao.executemany("DELETE FROM queue_retry_requests WHERE source_job_id = ? OR retry_job_id = ?", ((job_id, job_id) for job_id in orfaos))
        conexao.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return len(orfaos)
    finally:
        conexao.close()


def reservar_reenvio_sqlite(source_job_id: str, cooldown_seconds: int = 900, agora: float | None = None) -> bool:
    instante = time.time() if agora is None else float(agora)
    prazo = instante + max(60, int(cooldown_seconds))
    conexao = _sqlite_fila_conectar()
    try:
        conexao.execute("BEGIN IMMEDIATE")
        registro = conexao.execute(
            "SELECT reserved_until FROM queue_retry_requests WHERE source_job_id = ?",
            (str(source_job_id),),
        ).fetchone()
        if registro is not None and float(registro["reserved_until"]) > instante:
            conexao.rollback()
            return False
        conexao.execute(
            """
            INSERT INTO queue_retry_requests(source_job_id, reserved_until, retry_job_id, updated_at)
            VALUES(?, ?, '', ?)
            ON CONFLICT(source_job_id) DO UPDATE SET
                reserved_until=excluded.reserved_until,
                retry_job_id='',
                updated_at=excluded.updated_at
            """,
            (str(source_job_id), prazo, instante),
        )
        conexao.commit()
        return True
    except Exception:
        conexao.rollback()
        raise
    finally:
        conexao.close()


def confirmar_reenvio_sqlite(source_job_id: str, retry_job_id: str, cooldown_seconds: int = 900) -> None:
    instante = time.time()
    conexao = _sqlite_fila_conectar()
    try:
        with conexao:
            conexao.execute(
                """
                UPDATE queue_retry_requests
                SET retry_job_id = ?, reserved_until = ?, updated_at = ?
                WHERE source_job_id = ?
                """,
                (str(retry_job_id), instante + max(60, int(cooldown_seconds)), instante, str(source_job_id)),
            )
    finally:
        conexao.close()


def liberar_reenvio_sqlite(source_job_id: str) -> None:
    conexao = _sqlite_fila_conectar()
    try:
        with conexao:
            conexao.execute(
                "DELETE FROM queue_retry_requests WHERE source_job_id = ? AND retry_job_id = ''",
                (str(source_job_id),),
            )
    finally:
        conexao.close()


def listar_resumos_jobs_sqlite(
    status: str | None = None,
    busca: str | None = None,
    limite: int = 100,
    deslocamento: int = 0,
) -> tuple[list[dict], int]:
    _sqlite_fila_reindexar()
    limite = max(1, min(int(limite), 500))
    deslocamento = max(0, int(deslocamento))
    filtros = []
    parametros: list[object] = []
    if status and status.lower() != "todos":
        filtros.append("status = ?")
        parametros.append(status.lower())
    termo = str(busca or "").strip().casefold()
    if termo:
        filtros.append("search_text LIKE ?")
        parametros.append("%" + termo + "%")
    where = (" WHERE " + " AND ".join(filtros)) if filtros else ""
    conexao = _sqlite_fila_conectar()
    try:
        total = int(conexao.execute("SELECT COUNT(*) FROM queue_jobs" + where, parametros).fetchone()[0])
        registros = conexao.execute(
            "SELECT summary_payload FROM queue_jobs" + where
            + " ORDER BY created_at DESC, job_id DESC LIMIT ? OFFSET ?",
            [*parametros, limite, deslocamento],
        ).fetchall()
        resultado = []
        for registro in registros:
            try:
                resumo = json.loads(registro["summary_payload"])
            except (TypeError, ValueError):
                continue
            if isinstance(resumo, dict):
                resultado.append(resumo)
        return resultado, total
    finally:
        conexao.close()



def listar_jobs_sqlite(status: str | None = None, limite: int = 500) -> list[dict]:
    _sqlite_fila_reindexar()
    limite = max(1, min(int(limite), 5000))
    conexao = _sqlite_fila_conectar()
    try:
        if status:
            registros = conexao.execute(
                "SELECT payload FROM queue_jobs WHERE status = ? ORDER BY created_at DESC, job_id LIMIT ?",
                (status.lower(), limite),
            ).fetchall()
        else:
            registros = conexao.execute(
                "SELECT payload FROM queue_jobs ORDER BY created_at DESC, job_id LIMIT ?",
                (limite,),
            ).fetchall()
        resultado = []
        for registro in registros:
            try:
                job = json.loads(registro["payload"])
            except (TypeError, ValueError):
                continue
            if isinstance(job, dict):
                resultado.append(job)
        return resultado
    finally:
        conexao.close()



