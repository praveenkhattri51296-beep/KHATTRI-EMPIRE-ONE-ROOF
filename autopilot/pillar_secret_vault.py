"""Per-pillar facade for the repository's owner-operated local secret vault.

Only CH2, Facebook, Instagram and CH3 receive independent vault paths here.
This facade enforces namespace and path separation, but it does not turn the
local encrypted-file implementation into a managed secret store. Do not put
live production credentials in this prototype; use one externally managed,
least-privilege store and identity per pillar after independent review.
"""
from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from autopilot import secret_vault
from autopilot.secret_vault import VaultError

MANAGED_PILLARS = frozenset({"CH2", "FACEBOOK", "INSTAGRAM", "CH3"})
_ENTRY_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")


class PillarVaultError(VaultError):
    """A requested local secret operation crosses the per-pillar boundary."""


class PillarSecretVault:
    """Expose one existing local encrypted vault with an immutable pillar scope."""

    def __init__(self, root: Path, pillar: str):
        if type(pillar) is not str or pillar not in MANAGED_PILLARS:
            raise PillarVaultError("pillar vault is outside the managed non-CH1 scope")
        if not isinstance(root, (str, Path)) or not str(root):
            raise PillarVaultError("pillar vault root is invalid")
        self.root = Path(root)
        self.pillar = pillar
        self._namespace = pillar.lower() + "."
        self.path = self.root / pillar.lower() / "vault.json.enc"

    def _entry_name(self, name: str) -> None:
        if (
            type(name) is not str
            or not _ENTRY_NAME.fullmatch(name)
            or not name.startswith(self._namespace)
            or len(name) <= len(self._namespace)
            or name[-1] in ".-_"
        ):
            raise PillarVaultError("secret name must stay inside this pillar namespace")

    def _validate_root(self) -> None:
        # The root is caller-provisioned. Walk it without following symlinks,
        # then independently enforce the private-directory policy rather than
        # relying on the lower-level helper to reject an unsafe mode.
        try:
            with secret_vault._parent_fd(self.root / "root-check", private=True):
                pass
            info = self.root.stat(follow_symlinks=False)
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o700
            ):
                raise PillarVaultError("pillar vault root must be owner-private with mode 0700")
        except PillarVaultError:
            raise
        except (OSError, VaultError) as exc:
            raise PillarVaultError("pillar vault root is missing or unsafe") from exc

    def initialize(self, passphrase: bytes) -> None:
        """Create this pillar's vault without replacing an existing file."""
        self._validate_root()
        try:
            secret_vault.initialize(self.path, passphrase)
        except VaultError as exc:
            raise PillarVaultError(str(exc)) from exc

    def put(self, passphrase: bytes, name: str, value: bytes) -> list[str]:
        """Add one secret; replacement remains disabled by the underlying vault."""
        self._entry_name(name)
        self._validate_root()
        try:
            existing = secret_vault.list_entries(self.path, passphrase)
            if any(not entry.startswith(self._namespace) for entry in existing):
                raise PillarVaultError("vault contains an entry outside this pillar namespace")
            entries = secret_vault.put(self.path, passphrase, name, value)
        except VaultError as exc:
            if isinstance(exc, PillarVaultError):
                raise
            raise PillarVaultError(str(exc)) from exc
        if any(not entry.startswith(self._namespace) for entry in entries):
            raise PillarVaultError("vault contains an entry outside this pillar namespace")
        return entries

    def get(self, passphrase: bytes, name: str) -> bytes:
        """Read one namespaced secret for a caller already authorized by its runtime."""
        self._entry_name(name)
        self._validate_root()
        try:
            entries = secret_vault.list_entries(self.path, passphrase)
            if any(not entry.startswith(self._namespace) for entry in entries):
                raise PillarVaultError("vault contains an entry outside this pillar namespace")
            return secret_vault.get(self.path, passphrase, name)
        except VaultError as exc:
            if isinstance(exc, PillarVaultError):
                raise
            raise PillarVaultError(str(exc)) from exc

    def list_entries(self, passphrase: bytes) -> list[str]:
        """Return names only, after enforcing that all entries belong to this pillar."""
        self._validate_root()
        try:
            entries = secret_vault.list_entries(self.path, passphrase)
        except VaultError as exc:
            raise PillarVaultError(str(exc)) from exc
        if any(not entry.startswith(self._namespace) for entry in entries):
            raise PillarVaultError("vault contains an entry outside this pillar namespace")
        return entries

    def locked_status(self) -> tuple[bool, bool]:
        """Report presence and file permissions only; this does not validate contents."""
        self._validate_root()
        try:
            return secret_vault.locked_status(self.path)
        except VaultError as exc:
            raise PillarVaultError(str(exc)) from exc
