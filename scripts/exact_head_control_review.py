"""Fail-closed consistency review of candidate source and control metadata.

Matching local documents, files and index entries are not independent approval
or proof of exact HEAD. This module does not authorize checkout.
"""

import hashlib
import json

BASE_SHA = "867d4700ee98deb58f80f634fd5f6bdc2d3fd63f"
TREE_METADATA_SHA256 = "d220ccf1dee76f76dea8497118f1bc6ebdf37f1c125663abcc96e829e07a1593"
POLICY_SHA256 = "0984b69272f46541188d169fede4881d74ab0528cbb0aee7f6c6b250cd18c412"
SCHEMA = "PINNED_CONTROL_BINDING_V1"
WORKFLOW_PATH = ".github/workflows/control-plane.yml"
ALLOWLIST_PATH = "config/reviewed-source-allowlist.json"

_CONTEXT = {
    "base_commit": BASE_SHA,
    "tree_metadata_sha256": TREE_METADATA_SHA256,
    "policy_sha256": POLICY_SHA256,
}
_RECORD_FIELDS = frozenset({
    "schema", "base_commit", "path", "base_tree_presence", "base_mode",
    "candidate_mode", "classification", "checkout_authorized", "policy_sha256",
})
_BINDING_DIGESTS = {
    WORKFLOW_PATH: "671e9790cb4fcfd4ea750dbba3ee905e1f58933ad35022d8de0aeb2f0972bb6a",
    ALLOWLIST_PATH: "2453b78dda929e503f9da1f8223401c66a9adc91679bbf372ee1eb4bc40ccf51",
}


def _expected(path):
    if path == WORKFLOW_PATH:
        presence, mode = "TRACKED", "100644"
    elif path == ALLOWLIST_PATH:
        presence, mode = "ABSENT", None
    else:
        return None
    return {
        "schema": SCHEMA,
        "base_commit": BASE_SHA,
        "path": path,
        "base_tree_presence": presence,
        "base_mode": mode,
        "candidate_mode": "UNOBSERVED",
        "classification": "UNKNOWN_BLOCKED",
        "checkout_authorized": False,
        "policy_sha256": POLICY_SHA256,
    }


def _decision(status, reason):
    return {
        "status": status,
        "reason": reason,
        "checkout_authorized": False,
        "classifications": {
            "workflow": "UNKNOWN_BLOCKED",
            "allowlist": "UNKNOWN_BLOCKED",
        },
    }


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite JSON value")


def default_classification(_path):
    """No path is authorized by this proposal reviewer."""
    return "UNKNOWN_BLOCKED"


def assess_json(raw, binding_raw=None, allowlist_raw=None):
    """Validate a review envelope without treating it as an attestation.

    Matching metadata is still UNBOUND. Any malformed, extra, ambiguous, stale,
    or authorization-bearing input is BLOCKED. No result grants checkout.
    """
    if type(raw) is not str or len(raw) > 16384:
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs,
                           parse_constant=_reject_constant)
    except (TypeError, ValueError, RecursionError, UnicodeError):
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    if type(value) is not dict or set(value) != {"context", "records"}:
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    context, records = value["context"], value["records"]
    if type(context) is not dict or context != _CONTEXT:
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    if type(records) is not list or len(records) != 2:
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    seen = set()
    for item in records:
        if type(item) is not dict or set(item) != _RECORD_FIELDS:
            return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
        path = item.get("path")
        if type(path) is not str or path in seen:
            return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
        expected = _expected(path)
        if expected is None or item != expected or item["checkout_authorized"] is not False:
            return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
        canonical = json.dumps(item, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=True).encode("ascii")
        if hashlib.sha256(canonical).hexdigest() != _BINDING_DIGESTS[path]:
            return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
        seen.add(path)
    if seen != {WORKFLOW_PATH, ALLOWLIST_PATH}:
        return _decision("BLOCKED", "INVALID_CONTROL_METADATA")
    if binding_raw is not None or allowlist_raw is not None:
        return _assess_owner_binding(raw, binding_raw, allowlist_raw)
    return _decision("UNBOUND", "INDEPENDENT_ATTESTATION_REQUIRED")

