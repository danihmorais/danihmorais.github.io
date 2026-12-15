from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from fila import MAX_ATTEMPTS, QUEUE_DIR


def _parse_data_admin(valor) -> datetime | None:
    if not valor:
        return None
    try:
        texto = str(valor).strip().replace("Z", "+00:00")
        data = datetime.fromisoformat(texto)
        if data.tzinfo is None:
            data = data.replace(tzinfo=timezone.utc)
        return data.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _segundos_entre_admin(inicio, fim) -> int | None:
    a = _parse_data_admin(inicio)
    b = _parse_data_admin(fim)
    if a is None or b is None:
        return None
    return max(0, int((b - a).total_seconds()))


def _sanitizar_dados_admin(valor, chave: str = ""):
    if isinstance(valor, dict):
        return {str(k): _sanitizar_dados_admin(v, str(k)) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_sanitizar_dados_admin(item, chave) for item in valor]
    if isinstance(valor, str):
        chave_lower = chave.casefold()
        texto = valor.strip()
        if "base64" in chave_lower or texto.startswith("data:image/") or (
            "imagem" in chave_lower and len(valor) > 1200
        ):
            return "[conteúdo de imagem omitido do painel]"

        if "dotacao" in chave_lower or "dotação" in chave_lower:
            partes = []
            imagens = 0
            for linha in valor.splitlines():
                linha_limpa = linha.strip()
                if not linha_limpa:
                    continue
                if linha_limpa.startswith("__IMG__") or linha_limpa.startswith("data:image/"):
                    imagens += 1
                    continue
                # Linhas que parecem conter a sequência base64 são omitidas por inteiro.
                if len(linha_limpa) > 500 and re.fullmatch(r"[A-Za-z0-9+/=]+", linha_limpa):
                    imagens += 1
                    continue
                partes.append(linha_limpa)
            descricao = []
            if imagens:
                descricao.append(f"{imagens} imagem(ns)")
            if partes:
                descricao.append("texto: " + "\n".join(partes))
            return " + ".join(descricao) or "Não informado"

        # Não exponha base64 incorporado em outros campos livres ou arrays.
        if "__IMG__" in valor or "data:image/" in valor:
            imagens = valor.count("__IMG__") + valor.count("data:image/")
            texto_sem_imagem = re.sub(
                r"__IMG__[A-Za-z0-9+/=]+|data:image/[^;]+;base64,[A-Za-z0-9+/=]+",
                "[imagem omitida]",
                valor,
            )
            texto_sem_imagem = re.sub(r"(?<![A-Za-z0-9])[A-Za-z0-9+/]{500,}={0,2}", "[conteúdo binário omitido]", texto_sem_imagem)
            return (texto_sem_imagem[:2500] + "… [conteúdo abreviado]" if len(texto_sem_imagem) > 2500 else texto_sem_imagem)

        if len(valor) > 2500:
            return valor[:2500] + "… [conteúdo abreviado]"
    return valor


_ADMIN_IMAGE_MARKER_RE = re.compile(
    r"__IMG__(?:data:image/(?:png|jpeg|jpg|webp|gif);base64,)?[A-Za-z0-9+/]+={0,2}|"
    r"data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/]+={0,2}",
    re.IGNORECASE,
)


def _chave_interna_edicao_admin(chave: str) -> bool:
    limpa = str(chave).replace("{", "").replace("}", "").upper()
    return limpa in {
        "ITENS_NOMES",
        "GESTORES_DADOS",
        "FISCAIS_DADOS",
        "PAGAMENTO_ETAPAS_RAW",
        "CAMINHO_IMAGEM_DOTACAO",
        "CONTATOS_SECRETARIAS",
    } or (limpa.startswith("RAW_") and limpa != "RAW_JUSTIFICATIVA_ESTIMATIVA_VALOR") or limpa.startswith("__")


def _dados_usuario_edicao_admin(dados: dict) -> dict:
    editaveis = {}
    for chave, valor in dados.items():
        if _chave_interna_edicao_admin(chave):
            continue
        if isinstance(valor, str):
            indice = 0

            def ocultar_imagem(correspondencia):
                nonlocal indice
                indice += 1
                return f"__ADMIN_PRESERVAR_IMAGEM_{indice}__"

            editaveis[str(chave)] = _ADMIN_IMAGE_MARKER_RE.sub(ocultar_imagem, valor)
        else:
            editaveis[str(chave)] = str(valor)
    return editaveis


def _restaurar_imagens_edicao_admin(original, editado):
    if not isinstance(original, str) or not isinstance(editado, str):
        return editado
    for indice, correspondencia in enumerate(_ADMIN_IMAGE_MARKER_RE.finditer(original), 1):
        editado = editado.replace(
            f"__ADMIN_PRESERVAR_IMAGEM_{indice}__",
            correspondencia.group(0),
        )
    return editado


