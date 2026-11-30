#!/usr/bin/env python3
"""Write a secret-free cross-agent snapshot of kit identity and runtime health."""
from __future__ import annotations

import json
import hashlib
import math
import os
import re
import stat
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

SCHEMA = "KHATTRI_SYSTEM_MANIFEST_V1"
DRIVE_IDS = {
    # Known artifact-staging folder, not a verified installed updater binding.
    "kit_update_source": "1X952KgV2ZT8PTT92eJvLkiynUa_AcdW0",
    # The old ID resolves under 09-VERSION-HISTORY, not a live mirror.
    "runtime_mirror": None,
}
HISTORICAL_RUNTIME_FOLDER_ID = "1uHhr6rudqBtoHv7LlWy46UWLcED37s1F"
GITHUB_REPOSITORY = "https://github.com/praveenkhattri51296-beep/youtube-uploader"


MAX_REPORT_BYTES = 256 * 1024


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("ambiguous report")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ValueError("non-finite report")


def _finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite report")
    return number


def _plain_route(folder: Path, *, allow_missing=False):
    result = []
    for parent in (*reversed(folder.parents), folder):
        try:
            info = parent.lstat()
        except FileNotFoundError:
            if allow_missing:
                continue
            raise
        if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise OSError("unsafe manifest route")
        result.append((info.st_dev, info.st_ino, info.st_mode))
    return tuple(result)


def _json(path: Path) -> dict:
    try:
        path = path.absolute()
        route = _plain_route(path.parent)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
                or not 0 < info.st_size <= MAX_REPORT_BYTES):
            return {}
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(path, flags), "rb") as stream:
            opened = os.fstat(stream.fileno())
            if not os.path.samestat(info, opened):
                return {}
            raw = stream.read(MAX_REPORT_BYTES + 1)
            after = os.fstat(stream.fileno())
        fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_nlink")
        current = path.lstat()
        if (len(raw) != info.st_size or any(getattr(info, k) != getattr(after, k) for k in fields)
                or any(getattr(info, k) != getattr(current, k) for k in fields)
                or _plain_route(path.parent) != route):
            return {}
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique, parse_constant=_reject_constant,
                           parse_float=_finite_float)
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _version_label(value):
    # A named scalar field is not permission to forward arbitrary report text.
    return value if isinstance(value, str) and re.fullmatch(r'[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}', value) else None


def _time_label(value):
    if not isinstance(value, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])', value):
        return None
    if value.endswith('-00:00'):
        return None  # RFC3339 unknown local offset is not observed UTC.
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return value if stamp.tzinfo is not None and stamp.utcoffset() is not None else None
    except ValueError:
        return None


def _health_label(value):
    return value if isinstance(value, str) and value in {'healthy', 'attention', 'critical', 'unknown', 'degraded'} else None


EVIDENCE_FILE = "verification-evidence.json"
EVIDENCE_SCHEMA = "KHATTRI_VERIFICATION_EVIDENCE_V1"
EVIDENCE_AREAS = ("installed_runtime", "drive", "dropbox", "telegram", "reboot")