# These pins identify candidate documents for consistency checking only. The
# owner authorized the original 20 exact sources; four candidate pins changed.
# Neither these pins nor the generated binding prove approval of the revised
# sources or controls, an independent attestation, or the current HEAD.
OWNER_PROPOSAL_SHA256 = "52e9f1a0ed32c528972670834ef6a7643c1da1a6b01b71cd0c52496826c77a1a"
OWNER_ORIGINAL_ALLOWLIST_SHA256 = "0a475b69e944d2b568976c4d2b43d7d724a85e707c8433feb9ff49238d2009ba"
OWNER_BINDING_SHA256 = "3a04258b45839a220770e07993a67054d6e7c6870b074888d771413abe41aef4"
OWNER_BINDING_PATH = "config/owner-control-binding.json"
OWNER_PROPOSAL_PATH = "config/unattested-control-binding-proposals.json"
OWNER_WORKFLOW_PATH = ".github/workflows/control-plane.yml"
OWNER_SCOPE = "CANDIDATE_SOURCE_PINS_UNATTESTED"
# Preserve the existing protected and unverified-package exclusions. These
# names are used only for no-follow presence and path checks, not blob reads.
_PROTECTED_PATHS = frozenset((
    "personal-vault/Owner-Secure-Vault-v2.zip",
    "personal-vault/PACKAGE-SHA256.txt",
    "owner-control-center/Owner-Secure-Control-Center-v1.9.zip",
    "owner-control-center/PACKAGE-SHA256.txt",
    "owner-safe-archive/Owner-Safe-Archive-v1.zip",
    "owner-safe-archive/ARCHIVE-MANIFEST-SHA256.json",
    "owner-safe-archive/PACKAGE-SHA256.txt",
    "state/google-drive-owner-safe-archive-2026-11-13.json",
    "state/google-drive-owner-vault-backup-2026-11-13.json",
    "state/restore-receipt.json",
    "state/tracked-archive-provenance-2026-11-13.json",
    "channel1-dark-v3/branding/unfortunately-human-branding-pack.zip",
    "channel1-dark-v3/branding/SHA256SUMS.txt",
    "bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip",
    "bridge/ch1-policy-diagnostic/PACKAGE-SHA256.txt",
    "bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip",
    "bridge/ch1-verifier-v10/PACKAGE-SHA256.txt",
    "bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip",
    "bridge/ch1-verifier/PACKAGE-SHA256.txt",
    "owner-guardian/Owner-Guardian-v4.zip",
    "owner-guardian/PACKAGE-SHA256.txt",
    "owner-guardian/SHA256SUMS.txt",
))


def _binding_failure(reason="OWNER_BINDING_INVALID"):
    return _decision("BLOCKED", reason)


def _owner_paths_commitment(paths):
    data = json.dumps(paths, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _owner_document(raw):
    if type(raw) is not bytes or len(raw) > 500000:
        raise ValueError("OWNER_BINDING_INVALID")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)


def _owner_path_valid(path):
    return (
        type(path) is str and bool(path) and not path.startswith("/")
        and "\\" not in path and "\x00" not in path
        and not any(ord(c) < 32 or ord(c) == 127 for c in path)
        and all(part not in ("", ".", "..", ".git") for part in path.split("/"))
        and path not in _PROTECTED_PATHS
    )


def _owner_sources(document):
    import re
    if type(document) is not dict:
        raise ValueError("OWNER_ALLOWLIST_INVALID")
    if (document.get("scope") != OWNER_SCOPE
            or document.get("checkout_authorized") is not False
            or document.get("separate_binding_verified") is not False
            or document.get("complete_for_full_validation") is not False
            or document.get("historical_aliases_checked") is not False):
        raise ValueError("OWNER_ALLOWLIST_INVALID")
    separate = document.get("separately_bound_paths")
    if type(separate) is not list or len(separate) != 2 or not all(type(x) is str for x in separate):
        raise ValueError("OWNER_ALLOWLIST_INVALID")
    if set(separate) != {OWNER_WORKFLOW_PATH, ALLOWLIST_PATH}:
        raise ValueError("OWNER_ALLOWLIST_INVALID")
    entries = document.get("sources")
    if type(entries) is not list or len(entries) != 20:
        raise ValueError("OWNER_ALLOWLIST_INVALID")
    seen = set()
    for i, entry in enumerate(entries):
        if type(entry) is not dict or set(entry) != {"path", "mode", "sha256", "git_oid"}:
            raise ValueError("OWNER_ALLOWLIST_INVALID")
        path = entry["path"]
        role = "config/" if i == 0 else "scripts/" if i <= 10 else "tests/"
        if (not _owner_path_valid(path) or not path.startswith(role) or path in seen
                or path in (OWNER_BINDING_PATH, OWNER_PROPOSAL_PATH, ALLOWLIST_PATH)
                or entry["mode"] not in ("100644", "100755")
                or type(entry["sha256"]) is not str or re.fullmatch(r"[0-9a-f]{64}", entry["sha256"]) is None
                or type(entry["git_oid"]) is not str or re.fullmatch(r"[0-9a-f]{40}", entry["git_oid"]) is None):
            raise ValueError("OWNER_ALLOWLIST_INVALID")
        seen.add(path)
    return entries


