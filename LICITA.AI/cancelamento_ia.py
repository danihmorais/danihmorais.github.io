from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import socket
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


def _fechar_socket_cliente(client) -> None:
    transportes = {getattr(client, "_transport", None)}
    montagens = getattr(client, "_mounts", None)
    if isinstance(montagens, dict):
        transportes.update(montagens.values())

    for transporte in transportes:
        pool = getattr(transporte, "_pool", None)
        conexoes = tuple(getattr(pool, "_connections", ()) or ())
        for conexao in conexoes:
            atual = conexao
            visitados = set()
            while atual is not None and id(atual) not in visitados:
                visitados.add(id(atual))
                stream = getattr(atual, "_network_stream", None)
                sock = getattr(stream, "_sock", None)
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    try:
                        sock.close()
                    except OSError:
                        pass
                atual = getattr(atual, "_connection", None)


def cancelar_chamadas_ativas(job_id: str) -> int:
    with _LOCK:
        clientes = tuple(_CLIENTES_ATIVOS.pop(str(job_id or ""), set()))
    for client in clientes:
        _fechar_socket_cliente(client)
        try:
            client.close()
        except Exception:
            pass
    return len(clientes)
