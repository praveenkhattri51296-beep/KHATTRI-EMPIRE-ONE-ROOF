"""Small local encrypted secret vault using OpenSSL plus encrypt-then-MAC.

Secret values are never printed. The vault is local-only and intentionally ignored by Git.
It is not a replacement for a managed production secret store.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # Native Windows and other unsupported platforms fail closed.
    fcntl = None


class VaultError(RuntimeError):
    pass


FORMAT_VERSION = 1
MAX_SECRET_BYTES = 256 * 1024
MAX_VAULT_BYTES = 8 * 1024 * 1024
PBKDF2_ITERATIONS = 300_000
SCRYPT_N = 1 << 15
OPENSSL_PATH = Path("/usr/bin/openssl")


def _require_safe_platform() -> None:
    required = (os.open, os.stat, os.mkdir, os.link, os.unlink, os.rename)
    if (os.name != "posix" or fcntl is None or not hasattr(os, "geteuid")
            or not all(hasattr(os, name) for name in ("O_NOFOLLOW", "O_DIRECTORY", "O_NONBLOCK"))
            or not all(operation in os.supports_dir_fd for operation in required)
            or os.stat not in os.supports_follow_symlinks
            or os.link not in os.supports_follow_symlinks):
        raise VaultError("safe vault filesystem operations are unavailable")


def _absolute_path(path: Path) -> Path:
    try:
        value = Path(path)
        if ".." in value.parts:
            raise VaultError("parent traversal is not permitted")
        absolute = value if value.is_absolute() else Path.cwd() / value
        if not absolute.name or absolute.name in (".", ".."):
            raise VaultError("a file path is required")
        return absolute
    except (OSError, TypeError, ValueError) as exc:
        raise VaultError("invalid vault or input path") from exc


def _safe_ancestor(info: os.stat_result) -> None:
    mode = stat.S_IMODE(info.st_mode)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.geteuid())
            or (mode & 0o022 and not mode & stat.S_ISVTX)):
        raise VaultError("unsafe directory ownership or permissions")


@contextlib.contextmanager
def _parent_fd(path: Path, *, private: bool = False,
               create_private_parent: bool = False) -> Iterator[tuple[int, str]]:
    """Walk each path component without following symlinks and pin its parent."""
    _require_safe_platform()
    absolute = _absolute_path(path)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = -1
    try:
        fd = os.open("/", flags)
        components = absolute.parts[1:-1]
        for index, component in enumerate(components):
            _safe_ancestor(os.fstat(fd))
            try:
                child = os.open(component, flags, dir_fd=fd)
            except FileNotFoundError:
                if not create_private_parent or index != len(components) - 1:
                    raise
                # Only create the final parent; never chmod an existing directory.
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        _safe_ancestor(info)
        if private and (info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700):
            raise VaultError("vault directory must be owner-only and mode 0700")
        yield fd, absolute.name
    except VaultError:
        raise
    except OSError as exc:
        raise VaultError("vault or input path is unsafe or inaccessible") from exc
    finally:
        if fd >= 0:
            os.close(fd)


@contextlib.contextmanager
def _directory_lock(fd: int, *, exclusive: bool) -> Iterator[None]:
    # Advisory locks serialize only cooperating processes on supported local filesystems.
    kind = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
    try:
        fcntl.flock(fd, kind | fcntl.LOCK_NB)
    except (BlockingIOError, OSError) as exc:
        raise VaultError("vault is busy or locking is unavailable") from exc
    try:
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid,
            info.st_nlink, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _private_regular(info: os.stat_result, limit: int) -> None:
    mode = stat.S_IMODE(info.st_mode)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or mode not in (0o400, 0o600)
            or info.st_size < 0 or info.st_size > limit):
        raise VaultError("file must be private, bounded, regular and have one link")


def _read_checked(parent: int, name: str, limit: int) -> tuple[bytes, os.stat_result]:
    if type(limit) is not int or not 0 < limit <= MAX_VAULT_BYTES:
        raise VaultError("invalid input size limit")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
    fd = -1
    try:
        fd = os.open(name, flags, dir_fd=parent)
        before = os.fstat(fd)
        _private_regular(before, limit)
        data = bytearray()
        while len(data) <= limit:
            part = os.read(fd, min(65536, limit + 1 - len(data)))
            if not part:
                break
            data.extend(part)
        after = os.fstat(fd)
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (len(data) != before.st_size or len(data) > limit
                or _identity(before) != _identity(after)
                or _identity(after) != _identity(current)):
            raise VaultError("file changed while being read")
        return bytes(data), after
    except VaultError:
        raise
    except OSError as exc:
        raise VaultError("file is missing or unsafe") from exc
    finally:
        if fd >= 0:
            os.close(fd)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except Exception as exc:
        raise VaultError("vault encoding is invalid") from exc


def _validate_passphrase(value: bytes) -> None:
    if type(value) is not bytes or not 16 <= len(value) <= 4096:
        raise VaultError("passphrase must be 16-4096 bytes")
    if b"\x00" in value or b"\n" in value or b"\r" in value:
        raise VaultError("passphrase file must contain one line without NUL bytes")


def read_private_file(path: Path, *, max_bytes: int = MAX_SECRET_BYTES) -> bytes:
    """Read exact bytes through no-follow descriptors; never modify the input."""
    with _parent_fd(path) as (parent, name):
        data, _ = _read_checked(parent, name, max_bytes)
        return data


def _trusted_openssl_fd() -> int:
    # Deliberately narrow Linux-only executable lookup: do not run a command
    # found in a caller-controlled PATH or follow an executable symlink.
    if not sys.platform.startswith("linux") or not os.path.isdir("/proc/self/fd"):
        raise VaultError("trusted local encryption service is unavailable")
    fd = -1
    try:
        with _parent_fd(OPENSSL_PATH) as (parent, name):
            directory = os.fstat(parent)
            if directory.st_uid != 0 or stat.S_IMODE(directory.st_mode) & 0o022:
                raise VaultError("trusted local encryption service is unavailable")
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0), dir_fd=parent)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0
                    or stat.S_IMODE(info.st_mode) & 0o022 or not info.st_mode & 0o111):
                raise VaultError("trusted local encryption service is unavailable")
        return fd
    except (OSError, VaultError) as exc:
        if fd >= 0:
            os.close(fd)
        raise VaultError("trusted local encryption service is unavailable") from exc


def _openssl(data: bytes, passphrase: bytes, *, decrypt: bool) -> bytes:
    read_fd = write_fd = executable_fd = -1
    try:
        executable_fd = _trusted_openssl_fd()
        read_fd, write_fd = os.pipe()
        remaining = memoryview(passphrase)
        while remaining:
            written = os.write(write_fd, remaining)
            if written <= 0:
                raise VaultError("local encryption service failed")
            remaining = remaining[written:]
        os.close(write_fd)
        write_fd = -1
        command = [
            f"/proc/self/fd/{executable_fd}", "enc", "-aes-256-cbc", "-pbkdf2", "-iter",
            str(PBKDF2_ITERATIONS), "-md", "sha256", "-pass", f"fd:{read_fd}",
        ]
        command.append("-d" if decrypt else "-salt")
        result = subprocess.run(
            command,
            input=data,
            capture_output=True,
            pass_fds=(read_fd, executable_fd),
            env={"PATH": "/usr/bin:/bin", "LANG": "C", "LC_ALL": "C"},
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise VaultError("local encryption service failed") from exc
    finally:
        if read_fd >= 0:
            os.close(read_fd)
        if write_fd >= 0:
            os.close(write_fd)
        if executable_fd >= 0:
            os.close(executable_fd)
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


def _json_object(data: bytes) -> dict[str, Any]:
    def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    try:
        result = json.loads(data, object_pairs_hook=unique_pairs)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise VaultError("vault JSON is invalid") from exc
    if not isinstance(result, dict):
        raise VaultError("vault JSON is invalid")
    return result


def _open(doc: dict[str, Any], passphrase: bytes) -> dict[str, Any]:
    required = {"version", "cipher", "pbkdf2_iterations", "mac_salt", "ciphertext", "mac"}
    if (set(doc) != required or type(doc.get("version")) is not int
            or doc["version"] != FORMAT_VERSION
            or doc.get("cipher") != "aes-256-cbc+encrypt-then-hmac-sha256"
            or any(type(doc.get(key)) is not str for key in ("mac_salt", "ciphertext", "mac"))):
        raise VaultError("vault format is invalid")
    if type(doc.get("pbkdf2_iterations")) is not int or doc["pbkdf2_iterations"] != PBKDF2_ITERATIONS:
        raise VaultError("vault KDF policy is invalid")
    salt = _unb64(doc["mac_salt"])
    supplied_mac = _unb64(doc["mac"])
    if len(salt) != 16 or len(supplied_mac) != hashlib.sha256().digest_size:
        raise VaultError("vault authentication or decryption failed")
    expected = hmac.new(_mac_key(passphrase, salt), _mac_message(doc), hashlib.sha256).digest()
    if not hmac.compare_digest(expected, supplied_mac):
        raise VaultError("vault authentication or decryption failed")
    plaintext = _openssl(_unb64(doc["ciphertext"]), passphrase, decrypt=True)
    payload = _json_object(plaintext)
    if not isinstance(payload.get("entries"), dict):
        raise VaultError("vault payload is invalid")
    return payload


def _cleanup_stage(parent: int, name: str, created: os.stat_result) -> None:
    """Unlink only the random staging inode created by this invocation."""
    try:
        current = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (not stat.S_ISREG(current.st_mode) or current.st_uid != os.geteuid()
            or (current.st_dev, current.st_ino) != (created.st_dev, created.st_ino)):
        raise VaultError("vault stage identity changed; inspect before retry")
    os.unlink(name, dir_fd=parent)


def _write_atomic(parent: int, name: str, doc: dict[str, Any],
                  expected: os.stat_result | None) -> None:
    data = (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode("utf-8")
    if len(data) > MAX_VAULT_BYTES:
        raise VaultError("vault would exceed its size limit")
    stage = ".vault-stage-" + os.urandom(16).hex()
    fd = -1
    created = None
    published = False
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
             | getattr(os, "O_CLOEXEC", 0))
    try:
        fd = os.open(stage, flags, 0o600, dir_fd=parent)
        os.fchmod(fd, 0o600)
        created = os.fstat(fd)
        _private_regular(created, MAX_VAULT_BYTES)
        remaining = memoryview(data)
        while remaining:
            written = os.write(fd, remaining)
            if written <= 0:
                raise VaultError("vault stage write failed")
            remaining = remaining[written:]
        os.fsync(fd)
        written_info = os.fstat(fd)
        if written_info.st_size != len(data) or written_info.st_nlink != 1:
            raise VaultError("vault stage changed during write")
        directory = os.fstat(parent)
        if directory.st_uid != os.geteuid() or stat.S_IMODE(directory.st_mode) != 0o700:
            raise VaultError("vault directory permissions changed")
        if expected is None:
            # Atomic no-clobber publication; even a dangling link blocks creation.
            os.link(stage, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
            published = True
            _cleanup_stage(parent, stage, created)
        else:
            current = os.stat(name, dir_fd=parent, follow_symlinks=False)
            _private_regular(current, MAX_VAULT_BYTES)
            if _identity(current) != _identity(expected):
                raise VaultError("vault changed while update was prepared")
            # Cooperative writers hold the directory lock. This is not an atomic
            # compare-and-swap against a malicious or noncooperating writer.
            os.rename(stage, name, src_dir_fd=parent, dst_dir_fd=parent)
            published = True
        final = os.stat(name, dir_fd=parent, follow_symlinks=False)
        _private_regular(final, MAX_VAULT_BYTES)
        if (final.st_dev, final.st_ino) != (created.st_dev, created.st_ino):
            raise VaultError("vault changed after publication; inspect before retry")
        os.fsync(parent)
    except FileExistsError as exc:
        message = ("vault staging collision; nothing was replaced" if fd < 0
                   else "vault already exists or is an unsafe link")
        raise VaultError(message) from exc
    except VaultError as exc:
        if published:
            raise VaultError("vault write may have completed; inspect before retry") from exc
        raise
    except OSError as exc:
        message = ("vault write may have completed; inspect before retry"
                   if published else "vault write failed without replacing the vault")
        raise VaultError(message) from exc
    finally:
        if fd >= 0:
            os.close(fd)
        if created is not None:
            try:
                _cleanup_stage(parent, stage, created)
            except (OSError, VaultError):
                # Preserve an unverified leftover rather than deleting another path.
                pass


def _valid_name(name: object) -> bool:
    return (type(name) is str and 0 < len(name) <= 100
            and all(c in "abcdefghijklmnopqrstuvwxyz0123456789._-" for c in name))


def _load_at(parent: int, name: str, passphrase: bytes) -> tuple[dict[str, Any], os.stat_result]:
    data, info = _read_checked(parent, name, MAX_VAULT_BYTES)
    payload = _open(_json_object(data), passphrase)
    entries = payload["entries"]
    if any(not _valid_name(key) or type(value) is not str for key, value in entries.items()):
        raise VaultError("vault entry metadata is invalid")
    return payload, info


def initialize(path: Path, passphrase: bytes) -> None:
    _validate_passphrase(passphrase)
    with _parent_fd(path, private=True, create_private_parent=True) as (parent, name):
        with _directory_lock(parent, exclusive=True):
            try:
                os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise VaultError("vault already exists or is an unsafe link")
            now = datetime.now(timezone.utc).isoformat()
            _write_atomic(parent, name,
                          _seal({"created_at": now, "updated_at": now, "entries": {}}, passphrase), None)


def list_entries(path: Path, passphrase: bytes) -> list[str]:
    return sorted(_load(path, passphrase)["entries"])


def put(path: Path, passphrase: bytes, name: str, value: bytes) -> list[str]:
    _validate_passphrase(passphrase)
    if not _valid_name(name):
        raise VaultError("secret name is invalid")
    if type(value) is not bytes or not value or len(value) > MAX_SECRET_BYTES:
        raise VaultError("secret value is empty or too large")
    with _parent_fd(path, private=True) as (parent, leaf):
        with _directory_lock(parent, exclusive=True):
            payload, expected = _load_at(parent, leaf, passphrase)
            if stat.S_IMODE(expected.st_mode) != 0o600:
                raise VaultError("vault is read-only")
            if name in payload["entries"]:
                raise VaultError("entry already exists; replacement is disabled")
            payload["entries"][name] = _b64(value)
            payload["updated_at"] = datetime.now(timezone.utc).isoformat()
            _write_atomic(parent, leaf, _seal(payload, passphrase), expected)
            return sorted(payload["entries"])


def get(path: Path, passphrase: bytes, name: str) -> bytes:
    if not _valid_name(name):
        raise VaultError("secret name is invalid")
    payload = _load(path, passphrase)
    if name not in payload["entries"]:
        raise VaultError("secret entry does not exist")
    value = _unb64(payload["entries"][name])
    if not value or len(value) > MAX_SECRET_BYTES:
        raise VaultError("vault entry is invalid")
    return value


def _load(path: Path, passphrase: bytes) -> dict[str, Any]:
    _validate_passphrase(passphrase)
    with _parent_fd(path, private=True) as (parent, name):
        with _directory_lock(parent, exclusive=False):
            payload, _ = _load_at(parent, name, passphrase)
            return payload


def locked_status(path: Path) -> tuple[bool, bool]:
    """Check presence and permissions only, not the vault contents or validity."""
    with _parent_fd(path, private=True) as (parent, name):
        with _directory_lock(parent, exclusive=False):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
            try:
                fd = os.open(name, flags, dir_fd=parent)
                try:
                    info = os.fstat(fd)
                    _private_regular(info, MAX_VAULT_BYTES)
                    current = os.stat(name, dir_fd=parent, follow_symlinks=False)
                    if _identity(info) != _identity(current):
                        raise VaultError("vault changed during status check")
                    return True, stat.S_IMODE(info.st_mode) == 0o600
                finally:
                    os.close(fd)
            except OSError as exc:
                raise VaultError("vault is missing or unsafe") from exc


def shred_input(path: Path) -> None:
    """Do not destroy inputs until aliasing and race safety are reviewed."""
    raise VaultError("input consumption is disabled pending vault hardening")
