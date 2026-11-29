import importlib.util
import json
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci_billing_recovery_watch.py"
spec = importlib.util.spec_from_file_location("ci_billing_recovery_watch", MODULE_PATH)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


def test_only_exact_github_billing_block_is_recognized():
    assert watch.billing_blocked([{"message": "The job was not started because recent account payments have failed or your spending limit needs to be increased. Please check Billing & plans."}])
    assert not watch.billing_blocked([{"message": "Tests failed: assertion error."}])
    assert not watch.billing_blocked([{"message": "spending limit needs to be increased"}])


def test_retry_has_six_hour_backoff(monkeypatch):
    monkeypatch.setattr(watch, "retry_candidate", lambda: ("abc123", 42))
    monkeypatch.setattr(watch, "load_state", lambda: {"abc123:42": 1000})
    called = []
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: called.append(a))
    assert not watch.run_once(now=1000 + watch.BACKOFF_SECONDS - 1)
    assert not called


def test_billing_retry_stays_held_even_after_backoff(monkeypatch):
    monkeypatch.setattr(watch, "retry_candidate", lambda: ("abc123", 42))
    def forbidden_state_read():
        raise AssertionError('read-only observation must not read legacy retry state')
    monkeypatch.setattr(watch, "load_state", forbidden_state_read)
    saved = []
    monkeypatch.setattr(watch, "save_state", lambda state: saved.append(state))
    called = []
    monkeypatch.setattr(watch.subprocess, "run", lambda *a, **k: called.append(a))
    assert not watch.run_once(now=100_000)
    assert not called
    assert not saved


def test_metadata_probe_closes_stdin_and_has_finite_deadline(monkeypatch):
    import subprocess
    seen = []
    def run(*args, **kwargs):
        seen.append(kwargs)
        return subprocess.CompletedProcess(args[0], 0, '[]', '')
    monkeypatch.setattr(watch.subprocess, 'run', run)
    assert watch.gh_json('api', 'synthetic-metadata') == []
    assert seen[0].get('stdin') == subprocess.DEVNULL
    assert 0 < seen[0].get('timeout', 0) <= 30


def test_save_state_uses_atomic_private_temp_file(tmp_path, monkeypatch):
    state_path = tmp_path / "watch-state.json"
    monkeypatch.setattr(watch, "STATE_PATH", state_path)
    watch.save_state({"head:run": 123})
    assert json.loads(state_path.read_text(encoding="utf-8")) == {"head:run": 123}
    assert list(tmp_path.iterdir()) == [state_path]


def test_save_state_refuses_symlink_target_without_touching_target(tmp_path, monkeypatch):
    protected = tmp_path / "protected.json"
    protected.write_text("owner data", encoding="utf-8")
    state_path = tmp_path / "watch-state.json"
    try:
        state_path.symlink_to(protected)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation unavailable")
    monkeypatch.setattr(watch, "STATE_PATH", state_path)
    with pytest.raises(OSError, match="must not be a symlink"):
        watch.save_state({"head:run": 123})
    assert protected.read_text(encoding="utf-8") == "owner data"
    assert state_path.is_symlink()
