"""Small local encrypted secret vault using OpenSSL plus encrypt-then-MAC.

Secret values are never printed. The vault is local-only and intentionally ignored by Git.
It is not a replacement for a managed production secret store.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class VaultError(RuntimeError):
    pass


FORMAT_VERSION = 1
MAX_SECRET_BYTES = 256 * 1024
PBKDF2_ITERATIONS = 300_000
SCRYPT_N = 1 << 15


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:
        raise VaultError("vault encoding is invalid") from exc


def _validate_passphrase(value: bytes) -> None:
    if not 16 <= len(value) <= 4096:
        raise VaultError("passphrase must be 16-4096 bytes")
    if b"\x00" in value or b"\n" in value or b"\r" in value:
        raise VaultError("passphrase file must contain one line without NUL bytes")


def read_private_file(path: Path, *, max_bytes: int = MAX_SECRET_BYTES) -> bytes:
    """Read one private regular file without following links in its path.

    Fail closed if directory-relative no-follow reads are unavailable. This
    does not guarantee that another process cannot modify the file in place.
    """
    if type(max_bytes) is not int or max_bytes < 0:
        raise VaultError("invalid input size limit")
    if (os.open not in os.supports_dir_fd or not hasattr(os, "O_DIRECTORY")
            or not hasattr(os, "O_NOFOLLOW")):
        raise VaultError("safe private-file reads are unavailable")
    directory_fd = file_fd = None
    try:
        path = Path(path)
        if ".." in path.parts:
            raise VaultError("input path must not contain parent traversal")
        parts = Path(os.path.abspath(path)).parts
        if len(parts) < 2 or parts[0] != os.path.sep:
            raise VaultError("invalid input path")
        dir_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory_fd = os.open(os.path.sep, dir_flags)
        for part in parts[1:-1]:
            next_fd = os.open(part, dir_flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = next_fd
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0),
                          dir_fd=directory_fd)
        before = os.fstat(file_fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise VaultError("input must be a single-link regular file")
        if stat.S_IMODE(before.st_mode) & 0o077:
            raise VaultError("input file permissions must be 0600 or stricter")
        if before.st_size > max_bytes:
            raise VaultError("input file is too large")
        data = bytearray()
        while len(data) <= max_bytes:
            chunk = os.read(file_fd, min(65536, max_bytes + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        after = os.fstat(file_fd)
        before_identity = (before.st_dev, before.st_ino, before.st_mode, before.st_nlink,
                           before.st_size, before.st_mtime_ns, before.st_ctime_ns)
        after_identity = (after.st_dev, after.st_ino, after.st_mode, after.st_nlink,
                          after.st_size, after.st_mtime_ns, after.st_ctime_ns)
        if len(data) > max_bytes or len(data) != before.st_size or before_identity != after_identity:
            raise VaultError("input changed while reading or exceeded the size limit")
        return bytes(data).rstrip(b"\r\n")
    except VaultError:
        raise
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise VaultError("input is missing, unsafe or unreadable") from exc
    finally:
        if file_fd is not None:
            os.close(file_fd)
        if directory_fd is not None:
            os.close(directory_fd)


def _openssl(data: bytes, passphrase: bytes, *, decrypt: bool) -> bytes:
    read_fd, write_fd = os.pipe()
    try:
        os.write(write_fd, passphrase)
    finally:
        os.close(write_fd)
    command = [
        "openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter",
        str(PBKDF2_ITERATIONS), "-md", "sha256", "-pass", f"fd:{read_fd}",
    ]
    if decrypt:
        command.append("-d")
    else:
        command.append("-salt")
    try:
        result = subprocess.run(
            command,
            input=data,
            capture_output=True,
            pass_fds=(read_fd,),
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VaultError("local encryption service failed") from exc
    finally:
        os.close(read_fd)
    if result.returncode != 0:
        raise VaultError("vault authentication or decryption failed")
    return result.stdout


def _mac_key(passphrase: bytes, salt: bytes) -> bytes:
    try:
        return hashlib.scrypt(
            passphrase,
            salt=salt,
            n=SCRYPT_N,
            r=8,
            p=1,
            maxmem=128 * 1024 * 1024,
            dklen=32,
        )
    except (ValueError, MemoryError) as exc:
        raise VaultError("vault key derivation failed") from exc


def _mac_message(doc: dict[str, Any]) -> bytes:
    fields = {key: doc[key] for key in ("version", "cipher", "pbkdf2_iterations", "mac_salt", "ciphertext")}
    return json.dumps(fields, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _seal(payload: dict[str, Any], passphrase: bytes) -> dict[str, Any]:
    plaintext = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext = _openssl(plaintext, passphrase, decrypt=False)
    salt = os.urandom(16)
    doc: dict[str, Any] = {
        "version": FORMAT_VERSION,
        "cipher": "aes-256-cbc+encrypt-then-hmac-sha256",
        "pbkdf2_iterations": PBKDF2_ITERATIONS,
        "mac_salt": _b64(salt),
        "ciphertext": _b64(ciphertext),
    }
    doc["mac"] = _b64(hmac.new(_mac_key(passphrase, salt), _mac_message(doc), hashlib.sha256).digest())
    return doc


def _open(doc: dict[str, Any], passphrase: bytes) -> dict[str, Any]:
    required = {"version", "cipher", "pbkdf2_iterations", "mac_salt", "ciphertext", "mac"}
    if set(doc) != required or doc.get("version") != FORMAT_VERSION:
        raise VaultError("vault format is invalid")
    if doc.get("pbkdf2_iterations") != PBKDF2_ITERATIONS:
        raise VaultError("vault KDF policy is invalid")
    salt = _unb64(str(doc["mac_salt"]))
    expected = hmac.new(_mac_key(passphrase, salt), _mac_message(doc), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, _unb64(str(doc["mac"]))):
        raise VaultError("vault authentication or decryption failed")
    plaintext = _openssl(_unb64(str(doc["ciphertext"])), passphrase, decrypt=True)
    try:
        payload = json.loads(plaintext)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise VaultError("vault payload is invalid") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("entries"), dict):
        raise VaultError("vault payload is invalid")
    return payload


def _write_atomic(path: Path, doc: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    if path.exists() and path.is_symlink():
        raise VaultError("vault path must not be a symlink")
    data = (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf-8")
    fd, temporary = tempfile.mkstemp(prefix=".vault-", dir=path.parent)
    temp_path = Path(temporary)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        os.chmod(path, 0o600)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def initialize(path: Path, passphrase: bytes) -> None:
    _validate_passphrase(passphrase)
    if path.exists():
        raise VaultError("vault already exists")
    now = datetime.now(timezone.utc).isoformat()
    _write_atomic(path, _seal({"created_at": now, "updated_at": now, "entries": {}}, passphrase))


def list_entries(path: Path, passphrase: bytes) -> list[str]:
    return sorted(_load(path, passphrase)["entries"])


def put(path: Path, passphrase: bytes, name: str, value: bytes) -> None:
    if not name or len(name) > 100 or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789._-" for c in name):
        raise VaultError("secret name is invalid")
    if not value or len(value) > MAX_SECRET_BYTES:
        raise VaultError("secret value is empty or too large")
    payload = _load(path, passphrase)
    payload["entries"][name] = _b64(value)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    _write_atomic(path, _seal(payload, passphrase))


def get(path: Path, passphrase: bytes, name: str) -> bytes:
    payload = _load(path, passphrase)
    if name not in payload["entries"]:
        raise VaultError("secret entry does not exist")
    return _unb64(payload["entries"][name])


def _load(path: Path, passphrase: bytes) -> dict[str, Any]:
    _validate_passphrase(passphrase)
    if path.is_symlink() or not path.is_file():
        raise VaultError("vault is missing or unsafe")
    if stat.S_IMODE(path.stat().st_mode) & 0o077:
        raise VaultError("vault permissions must be 0600 or stricter")
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VaultError("vault file is unreadable") from exc
    return _open(doc, passphrase)


def shred_input(path: Path) -> None:
    """Fail closed until linked-file and concurrent-path deletion is safe."""
    del path
    raise VaultError("automatic input destruction is disabled; no input was removed")