def _sincronizar_itens_nomes_admin(dados_usuario: dict) -> None:
    valor = dados_usuario.get("{{ITENS}}")
    try:
        itens = json.loads(re.sub(r"^__TABLE__", "", str(valor or "")))
    except (TypeError, ValueError):
        return
    if not isinstance(itens, list):
        return
    dados_usuario["ITENS_NOMES"] = json.dumps(
        [
            {
                "numero": item.get("numero", indice + 1),
                "nome": str(item.get("descricao", item.get("nome", ""))).strip(),
            }
            for indice, item in enumerate(itens)
            if isinstance(item, dict)
            and str(item.get("descricao", item.get("nome", ""))).strip()
        ],
        ensure_ascii=False,
    )


def _resumo_job_admin(job: dict, incluir_detalhes: bool = False) -> dict:
    job_id = str(job.get("job_id", ""))
    status = str(job.get("status", "desconhecido"))
    criado = job.get("created_at")
    finalizado = job.get("completed_at") or job.get("cancelled_at") or job.get("last_error_at")
    if status in {"queued", "processing", "cancelling", "retrying"} or not finalizado:
        finalizado_para_tempo = datetime.now(timezone.utc).isoformat()
    else:
        finalizado_para_tempo = finalizado

    dados_usuario = job.get("dados_usuario")
    if not isinstance(dados_usuario, dict):
        dados_usuario = {}
    dados_processados = job.get("dados_usuario_processados")
    if not isinstance(dados_processados, dict):
        dados_processados = job.get("pipeline_dados_usuario")
    if not isinstance(dados_processados, dict):
        dados_processados = {}
    objeto = (
        dados_usuario.get("{{OBJETO}}")
        or dados_usuario.get("OBJETO")
        or dados_processados.get("{{OBJETO}}")
        or dados_processados.get("OBJETO")
        or "Objeto não informado"
    )
    tentativas = job.get("attempt_history")
    if not isinstance(tentativas, list):
        tentativas = []
    historico_etapas = job.get("stage_history")
    if not isinstance(historico_etapas, list):
        historico_etapas = []
    processamento = sum(
        max(0, int(item.get("duration_seconds", 0) or 0))
        for item in tentativas
        if isinstance(item, dict)
    )
    if not tentativas:
        processamento = _segundos_entre_admin(job.get("started_at"), finalizado_para_tempo) or 0
    else:
        for item in tentativas:
            if isinstance(item, dict) and item.get("status") == "processing" and not item.get("ended_at"):
                processamento += _segundos_entre_admin(item.get("started_at"), datetime.now(timezone.utc).isoformat()) or 0

    resumo = {
        "job_id": job_id,
        "status": status,
        "email": str(job.get("email") or ""),
        "objeto": str(objeto)[:500],
        "created_at": criado,
        "started_at": job.get("started_at"),
        "last_attempt_started_at": job.get("last_attempt_started_at"),
        "completed_at": job.get("completed_at"),
        "last_error_at": job.get("last_error_at"),
        "current_stage": job.get("current_stage"),
        "attempts": int(job.get("attempts", 0) or 0),
        "resolved_model": job.get("resolved_model"),
        "completed_stages": job.get("completed_stages", []),
        "retry_at": job.get("retry_at"),
        "retry_of": job.get("retry_of"),
        "last_error": str(job.get("last_error") or "")[:4000],
        "result": job.get("result"),
        "failure_notification": job.get("failure_notification"),
        "attempt_history": tentativas,
        "stage_history": historico_etapas,
        "queue_wait_seconds": _segundos_entre_admin(criado, job.get("started_at")),
        "processing_seconds": processamento,
        "elapsed_seconds": _segundos_entre_admin(criado, finalizado_para_tempo),
        "max_attempts": MAX_ATTEMPTS,
        "cancel_requested": bool(job.get("cancel_requested")) or (QUEUE_DIR / f"{job_id}.cancel").exists(),
        "cancelled_at": job.get("cancelled_at"),
        "cancelled_by": job.get("cancelled_by"),
    }
    if incluir_detalhes:
        resumo["instrucoes"] = str(job.get("instrucoes") or "")[:8000]
        resumo["dados_usuario"] = _sanitizar_dados_admin(dados_usuario)
        resumo["dados_usuario_processados"] = _sanitizar_dados_admin(dados_processados)
        container = job.get("dados_ia")
        pipeline = container.get("__LICITA_PIPELINE__") if isinstance(container, dict) else None
        resumo["etapas_planejadas"] = [
            str(etapa.get("id", ""))
            for etapa in (pipeline.get("etapas", []) if isinstance(pipeline, dict) else [])
            if isinstance(etapa, dict)
        ]
    return resumo