def _assess_owner_binding(raw, binding_raw, allowlist_raw):
    import hmac
    import re
    try:
        if (type(raw) is not str or type(binding_raw) is not bytes or type(allowlist_raw) is not bytes
                or not hmac.compare_digest(hashlib.sha256(raw.encode("utf-8")).hexdigest(), OWNER_PROPOSAL_SHA256)
                or not hmac.compare_digest(hashlib.sha256(binding_raw).hexdigest(), OWNER_BINDING_SHA256)):
            return _binding_failure()
        binding = _owner_document(binding_raw)
        keys = {"schema", "base_commit", "proposal_sha256", "original_allowlist_sha256",
                "revised_allowlist_sha256", "original_paths_sha256", "candidate_source_count",
                "workflow_path", "workflow_mode", "workflow_sha256", "workflow_git_oid", "workflow_base_git_oid",
                "source_checkout_authorized", "control_checkout_authorized",
                "protected_zip_access_authorized", "history_sweep_authorized"}
        if (type(binding) is not dict or set(binding) != keys
                or binding["schema"] != "candidate-control-binding-v1"
                or binding["base_commit"] != BASE_SHA
                or binding["proposal_sha256"] != OWNER_PROPOSAL_SHA256
                or binding["original_allowlist_sha256"] != OWNER_ORIGINAL_ALLOWLIST_SHA256
                or type(binding["candidate_source_count"]) is not int or binding["candidate_source_count"] != 20
                or binding["source_checkout_authorized"] is not False
                or binding["control_checkout_authorized"] is not False
                or binding["workflow_path"] != OWNER_WORKFLOW_PATH
                or binding["workflow_mode"] not in ("100644", "100755")
                or binding["protected_zip_access_authorized"] is not False
                or binding["history_sweep_authorized"] is not False):
            return _binding_failure()
        for key in ("revised_allowlist_sha256", "original_paths_sha256", "workflow_sha256"):
            if type(binding[key]) is not str or re.fullmatch(r"[0-9a-f]{64}", binding[key]) is None:
                return _binding_failure()
        for key in ("workflow_git_oid", "workflow_base_git_oid"):
            if type(binding[key]) is not str or re.fullmatch(r"[0-9a-f]{40}", binding[key]) is None:
                return _binding_failure()
        if not hmac.compare_digest(hashlib.sha256(allowlist_raw).hexdigest(), binding["revised_allowlist_sha256"]):
            return _binding_failure()
        entries = _owner_sources(_owner_document(allowlist_raw))
        if not hmac.compare_digest(_owner_paths_commitment([x["path"] for x in entries]), binding["original_paths_sha256"]):
            return _binding_failure()
        result = _decision("UNBOUND", "INDEPENDENT_ATTESTATION_AND_HEAD_REQUIRED")
        # Self-pinned candidate documents establish consistency, not authority.
        result["candidate_scope"] = "20_CURRENT_SOURCE_PATHS"
        result["control_checkout_authorized"] = False
        result["protected_zip_access_authorized"] = False
        result["history_sweep_authorized"] = False
        result["independent_attestation_verified"] = False
        result["head_verified"] = False
        result["head_index_matches_supplied_pin"] = False
        result["workflow_base_oid_matches"] = False
        result["source_count"] = len(entries)
        return result
    except (ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        return _binding_failure()


def _owner_identity(st):
    return (st.st_dev, st.st_ino, st.st_mode, st.st_nlink, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def _owner_open_parent(root_fd, path):
    import os
    import stat
    if not _owner_path_valid(path):
        raise ValueError("OWNER_SOURCE_UNSAFE")
    parts = path.split("/")
    current = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            before = os.stat(part, dir_fd=current, follow_symlinks=False)
            if not stat.S_ISDIR(before.st_mode):
                raise ValueError("OWNER_SOURCE_UNSAFE")
            nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            if _owner_identity(before) != _owner_identity(os.fstat(nxt)):
                os.close(nxt)
                raise ValueError("OWNER_SOURCE_CHANGED")
            os.close(current)
            current = nxt
        return current, parts[-1]
    except BaseException:
        os.close(current)
        raise


def _owner_stat_beneath(root_fd, path):
    import os
    import stat
    parent, name = _owner_open_parent(root_fd, path)
    try:
        st = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError("OWNER_SOURCE_UNSAFE")
        return _owner_identity(st)
    finally:
        os.close(parent)


def _owner_read_beneath(root_fd, path, maximum, mode=None):
    import os
    import stat
    parent, name = _owner_open_parent(root_fd, path)
    fd = None
    try:
        before = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or before.st_size < 0 or before.st_size > maximum
                or (mode is not None and stat.S_IMODE(before.st_mode) != int(mode[-3:], 8))):
            raise ValueError("OWNER_SOURCE_UNSAFE")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        if _owner_identity(before) != _owner_identity(os.fstat(fd)):
            raise ValueError("OWNER_SOURCE_CHANGED")
        data = bytearray()
        while len(data) < before.st_size:
            chunk = os.read(fd, min(65536, before.st_size - len(data)))
            if not chunk:
                raise ValueError("OWNER_SOURCE_CHANGED")
            data.extend(chunk)
        if (os.read(fd, 1) or _owner_identity(before) != _owner_identity(os.fstat(fd))
                or _owner_identity(before) != _owner_identity(os.stat(name, dir_fd=parent, follow_symlinks=False))):
            raise ValueError("OWNER_SOURCE_CHANGED")
        return bytes(data), _owner_identity(before)
    finally:
        if fd is not None:
            os.close(fd)
        os.close(parent)


def _owner_git_metadata(root, *args):
    """Run one bounded Git metadata command without inherited Git configuration."""
    import os
    import subprocess

    env = {
        "PATH": "/usr/bin:/bin", "LC_ALL": "C", "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1",
        "GIT_OPTIONAL_LOCKS": "0", "GIT_ALLOW_PROTOCOL": "",
    }
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                           "-c", "core.hooksPath=/dev/null", *args], cwd=root, env=env,
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=10, check=False)


