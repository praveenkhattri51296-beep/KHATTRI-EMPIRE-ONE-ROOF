"""Read-only Telegram status notifier for Khattri Supreme V1.

Reads local runtime status receipts (trading-status.json, auto-updater-status.json)
and sends a clean status card to the Owner's private Telegram chat using
TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from .env.

Safety invariants:
- Read-only: never places orders, never modifies ledgers, never publishes externally.
- If TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is absent, exits cleanly with 0 network calls.
"""
from __future__ import annotations

import importlib.util
import json
import math
import os
import re
import stat
import unicodedata
from http.client import HTTPException
import urllib.request
from pathlib import Path
from typing import Any


def load_dotenv_file(env_path: Path) -> dict[str, str]:
    raw = _read_local_bytes(env_path)
    if raw is None:
        return {}
    try:
        lines = raw.decode('utf-8').splitlines()
    except UnicodeError:
        return {}
    values: dict[str, str] = {}
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        if not key or key in values:
            return {}
        values[key] = val.strip().strip('"').strip("'")
    return values


MAX_STATUS_BYTES = 256 * 1024


def _read_local_bytes(path: Path) -> bytes | None:
    try:
        path = path.absolute()
        # Check ancestors top-down so a linked directory is never traversed.
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return None
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_STATUS_BYTES:
            return None
        fields = ('st_dev', 'st_ino', 'st_size', 'st_mtime_ns', 'st_ctime_ns', 'st_nlink')
        before = tuple(getattr(info, key) for key in fields)
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
        with os.fdopen(os.open(path, flags), 'rb') as stream:
            opened = os.fstat(stream.fileno())
            if not stat.S_ISREG(opened.st_mode) or tuple(getattr(opened, key) for key in fields) != before:
                return None
            raw = stream.read(MAX_STATUS_BYTES + 1)
            after = os.fstat(stream.fileno())
        if (len(raw) != info.st_size or len(raw) > MAX_STATUS_BYTES
                or tuple(getattr(after, key) for key in fields) != before
                or tuple(getattr(path.lstat(), key) for key in fields) != before):
            return None
        return raw
    except (OSError, ValueError, UnicodeError, RecursionError):
        return None


def _read_json(path: Path) -> dict[str, Any]:
    raw = _read_local_bytes(path)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=_response_object,
                          parse_float=_response_number, parse_constant=_response_number)
        return data if isinstance(data, dict) else {}
    except (ValueError, UnicodeError, RecursionError):
        return {}


def format_status_message(trading: dict[str, Any], updater: dict[str, Any]) -> str:
    feed = trading.get("feed_health", "UNKNOWN")
    regime = trading.get("active_regime", "UNKNOWN")
    readiness = trading.get("readiness_pct")
    readiness_label = (f"{readiness}%" if type(readiness) in (int, float)
                       and 0 <= readiness <= 100 and math.isfinite(readiness) else "UNKNOWN")
    live_orders = trading.get("live_orders", "UNKNOWN")
    stages = trading.get("readiness_stages")
    stages = stages if isinstance(stages, dict) else {}
    live_release = stages.get("live_release", "UNKNOWN")
    oos = stages.get("historical_oos_points", "UNKNOWN")
    oos_target = stages.get("historical_oos_close_target", "UNKNOWN")
    fwd = stages.get("forward_paper_points", "UNKNOWN")
    fwd_target = stages.get("forward_close_target", "UNKNOWN")
    paper_state = trading.get("paper_simulation_state", "UNKNOWN")
    updater_ver = updater.get("current_version", "unknown")
    updater_mode = updater.get("mode", "unknown")

    return (
        "KHATTRI SUPREME V1 - LOCAL SNAPSHOT\n"
        "Freshness and live operation not verified\n"
        f"Feed: {feed} | Regime: {regime}\n"
        f"Paper: {paper_state} | Readiness: {readiness_label}\n"
        f"OOS: {oos}/{oos_target} | Forward: {fwd}/{fwd_target}\n"
        f"Updater: v{updater_ver} ({updater_mode})\n"
        f"Safety: live_orders={live_orders} | live_release={live_release}"
    )


MAX_RESPONSE_BYTES = 64 * 1024


