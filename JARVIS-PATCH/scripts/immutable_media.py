"""Linux-only immutable in-memory media snapshot, experimental and not wired live.

The snapshot is sealed against writes and resizing before it is passed to a
consumer. Fails closed when sealing is unavailable. Caller must keep the context
open while consuming the returned /proc/self/fd path. No network operations.
This is not a substitute for approved media or cross-host production tests.
"""
import contextlib
import hashlib
import os
import re

class SnapshotError(Exception):
    pass

@contextlib.contextmanager
def snapshot(path, *, expected_sha256, expected_size, max_bytes):
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256):
        raise SnapshotError('Expected digest required')
    if (type(expected_size) is not int or type(max_bytes) is not int or
            expected_size <= 0 or max_bytes <= 0 or expected_size > max_bytes):
        raise SnapshotError('Invalid size or snapshot exceeds limit')
    fd = None
    try:
        try:
            import fcntl
            required = ('F_ADD_SEALS', 'F_GET_SEALS', 'F_SEAL_WRITE', 'F_SEAL_GROW', 'F_SEAL_SHRINK', 'F_SEAL_SEAL')
            if not hasattr(os, 'memfd_create') or not hasattr(os, 'MFD_ALLOW_SEALING') or any(not hasattr(fcntl, k) for k in required):
                raise SnapshotError('Immutable snapshot unavailable')
            fd = os.memfd_create('jarvis-reviewed-media', os.MFD_ALLOW_SEALING | getattr(os, 'MFD_CLOEXEC', 0))
            h = hashlib.sha256(); total = 0
            with open(path, 'rb') as source:
                while True:
                    block = source.read(1024 * 1024)
                    if not block:
                        break
                    total += len(block)
                    if total > expected_size:
                        raise SnapshotError('Media size mismatch')
                    h.update(block)
                    view = memoryview(block)
                    while view:
                        n = os.write(fd, view)
                        if n <= 0:
                            raise SnapshotError('Snapshot write failed')
                        view = view[n:]
            if total != expected_size or h.hexdigest() != expected_sha256:
                raise SnapshotError('Media digest or size mismatch')
            seals = fcntl.F_SEAL_WRITE | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
            fcntl.fcntl(fd, fcntl.F_ADD_SEALS, seals)
            if (fcntl.fcntl(fd, fcntl.F_GET_SEALS) & seals) != seals:
                raise SnapshotError('Snapshot seal incomplete')
            proc_path = f'/proc/self/fd/{fd}'
            if not os.path.isfile(proc_path):
                raise SnapshotError('Snapshot path unavailable')
            sealed_hash = hashlib.sha256()
            with open(proc_path, 'rb') as sealed:
                for block in iter(lambda: sealed.read(1024 * 1024), b''):
                    sealed_hash.update(block)
            if os.fstat(fd).st_size != expected_size or sealed_hash.hexdigest() != expected_sha256:
                raise SnapshotError('Sealed snapshot mismatch')
        except SnapshotError:
            raise
        except (OSError, ImportError, AttributeError):
            raise SnapshotError('Immutable snapshot unavailable') from None
        yield proc_path
    finally:
        if fd is not None:
            os.close(fd)
