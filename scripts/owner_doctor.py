#!/usr/bin/env python3
"""Read-only watchdog and auto-doctor for the owner control plane.

The doctor's own writes are limited to two derived reports; it has no cloud or
laptop mutation operation. Legacy mode invokes other repository checks that may
read protected material and have separate report-writing behavior; it requires
separately authorized full-audit scope. The scoped preflight reads only the
workflow and never runs those checks or contacts a provider.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import selectors
import signal
import stat
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT=ROOT/"reports/owner-doctor.json"
TEXT=ROOT/"reports/owner-doctor.txt"
SHA256=re.compile(r"^[a-f0-9]{64}$")
MD5=re.compile(r"^[a-f0-9]{32}$")


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_time(value: object) -> datetime | None:
    if not isinstance(value,str): return None
    try:
        parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):return None


PROVIDERS = ('google_drive', 'dropbox', 'github')
MAX_SAMPLE_BYTES = 2_000_000
MAX_WORKFLOW_BYTES = 1_000_000
MAX_STATUS_CHARS = 500_000
MAX_STATUS_BYTES = 500_000
MAX_REPORT_BYTES = 1_000_000
MAX_RECEIPT_BYTES = 100_000


def _short_identifier(value: object) -> bool:
    # Identifiers are compared in memory only and never included in the result.
    return (type(value) is str and 0 < len(value) <= 512 and value == value.strip()
            and all(32 <= ord(char) < 127 for char in value))


def audit_pinned_samples(pins: object, samples: object) -> dict:
    """Compare three caller-supplied byte samples with separately supplied pins.

    This function performs no I/O and does not authenticate providers, approve
    the input scope or establish the authority/freshness of a pin. The caller
    must establish those properties independently. It is a bounded digest
    comparison, not a backup, scheduled audit, restore or repair.
    """
    results = {provider: 'INVALID_INPUT' for provider in PROVIDERS}
    valid_maps = (type(pins) is dict and type(samples) is dict
                  and set(pins) == set(PROVIDERS) and set(samples) <= set(PROVIDERS))
    if valid_maps:
        for provider in PROVIDERS:
            pin = pins[provider]
            if (type(pin) is not dict or set(pin) != {'resource_id', 'revision', 'size', 'sha256'}
                    or not _short_identifier(pin.get('resource_id'))
                    or not _short_identifier(pin.get('revision'))
                    or type(pin.get('size')) is not int or not 0 <= pin['size'] <= MAX_SAMPLE_BYTES
                    or type(pin.get('sha256')) is not str or not SHA256.fullmatch(pin['sha256'])):
                results[provider] = 'INVALID_PIN'
                continue
            if provider not in samples:
                results[provider] = 'MISSING'
                continue
            sample = samples[provider]
            if (type(sample) is not dict or set(sample) != {'resource_id', 'revision', 'content'}
                    or not _short_identifier(sample.get('resource_id'))
                    or not _short_identifier(sample.get('revision'))
                    or type(sample.get('content')) is not bytes
                    or len(sample['content']) > MAX_SAMPLE_BYTES):
                results[provider] = 'INVALID_SAMPLE'
            elif sample['resource_id'] != pin['resource_id']:
                results[provider] = 'IDENTITY_MISMATCH'
            elif sample['revision'] != pin['revision']:
                results[provider] = 'REVISION_MISMATCH'
            elif len(sample['content']) != pin['size']:
                results[provider] = 'SIZE_MISMATCH'
            elif not hmac.compare_digest(hashlib.sha256(sample['content']).hexdigest(), pin['sha256']):
                results[provider] = 'HASH_MISMATCH'
            else:
                results[provider] = 'MATCH'
    return {
        'state': 'MATCHED_PINS' if all(value == 'MATCH' for value in results.values()) else 'BLOCKED',
        'provider_results': results,
        'scope': 'caller-supplied-in-memory-samples-only',
        'provider_origin_authenticated': False,
        'pin_authority_verified': False,
        'freshness_or_continuous_monitoring_verified': False,
        'repair_performed': False,
    }


def control_plane_jobs(workflow: str) -> dict[str, str]:
    """Return only the exact known job layout; this is a static wiring check."""
    names = ('audit', 'scoped_pr', 'scoped_final', 'target_guard', 'main_scoped_audit', 'main_scoped_final')
    if type(workflow) is not str or workflow.count('\njobs:\n') != 1:
        return {}
    jobs = workflow.split('\njobs:\n', 1)[1]
    found = re.findall(r'(?m)^  ([A-Za-z_][A-Za-z0-9_-]*):[ \t]*$', jobs)
    if found != list(names):
        return {}
    parts = re.split(r'(?m)^  (' + '|'.join(names) + r'):[ \t]*$', jobs)
    return dict(zip(names, parts[2::2])) if len(parts) == 2 * len(names) + 1 else {}


def main_scoped_wiring_observed(workflow: str) -> bool:
    """Recognize fixed static wiring; this does not verify source trust or execution."""
    jobs = control_plane_jobs(workflow)
    if not jobs:
        return False
    audit, main, final = jobs['audit'], jobs['main_scoped_audit'], jobs['main_scoped_final']
    main_blocks = re.split(r'(?m)(?=^      - )', main)
    final_blocks = re.split(r'(?m)(?=^      - )', final)
    if len(main_blocks) != 3 or len(final_blocks) != 2:
        return False
    event_if = ("(github.event_name == 'push' && github.ref == 'refs/heads/main') || "
                "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'")
    main_header = (
        '\n    name: main-scoped-audit\n'
        f'    if: ${{{{ {event_if} }}}}\n'
        "    runs-on: ubuntu-24.04\n    timeout-minutes: 10\n    env:\n"
        "      CONTROL_PLANE_STOP: ${{ vars.CONTROL_PLANE_STOP }}\n"
        "      GIT_ALLOW_PROTOCOL: ''\n      GIT_NO_LAZY_FETCH: '1'\n"
        "      GIT_TERMINAL_PROMPT: '0'\n      PYTHONDONTWRITEBYTECODE: '1'\n    steps:\n"
    )
    final_header = (
        '\n    name: main-scoped-final\n    needs: [main_scoped_audit]\n'
        f'    if: ${{{{ always() && ({event_if}) }}}}\n'
        "    runs-on: ubuntu-24.04\n    timeout-minutes: 10\n    env:\n"
        "      CONTROL_PLANE_STOP: ${{ vars.CONTROL_PLANE_STOP }}\n    steps:\n"
    )
    begin, end = '          # BEGIN MAIN SCOPED VERIFIER\n', '          # END MAIN SCOPED VERIFIER\n'
    try:
        first = main.split(begin, 1)[1].split(end, 1)[0]
        second = final.split(begin, 1)[1].split(end, 1)[0]
    except IndexError:
        return False
    source_step = (
        '      - name: Verify live scope and materialize selected current-tree sources\n'
        '        id: main_scoped_source\n        shell: bash\n        env:\n'
        '          GH_TOKEN: ${{ github.token }}\n        run: |\n'
        "          set -euo pipefail\n          python3 -I - <<'PYMAIN'\n"
        + begin + first + end + '          PYMAIN'
    )
    final_step = (
        '      - name: Revalidate live ref on a clean runner\n        shell: bash\n        env:\n'
        '          GH_TOKEN: ${{ github.token }}\n'
        '          SCOPED_RESULT: ${{ needs.main_scoped_audit.result }}\n        run: |\n'
        "          set -euo pipefail\n          python3 -I - --final <<'PYFINAL'\n"
        + begin + second + end + '          PYFINAL'
    )
    # Compare the complete regression step, not just convenient fragments: a
    # skipped step, early success or extra command must not look safely wired.
    # Deliberate edits require inspecting and updating this explicit contract.
    expected_test_step = r'''      - name: Run bounded main scoped regressions
        shell: bash
        run: |
          set -euo pipefail
          mkdir -p "${RUNNER_TEMP}/main-scoped-home"
          cd "${RUNNER_TEMP}/main-scoped-src"
          set +e
          env -i PATH="$PATH" HOME="${RUNNER_TEMP}/main-scoped-home" TMPDIR="$RUNNER_TEMP" \
            PYTHONPATH="$PWD:$PWD/tests" PYTHONDONTWRITEBYTECODE=1 \
            GIT_ALLOW_PROTOCOL='' GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0 \
            timeout 180s python3 -m unittest -v \
              test_main_scoped_validation test_owner_doctor \
              test_ultimate_status test_ultimate_status_safety 2>&1 \
              | head -c 2000001 > "${RUNNER_TEMP}/main-scoped-tests.log"
          results=("${PIPESTATUS[@]}")
          set -e
          if [ "${results[0]}" -ne 0 ] || [ "${results[1]}" -ne 0 ] || \
             [ "$(wc -c < "${RUNNER_TEMP}/main-scoped-tests.log")" -gt 2000000 ]; then
            echo '::error title=Main scoped regressions::Tests failed or exceeded the log limit; raw output remains in runner temp.'
            exit 1
          fi'''
    return (
        "if: ${{ github.event_name == 'pull_request' && github.event.pull_request.number == 64 }}" in audit
        and main_blocks[0] == main_header and final_blocks[0] == final_header
        and main.count(begin) == main.count(end) == final.count(begin) == final.count(end) == 1
        and first == second
        and main_blocks[1].rstrip('\n') == source_step
        and final_blocks[1].rstrip('\n') == final_step
        and main_blocks[2].rstrip('\n') == expected_test_step
        and 'upload-artifact' not in workflow.casefold()
        and re.search(r'(?m)^\s*continue-on-error:', workflow) is None
    )


def scoped_preflight_report(workflow: str) -> dict:
    """Describe static workflow wiring without claiming live execution."""
    audit = control_plane_jobs(workflow).get('audit', '')
    guard = (
        '          elif [[ "$GITHUB_EVENT_NAME" =~ ^(push|schedule|workflow_dispatch)$ ]]; then\n'
        '            # Main-ref identity alone is not a protected/history-read grant.\n'
        '            # Refuse before checkout until a separate owner scope is established.\n'
        "            echo '::error::Full main audit paused before checkout: separate protected/history authorization is required.'\n"
        '            exit 1\n'
    )
    checkout = audit.find('      - uses: actions/checkout@')
    guard_observed = (audit.count(guard) == 1 and checkout >= 0 and 0 <= audit.find(guard) < checkout)
    return {
        'overall': 'BLOCKED',
        'scope': 'local-workflow-text-only-no-provider-connection',
        'main_audit': {
            'six_hour_schedule_configured': workflow.count('    - cron: "17 */6 * * *"') == 1,
            'pre_checkout_pause_guard_observed': guard_observed,
            'legacy_full_job_pr64_only': ("if: ${{ github.event_name == 'pull_request' && "
                                          "github.event.pull_request.number == 64 }}") in audit,
            'main_scoped_wiring_observed': main_scoped_wiring_observed(workflow),
            'live_execution': 'UNVERIFIED',
        },
        'providers': {provider: {'automated_sha256': 'UNVERIFIED', 'cloud_self_heal': 'UNVERIFIED'}
                      for provider in PROVIDERS},
        'in_memory_pin_comparison_available': True,
        'continuous_monitoring_verified': False,
        'legacy_self_healing_scope': 'report-regeneration-only',
        'repair_performed': False,
        'protected_or_historical_reads_authorized': False,
    }


def _file_snapshot(info) -> tuple:
    return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def read_scoped_workflow(root: Path) -> str:
    """Read only the fixed workflow path, without following links or opening state."""
    if (not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY')
            or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd
            or os.stat not in os.supports_follow_symlinks):
        raise ValueError('safe scoped workflow reading is unavailable')
    root = Path(os.path.abspath(root))
    if any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError('safe scoped workflow reading is unavailable')
    descriptors = []
    directories = []
    try:
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory = os.open(root, directory_flags)
        descriptors.append(directory)
        root_info = os.fstat(directory)
        if not stat.S_ISDIR(root_info.st_mode):
            raise ValueError('unsafe workflow root')
        for name in ('.github', 'workflows'):
            named = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISDIR(named.st_mode):
                raise ValueError('unsafe workflow directory')
            child = os.open(name, directory_flags, dir_fd=directory)
            descriptors.append(child)
            opened = os.fstat(child)
            if (named.st_dev, named.st_ino) != (opened.st_dev, opened.st_ino):
                raise ValueError('workflow directory changed')
            directories.append((directory, name, opened))
            directory = child
        name = 'control-plane.yml'
        before = os.stat(name, dir_fd=directory, follow_symlinks=False)
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or not 0 < before.st_size <= MAX_WORKFLOW_BYTES):
            raise ValueError('unsafe workflow file')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0), dir_fd=directory)
        descriptors.append(fd)
        if _file_snapshot(os.fstat(fd)) != _file_snapshot(before):
            raise ValueError('workflow file changed')
        data = bytearray()
        while len(data) <= MAX_WORKFLOW_BYTES:
            chunk = os.read(fd, min(65536, MAX_WORKFLOW_BYTES + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != before.st_size or len(data) > MAX_WORKFLOW_BYTES:
            raise ValueError('workflow file changed')
        # Check bytes as well as metadata: some filesystems expose unchanged
        # timestamps for same-size rewrites. This is not an exclusive lock.
        os.lseek(fd, 0, os.SEEK_SET)
        reread = bytearray()
        while len(reread) <= MAX_WORKFLOW_BYTES:
            chunk = os.read(fd, min(65536, MAX_WORKFLOW_BYTES + 1 - len(reread)))
            if not chunk:
                break
            reread.extend(chunk)
        if (bytes(reread) != bytes(data)
                or _file_snapshot(os.fstat(fd)) != _file_snapshot(before)
                or _file_snapshot(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _file_snapshot(before)):
            raise ValueError('workflow file changed')
        for parent, part, expected in directories:
            current = os.stat(part, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (expected.st_dev, expected.st_ino):
                raise ValueError('workflow directory changed')
        current_root = root.lstat()
        if not stat.S_ISDIR(current_root.st_mode) or (current_root.st_dev, current_root.st_ino) != (root_info.st_dev, root_info.st_ino):
            raise ValueError('workflow root changed')
        return bytes(data).decode('utf-8')
    except (OSError, UnicodeError, ValueError):
        raise ValueError('safe scoped workflow reading is unavailable') from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def _write_derived_reports(root: Path, json_payload: bytes, text_payload: bytes, *,
                           json_name: str, text_name: str) -> None:
    """Regenerate one explicitly allowed pair using anchored atomic renames.

    This is not a two-file transaction or a substitute for OS isolation. A
    failed second rename can leave the text and JSON from different generations.
    Symlinks, hardlinks, observed target changes and unsupported platforms fail
    closed; another process can still race the final check and rename.
    """
    if (json_name, text_name) not in (('owner-doctor.json', 'owner-doctor.txt'),
                                      ('ultimate-status.json', 'ultimate-status.txt')):
        raise ValueError('unsafe report names')
    payloads = {text_name: text_payload, json_name: json_payload}
    if (any(type(value) is not bytes or len(value) > MAX_REPORT_BYTES for value in payloads.values())
            or not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY')
            or any(function not in os.supports_dir_fd for function in (os.open, os.stat, os.mkdir, os.unlink, os.rename))
            or os.stat not in os.supports_follow_symlinks):
        raise ValueError('safe report regeneration unavailable')
    root = Path(os.path.abspath(root))
    if any(path.is_symlink() for path in (root, *root.parents)):
        raise ValueError('safe report regeneration unavailable')
    descriptors = []
    temporary = {}
    directory = None
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        root_fd = os.open(root, flags)
        descriptors.append(root_fd)
        root_info = os.fstat(root_fd)
        if not stat.S_ISDIR(root_info.st_mode):
            raise ValueError('unsafe report root')
        try:
            os.mkdir('reports', 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        named_dir = os.stat('reports', dir_fd=root_fd, follow_symlinks=False)
        if not stat.S_ISDIR(named_dir.st_mode):
            raise ValueError('unsafe report directory')
        directory = os.open('reports', flags, dir_fd=root_fd)
        descriptors.append(directory)
        opened_dir = os.fstat(directory)
        if (opened_dir.st_dev, opened_dir.st_ino) != (named_dir.st_dev, named_dir.st_ino):
            raise ValueError('report directory changed')

        def target_snapshot(name):
            try:
                item = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISREG(item.st_mode) or item.st_nlink != 1:
                raise ValueError('unsafe report target')
            return _file_snapshot(item)

        previous = {name: target_snapshot(name) for name in payloads}
        for name, payload in payloads.items():
            temp_name = '.doctor-' + secrets.token_hex(16) + '.tmp'
            fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
            try:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError('unsafe report temporary file')
                temporary[temp_name] = (info.st_dev, info.st_ino)
                offset = 0
                while offset < len(payload):
                    count = os.write(fd, payload[offset:])
                    if count <= 0:
                        raise ValueError('report write failed')
                    offset += count
                os.fsync(fd)
            finally:
                os.close(fd)
        current_dir = os.stat('reports', dir_fd=root_fd, follow_symlinks=False)
        current_root = root.lstat()
        if (not stat.S_ISDIR(current_dir.st_mode) or (current_dir.st_dev, current_dir.st_ino) != (opened_dir.st_dev, opened_dir.st_ino)
                or not stat.S_ISDIR(current_root.st_mode) or (current_root.st_dev, current_root.st_ino) != (root_info.st_dev, root_info.st_ino)
                or any(target_snapshot(name) != previous[name] for name in payloads)):
            raise ValueError('report destination changed')
        # Read back each staged file without following links. This is not a lock
        # against another process changing it after the check.
        for (name, payload), (temp_name, identity) in zip(payloads.items(), temporary.items()):
            fd = os.open(temp_name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0), dir_fd=directory)
            try:
                before = os.fstat(fd)
                if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size != len(payload)
                        or (before.st_dev, before.st_ino) != identity):
                    raise ValueError('staged report changed')
                actual = bytearray()
                while len(actual) <= len(payload):
                    chunk = os.read(fd, min(65536, len(payload) + 1 - len(actual)))
                    if not chunk:
                        break
                    actual.extend(chunk)
                named = os.stat(temp_name, dir_fd=directory, follow_symlinks=False)
                if (bytes(actual) != payload or _file_snapshot(os.fstat(fd)) != _file_snapshot(before)
                        or _file_snapshot(named) != _file_snapshot(before)):
                    raise ValueError('staged report readback mismatch')
            finally:
                os.close(fd)
        # Text is installed first; JSON, the usual machine-readable report, is last.
        for name in payloads:
            temp_name = next(iter(temporary))
            current = os.stat(temp_name, dir_fd=directory, follow_symlinks=False)
            if (not stat.S_ISREG(current.st_mode) or current.st_nlink != 1
                    or (current.st_dev, current.st_ino) != temporary[temp_name]):
                raise ValueError('staged report changed')
            os.rename(temp_name, name, src_dir_fd=directory, dst_dir_fd=directory)
            del temporary[temp_name]
        os.fsync(directory)
    except (OSError, ValueError):
        raise ValueError('safe report regeneration unavailable') from None
    finally:
        if directory is not None:
            for name, identity in temporary.items():
                try:
                    item = os.stat(name, dir_fd=directory, follow_symlinks=False)
                    if stat.S_ISREG(item.st_mode) and (item.st_dev, item.st_ino) == identity:
                        os.unlink(name, dir_fd=directory)
                except OSError:
                    pass
        for fd in reversed(descriptors):
            os.close(fd)


def write_doctor_reports(root: Path, json_payload: bytes, text_payload: bytes) -> None:
    _write_derived_reports(root, json_payload, text_payload,
                           json_name='owner-doctor.json', text_name='owner-doctor.txt')


def write_ultimate_reports(root: Path, json_payload: bytes, text_payload: bytes) -> None:
    _write_derived_reports(root, json_payload, text_payload,
                           json_name='ultimate-status.json', text_name='ultimate-status.txt')


def run_bounded_owner_status(command, root: Path, *, timeout_seconds: float = 60,
                             max_bytes: int = MAX_STATUS_BYTES):
    """Capture the trusted legacy child's stdout within time and byte limits.

    Process groups are used for best-effort cleanup, not OS isolation. The
    scoped preflight never calls this function.
    """
    if (os.name != 'posix' or type(timeout_seconds) not in (int, float) or not 0 < timeout_seconds <= 300
            or type(max_bytes) is not int or not 0 < max_bytes <= MAX_STATUS_BYTES):
        return None
    process = None
    completed = False
    try:
        process = subprocess.Popen(command, cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        if process.stdout is None:
            return None
        deadline = time.monotonic() + timeout_seconds
        data = bytearray()
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not selector.select(remaining):
                    return None
                chunk = os.read(process.stdout.fileno(), min(65536, max_bytes + 1 - len(data)))
                if not chunk:
                    selector.unregister(process.stdout)
                    break
                data.extend(chunk)
                if len(data) > max_bytes:
                    return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        process.wait(timeout=remaining)
        stdout = bytes(data).decode('utf-8')
        completed = True
        return subprocess.CompletedProcess(command, process.returncode, stdout, '')
    except (OSError, ValueError, UnicodeError, subprocess.TimeoutExpired):
        return None
    finally:
        if process is not None:
            if not completed:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (OSError, ProcessLookupError):
                    pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                    process.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if process.stdout is not None:
                process.stdout.close()


def _unique_json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = value
    return result


def _invalid_json_constant(_value):
    raise ValueError('invalid JSON number')


def generated_owner_status(result) -> tuple[dict, list[str]]:
    """Use this invocation's output only; never fall back to a stale report."""
    unavailable = {'overall': 'BLOCKED', 'attention': [], 'laptop': {}, 'toonbaazi': {}}
    if (getattr(result, 'returncode', None) != 0 or type(getattr(result, 'stdout', None)) is not str
            or len(result.stdout) > MAX_STATUS_CHARS):
        return unavailable, ['owner status generation failed or returned no bounded output']
    try:
        status = json.loads(result.stdout, object_pairs_hook=_unique_json_pairs,
                            parse_constant=_invalid_json_constant)
        if (type(status) is not dict or status.get('overall') not in ('HEALTHY', 'ATTENTION')
                or type(status.get('failures')) is not list or status['failures']
                or type(status.get('attention')) is not list
                or any(type(item) is not str or len(item) > 1000 for item in status['attention'])
                or status['overall'] != ('ATTENTION' if status['attention'] else 'HEALTHY')
                or type(status.get('laptop')) is not dict or type(status.get('toonbaazi')) is not dict):
            raise ValueError('invalid owner status')
    except (ValueError, TypeError, RecursionError):
        return unavailable, ['owner status output invalid or inconsistent']
    return status, []