def _response_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('ambiguous provider response')
        result[key] = value
    return result


def _response_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError('nonfinite provider response')
    return number


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _message_safe(text: str, token: str = '') -> bool:
    """Reuse the packaged firewall; unavailable or partial scans never send."""
    try:
        if not isinstance(text, str) or (token and token in text):
            return False
        # Keep ordinary Unicode and card line breaks; refuse terminal controls,
        # bidi overrides/isolates and alternate separators that can disguise status.
        if any((unicodedata.category(ch) in ('Cc', 'Zl', 'Zp') and ch != '\n')
               or unicodedata.bidirectional(ch) in
               ('LRE', 'RLE', 'LRO', 'RLO', 'PDF', 'LRI', 'RLI', 'FSI', 'PDI')
               for ch in text):
            return False
        firewall = Path(__file__).absolute().with_name('secret_firewall.py')
        for part in (*reversed(firewall.parents), firewall):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                return False
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        spec = importlib.util.spec_from_file_location('_telegram_secret_firewall', firewall)
        if spec is None or spec.loader is None:
            return False
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        raw = text.encode('utf-8')
        return len(raw) <= module.HEAD_BYTES and module.scan_bytes(raw) == []
    except Exception:
        return False


def send_telegram_message(token: str, chat_id: str, text: str, *, acknowledgement: dict | None = None) -> bool:
    # Caller-owned receipt contains no token, raw chat identifier or message text.
    # Clear stale success even if this attempt fails before transport.
    if acknowledgement is not None:
        acknowledgement.clear()
    if (not isinstance(token, str) or not re.fullmatch(r'[0-9]{1,20}:[A-Za-z0-9_-]{1,200}', token)
            or not isinstance(chat_id, str)
            or not re.fullmatch(r'(?:-?[1-9][0-9]{0,19}|@[A-Za-z][A-Za-z0-9_]{4,31})', chat_id)
            or not isinstance(text, str) or not 0 < len(text) <= 4096
            or not _message_safe(text, token)):
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        with opener.open(req, timeout=15) as resp:
            if not 200 <= resp.status < 300:
                return False
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return False
        body = json.loads(raw.decode('utf-8'), object_pairs_hook=_response_object,
                          parse_float=_response_number, parse_constant=_response_number)
        if not isinstance(body, dict) or body.get('ok') is not True:
            return False
        result = body.get('result')
        if (not isinstance(result, dict) or type(result.get('message_id')) is not int
                or result['message_id'] <= 0 or not isinstance(result.get('chat'), dict)):
            return False
        chat = result['chat']
        if type(chat.get('id')) is not int or chat['id'] == 0:
            return False
        if chat_id.startswith('@'):
            username = chat.get('username')
            matched = isinstance(username, str) and username.casefold() == chat_id[1:].casefold()
        else:
            matched = str(chat['id']) == chat_id
        if matched and acknowledgement is not None:
            import hashlib
            acknowledgement.update(schema='KHATTRI_TELEGRAM_ACK_V1', destination_matched=True,
                                   message_id=result['message_id'],
                                   destination_sha256=hashlib.sha256(str(chat['id']).encode('utf-8')).hexdigest())
        return matched
    except (OSError, HTTPException, ValueError, UnicodeError, RecursionError):
        return False


def notify_once(runtime_dir: Path, env_path: Path | None = None) -> tuple[bool, str]:
    env_vals = load_dotenv_file(env_path) if env_path else {}
    token = os.environ.get("TELEGRAM_BOT_TOKEN") or env_vals.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or env_vals.get("TELEGRAM_CHAT_ID", "")
    trading = _read_json(runtime_dir / "trading-status.json")
    updater = _read_json(runtime_dir / "auto-updater-status.json")
    msg = format_status_message(trading, updater)
    if not _message_safe(msg, token):
        return False, 'KHATTRI SUPREME V1 - status withheld: content safety not verified'
    if not token or not chat_id:
        return False, msg
    ok = send_telegram_message(token, chat_id, msg)
    return ok, msg