def verification_observation(doc: object, version: dict, *, now: datetime | None = None) -> dict:
    """Correlate supplied non-secret evidence; never authenticate its provenance.

    Producers supply this opt-in record through their existing guarded writer.
    Merely matching local fields cannot establish native/provider acceptance.
    Unknown fields are never forwarded into the cross-agent manifest.
    """
    result = {"schema": "KHATTRI_VERIFICATION_OBSERVATION_V1",
              "scope": "supplied_records_only", "independently_verified": False,
              "execution_authorized": False, "areas": {k: "missing" for k in EVIDENCE_AREAS},
              "reasons": {k: "not_supplied" for k in EVIDENCE_AREAS}}
    if doc is None:
        return result
    result['areas'] = {k: 'invalid' for k in EVIDENCE_AREAS}
    result['reasons'] = {k: 'invalid_envelope' for k in EVIDENCE_AREAS}
    if not isinstance(doc, dict) or not doc or not isinstance(version, dict):
        return result
    def digest(value):
        return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None
    def instant(value):
        if _time_label(value) is None:
            return None
        try:
            return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)
        except (ValueError, OverflowError):
            return None
    release = doc.get('release')
    run = doc.get('run_id')
    if (doc.get('schema') != EVIDENCE_SCHEMA or not isinstance(release, dict)
            or _version_label(release.get('version')) is None
            or not digest(release.get('worker_sha256'))
            or not digest(release.get('index_sha256'))
            or not isinstance(run, str) or not re.fullmatch(r'[0-9a-f]{32}', run)):
        return result
    if (release['version'] != version.get('version')
            or release['worker_sha256'] != version.get('worker_sha256')):
        result['reasons'] = {k: 'release_binding_mismatch' for k in EVIDENCE_AREAS}
        return result
    result['reasons'] = {k: 'invalid_clock' for k in EVIDENCE_AREAS}
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        return result
    result['reasons'] = {k: 'invalid_records' for k in EVIDENCE_AREAS}
    records = doc.get('records')
    if not isinstance(records, dict):
        return result
    for area in EVIDENCE_AREAS:
        if area not in records:
            result['areas'][area] = 'missing'
            result['reasons'][area] = 'not_supplied'
            continue
        item = records[area]
        result['reasons'][area] = 'invalid_record'
        if not isinstance(item, dict):
            continue
        if 'run_id' not in item or 'index_sha256' not in item:
            result['reasons'][area] = 'binding_fields_missing'
            continue
        if item['run_id'] != run or item['index_sha256'] != release['index_sha256']:
            result['reasons'][area] = 'record_binding_mismatch'
            continue
        sampled, expires = instant(item.get('observed_utc')), instant(item.get('expires_utc'))
        result['reasons'][area] = 'invalid_validity_window'
        if sampled is None or expires is None or not 0 < (expires - sampled).total_seconds() <= 86400:
            continue
        if not sampled <= now <= expires:
            result['areas'][area] = 'not_current'
            result['reasons'][area] = 'expired' if now > expires else 'observation_in_future'
            continue
        result['reasons'][area] = 'invalid_or_mismatched_fields'
        valid = False
        if area == 'installed_runtime':
            valid = (item.get('version') == release['version']
                     and item.get('primary_worker_sha256') == release['worker_sha256']
                     and item.get('secondary_worker_sha256') == release['worker_sha256']
                     and item.get('observed_index_sha256') == release['index_sha256'])
        elif area in ('drive', 'dropbox'):
            captured = instant(item.get('provider_modified_utc'))
            valid = (digest(item.get('local_sha256')) and captured is not None and captured <= sampled
                     and digest(item.get('route_sha256')) and digest(item.get('revision_sha256')))
            if area == 'drive':
                valid = valid and item.get('provider_sha256') == item.get('local_sha256')
            else:
                # Existing native bridge receipts are bounded below one 4MiB block.
                size = item.get('size_bytes')
                valid = (valid and type(size) is int and 0 < size <= MAX_REPORT_BYTES
                         and item.get('content_hash') == hashlib.sha256(
                             bytes.fromhex(item['local_sha256'])).hexdigest())
        elif area == 'telegram':
            valid = (item.get('destination_matched') is True and digest(item.get('destination_sha256'))
                     and type(item.get('message_id')) is int and item['message_id'] > 0
                     and type(item.get('event_sequence')) is int and item['event_sequence'] > 0)
        elif area == 'reboot':
            valid = (digest(item.get('previous_boot_sha256')) and digest(item.get('current_boot_sha256'))
                     and item['previous_boot_sha256'] != item['current_boot_sha256']
                     and digest(item.get('previous_state_sha256'))
                     and item.get('recovered_state_sha256') == item['previous_state_sha256']
                     and item.get('directory_sync_observed') is True
                     and item.get('owned_supervisor_recovered') is True)
        if valid:
            result['areas'][area] = 'correlated_supplied_record'
            result['reasons'][area] = 'fields_correlated_not_authenticated'
    return result


def _verification_file_observation(runtime: Path, version: dict, *, now: datetime | None = None) -> dict:
    path = runtime / EVIDENCE_FILE
    doc = _json(path)
    if not doc:
        # Only absence through a safe route is missing. Never mask a rejected
        # file, an unreadable route or a broken link as not-yet-supplied input.
        try:
            _plain_route(path.absolute().parent)
            path.lstat()
        except FileNotFoundError:
            try:
                _plain_route(path.absolute().parent)
            except OSError:
                pass
            else:
                return verification_observation(None, version, now=now)
        except OSError:
            pass
    return verification_observation(doc, version, now=now)


def readiness_summary(observation: dict, pr: object = None, *, expected_head: str | None = None,
                      now: datetime | None = None) -> dict:
    """Advisory only: percentages measure supplied-record coverage, not completion."""
    areas = observation.get('areas', {}) if isinstance(observation, dict) else {}
    count = sum(areas.get(k) == 'correlated_supplied_record' for k in EVIDENCE_AREAS)
    result = dict(schema='KHATTRI_READINESS_SUMMARY_V1', correlated_records=count,
                  required_records=len(EVIDENCE_AREAS), supplied_record_coverage_percent=100 * count / len(EVIDENCE_AREAS),
                  overall_completion_percent=None, independently_verified=False,
                  execution_authorized=False, deployment_authorized=False, merge_authorized=False,
                  rollout_state='hold_independent_native_provider_and_release_acceptance_required',
                  pr_state='missing', pr_reasons=['snapshot_not_supplied'])
    if pr is None:
        return result
    reasons = []
    if not isinstance(pr, dict):
        result.update(pr_state='invalid', pr_reasons=['invalid_snapshot'])
        return result
    if not isinstance(expected_head, str) or not re.fullmatch(r'[0-9a-f]{40}', expected_head):
        reasons.append('expected_head_required')
    elif pr.get('headRefOid') != expected_head:
        reasons.append('head_mismatch')
    raw = pr.get('observed_utc')
    clock = datetime.now(timezone.utc) if now is None else now
    if (_time_label(raw) is None or not isinstance(clock, datetime)
            or clock.tzinfo is None or clock.utcoffset() is None):
        reasons.append('invalid_snapshot_time')
    else:
        try:
            age = (clock - datetime.fromisoformat(raw.replace('Z', '+00:00'))).total_seconds()
            if age < 0:
                reasons.append('snapshot_in_future')
            elif age > 300:
                reasons.append('snapshot_stale')
        except (ValueError, OverflowError):
            reasons.append('invalid_snapshot_time')
    if type(pr.get('number')) is not int or pr['number'] != 218 or pr.get('baseRefName') != 'main':
        reasons.append('pr_identity_mismatch')
    if pr.get('state') != 'OPEN':
        reasons.append('pr_not_open')
    if pr.get('isDraft') is not False:
        reasons.append('draft_or_unknown')
    if pr.get('mergeable') != 'MERGEABLE' or pr.get('mergeStateStatus') != 'CLEAN':
        reasons.append('merge_state_not_clean')
    checks = pr.get('statusCheckRollup')
    required = {'scoped-pr', 'scoped-target-metadata', 'scoped-final'}
    if (not isinstance(checks, list) or not checks
            or not all(isinstance(c, dict) and isinstance(c.get('name'), str)
                       and c.get('status') == 'COMPLETED' and c.get('conclusion') == 'SUCCESS' for c in checks)
            or not required <= {c.get('name') for c in checks if isinstance(c, dict)}):
        reasons.append('checks_missing_or_not_successful')
    result.update(pr_state='hold' if reasons else 'snapshot_checks_passed_not_authorization',
                  pr_reasons=reasons or ['independent_required_checks_reviews_and_release_gates_still_required'])
    return result