def status_attestation_safely_gated(workflow: str) -> bool:
    """Check the no-upload wiring; execution is verified later by the scan step."""
    blocks = re.split(r'(?m)(?=^      - )', workflow)
    def named(name):
        return [(i, block.splitlines()) for i, block in enumerate(blocks)
                if block.startswith('      - name: ' + name + '\n')]
    authorization = named('Bind the checked-out head to the live owner authorization')
    install = named('Install pinned offline artifact scanner')
    pre_scan = named('Revalidate live authorization before scanning')
    manifest = named('Build tamper-evident status proof manifest')
    scan = named('Verify job-controlled artifact inputs')
    if (len(authorization) != 1 or len(install) != 1 or len(pre_scan) != 1 or len(manifest) != 1 or len(scan) != 1
            or not authorization[0][0] < install[0][0] < pre_scan[0][0] < manifest[0][0] < scan[0][0]):
        return False
    actions = re.findall(r'\buses:\s*([^\s]+)', workflow)
    jobs = control_plane_jobs(workflow)
    if not jobs:
        return False
    audit_job, scoped_job, final_job, target_job = (jobs[name] for name in
        ('audit', 'scoped_pr', 'scoped_final', 'target_guard'))
    scoped_blocks = re.split(r'(?m)(?=^      - )', scoped_job)
    def scoped_named(name):
        return [(i, block) for i, block in enumerate(scoped_blocks)
                if block.startswith('      - name: ' + name + '\n')]
    names = ('Verify scoped owner authorization before checkout',
             'Fetch exact scoped checkout without persisted credentials',
             'Bind scoped checkout to live authorization', 'Install pinned scoped log scanner',
             'Run scoped safety regressions', 'Scan scoped test log offline without publication')
    selected = [scoped_named(name) for name in names]
    if any(len(items) != 1 for items in selected) or [x[0][0] for x in selected] != sorted(x[0][0] for x in selected):
        return False
    beginning = '# BEGIN CLEAN-RUNNER SCOPED RECHECK\n'
    ending = '          # END CLEAN-RUNNER SCOPED RECHECK'
    try:
        final_guard = final_job.split(beginning, 1)[1].split(ending, 1)[0]
        target_guard = target_job.split(beginning, 1)[1].split(ending, 1)[0]
    except IndexError:
        return False
    scoped_ok = (
        "github.event_name == 'pull_request'" in scoped_job
        and "github.event.pull_request.number >= 66" in scoped_job
        and "github.event_name == 'pull_request_target'" not in scoped_job
        and not re.search(r'(?m)^\s*-\s*uses:', scoped_job + final_job + target_job)
        and 'Full main audit paused before checkout' in audit_job
        and 'id: scoped_guard' in selected[0][0][1]
        and '# BEGIN EMBEDDED SCOPED VERIFIER' in selected[0][0][1]
        and '# END EMBEDDED SCOPED VERIFIER' in selected[0][0][1]
        and all(fragment in selected[1][0][1] for fragment in (
            'id: scoped_checkout', '--filter=blob:none --depth=1', 'core.sparseCheckout true',
            'SCOPED_PATTERNS: ${{ steps.scoped_guard.outputs.sparse_paths }}',
            'unset auth GH_TOKEN', "git config --local --get-regexp '^http\\..*extraheader$'"))
        and 'id: scoped_checkout_authorization' in selected[2][0][1]
        and 'python3 scripts/scoped_pr_validation.py' in selected[2][0][1]
        and 'id: scoped_scanner_install' in selected[3][0][1]
        and '--require-hashes --target' in selected[3][0][1]
        and 'id: scoped_tests' in selected[4][0][1]
        and 'env -i PATH=' in selected[4][0][1]
        and 'scoped-pr-tests.log' in selected[4][0][1]
        and 'GH_TOKEN' not in ''.join(scoped_blocks[selected[4][0][0]:])
        and "if: ${{ always() && steps.scoped_checkout_authorization.outcome == 'success' && steps.scoped_scanner_install.outcome == 'success' }}" in selected[5][0][1]
        and 'python3 -I -' in selected[5][0][1]
        and 'needs: [scoped_pr]' in final_job and "needs.scoped_pr.result" in final_job
        and "github.event_name == 'pull_request_target'" in target_job
        and "github.event.pull_request.number >= 67" in target_job
        and final_guard == target_guard and 'module.verify_live(identity, token)' in final_guard
        and 'python3 -I -' in final_job and 'python3 -I -' in target_job
    )
    return (
        len(actions) == 2
        and re.fullmatch(r'actions/checkout@[0-9a-f]{40}', actions[0]) is not None
        and re.fullmatch(r'actions/setup-python@[0-9a-f]{40}', actions[1]) is not None
        and scoped_ok
        and main_scoped_wiring_observed(workflow)
        and 'upload-artifact' not in workflow.casefold()
        and re.search(r'(?m)^\s*(?:continue-on-error|retention-days):', workflow) is None
        and authorization[0][1] == [
            '      - name: Bind the checked-out head to the live owner authorization',
            '        id: checkout_authorization',
            '        env:',
            '          GH_TOKEN: ${{ github.token }}',
            '          AUTH_HEAD: ${{ github.event.pull_request.head.sha || github.sha }}',
            '          AUTH_EVENT: ${{ github.event_name }}',
            '        run: |',
            '          python3 scripts/owner_validation_authorization.py --head "$AUTH_HEAD" --event "$AUTH_EVENT" >> "$GITHUB_ENV"',
        ]
        and install[0][1] == [
            '      - name: Install pinned offline artifact scanner',
            '        id: artifact_scanner_install',
            '        run: |',
            '          test ! -e "${RUNNER_TEMP}/ci-secret-scanner" && test ! -L "${RUNNER_TEMP}/ci-secret-scanner"',
            '          python -m pip install --disable-pip-version-check --no-cache-dir --ignore-installed --only-binary=:all: --require-hashes --target "${RUNNER_TEMP}/ci-secret-scanner" -r config/ci-secret-scan-requirements.txt',
        ]
        and pre_scan[0][1] == [
            '      - name: Revalidate live authorization before scanning',
            '        id: pre_scan_authorization',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' }}",
            '        env:',
            '          GH_TOKEN: ${{ github.token }}',
            "        run: python3 -c 'from pathlib import Path; from scripts.owner_validation_authorization import runtime_authorized; raise SystemExit(0 if runtime_authorized(Path.cwd()) else 1)' > /dev/null 2>&1",
        ]
        and manifest[0][1] == [
            '      - name: Build tamper-evident status proof manifest',
            '        id: status_manifest',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}",
            '        run: python scripts/status_proof_manifest.py --output "${RUNNER_TEMP}/status-proof-manifest.json" > /dev/null 2>&1',
        ]
        and scan[0][1] == [
            '      - name: Verify job-controlled artifact inputs',
            '        id: scoped_artifact_scan',
            "        if: ${{ always() && steps.checkout_authorization.outcome == 'success' && steps.pre_scan_authorization.outcome == 'success' }}",
            '        env:',
            '          PYTHONPATH: ${{ runner.temp }}/ci-secret-scanner',
            '          SCANNER_INSTALL_STEP_OUTCOME: ${{ steps.artifact_scanner_install.outcome }}',
            '          MANIFEST_STEP_OUTCOME: ${{ steps.status_manifest.outcome }}',
            '        run: python scripts/ci_artifact_secret_gate.py > /dev/null 2>&1',
        ]
    )