MILESTONE_OUTBOX = 'telegram-milestones.json'
MILESTONE_SCHEMA = 'KHATTRI_TELEGRAM_MILESTONES_V1'
MILESTONE_RECONCILE = 'telegram-milestone-reconcile.json'
_MILESTONE_STATES = frozenset(('running', 'degraded', 'holding', 'stopped'))


def milestone_observation(doc: object) -> dict:
    """Pure redacted projection; stored responses are not independent delivery proof."""
    result = dict(schema='KHATTRI_TELEGRAM_OBSERVATION_V1', state='unavailable',
                  scope='stored_outbox_only', destination_matched_response_observed=False,
                  device_delivery_verified=False, network_calls=0)
    if not isinstance(doc, dict) or not doc:
        return result
    result['state'] = 'invalid'
    if (doc.get('schema') != MILESTONE_SCHEMA or type(doc.get('sequence')) is not int
            or doc['sequence'] < 0 or 'pending' not in doc or 'last_state' not in doc):
        return result
    sequence, state, pending = doc['sequence'], doc['last_state'], doc['pending']
    if sequence == 0:
        if state is None and pending is None and 'last_acknowledgement' not in doc:
            result['state'] = 'no_events'
        return result
    if not isinstance(state, str) or state not in _MILESTONE_STATES:
        return result
    if pending is not None:
        if (not isinstance(pending, dict) or pending.get('state') != state
                or pending.get('phase') not in ('pending', 'inflight', 'unknown')
                or type(pending.get('attempts')) is not int or not 0 <= pending['attempts'] <= 1000000):
            return result
        result['state'] = 'pending' if pending['phase'] == 'pending' else 'unknown'
        return result  # Never promote an older successful event over a new one.
    ack = doc.get('last_acknowledgement')
    if ack is None:
        result['state'] = 'no_provider_acknowledgement'
        return result
    if (not isinstance(ack, dict) or ack.get('schema') != 'KHATTRI_TELEGRAM_ACK_V1'
            or ack.get('scope') != 'provider_response_only_not_device_delivery'
            or ack.get('destination_matched') is not True
            or type(ack.get('sequence')) is not int or ack['sequence'] != sequence
            or ack.get('state') != state or type(ack.get('message_id')) is not int or ack['message_id'] <= 0
            or not isinstance(ack.get('destination_sha256'), str)
            or not re.fullmatch(r'[0-9a-f]{64}', ack['destination_sha256'])):
        return result
    try:
        if type(ack.get('observed_at')) not in (int, float) or ack['observed_at'] < 0 or not math.isfinite(ack['observed_at']):
            return result
    except OverflowError:
        return result
    result.update(state='matched_response_recorded', destination_matched_response_observed=True,
                  event_sequence=sequence, event_state=state)
    return result