def recorded_test_observation(doc: object, version: dict, *, now: datetime | None = None) -> dict:
    """Project an existing producer summary, never launch tests or trust free text."""
    result = dict(schema='KHATTRI_RECORDED_TEST_OBSERVATION_V1', state='missing',
                  scope='recorded_summary_only_not_independently_verified', pass_percent=None)
    if doc is None:
        return result
    result['state'] = 'invalid'
    if (not isinstance(doc, dict) or doc.get('schema') != 'KHATTRI_TEST_SUMMARY_V1'
            or not isinstance(version, dict)):
        return result
    if (doc.get('version') != version.get('version') or _version_label(doc.get('version')) is None
            or not isinstance(doc.get('worker_sha256'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', doc['worker_sha256'])):
        return result
    if doc['worker_sha256'] != version.get('worker_sha256'):
        result['state'] = 'mismatch'
        return result
    counts = [doc.get(k) for k in ('run', 'passed', 'failed', 'errors', 'skipped')]
    if not all(type(v) is int and 0 <= v <= 10000000 for v in counts):
        return result
    run, passed, failed, errors, skipped = counts
    if run != passed + failed + errors + skipped or run == 0:
        return result
    raw = doc.get('observed_utc')
    clock = datetime.now(timezone.utc) if now is None else now
    if _time_label(raw) is None or not isinstance(clock, datetime) or clock.tzinfo is None:
        return result
    try:
        age = (clock - datetime.fromisoformat(raw.replace('Z', '+00:00'))).total_seconds()
    except (ValueError, OverflowError):
        return result
    if age < 0 or age > 86400:
        result['state'] = 'future' if age < 0 else 'stale'
        return result
    result.update(state='recorded', run=run, passed=passed, failed=failed, errors=errors, skipped=skipped,
                  pass_percent=100 * passed / (run-skipped) if run > skipped else None)
    return result


def _recorded_test_file(runtime: Path, version: dict, *, now: datetime | None = None) -> dict:
    path = runtime / 'test-summary.json'
    doc = _json(path)
    if not doc:
        try:
            _plain_route(path.absolute().parent)
            path.lstat()
        except FileNotFoundError:
            return recorded_test_observation(None, version, now=now)
        except OSError:
            pass
    return recorded_test_observation(doc, version, now=now)


def source_observation(value: object, *, now: datetime, max_age_seconds: int) -> dict:
    """UTC/IST represent the same source instant, never refreshed by collection."""
    result = dict(state='missing', observed_utc=None, observed_ist=None, age_seconds=None,
                  scope='stored_source_timestamp_only')
    if value is None:
        return result
    result['state'] = 'invalid'
    if _time_label(value) is None:
        return result
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone(timezone.utc)
        age = (now - stamp).total_seconds()
        ist = stamp.astimezone(timezone(timedelta(hours=5, minutes=30)))
    except (ValueError, OverflowError):
        return result
    result.update(state='future' if age < 0 else 'stale' if age > max_age_seconds else 'current',
                  observed_utc=stamp.isoformat(), observed_ist=ist.isoformat(), age_seconds=age)
    return result


def channel_preparation_observation(nightly: object, *, now: datetime, version: dict | None = None) -> dict:
    """Observe existing prep reports only; never schedule, block or unlock a lane."""
    lanes = ('CH1', 'CH2', 'CH3', 'Instagram', 'Facebook', 'Trading')
    result = {name: dict(state='not_reported', scope='stored_prep_report_only',
                        execution_authorized=False, revenue_verified=False) for name in lanes}
    if not isinstance(nightly, dict):
        return result
    if version is not None:
        if nightly.get('schema') != 'KHATTRI_NIGHTLY_STATUS_V1':
            for lane in result.values():
                lane['state'] = 'schema_unconfirmed'
            return result
        kit = nightly.get('kit')
        if (not isinstance(version, dict) or _version_label(version.get('version')) is None
                or not isinstance(kit, dict) or kit.get('version') != version['version']):
            for lane in result.values():
                lane['state'] = 'version_unconfirmed_or_mismatched'
            return result
    wrapper = source_observation(nightly.get('generated_utc'), now=now, max_age_seconds=600)
    if wrapper['state'] != 'current':
        for lane in result.values():
            lane['state'] = 'nightly_' + wrapper['state']
            lane['observation'] = dict(wrapper)
        return result
    stage = nightly.get('stage1')
    if not isinstance(stage, dict):
        return result
    halt = stage.get('security_halt')
    halt = halt.get('marker_present') if isinstance(halt, dict) else halt
    if type(stage.get('owner_pause')) is not bool or type(halt) is not bool:
        for lane in result.values():
            lane['state'] = 'hold_boundary_unconfirmed'
        return result
    rows = stage.get('pillars')
    if not isinstance(rows, list):
        return result
    suite = stage.get('suite') if isinstance(stage.get('suite'), dict) else {}
    for name in lanes[:-1]:
        matches = [row for row in rows if isinstance(row, dict) and row.get('pillar') == name]
        if not matches:
            continue
        if len(matches) != 1:
            result[name]['state'] = 'invalid'
            continue
        row = matches[0]
        # CH1 queue is sampled by nightly; other prep verdicts must retain the
        # suite producer timestamp, not a refreshed nightly wrapper timestamp.
        sampled = nightly.get('generated_utc') if name == 'CH1' else suite.get('generated_utc')
        clock = source_observation(sampled, now=now, max_age_seconds=600)
        result[name]['observation'] = clock
        if clock['state'] != 'current':
            result[name]['state'] = clock['state']
            continue
        if (datetime.fromisoformat(clock['observed_utc'])
                > datetime.fromisoformat(wrapper['observed_utc'])):
            # A wrapper cannot have observed a producer report from its future,
            # even if both timestamps happen to be fresh at collection time.
            result[name]['state'] = 'source_after_nightly'
            continue
        if stage.get('owner_pause') is True or halt is True:
            result[name]['state'] = 'reported_hold'
            continue
        state = row.get('state')
        allowed = {
            'CH1': {'ready', 'partial', 'unknown'},
            'CH2': {'pre_go_prepared_report_only', 'pre_staged_not_wired_in_kit',
                    'ch2_prep_partial', 'ch2_prep_pending', 'ch2_prep_error'},
            # No CH3 evaluator currently exists: do not borrow another lane's
            # prepared claim, even if a supplied report labels the row CH3.
            'CH3': {'pre_staged_not_wired_in_kit'},
            'Instagram': {'pre_go_prepared_report_only', 'pre_staged_not_wired_in_kit',
                          'igfb_prep_partial', 'igfb_prep_pending', 'igfb_prep_error'},
            'Facebook': {'pre_go_prepared_report_only', 'pre_staged_not_wired_in_kit',
                         'igfb_prep_partial', 'igfb_prep_pending', 'igfb_prep_error'},
        }[name]
        result[name]['state'] = ('reported_' + state if isinstance(state, str) and state in allowed else 'invalid')
    # Trading is deliberately not inferred from media prep or heartbeat. Its
    # existing dedicated paper observer remains authoritative for report scope.
    return result


def coordination_observation(doc: object, *, expected_head: object, now: datetime) -> dict:
    """Advisory overlap detection, not a lock, live probe or merge permission."""
    result = dict(schema='KHATTRI_COORDINATION_OBSERVATION_V1', state='missing',
                  scope='supplied_observation_only_not_a_lock', watcher='unknown',
                  active_loops='unknown', progress_updates=None, self_improvement_updates=None,
                  merge_sync_gate='hold', execution_authorized=False, merge_authorized=False,
                  deployment_authorized=False, network_calls=0, files_written=False)
    if doc is None:
        return result
    result['state'] = 'invalid'
    if (not isinstance(doc, dict) or doc.get('schema') != 'KHATTRI_COORDINATION_STATUS_V1'
            or not isinstance(expected_head, str) or not re.fullmatch(r'[0-9a-f]{40}', expected_head)):
        return result
    stamp = source_observation(doc.get('observed_utc'), now=now, max_age_seconds=90)
    result['observation'] = stamp
    if stamp['state'] != 'current':
        result['state'] = 'observation_' + stamp['state']
        return result
    for key in ('repo_head', 'watcher_head'):
        value = doc.get(key)
        if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{40}', value):
            return result
        if value != expected_head:
            result['state'] = 'head_mismatch'
            return result
    watcher = doc.get('watcher')
    if (watcher not in ('idle', 'polling', 'syncing') or type(doc.get('merge_inflight')) is not bool
            or type(doc.get('sync_inflight')) is not bool or type(doc.get('loops_running')) is not bool
            or (watcher == 'syncing') != doc['sync_inflight']):
        return result
    for key in ('progress_updates', 'self_improvement_updates'):
        value = doc.get(key)
        if type(value) is not int or not 0 <= value <= 10000000:
            return result
    result.update(watcher='reported_' + watcher,
                  active_loops='reported_running' if doc['loops_running'] else 'reported_not_running',
                  progress_updates=doc['progress_updates'], self_improvement_updates=doc['self_improvement_updates'])
    if doc['merge_inflight'] or doc['sync_inflight']:
        result['state'] = 'overlap_reported' if doc['merge_inflight'] and doc['sync_inflight'] else 'operation_inflight'
    else:
        result['state'] = 'no_overlap_reported_not_permission'
        result['merge_sync_gate'] = 'independent_lease_and_required_checks_still_required'
    return result


def _coordination_file(runtime: Path, *, expected_head: object, now: datetime) -> dict:
    path = runtime / 'coordination-status.json'
    doc = _json(path)
    if not doc:
        try:
            _plain_route(path.absolute().parent)
            path.lstat()
        except FileNotFoundError:
            doc = None
        except OSError:
            pass
    return coordination_observation(doc, expected_head=expected_head, now=now)


def update_readiness_progress(tests: dict, coordination: dict, readiness: dict) -> dict:
    """Advance a fixed scoped evidence meter; never manufacture overall acceptance."""
    tests_pass = (tests.get('state') == 'recorded' and tests.get('failed') == 0
                  and tests.get('errors') == 0 and type(tests.get('passed')) is int
                  and tests['passed'] > 0)
    idle = coordination.get('state') == 'no_overlap_reported_not_permission'
    pr_pass = readiness.get('pr_state') == 'snapshot_checks_passed_not_authorization'
    proof_pass = (readiness.get('correlated_records') == len(EVIDENCE_AREAS))
    milestones = dict(repo_tests=tests_pass, coordination=idle, pr_snapshot=pr_pass,
                      supplied_proof_coverage=proof_pass)
    return dict(schema='KHATTRI_UPDATE_PROGRESS_V1',
                scope='four_supplied_evidence_milestones_not_overall_completion',
                milestones=milestones, completed=sum(milestones.values()), required=4,
                scoped_progress_percent=25 * sum(milestones.values()),
                repo_status='recorded_tests_passed' if tests_pass else 'hold',
                merge_status='candidate_requires_independent_checks_and_lease' if tests_pass and idle and pr_pass else 'hold',
                deploy_status='hold_reviewed_pinned_cutover_and_native_acceptance_required',
                overall_completion_percent=None, merge_authorized=False,
                deployment_authorized=False, active_loops_modified=False)


def supervisor_observation(doc: object, *, now: datetime) -> dict:
    """Redact the existing supervisor receipt; do not infer native ownership."""
    result = dict(state='missing', reported_state='unknown', observed_utc=None,
                  observed_ist=None, age_seconds=None, owned_roles_reported=0,
                  respawns_total=None, native_ownership_verified=False)
    if not doc:
        return result
    result['state'] = 'invalid'
    states = {'running', 'degraded', 'worker_starting', 'holding', 'stopped', 'hold_cleanup_unconfirmed'}
    if (not isinstance(doc, dict) or doc.get('schema') != 'KHATTRI_CORE_SUPERVISOR_V1'
            or doc.get('loop') != 'watch' or not isinstance(doc.get('supervisor_state'), str)
            or doc.get('supervisor_state') not in states
            or doc.get('publish_authorized') is not False):
        return result
    roles = doc.get('sidecars')
    count = doc.get('respawns_total')
    if not isinstance(roles, dict) or type(count) is not int or not 0 <= count <= 10000000:
        return result
    known = {'worker', 'KHATTRI-AUTO-UPDATER', 'KHATTRI-DRIVE-MIRROR',
             'KHATTRI-KEEP-AWAKE', 'KHATTRI-NIGHTLY-STATUS', 'KHATTRI-SCHEDULER'}
    if any(role not in known or not isinstance(row, dict) or row.get('state') != 'owned_running'
           for role, row in roles.items()):
        return result
    stamp = source_observation(doc.get('generated_utc'), now=now, max_age_seconds=180)
    for key in ('state', 'observed_utc', 'observed_ist', 'age_seconds'):
        result[key] = stamp[key]
    if stamp['state'] == 'current':
        result.update(reported_state=doc['supervisor_state'], owned_roles_reported=len(roles),
                      respawns_total=count)
    return result


def consolidated_status(snapshot: dict) -> dict:
    """One redacted view of existing observations, never a live-process claim."""
    sources = snapshot['source_observations']
    health = snapshot['health']
    def signal(name, stamp):
        observation = sources[name]
        return dict(state=observation['state'], last_seen_utc=stamp,
                    age_seconds=observation.get('age_seconds'))
    worker = signal('worker', health['heartbeat_utc'])
    worker['health'] = ('reported_ok' if health['heartbeat_ok'] is True else
                        'reported_not_ok' if health['heartbeat_ok'] is False else 'unknown') if worker['state'] == 'current' else 'unknown'
    coordination = snapshot['coordination']
    progress = snapshot['update_progress']
    return dict(schema='KHATTRI_CONSOLIDATED_STATUS_V1',
                scope=snapshot['observation_scope'], generated_utc=snapshot['generated_utc'],
                generated_ist=snapshot['generated_ist'], laptop_worker=worker,
                scheduler=signal('scheduler', health['scheduler_tick_utc']),
                supervisor=snapshot['supervisor'],
                updater=dict(state=sources['updater']['state'],
                             age_seconds=sources['updater'].get('age_seconds'),
                             version=health['updater_version']),
                watcher=coordination['watcher'], active_loops=coordination['active_loops'],
                coordination_state=coordination['state'],
                repo_tests=snapshot['recorded_tests']['state'],
                repo_status=progress['repo_status'], merge_status=progress['merge_status'],
                deploy_status=progress['deploy_status'],
                scoped_progress_percent=progress['scoped_progress_percent'],
                overall_completion_percent=None, laptop_verified=False,
                deployment_authorized=False)


def build_manifest(kit_root: Path, runtime: Path, *, now: datetime | None = None) -> dict:
    now = datetime.now(timezone.utc) if now is None else now
    if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('aware observation clock required')
    now = now.astimezone(timezone.utc)
    version = _json(kit_root / "VERSION.json")
    heartbeat = _json(runtime / "heartbeat.json")
    scheduler = _json(runtime / "scheduler-status.json")
    nightly = _json(runtime / "nightly-status.json")
    updater = _json(runtime / "auto-updater-status.json")
    verification = _verification_file_observation(runtime, version, now=now)
    tests = _recorded_test_file(runtime, version, now=now)
    coordination = _coordination_file(runtime, expected_head=version.get('main_commit'), now=now)
    readiness = readiness_summary(verification)
    jobs = scheduler.get("jobs")
    known_jobs = {"integrity", "thermal", "suite", "backup", "stage1", "e4d", "storage"}
    snapshot = {
        "schema": SCHEMA,
        "generated_utc": now.replace(microsecond=0).isoformat(),
        "generated_ist": now.astimezone(timezone(timedelta(hours=5, minutes=30))).replace(microsecond=0).isoformat(),
        "observation_scope": "stored_local_reports_not_live_process_or_provider_attestation",
        "source_observations": {
            "worker": source_observation(heartbeat.get('updated_at_utc') if 'updated_at_utc' in heartbeat else heartbeat.get('utc'), now=now, max_age_seconds=180),
            "scheduler": source_observation(scheduler.get('tick_utc'), now=now, max_age_seconds=180),
            "nightly": source_observation(nightly.get('generated_utc'), now=now, max_age_seconds=180),
            "updater": source_observation(updater.get('updated_utc') if 'updated_utc' in updater else updater.get('generated_utc'), now=now, max_age_seconds=600),
        },
        "git_provenance": {
            "scope": "packaged_manifest_only_not_current_checkout",
            "build_commit": version.get('main_commit') if isinstance(version.get('main_commit'), str) and re.fullmatch(r'[0-9a-f]{40}', version['main_commit']) else None,
            "current_checkout_verified": False,
        },
        "system": {
            "kit_version": _version_label(version.get("version")),
            "canonical_display_name": "KHATTRI SUPREME V1",
            "canonical_windows_root": r"D:\Khattri-Supreme-V1\CORE-LIVE\KHATTRI-SUPREME-V1",
            "legacy_windows_root": r"D:\Khattri-Supreme-V1\CORE-LIVE\Khattri-Sovereign-Core-v11",
            "publish_authorized": False,
            "bootstrap_pr": 87,
        },
        "sources": {
            "google_drive_folder_ids": dict(DRIVE_IDS),
            "google_drive_route_observation": {
                "current_runtime_provider_route_verified": False,
                "installed_update_watch_route_verified": False,
                "kit_folder_scope": "artifact_staging_only_not_verified_watched_destination",
                "historical_runtime_folder_id": HISTORICAL_RUNTIME_FOLDER_ID,
                "historical_runtime_scope": "archived_copy_not_live_status_source",
            },
            "github_repositories": [GITHUB_REPOSITORY],
        },
        "supervisor": supervisor_observation(_json(runtime / 'core-supervisor-status.json'), now=now),
        "verification": verification,
        "readiness": readiness,
        "recorded_tests": tests,
        "coordination": coordination,
        "update_progress": update_readiness_progress(tests, coordination, readiness),
        "channel_preparation": channel_preparation_observation(nightly, now=now, version=version),
        "health": {
            "heartbeat_ok": heartbeat.get("ok") if type(heartbeat.get("ok")) is bool else None,
            # Prefer the current worker schema; a malformed canonical value
            # must not be masked by a stale legacy alias. Still report-only.
            "heartbeat_utc": (_time_label(heartbeat.get("updated_at_utc")) if "updated_at_utc" in heartbeat
                              else _time_label(heartbeat.get("utc")) or _time_label(heartbeat.get("timestamp"))),
            "scheduler_tick_utc": _time_label(scheduler.get("tick_utc")),
            "scheduler_jobs": sorted(known_jobs.intersection(jobs)) if isinstance(jobs, dict) else [],
            "nightly_health": _health_label(nightly["health"].get("state") if isinstance(nightly.get("health"), dict) else nightly.get("health_state")),
            "updater_version": _version_label(updater.get("current_version")),
        },
    }

    snapshot["consolidated_status"] = consolidated_status(snapshot)
    return snapshot


def write_manifest(kit_root: Path, runtime: Path) -> Path:
    runtime = runtime.absolute()
    _plain_route(runtime, allow_missing=True)  # Before mkdir can traverse links.
    runtime.mkdir(parents=True, exist_ok=True)
    route = _plain_route(runtime)
    target = runtime / "SYSTEM-MANIFEST.json"
    def fingerprint(info):
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    def target_identity():
        try:
            info = target.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400):
            raise OSError("unsafe manifest target")
        return fingerprint(info)
    original = target_identity()
    payload = build_manifest(kit_root, runtime)
    fd, temp_name = tempfile.mkstemp(prefix=".SYSTEM-MANIFEST-", suffix=".tmp", dir=runtime)
    scratch, created = Path(temp_name), None
    def owned():
        try:
            info = scratch.lstat()
            return (created is not None and _plain_route(runtime) == route
                    and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                    and not getattr(info, "st_file_attributes", 0) & 0x400
                    and os.path.samestat(info, created))
        except OSError:
            return False
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            created = os.fstat(stream.fileno())
            json.dump(payload, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            completed = fingerprint(os.fstat(stream.fileno()))
        if not owned() or fingerprint(scratch.lstat()) != completed or target_identity() != original:
            raise OSError("manifest changed before replacement")
        os.replace(scratch, target)
        if _plain_route(runtime) != route or fingerprint(target.lstat())[:6] != completed[:6]:
            raise OSError("manifest changed after replacement")
    finally:
        if owned():
            scratch.unlink(missing_ok=True)
    return target


def isolated_paper_backtest(prices: list, positions: list, *, cost_bps: float = 0) -> dict:
    """Pure long/flat arithmetic on caller-supplied fixtures, never a broker API.

    Position i is a predeclared exposure for price interval i..i+1. Caller is
    responsible for historical availability; this engine cannot prove no leakage.
    """
    if (not isinstance(prices, list) or not 2 <= len(prices) <= 10000
            or not isinstance(positions, list) or len(positions) != len(prices)-1
            or type(cost_bps) not in (int, float) or not 0 <= cost_bps <= 10000):
        raise ValueError('invalid_paper_fixture')
    if (not all(type(v) in (int, float) and 0 < v <= 1e12 for v in prices)
            or not all(type(v) is int and v in (0, 1) for v in positions)):
        raise ValueError('invalid_paper_fixture')
    equity, previous = 1.0, 0
    peak, max_drawdown, turnover = 1.0, 0.0, 0
    for index, position in enumerate(positions):
        change = abs(position-previous)
        turnover += change
        fee = change * cost_bps / 10000
        equity *= 1 - fee
        # Count entry-cost drawdown even if the subsequent interval recovers.
        max_drawdown = max(max_drawdown, 1 - equity / peak)
        if position:
            equity *= prices[index+1] / prices[index]
        if not math.isfinite(equity):
            raise ValueError('paper_numeric_overflow')
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, 1 - equity / peak)
        previous = position
    turnover += previous
    equity *= 1 - previous * cost_bps / 10000  # Explicit final liquidation cost.
    max_drawdown = max(max_drawdown, 1 - equity / peak)
    return dict(schema='KHATTRI_ISOLATED_PAPER_BACKTEST_V1', scope='caller_fixture_only',
                intervals=len(positions), final_equity_multiple=equity,
                max_drawdown_percent=100 * max_drawdown, turnover_units=turnover,
                exposed_intervals=sum(positions), cost_bps=cost_bps,
                drawdown_scope='fixture_interval_endpoints_and_cost_events_only',
                live_trades=0, network_calls=0, real_money_authorized=False,
                strategy_validated=False, revenue_verified=False)


def safe_prep_check(kit_root: Path, idea: str) -> dict:
    """One-shot existing offline builders, in-memory only; no runtime writes."""
    from runpy import run_path
    scripts = Path(__file__).resolve().parent
    components = {}
    def invoke(name, function, argument, fallback):
        try:
            value = run_path(str(scripts / (name + '.py')))[function](argument)
            if isinstance(fallback, tuple):
                if (not isinstance(value, tuple) or len(value) != 2
                        or (value[0] is not None and not isinstance(value[0], dict))
                        or not isinstance(value[1], str)):
                    raise ValueError('invalid component shape')
            elif not isinstance(value, dict) or value.get('state') not in ('pending', 'partial', 'prepared', 'blocked'):
                raise ValueError('invalid component shape')
        except Exception:
            # Isolate ordinary component failure; never swallow interrupts or
            # expose arbitrary exception messages/paths from a broken package.
            components[name] = 'unavailable'
            return fallback
        components[name] = 'builder_returned_not_readiness'
        return value
    package, package_reason = invoke('pillar_package', 'build_package', idea, (None, 'component_unavailable'))
    specs, social_reason = invoke('igfb_prep', 'build_spec', idea, (None, 'component_unavailable'))
    checklist = invoke('ch2_prep', 'build_checklist',
                       kit_root / 'app/toonbaazi/production/episodes/tb-s01e01',
                       dict(state='pending', items=[], reason='component_unavailable'))
    # CH3 identity/rights/format are not inferred from CH1 or CH2. A separate
    # requirements draft is useful prep, not a ready asset or publisher.
    ch3 = dict(pillar='CH3', state='isolated_requirements_draft',
               required=['independent_channel_brief', 'rights_review', 'format_review'],
               execution_authorized=False)
    return dict(schema='KHATTRI_SAFE_PREP_CHECK_V1', scope='offline_in_memory_only',
                components=components, package=package, package_reason=package_reason,
                social=specs, social_reason=social_reason, ch2=checklist, ch3=ch3,
                trading=isolated_paper_backtest([100.0, 101.0, 99.0], [0, 0]),
                trading_input_scope='built_in_synthetic_flat_fixture_not_live_or_strategy_evidence',
                update_readiness=dict(state='hold_reviewed_pinned_route_required',
                    source_mode='standalone_runtime_kit_not_assumed_git_checkout',
                    git_pull_performed=False, auto_pull_enabled=False, deployment_authorized=False),
                network_calls=0, files_written=False, publish_authorized=False,
                deployment_authorized=False, real_money_authorized=False)


WORKFLOW_TEMPLATE_SHA256 = "8b57fa7dccc192fef310b305044db31f39123072163a8e8cd0745afe79696427"


def kit_self_check(kit_root: Path) -> dict:
    """Bounded local contract checks; no workflows, processes or native probes."""
    now = datetime.now(timezone.utc)
    snapshot = build_manifest(kit_root, kit_root / 'runtime', now=now)
    checks = {}
    utc = datetime.fromisoformat(snapshot['generated_utc'])
    ist = datetime.fromisoformat(snapshot['generated_ist'])
    checks['utc_ist'] = ('passed' if utc == ist and ist.utcoffset() == timedelta(hours=5, minutes=30)
                         else 'invalid')
    checks['manifest_boundary'] = ('passed' if snapshot['system']['publish_authorized'] is False
        and snapshot['readiness']['merge_authorized'] is False
        and snapshot['readiness']['deployment_authorized'] is False
        and snapshot['readiness']['overall_completion_percent'] is None else 'invalid')
    checks['precheck_boundary'] = ('passed' if readiness_summary({})['merge_authorized'] is False else 'invalid')
    checks['synthetic_paper'] = ('passed' if isolated_paper_backtest([100, 110], [0])['final_equity_multiple'] == 1 else 'invalid')
    # Exact public repository template only. A laptop kit lacking repository
    # metadata is honestly missing this check, not failed live operation.
    path = Path(__file__).absolute().parents[3] / '.github/workflows/v1-proof-precheck.yml'
    checks['workflow_template'] = 'invalid'
    try:
        route = _plain_route(path.parent)
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & 0x400 or not 0 < info.st_size <= 65536):
            raise OSError('unsafe template')
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            raw = stream.read(65537)
            after = os.fstat(stream.fileno())
        fields = ('st_dev', 'st_ino', 'st_mode', 'st_nlink', 'st_size', 'st_mtime_ns')
        current = path.lstat()
        if (len(raw) == info.st_size and len(raw) <= 65536
                and all(getattr(info, k) == getattr(opened, k) == getattr(after, k) == getattr(current, k) for k in fields)
                and opened.st_ctime_ns == after.st_ctime_ns and info.st_ctime_ns == current.st_ctime_ns
                and route == _plain_route(path.parent)
                and hashlib.sha256(raw).hexdigest() == WORKFLOW_TEMPLATE_SHA256):
            checks['workflow_template'] = 'passed'
    except FileNotFoundError:
        checks['workflow_template'] = 'missing'
    except (OSError, ValueError):
        pass
    return dict(schema='KHATTRI_KIT_SELF_CHECK_V1', generated_utc=snapshot['generated_utc'],
                generated_ist=snapshot['generated_ist'], checks=checks,
                state='local_contracts_passed' if set(checks.values()) == {'passed'} else 'hold',
                scope='local_code_and_template_only_not_live_acceptance',
                merge_authorized=False, deployment_authorized=False, laptop_verified=False,
                network_calls=0, files_written=False)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kit-root", default=str(Path(__file__).resolve().parents[2]))
    ap.add_argument("--runtime", default="runtime")
    ap.add_argument("--self-check", action="store_true", help="Read-only bounded manifest/precheck/time/workflow contract validation")
    ap.add_argument("--safe-prep-check", action="store_true", help="Run isolated existing prep builders and synthetic paper arithmetic in memory")
    ap.add_argument("--idea", default="midnight chai mystery", help="Three-word offline prep idea")
    ap.add_argument("--snapshot-only", action="store_true", help="Print a fresh redacted snapshot without writing or controlling processes")
    ap.add_argument("--readiness-only", action="store_true", help="Print redacted advisory status without writing or starting anything")
    ap.add_argument("--expected-head", help="Independently known exact Git head for optional PR snapshot comparison")
    args = ap.parse_args(argv)
    if sum((args.snapshot_only, args.readiness_only, args.safe_prep_check, args.self_check)) > 1:
        ap.error("choose one read-only view")
    if args.expected_head is not None and not args.readiness_only:
        ap.error("--expected-head requires --readiness-only")
    kit_root = Path(args.kit_root).expanduser()
    runtime = Path(args.runtime).expanduser()
    if not runtime.is_absolute():
        runtime = kit_root / runtime
    if args.self_check:
        result = kit_self_check(kit_root)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['state'] == 'local_contracts_passed' else 2
    if args.safe_prep_check:
        print(json.dumps(dict(snapshot=build_manifest(kit_root, runtime),
                              prep=safe_prep_check(kit_root, args.idea)), sort_keys=True))
        return 2  # Successful observation is never release/live authorization.
    if args.snapshot_only:
        print(json.dumps(build_manifest(kit_root, runtime), sort_keys=True))
        return 2
    if args.readiness_only:
        now = datetime.now(timezone.utc)
        version = _json(kit_root / 'VERSION.json')
        observation = _verification_file_observation(runtime, version, now=now)
        pr_path = runtime / 'pr218-readiness.json'
        pr = _json(pr_path)
        if not pr:
            try:
                _plain_route(pr_path.absolute().parent)
                pr_path.lstat()
            except FileNotFoundError:
                pr = None
            except OSError:
                pass
        tests = _recorded_test_file(runtime, version, now=now)
        readiness = readiness_summary(observation, pr, expected_head=args.expected_head, now=now)
        coordination = _coordination_file(runtime, expected_head=args.expected_head, now=now)
        progress = update_readiness_progress(tests, coordination, readiness)
        snapshot = build_manifest(kit_root, runtime, now=now)
        snapshot.update(verification=observation, recorded_tests=tests, readiness=readiness,
                        coordination=coordination, update_progress=progress)
        print(json.dumps(dict(verification=observation, recorded_tests=tests, readiness=readiness,
                              coordination=coordination, update_progress=progress,
                              consolidated_status=consolidated_status(snapshot)), sort_keys=True))
        return 2  # Report only, never a GO or an executor.
    try:
        target = write_manifest(kit_root, runtime)
    except (OSError, ValueError):
        print("SYSTEM_MANIFEST_HOLD reason=unsafe_or_unavailable_runtime")
        return 1
    print(f"SYSTEM_MANIFEST_WRITTEN path={target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