def _owner_exact_head_index(root, expected_head):
    """Compare a supplied HEAD pin and its index using current-tree metadata.

    This is not owner approval, an attestation, a worktree cleanliness check,
    or permission to open protected objects. The caller must obtain the expected
    commit from an independent source, such as an exact PR event.
    """
    import re
    import subprocess

    if type(expected_head) is not str or re.fullmatch(r"[0-9a-f]{40}", expected_head) is None:
        return False
    try:
        first = _owner_git_metadata(root, "rev-parse", "--verify", "HEAD^{commit}")
        if first.returncode != 0 or first.stdout != expected_head.encode("ascii") + b"\n":
            return False
        # --cached compares tree/index metadata only: no worktree blob content,
        # rename detection, external diff driver, text conversion, or history walk.
        diff = _owner_git_metadata(root, "diff-index", "--cached", "--quiet", "--no-renames",
                                   "--no-ext-diff", "--no-textconv", "HEAD", "--")
        last = _owner_git_metadata(root, "rev-parse", "--verify", "HEAD^{commit}")
        return diff.returncode == 0 and last.returncode == 0 and last.stdout == first.stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def _owner_base_workflow_matches(root, base_commit, expected_oid):
    """Compare the named workflow entry in one exact base tree; never open a blob."""
    import re
    import subprocess

    if any(type(value) is not str or re.fullmatch(r"[0-9a-f]{40}", value) is None
           for value in (base_commit, expected_oid)):
        return False
    try:
        entry = _owner_git_metadata(root, "--literal-pathspecs", "ls-tree", "-z", "--full-tree",
                                    base_commit, "--", OWNER_WORKFLOW_PATH)
        expected = (b"100644 blob " + expected_oid.encode("ascii") + b"\t"
                    + OWNER_WORKFLOW_PATH.encode("ascii") + b"\0")
        return entry.returncode == 0 and entry.stdout == expected
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def verify_owner_binding(root, expected_head=None):
    import os
    import stat
    root_fd = None
    try:
        path = os.path.abspath(os.fspath(root))
        current = os.path.sep
        for part in path.split(os.path.sep)[1:]:
            if part:
                current = os.path.join(current, part)
                if not stat.S_ISDIR(os.lstat(current).st_mode):
                    return _binding_failure("OWNER_ROOT_UNSAFE")
        before = os.lstat(path)
        if not stat.S_ISDIR(before.st_mode):
            return _binding_failure("OWNER_ROOT_UNSAFE")
        root_fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        root_identity = _owner_identity(os.fstat(root_fd))
        if root_identity != _owner_identity(before):
            return _binding_failure("OWNER_ROOT_CHANGED")
        snapshots = []
        proposal, p = _owner_read_beneath(root_fd, OWNER_PROPOSAL_PATH, 500000)
        snapshots.append((OWNER_PROPOSAL_PATH, p))
        binding, b = _owner_read_beneath(root_fd, OWNER_BINDING_PATH, 500000)
        snapshots.append((OWNER_BINDING_PATH, b))
        allowlist, a = _owner_read_beneath(root_fd, ALLOWLIST_PATH, 500000)
        snapshots.append((ALLOWLIST_PATH, a))
        decision = assess_json(proposal.decode("utf-8"), binding, allowlist)
        if (decision.get("status") != "UNBOUND"
                or decision.get("reason") != "INDEPENDENT_ATTESTATION_AND_HEAD_REQUIRED"):
            return decision
        entries = _owner_sources(_owner_document(allowlist))
        expected_index = dict(_owner_index_pin(rel, data, snap) for rel, data, snap in (
            (OWNER_PROPOSAL_PATH, proposal, p),
            (OWNER_BINDING_PATH, binding, b),
            (ALLOWLIST_PATH, allowlist, a),
        ))
        reviewer_path = "scripts/exact_head_control_review.py"
        reviewer_data, reviewer_snapshot = _owner_read_beneath(root_fd, reviewer_path, 2000000)
        snapshots.append((reviewer_path, reviewer_snapshot))
        index_path, index_pin = _owner_index_pin(reviewer_path, reviewer_data, reviewer_snapshot)
        expected_index[index_path] = index_pin
        binding_document = _owner_document(binding)
        workflow, workflow_snapshot = _owner_read_beneath(
            root_fd, OWNER_WORKFLOW_PATH, 2000000, binding_document["workflow_mode"]
        )
        workflow_header = b"blob " + str(len(workflow)).encode("ascii") + b"\0"
        if (hashlib.sha256(workflow).hexdigest() != binding_document["workflow_sha256"]
                or hashlib.sha1(workflow_header + workflow).hexdigest() != binding_document["workflow_git_oid"]):
            return _binding_failure("OWNER_CONTROL_PIN_MISMATCH")
        snapshots.append((OWNER_WORKFLOW_PATH, workflow_snapshot))
        expected_index[os.fsencode(OWNER_WORKFLOW_PATH)] = (
            binding_document["workflow_mode"], binding_document["workflow_git_oid"]
        )
        identities = set()
        for entry in entries:
            data, snap = _owner_read_beneath(root_fd, entry["path"], 2000000, entry["mode"])
            inode = (snap[0], snap[1])
            if inode in identities:
                return _binding_failure("OWNER_SOURCE_UNSAFE")
            identities.add(inode)
            git_header = b"blob " + str(len(data)).encode("ascii") + b"\0"
            if (hashlib.sha256(data).hexdigest() != entry["sha256"]
                    or hashlib.sha1(git_header + data).hexdigest() != entry["git_oid"]):
                return _binding_failure("OWNER_SOURCE_PIN_MISMATCH")
            snapshots.append((entry["path"], snap))
            expected_index[os.fsencode(entry["path"])] = (entry["mode"], entry["git_oid"])
            data = None
        index_data, index_identity = _owner_read_index(root_fd)
        if len(expected_index) != 25 or not _owner_index_matches(index_data, expected_index):
            return _binding_failure("OWNER_INDEX_MISMATCH")
        if expected_head is not None:
            if not _owner_exact_head_index(path, expected_head):
                return _binding_failure("HEAD_OR_INDEX_MISMATCH")
            if not _owner_base_workflow_matches(path, BASE_SHA, binding_document["workflow_base_git_oid"]):
                return _binding_failure("WORKFLOW_BASE_MISMATCH")
            # Matching a caller-supplied pin is a metadata fact, not an
            # independently established identity or a checkout authorization.
            decision["head_index_matches_supplied_pin"] = True
            decision["workflow_base_oid_matches"] = True
        if (_owner_identity(os.fstat(root_fd)) != root_identity
                or _owner_identity(os.lstat(path)) != root_identity
                or _owner_stat_index(root_fd) != index_identity
                or any(_owner_stat_beneath(root_fd, rel) != snap for rel, snap in snapshots)):
            return _binding_failure("OWNER_SOURCE_CHANGED")
        # A matching working tree and index are useful diagnostics, not proof
        # that the revised bytes or controls were independently authorized.
        decision["staged_source_count"] = len(entries)
        decision["staged_control_count"] = 5
        return decision
    except (OSError, ValueError, TypeError, UnicodeError, KeyError, RecursionError):
        return _binding_failure("OWNER_BINDING_UNAVAILABLE")
    finally:
        if root_fd is not None:
            os.close(root_fd)


