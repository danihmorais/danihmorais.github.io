from __future__ import annotations

import asyncio
import getpass
import hashlib
import os
import secrets
import sys
import tempfile
import time
import warnings
from collections import deque
from pathlib import Path
from urllib.parse import unquote

PASSWORD_FILE = Path.home() / ".local" / "state" / "publicador" / "senha-equipe"
MAX_FAILURES = 5
WINDOW = 60
VERSION = b"scrypt-1:"


class TooManyAttempts(Exception):
    pass


def _digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2, dklen=32
    )


def _valid(password: str) -> bool:
    return 8 <= len(password) <= 128 and bool(password.strip()) and "\n" not in password and "\r" not in password


def _save(password: str) -> None:
    salt = secrets.token_bytes(16)
    record = VERSION + salt + _digest(password, salt)
    PASSWORD_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(dir=PASSWORD_FILE.parent, delete=False)
    try:
        with temp:
            temp.write(record)
        os.replace(temp.name, PASSWORD_FILE)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def configure(action: str) -> None:
    if action == "remover-senha":
        PASSWORD_FILE.unlink(missing_ok=True)
        print("Senha da equipe removida.")
        return
    if action != "senha" or not sys.stdin.isatty():
        raise SystemExit("Execute a opção senha em um terminal interativo.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("Nova senha da equipe (8 a 128 caracteres): ")
        if not _valid(password):
            raise SystemExit("Use de 8 a 128 caracteres e não deixe a senha em branco.")
        if password != getpass.getpass("Confirme a senha: "):
            raise SystemExit("As senhas não coincidem. Nada foi alterado.")
    _save(password)
    print("Senha da equipe cadastrada. A chave original continua válida.")


class TeamPassword:
    def __init__(self):
        self.failures = deque(maxlen=MAX_FAILURES)
        self.lock = asyncio.Lock()

    async def verify(self, header: str) -> bool:
        if not header or len(header) > 1536:
            return False
        try:
            password = unquote(header, encoding="utf-8", errors="strict")
            if not _valid(password):
                return False
            record = PASSWORD_FILE.read_bytes()
        except (OSError, UnicodeError):
            return False
        if not record.startswith(VERSION) or len(record) != len(VERSION) + 48:
            return False
        now = time.monotonic()
        if self.lock.locked() or (len(self.failures) == MAX_FAILURES and now - self.failures[0] < WINDOW):
            raise TooManyAttempts
        async with self.lock:
            self.failures.append(now)
            salt, expected = record[-48:-32], record[-32:]
            try:
                actual = await asyncio.to_thread(_digest, password, salt)
                if not secrets.compare_digest(expected, actual) or PASSWORD_FILE.read_bytes() != record:
                    return False
            except (OSError, ValueError):
                return False
            self.failures.clear()
            return True


if __name__ == "__main__":
    try:
        configure(sys.argv[1] if len(sys.argv) == 2 else "")
    except (getpass.GetPassWarning, EOFError, KeyboardInterrupt):
        raise SystemExit("Operação cancelada. Use um terminal com digitação oculta.") from None
    except (OSError, ValueError) as error:
        raise SystemExit(f"Não foi possível alterar a senha da equipe ({type(error).__name__}).") from None
