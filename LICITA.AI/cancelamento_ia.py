from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import threading


_JOB_ATUAL: ContextVar[str | None] = ContextVar("licita_ai_job_atual", default=None)
_LOCK = threading.Lock()
_CLIENTES_ATIVOS: dict[str, set[object]] = {}


@contextmanager
def contexto_job(job_id: str):
    token = _JOB_ATUAL.set(str(job_id or ""))
    try:
        yield
    finally:
        _JOB_ATUAL.reset(token)


@contextmanager
def cliente_ia_ativo(client):
    job_id = _JOB_ATUAL.get()
    registrado = bool(job_id)
    if registrado:
        with _LOCK:
            _CLIENTES_ATIVOS.setdefault(job_id, set()).add(client)
    try:
        yield
    finally:
        if registrado:
            with _LOCK:
                clientes = _CLIENTES_ATIVOS.get(job_id)
                if clientes is not None:
                    clientes.discard(client)
                    if not clientes:
                        _CLIENTES_ATIVOS.pop(job_id, None)


def cancelar_chamadas_ativas(job_id: str) -> int:
    with _LOCK:
        clientes = tuple(_CLIENTES_ATIVOS.pop(str(job_id or ""), set()))
    for client in clientes:
        try:
            client.close()
        except Exception:
            pass
    return len(clientes)