def read_bounded_receipt(path: Path) -> bytes | None:
    """Read one regular receipt through no-follow directory descriptors.

    Missing paths return None; unsafe links, changing files, excessive size and
    unsupported platforms fail closed. This does not authorize the read, prove
    receipt provenance, or prevent every concurrent filesystem race.
    """
    if (not hasattr(os, 'O_NOFOLLOW') or not hasattr(os, 'O_DIRECTORY')
            or os.open not in os.supports_dir_fd or os.stat not in os.supports_dir_fd
            or os.stat not in os.supports_follow_symlinks):
        raise ValueError('safe receipt read unavailable')
    target = Path(os.path.abspath(path))
    parts = target.parts
    if len(parts) < 2 or parts[0] != os.path.sep:
        raise ValueError('unsafe receipt path')
    descriptors = []
    directories = []
    try:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory = os.open(os.path.sep, flags)
        descriptors.append(directory)
        for name in parts[1:-1]:
            try:
                named = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                return None
            if not stat.S_ISDIR(named.st_mode):
                raise ValueError('unsafe receipt directory')
            child = os.open(name, flags, dir_fd=directory)
            descriptors.append(child)
            opened = os.fstat(child)
            if (named.st_dev, named.st_ino) != (opened.st_dev, opened.st_ino):
                raise ValueError('receipt directory changed')
            directories.append((directory, name, opened))
            directory = child
        name = parts[-1]
        try:
            before = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1
                or not 0 <= before.st_size <= MAX_RECEIPT_BYTES):
            raise ValueError('unsafe receipt file')
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0), dir_fd=directory)
        descriptors.append(fd)
        if _file_snapshot(os.fstat(fd)) != _file_snapshot(before):
            raise ValueError('receipt changed')
        data = bytearray()
        while len(data) <= MAX_RECEIPT_BYTES:
            chunk = os.read(fd, min(65536, MAX_RECEIPT_BYTES + 1 - len(data)))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != before.st_size or len(data) > MAX_RECEIPT_BYTES:
            raise ValueError('receipt changed')
        # Some filesystems expose unchanged timestamps for two same-size writes.
        # Read twice from the same descriptor and compare bytes as well as metadata.
        os.lseek(fd, 0, os.SEEK_SET)
        reread = bytearray()
        while len(reread) <= MAX_RECEIPT_BYTES:
            chunk = os.read(fd, min(65536, MAX_RECEIPT_BYTES + 1 - len(reread)))
            if not chunk:
                break
            reread.extend(chunk)
        if (bytes(reread) != bytes(data)
                or _file_snapshot(os.fstat(fd)) != _file_snapshot(before)
                or _file_snapshot(os.stat(name, dir_fd=directory, follow_symlinks=False)) != _file_snapshot(before)):
            raise ValueError('receipt changed')
        for parent, component, expected in directories:
            current = os.stat(component, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (expected.st_dev, expected.st_ino):
                raise ValueError('receipt directory changed')
        return bytes(data)
    except (OSError, ValueError):
        raise ValueError('safe receipt read unavailable') from None
    finally:
        for fd in reversed(descriptors):
            os.close(fd)


def validate_restore_receipt(path: Path | None) -> tuple[dict,list[str]]:
    minimal = {"state":"UNVERIFIED", "structure_valid":False, "provider_or_restore_authenticated":False,
               "mutation_authorized":False, "full_disaster_recovery_proven":False}
    if path is None:
        return minimal, []
    try:
        content = read_bounded_receipt(path)
        if content is None:
            return minimal, []
        raw = json.loads(content.decode('utf-8'), object_pairs_hook=_unique_json_pairs,
                         parse_constant=_invalid_json_constant)
        if type(raw) is not dict:
            raise ValueError('receipt must be an object')
    except (OSError, ValueError, TypeError, RecursionError):
        return ({**minimal, "state":"BLOCKED"}, ["restore receipt unavailable or invalid"])
    failures=[]
    tested=parse_time(raw.get("tested_at"));metadata_verified=parse_time(raw.get("provider_metadata_verified_at"));now=datetime.now(timezone.utc)
    source=raw.get("source_sha256");restored=raw.get("restored_sha256");md5=raw.get("source_md5")
    source_valid=type(source) is str and SHA256.fullmatch(source) is not None
    if type(raw.get("schema")) is not int or raw["schema"] != 1: failures.append("restore receipt schema is unsupported")
    if raw.get("source_provider") not in ("google_drive","dropbox"): failures.append("restore receipt source provider is unsupported")
    if raw.get("source_artifact_class") != "toonbaazi_longform_blueprint_guidance_backup": failures.append("restore receipt artifact class is unsupported")
    if type(md5) is not str or not MD5.fullmatch(md5): failures.append("restore receipt provider checksum is invalid")
    if raw.get("source_owned_by_owner") is not True or raw.get("source_trashed") is not False: failures.append("restore receipt source ownership or active state is unverified")
    if metadata_verified is None or metadata_verified > now+timedelta(minutes=10): failures.append("restore receipt provider metadata verification is missing or future-dated")
    if not source_valid or type(restored) is not str or source != restored: failures.append("restore receipt hashes are missing or unequal")
    if type(raw.get("bytes")) is not int or raw["bytes"] <= 0: failures.append("restore receipt byte count is invalid")
    if raw.get("restore_opened") is not True: failures.append("restore receipt does not prove an opened restore")
    if raw.get("archive_test_passed") is not True: failures.append("restore receipt archive test did not pass")
    expected_entries=raw.get("expected_entry_count");opened_entries=raw.get("opened_entry_count")
    if type(expected_entries) is not int or expected_entries <= 0: failures.append("restore receipt entry count is invalid")
    if type(opened_entries) is not int or opened_entries <= 0 or type(expected_entries) is not int or opened_entries > expected_entries: failures.append("restore receipt opened-entry proof is invalid")
    if raw.get("scope") != "scoped-project-backup-restore-not-full-disaster-recovery": failures.append("restore receipt scope is missing or overclaimed")
    if any(raw.get(key) is not False for key in ("cloud_mutation","personal_data_in_receipt","finance_or_trading_touched")): failures.append("restore receipt safety boundary is missing or unsafe")
    if tested is None or tested > now+timedelta(minutes=10): failures.append("restore receipt timestamp is missing or future-dated")
    # Locally supplied JSON is only a claim: even a well-formed equal-hash
    # receipt cannot authenticate the provider or independently prove a restore.
    return ({
        "state":"BLOCKED" if failures else "UNVERIFIED", "structure_valid":not failures,
        "provider_or_restore_authenticated":False, "fields_are_self_asserted":True,
        "tested_at":tested.isoformat() if tested is not None else None,"hash_match":None,
        "declared_hashes_match":bool(source_valid and type(restored) is str and source == restored),
        "bytes_positive":type(raw.get("bytes")) is int and raw["bytes"]>0,
        "restore_opened":None,"archive_test_passed":None,
        "receipt_claims_restore_opened":raw.get("restore_opened") is True,
        "receipt_claims_archive_test_passed":raw.get("archive_test_passed") is True,
        # Only validated scalar fields are echoed. Malformed fields may contain
        # arbitrary private strings or nested data and must not enter reports.
        "source_provider":raw.get("source_provider") if raw.get("source_provider") in ("google_drive","dropbox") else None,
        "scope":raw.get("scope") if raw.get("scope") == "scoped-project-backup-restore-not-full-disaster-recovery" else None,
        "expected_entry_count":expected_entries if type(expected_entries) is int and expected_entries > 0 else None,
        "opened_entry_count":opened_entries if type(opened_entries) is int and opened_entries > 0 else None,
        "mutation_authorized":False,"full_disaster_recovery_proven":False,
    },failures)


def main() -> int:
    parser=argparse.ArgumentParser()
    parser.add_argument("--guardian-status",type=Path)
    parser.add_argument("--previous-guardian-status",type=Path)
    parser.add_argument("--restore-receipt",type=Path)
    parser.add_argument("--scoped-preflight",action="store_true",
                        help="Inspect only local workflow wiring; never run the legacy checks or contact providers")
    args=parser.parse_args()
    if args.scoped_preflight:
        if any(value is not None for value in (args.guardian_status, args.previous_guardian_status, args.restore_receipt)):
            parser.error('scoped preflight cannot read optional status or receipt files')
        try:
            report = scoped_preflight_report(read_scoped_workflow(ROOT))
        except ValueError:
            report = {'overall': 'BLOCKED', 'scope': 'local-workflow-text-only-no-provider-connection',
                      'error': 'scoped workflow unavailable', 'repair_performed': False}
        print(json.dumps(report, indent=2))
        # Static wiring and in-memory comparison cannot establish live health.
        return 1

    status_command=[sys.executable,str(ROOT/"scripts/owner_status.py")]
    if args.guardian_status:status_command += ["--guardian-status",str(args.guardian_status)]
    if args.previous_guardian_status:status_command += ["--previous-guardian-status",str(args.previous_guardian_status)]
    try:
        status_run=run_bounded_owner_status(status_command,ROOT,timeout_seconds=60)
        status,status_failures=generated_owner_status(status_run)
    except (OSError, subprocess.TimeoutExpired):
        status,status_failures=generated_owner_status(None)
    failures=list(status_failures)

    workflow=(ROOT/".github/workflows/control-plane.yml").read_text(encoding="utf-8")
    dependabot=(ROOT/".github/dependabot.yml").read_text(encoding="utf-8")
    continuity=load(ROOT/"config/continuity-contract.json")
    ultimate=load(ROOT/"config/ultimate-extreme-god-tier.json")
    checks={
        "continuity_contract_safe":continuity.get("version") == 1 and all(value is False for value in continuity.get("boundaries",{}).values()) and all(continuity.get("operating_preferences",{}).get(key) is True for key in ("evidence_first","avoid_redundant_full_rechecks","reuse_fresh_passing_automatic_evidence")),
        "six_hour_schedule":"cron: \"17 */6 * * *\"" in workflow,
        # Presence in the historical PR-only job is not a scheduled execution.
        "hygiene_gate_legacy_step_present":"python scripts/hygiene_gate.py" in workflow,
        "agent_guard_legacy_step_present":"python scripts/agent_guard.py" in workflow,
        "production_gate_legacy_step_present":"python scripts/production_gate.py" in workflow,
        "evidence_readiness_legacy_step_present":"python scripts/evidence_readiness.py" in workflow,
        "ch1_control_gate_legacy_step_present":"python scripts/ch1_control_gate.py" in workflow,
        "owner_status_legacy_step_present":"python scripts/owner_status.py" in workflow,
        "doctor_legacy_step_present":"python scripts/owner_doctor.py" in workflow,
        "ultimate_status_legacy_step_present":"python scripts/ultimate_status.py" in workflow,
        "main_scoped_audit_static_wiring":main_scoped_wiring_observed(workflow),
        "ultimate_contract_safe":ultimate.get("name") == "ULTIMATE EXTREME GOD-TIER" and ultimate.get("score_policy",{}).get("never_claim_overall_100_until_all_external_evidence_passes") is True and ultimate.get("automation",{}).get("self_modify_or_auto_merge") is False,
        "status_attestation_fail_closed_wiring":status_attestation_safely_gated(workflow),
        "github_actions_update_monitor":"package-ecosystem: github-actions" in dependabot,
        "python_update_monitor":"package-ecosystem: pip" in dependabot,
    }
    for name,ok in checks.items():
        if not ok:failures.append("automation drift: "+name)

    receipt_path = args.restore_receipt if args.restore_receipt is not None else ROOT/"state/restore-receipt.json"
    receipt,receipt_failures=validate_restore_receipt(receipt_path);failures.extend(receipt_failures)
    automation=scoped_preflight_report(workflow)
    # Do not copy arbitrary legacy child diagnostics into the doctor report.
    attention = ["owner status reported attention; child details withheld"] if status.get("attention") else []
    if automation['main_audit']['legacy_full_job_pr64_only']:
        attention.append("legacy full audit is restricted to PR #64; scoped main execution is unverified")
    else:
        attention.append("main full-audit execution and authorization are unverified")
    attention.append("Drive, Dropbox and GitHub automated SHA-256 audits and cloud self-healing are unverified")
    if receipt["state"] == "UNVERIFIED":attention.append("restore evidence is absent or self-asserted; backup recovery remains unproven")
    recommendations=[]
    laptop_state=status.get("laptop",{}).get("state")
    if laptop_state == "UNVERIFIED":recommendations.append("Install/run Guardian V4 once on the owner laptop; do not weaken endpoint security.")
    elif laptop_state == "BLOCKED_BY_WINDOWS_POLICY":recommendations.append("Do not retry unchanged laptop packages, use Administrator mode, weaken endpoint security or relocate code; scheduled main and cloud audits remain unverified.")
    if receipt["state"] != "VERIFIED":recommendations.append("Keep recovery unverified until a separately authorized restore test succeeds.")
    if status.get("toonbaazi",{}).get("release_ready") is not True:recommendations.append("Keep Toonbaazi originals until render, rights, QC and owner approval all pass.")

    overall="BLOCKED" if failures else "ATTENTION" if attention else "HEALTHY"
    report={
        "version":1,"generated_at":datetime.now(timezone.utc).isoformat(),"overall":overall,
        "failures":failures,"attention":attention,"checks":checks,"restore_receipt":receipt,
        "owner_status":status.get("overall"),"automation_evidence":automation,"recommendations":recommendations,
        "safe_healing":{"reports_regenerated":True,"owner_status_generation_succeeded":not status_failures,
                        "doctor_owned_write_scope":"two-derived-reports-only","legacy_child_side_effects_verified":False,
                        "destructive_actions_attempted":None,"self_modification_attempted":None,"automatic_upgrade_or_merge":None,
                        "doctor_owned_destructive_actions_attempted":False,"doctor_owned_self_modification_attempted":False,
                        "doctor_owned_automatic_upgrade_or_merge":False},
        "boundaries":{"cloud_mutation":None,"laptop_mutation":None,"money_or_trading_action":None,"permanent_deletion":None},
    }
    lines=["OWNER AUTO-DOCTOR",f"Overall: {overall}",f"Checks passed: {sum(checks.values())}/{len(checks)}","Doctor-owned healing: reports regenerated only","Cloud/laptop/money/permanent-delete mutation: UNVERIFIED (legacy child side effects unverified)"]
    if attention:lines.append("Attention: "+" | ".join(attention))
    if failures:lines.append("Failures: "+" | ".join(failures))
    try:
        write_doctor_reports(ROOT, (json.dumps(report,indent=2)+"\n").encode('utf-8'),
                             ("\n".join(lines)+"\n").encode('utf-8'))
    except ValueError:
        print(json.dumps({'overall': 'BLOCKED', 'failures': ['safe doctor report regeneration failed']}))
        return 1
    print(json.dumps(report,indent=2))
    return 1 if failures else 0


if __name__=="__main__":sys.exit(main())