def protected_zip_hidden(root):
    """Check direct excluded paths only; callers still need Git and alias isolation."""
    import os
    for rel in _PROTECTED_PATHS:
        path = os.path.join(os.fspath(root), *rel.split("/"))
        try:
            os.lstat(path)
            return False
        except FileNotFoundError:
            continue
        except OSError:
            return False
    return True


def _owner_git_directory(root_fd):
    import os
    import stat
    before = os.stat(".git", dir_fd=root_fd, follow_symlinks=False)
    if not stat.S_ISDIR(before.st_mode):
        raise ValueError("OWNER_INDEX_UNSAFE")
    fd = os.open(".git", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
    if _owner_identity(before) != _owner_identity(os.fstat(fd)):
        os.close(fd)
        raise ValueError("OWNER_INDEX_CHANGED")
    return fd, _owner_identity(before)


def _owner_read_index(root_fd):
    import os
    git_fd, directory_identity = _owner_git_directory(root_fd)
    try:
        data, index_identity = _owner_read_beneath(git_fd, "index", 10000000)
        if _owner_identity(os.fstat(git_fd)) != directory_identity:
            raise ValueError("OWNER_INDEX_CHANGED")
        return data, (directory_identity, index_identity)
    finally:
        os.close(git_fd)


def _owner_stat_index(root_fd):
    import os
    git_fd, directory_identity = _owner_git_directory(root_fd)
    try:
        return directory_identity, _owner_stat_beneath(git_fd, "index")
    finally:
        os.close(git_fd)


def _owner_index_matches(data, expected):
    import struct
    if (type(data) is not bytes or len(data) < 32 or data[:4] != b"DIRC"
            or hashlib.sha1(data[:-20]).digest() != data[-20:]):
        return False
    version, count = struct.unpack(">II", data[4:12])
    if version not in (2, 3) or count > 50000:
        return False
    end_of_entries = len(data) - 20
    position = 12
    found = set()
    previous = None
    for _ in range(count):
        start = position
        if position + 62 > end_of_entries:
            return False
        mode = struct.unpack(">I", data[position + 24:position + 28])[0]
        oid = data[position + 40:position + 60]
        flags = struct.unpack(">H", data[position + 60:position + 62])[0]
        position += 62
        if flags & 0x4000:
            if version < 3 or position + 2 > end_of_entries:
                return False
            position += 2
        name_end = data.find(b"\0", position, end_of_entries)
        if name_end < position:
            return False
        name = data[position:name_end]
        declared_length = flags & 0x0FFF
        if (not name or (declared_length < 0x0FFF and declared_length != len(name))
                or (flags & 0x3000) or (previous is not None and previous >= name)):
            return False
        previous = name
        position = start + ((name_end - start + 8) // 8) * 8
        if position > end_of_entries or any(data[name_end + 1:position]):
            return False
        if name in expected:
            expected_mode, expected_oid = expected[name]
            if (name in found or (flags & 0xC000) or mode != int(expected_mode, 8)
                    or oid.hex() != expected_oid):
                return False
            found.add(name)
    while position < end_of_entries:
        if position + 8 > end_of_entries:
            return False
        signature = data[position:position + 4]
        size = struct.unpack(">I", data[position + 4:position + 8])[0]
        position += 8
        if not (b"A" <= signature[:1] <= b"Z") or size > end_of_entries - position:
            return False
        position += size
    return position == end_of_entries and found == set(expected)


def _owner_index_pin(path, data, identity):
    import os
    import stat
    mode = stat.S_IMODE(identity[2])
    if mode not in (0o644, 0o755):
        raise ValueError("OWNER_INDEX_UNSAFE")
    blob = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
    return os.fsencode(path), ("100755" if mode == 0o755 else "100644", hashlib.sha1(blob).hexdigest())
