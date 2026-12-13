"""Secret storage in the OS credential store (Windows Credential Manager / macOS Keychain).

Backends: ``keyring`` (default), ``file`` (encrypted, for containers) and ``memory`` (tests).
Values never touch the database, logs or API responses; the database only records *which*
secret names are set (``secrets_index``). Replaces market-lab's plain-text ``settings.json`` and
tredye-noti's ``.env`` / token files; follows market-intelligence-terminal's keyring approach.
"""
from __future__ import annotations

import threading

from .config import get_settings
from .logging import get_logger

log = get_logger("app.secrets")


class _MemoryBackend:
    """Test-only backend (``UTP_SECRETS_BACKEND=memory``)."""

    def __init__(self) -> None:
        self._data: dict[str, str] = {}
        self._lock = threading.Lock()

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._data.get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            self._data[name] = value

    def delete(self, name: str) -> None:
        with self._lock:
            self._data.pop(name, None)


class _KeyringBackend:
    def __init__(self, service: str) -> None:
        import keyring  # imported lazily so tests never touch the real store
        self._kr = keyring
        self._service = service

    def get(self, name: str) -> str | None:
        return self._kr.get_password(self._service, name)

    def set(self, name: str, value: str) -> None:
        self._kr.set_password(self._service, name, value)

    def delete(self, name: str) -> None:
        try:
            self._kr.delete_password(self._service, name)
        except Exception:  # keyring.errors.PasswordDeleteError when absent
            pass


class _FileBackend:
    """Encrypted JSON file (Fernet: AES-128-CBC + HMAC-SHA256) for containers/headless hosts.

    Key: ``UTP_SECRETS_KEY`` — a Fernet key, or any passphrase (stretched with scrypt and a random
    salt stored in the file). Without it a random key is generated into ``<data_dir>/secrets.key``
    (file permissions 600 where supported); keep that file out of backups shared with the data.
    """

    def __init__(self, path, key_setting: str, key_file) -> None:
        from pathlib import Path
        self._path = Path(path)
        self._key_setting = key_setting
        self._key_file = Path(key_file)
        self._lock = threading.Lock()
        self._fernet = None
        self._salt: bytes | None = None

    def _cipher(self, salt: bytes):
        import base64
        import hashlib

        from cryptography.fernet import Fernet
        k = self._key_setting.strip()
        if k:
            try:
                return Fernet(k.encode())
            except ValueError:  # not a Fernet key: treat as a passphrase
                raw = hashlib.scrypt(k.encode(), salt=salt, n=2 ** 15, r=8, p=1, maxmem=64 * 1024 * 1024, dklen=32)
                return Fernet(base64.urlsafe_b64encode(raw))
        if not self._key_file.exists():
            self._key_file.parent.mkdir(parents=True, exist_ok=True)
            self._key_file.write_bytes(Fernet.generate_key())
            try:
                import os
                os.chmod(self._key_file, 0o600)
            except OSError:
                pass
            log.warning("generated a secrets key file; set UTP_SECRETS_KEY to keep the key elsewhere",
                        extra={"extra_fields": {"key_file": str(self._key_file)}})
        return Fernet(self._key_file.read_bytes().strip())

    def _load(self) -> dict[str, str]:
        import base64
        import json
        import os

        from cryptography.fernet import InvalidToken
        if not self._path.exists():
            self._salt = self._salt or os.urandom(16)
            self._fernet = self._fernet or self._cipher(self._salt)
            return {}
        doc = json.loads(self._path.read_text(encoding="utf-8"))
        salt = base64.b64decode(doc["salt"])
        if self._fernet is None or self._salt != salt:
            self._salt, self._fernet = salt, self._cipher(salt)
        try:
            return json.loads(self._fernet.decrypt(doc["data"].encode()))
        except InvalidToken as e:
            raise RuntimeError("Cannot decrypt the secrets file: wrong UTP_SECRETS_KEY or key file") from e

    def _save(self, data: dict[str, str]) -> None:
        import base64
        import json
        assert self._fernet is not None and self._salt is not None
        doc = {"v": 1, "salt": base64.b64encode(self._salt).decode(),
               "data": self._fernet.encrypt(json.dumps(data).encode()).decode()}
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(doc), encoding="utf-8")
        tmp.replace(self._path)

    def get(self, name: str) -> str | None:
        with self._lock:
            return self._load().get(name)

    def set(self, name: str, value: str) -> None:
        with self._lock:
            data = self._load()
            data[name] = value
            self._save(data)

    def delete(self, name: str) -> None:
        with self._lock:
            data = self._load()
            if data.pop(name, None) is not None:
                self._save(data)


_backend = None
_backend_lock = threading.Lock()


def _store():
    global _backend
    with _backend_lock:
        if _backend is None:
            s = get_settings()
            if s.secrets_backend == "memory":
                _backend = _MemoryBackend()
            elif s.secrets_backend == "file":
                _backend = _FileBackend(s.secrets_file or s.data_dir / "secrets.enc", s.secrets_key,
                                        s.data_dir / "secrets.key")
            else:
                _backend = _KeyringBackend(s.keyring_service)
        return _backend


def reset_backend() -> None:
    global _backend
    with _backend_lock:
        _backend = None


_listeners: list = []  # callbacks(name) after a secret is set or deleted


def on_secret_change(fn) -> None:
    if fn not in _listeners:
        _listeners.append(fn)


def _notify(name: str) -> None:
    for fn in list(_listeners):
        try:
            fn(name)
        except Exception as e:
            log.warning("secret listener failed: %s", e)


def get_secret(name: str) -> str | None:
    return _store().get(name)


def set_secret(name: str, value: str) -> None:
    _store().set(name, value)
    log.info("secret stored", extra={"extra_fields": {"secret": name}})
    _notify(name)


def delete_secret(name: str) -> None:
    _store().delete(name)
    log.info("secret deleted", extra={"extra_fields": {"secret": name}})
    _notify(name)