def _save_milestones(runtime: Path, doc: dict) -> None:
    """Single owned nightly writer; durable intent precedes any network attempt."""
    import tempfile
    encoded = json.dumps(doc, sort_keys=True, allow_nan=False).encode('utf-8')
    if len(encoded) > MAX_STATUS_BYTES:
        raise OSError('outbox exceeds byte limit')
    runtime = runtime.absolute()
    def route_identity():
        route = []
        for parent in (*reversed(runtime.parents), runtime):
            info = parent.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise OSError('unsafe runtime')
            route.append((info.st_dev, info.st_ino, info.st_mode))
        return tuple(route)
    route = route_identity()
    runtime_identity = route[-1][:2]
    target = runtime / MILESTONE_OUTBOX
    def target_identity():
        try:
            info = target.lstat()
        except FileNotFoundError:
            return None
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise OSError('unsafe outbox')
        return (info.st_dev, info.st_ino, info.st_mode, info.st_nlink,
                info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    original = target_identity()
    if original is not None and _read_local_bytes(target) is None:
        raise OSError('unsafe outbox')
    fd, name = tempfile.mkstemp(prefix='.telegram-milestones-', suffix='.tmp', dir=runtime)
    scratch = Path(name)
    created = None

    def owns(path):
        try:
            parent, entry = runtime.lstat(), path.lstat()
            return (created is not None and route_identity() == route
                    and (parent.st_dev, parent.st_ino) == runtime_identity
                    and stat.S_ISDIR(parent.st_mode)
                    and not getattr(parent, 'st_file_attributes', 0) & 0x400
                    and stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1
                    and not getattr(entry, 'st_file_attributes', 0) & 0x400
                    and os.path.samestat(entry, created))
        except OSError:
            return False

    try:
        with os.fdopen(fd, 'wb') as stream:
            created = os.fstat(stream.fileno())
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        if not owns(scratch) or _read_local_bytes(scratch) != encoded or not owns(scratch):
            raise OSError('staged outbox changed')
        if target_identity() != original:
            raise OSError('outbox changed before replacement')
        os.replace(name, target)
        if not owns(target) or _read_local_bytes(target) != encoded or not owns(target):
            raise OSError('published outbox changed')
        # Persist the name replacement as well as the file contents before
        # allowing delivery. A failed intent save must never reach the sender.
        # Windows needs native directory-durability acceptance separately.
        if os.name == 'posix':
            directory = os.open(runtime, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                opened = os.fstat(directory)
                if (opened.st_dev, opened.st_ino) != runtime_identity:
                    raise OSError('runtime changed during outbox save')
                os.fsync(directory)
            finally:
                os.close(directory)
    finally:
        # A replaced scratch path belongs to somebody else. Never delete it.
        if owns(scratch):
            scratch.unlink(missing_ok=True)


def _deliver_milestone(text: str, *, acknowledgement: dict | None = None) -> str:
    # No dotenv discovery, no credential reads until explicit delivery opt-in.
    if os.environ.get('KHATTRI_TELEGRAM_MILESTONES') != '1':
        return 'defer'
    token, chat = os.environ.get('TELEGRAM_BOT_TOKEN'), os.environ.get('TELEGRAM_CHAT_ID')
    if not token or not chat:
        return 'defer'
    # False from the legacy Boolean helper may mean response lost after send.
    # Telegram has no idempotency key: never retry such ambiguous delivery.
    return 'sent' if send_telegram_message(token, chat, text, acknowledgement=acknowledgement) else 'unknown'



def _reconcile_unknown(runtime: Path, doc: dict) -> str:
    """Consume only exact local retire-without-resend evidence; never delivery proof.

    Called by the same single owned nightly writer as milestone_tick. The local
    decision must bind the current outbox bytes and event; stale receipts cannot
    clear later ambiguity. The receipt is retained, not deleted or retimestamped.
    """
    import hashlib
    pending = doc.get('pending')
    if not isinstance(pending, dict) or pending.get('phase') not in ('unknown', 'inflight'):
        return 'hold'
    raw = _read_local_bytes(runtime / MILESTONE_OUTBOX)
    decision = _read_json(runtime / MILESTONE_RECONCILE)
    keys = {'schema', 'outbox_sha256', 'sequence', 'state', 'decision'}
    if (raw is None or not decision or set(decision) != keys
            or decision.get('schema') != 'KHATTRI_TELEGRAM_RECONCILE_V1'
            or decision.get('decision') != 'retire_without_resend'
            or type(decision.get('sequence')) is not int
            or decision['sequence'] != doc['sequence']
            or decision.get('state') != pending['state']
            or decision.get('outbox_sha256') != hashlib.sha256(raw).hexdigest()):
        return 'unknown'
    # Bind the validated in-memory state to exactly the pinned on-disk bytes.
    if _read_json(runtime / MILESTONE_OUTBOX) != doc:
        return 'hold'
    updated = dict(doc)
    updated['pending'] = None
    updated['last_reconciliation'] = {
        'sequence': doc['sequence'], 'state': pending['state'],
        'decision': 'retire_without_resend', 'delivery_confirmed': False,
        'outbox_sha256': decision['outbox_sha256']}
    if _read_local_bytes(runtime / MILESTONE_OUTBOX) != raw:
        return 'hold'
    _save_milestones(runtime, updated)
    return 'retired_without_resend'


def milestone_tick(runtime: Path, *, now: float | None = None, sender=None) -> str:
    """Coalesced observed supervisor transitions; one persistent pending event.

    Existing owned nightly loop is the only production caller. Pending delivery
    coalesces intermediate transitions; no claim to a lossless event history.
    Restart after in-flight intent never resends. Unknown outcomes require review.
    """
    import time
    from datetime import datetime, timezone
    def valid_time(value):
        # JSON integers may exceed float range; malformed local state must HOLD,
        # not crash the owned nightly hook or reach a sender.
        try:
            return type(value) in (int, float) and value >= 0 and math.isfinite(value)
        except OverflowError:
            return False

    now = time.time() if now is None else now
    if not valid_time(now):
        return 'hold'
    target = runtime / MILESTONE_OUTBOX
    doc = _read_json(target)
    if not doc:
        if target.exists() or target.is_symlink():
            return 'hold'
        doc = dict(schema=MILESTONE_SCHEMA, last_state=None, sequence=0, pending=None)
    if (not {'schema', 'sequence', 'last_state', 'pending'} <= doc.keys()
            or doc.get('schema') != MILESTONE_SCHEMA or type(doc.get('sequence')) is not int
            or doc['sequence'] < 0
            or (doc['sequence'] == 0 and (doc['last_state'] is not None or doc['pending'] is not None))
            or (doc['sequence'] > 0 and (not isinstance(doc['last_state'], str)
                                       or doc['last_state'] not in _MILESTONE_STATES))):
        return 'hold'
    pending = doc.get('pending')
    if pending is not None:
        if (not isinstance(pending, dict) or not isinstance(pending.get('state'), str) or pending['state'] not in _MILESTONE_STATES
                or pending.get('phase') not in ('pending', 'inflight', 'unknown')
                or type(pending.get('attempts')) is not int or not 0 <= pending['attempts'] <= 1000000
                or pending['state'] != doc['last_state']
                or not valid_time(pending.get('next_at'))):
            return 'hold'
        if pending['phase'] in ('inflight', 'unknown'):
            # Retiring a pinned ambiguous event never retries it or confirms delivery.
            return _reconcile_unknown(runtime, doc)
    else:
        report = _read_json(runtime / 'core-supervisor-status.json')
        try:
            stamp = datetime.fromisoformat(report['generated_utc'].replace('Z', '+00:00'))
            age = now - stamp.astimezone(timezone.utc).timestamp()
            if stamp.tzinfo is None or not 0 <= age <= 90:
                return 'stale'
        except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
            return 'stale'
        state = report.get('supervisor_state')
        if (report.get('schema') != 'KHATTRI_CORE_SUPERVISOR_V1'
                or report.get('publish_authorized') is not False or not isinstance(state, str) or state not in _MILESTONE_STATES):
            return 'hold'
        if state == doc['last_state']:
            return 'deduplicated'
        doc['sequence'] += 1
        doc['last_state'] = state
        pending = dict(state=state, phase='pending', attempts=0, next_at=now)
        doc['pending'] = pending
        _save_milestones(runtime, doc)
    if now < pending['next_at']:
        return 'backoff'
    pending['phase'] = 'inflight'
    _save_milestones(runtime, doc)  # Failure here prevents all network calls.
    text = ('KHATTRI SUPREME V1 - observed supervisor milestone: ' + pending['state']
            + '. Event ' + str(doc['sequence']) + '. Not an uptime or publish authorization.')
    acknowledgement = {}
    try:
        result = (sender(text) if sender is not None else
                  _deliver_milestone(text, acknowledgement=acknowledgement))
    except Exception:
        result = 'unknown'
    pending['attempts'] = min(pending['attempts'] + 1, 1000000)
    if result == 'sent':
        # Only the built-in destination-validating transport can produce this
        # receipt. Injected test senders/legacy Boolean success are not proof.
        if acknowledgement:
            doc['last_acknowledgement'] = dict(acknowledgement, sequence=doc['sequence'],
                                               state=pending['state'], observed_at=now,
                                               scope='provider_response_only_not_device_delivery')
        else:
            doc.pop('last_acknowledgement', None)
        doc['pending'] = None
    elif result == 'defer':
        pending['phase'] = 'pending'
        pending['next_at'] = now + min(60 * (2 ** min(pending['attempts'] - 1, 4)), 900)
    else:
        pending['phase'] = 'unknown'
        result = 'unknown'
    _save_milestones(runtime, doc)
    return result
