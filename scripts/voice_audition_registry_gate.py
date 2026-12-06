#!/usr/bin/env python3
"""Verify owner-gated voice audition preservation and rejected-ID boundaries."""

from __future__ import annotations
import hashlib, json, re, sys
from pathlib import Path, PureWindowsPath

ROOT = Path(__file__).resolve().parents[1]
REG = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-audition-registry.json"
SEL = ROOT / "toonbaazi/production/episodes/tb-s01e01/active-selection.json"
CAST = ROOT / "toonbaazi/production/episodes/tb-s01e01/voice-casting-lock.json"
SHA = re.compile(r"^[a-f0-9]{64}$")
ROLES = {"GOLU", "KHATTRI", "ROCKY", "PROFESSOR"}
REJECTED = {f"voice-{i:02d}" for i in range(6, 12)}
# Owner locked the full cast across two sessions; both spellings of the
# owner-locked identity state appear in the recorded data.
OWNER_LOCKED_STATES = {"OWNER_CONFIRMED_LOCKED", "OWNER_LOCKED_IDENTITY_CONFIRMED"}
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))
from scripts.v1_release_evidence import (
    _read as _read_bounded,
    _object as _strict_object,
    MAX_BYTES,
)

# Registry JSON inputs are small structured documents; keep this gate's own
# tight input bound instead of inheriting the (now larger) evidence caps.
REGISTRY_JSON_MAX_BYTES = 2_000_000


def digest(p):
    return hashlib.sha256(_read_bounded(p.absolute(), MAX_BYTES)[0]).hexdigest()


def evaluate(root: Path = ROOT) -> tuple[dict, list[str]]:
    try:
        reg, sel, casting = (
            _strict_object(
                _read_bounded((root / path.relative_to(ROOT)).absolute(), REGISTRY_JSON_MAX_BYTES)[0]
            )
            for path in (REG, SEL, CAST)
        )
        if (
            not isinstance(reg.get("roles"), dict)
            or not all(isinstance(v, dict) for v in reg["roles"].values())
            or not isinstance(casting.get("cast"), dict)
            or not all(isinstance(v, dict) for v in casting["cast"].values())
            or not isinstance(reg.get("takes"), list)
            or not isinstance(reg.get("boundaries"), dict)
            or not isinstance(reg.get("audio_root"), str)
            or not reg["audio_root"].strip()
        ):
            raise ValueError("invalid registry containers")
        audio_directory = reg["audio_root"]
        if (
            Path(audio_directory).is_absolute()
            or PureWindowsPath(audio_directory).anchor
            or ".." in PureWindowsPath(audio_directory).parts
            or "\x00" in audio_directory
        ):
            raise ValueError("audio root must remain local and relative")
        for key in ("required_take_fields", "rejected_voice_ids", "owner_decisions"):
            if not isinstance(reg.get(key), list) or not all(
                isinstance(v, str) and v.strip() for v in reg[key]
            ):
                raise ValueError("invalid registry field list")
    except (OSError, ValueError, RecursionError):
        fail = ["voice registry inputs are invalid or unsafe"]
        return {
            "version": 1,
            "ok": False,
            "state": "BLOCKED",
            "candidate_sha256": None,
            "roles": {},
            "takes_present": None,
            "takes_verified": 0,
            "verified_exact_take_roles": [],
            "rejected_voice_ids": sorted(REJECTED),
            "final_voice_score": None,
            "failures": fail,
            "truth": "Input evidence could not be verified; no identity, audio, consent or publish approval inferred.",
        }, fail
    fail = []
    roles = reg.get("roles", {})
    takes = reg.get("takes", [])
    required = set(reg.get("required_take_fields", []))
    audio_root = reg.get("audio_root", "") + "/"
    if (
        not isinstance(reg.get("candidate_sha256"), str)
        or not SHA.fullmatch(reg["candidate_sha256"])
        or reg.get("candidate_sha256") != sel.get("active_script_sha256")
        or type(sel.get("production_revision")) is not int
        or sel.get("production_revision") != 4
    ):
        fail.append("active candidate/revision binding drift")
    cast = casting.get("cast", {})
    expected_roles = {"GOLU", "KHATTRI", "ROCKY", "PROFESSOR"}
    if set(roles) != expected_roles or set(cast) != expected_roles:
        fail.append("cast role set drift")
    # Owner locked identities across two sessions (Nov 30 and Dec 1), which
    # recorded the same owner decision under two state spellings. Both spellings
    # mean "owner listened and locked"; anything else is still drift.
    for role in expected_roles:
        identity = roles.get(role, {}).get("identity_voice_id")
        ai_tts = roles.get(role, {}).get("voice_source") == "AI_TTS_GENERATED"
        if (
            not isinstance(identity, str)
            or not identity.strip()
            or (identity in REJECTED and not ai_tts)
        ):
            fail.append(f"{role} identity reference invalid")
    for role in ("GOLU", "KHATTRI", "ROCKY"):
        cast_row = cast.get(role, {})
        take_locked = cast_row.get("exact_performance_take_locked")
        locked_file = cast_row.get("locked_file")
        take_evidence_ok = isinstance(locked_file, dict) and any(
            isinstance(locked_file.get(k), str) and locked_file.get(k).strip()
            for k in ("drive_id", "drive_link", "workspace_path")
        )
        if (
            roles.get(role, {}).get("identity_voice_id")
            != cast_row.get("voice_id")
            or roles.get(role, {}).get("identity_state") not in OWNER_LOCKED_STATES
            or cast_row.get("identity_state") not in OWNER_LOCKED_STATES
            or take_locked not in (True, False)
            or (take_locked is True and not take_evidence_ok)
        ):
            fail.append(f"{role} identity/take state drift")
    if (
        roles.get("PROFESSOR", {}).get("identity_voice_id")
        != cast.get("PROFESSOR", {}).get("voice_id")
        or roles.get("PROFESSOR", {}).get("identity_state") not in OWNER_LOCKED_STATES
        or cast.get("PROFESSOR", {}).get("identity_state") not in OWNER_LOCKED_STATES
    ):
        fail.append("Professor audition/take state drift")
    if set(reg.get("rejected_voice_ids", [])) != REJECTED:
        fail.append("rejected auto/skipped voice set drift")
    boundaries = reg.get("boundaries", {})
    for key in (
        "auto_select_voice",
        "auto_promote_skipped_voice",
        "claims_audio_exists",
        "claims_exact_take_locked",
        "claims_voice_rights",
        "claims_final_voice_score",
        "authorizes_publish",
    ):
        if boundaries.get(key) is not False:
            fail.append("voice registry boundary drift")
    if boundaries.get("claims_full_cast") is not (
        casting.get("status")
        in {"FULL_CAST_IDENTITY_LOCK", "FULL_CAST_LOCK_GOLU_ROCKY_KHATTRI_PROFESSOR_PENDING"}
    ):
        fail.append("full-cast identity scope drift")
    seen = set()
    verified = 0
    exact_take_ids_by_role: dict[str, set[str]] = {role: set() for role in ROLES}
    for i, take in enumerate(takes):
        take_failure_start = len(fail)
        if not isinstance(take, dict) or required - set(take):
            fail.append(f"take {i} required fields missing")
            continue
        tid = take.get("take_id")
        role = take.get("role")
        voice = take.get("voice_id")
        rel = take.get("audio_path", "")
        if not isinstance(tid, str) or not tid.strip() or tid in seen:
            fail.append(f"take {i} id missing or duplicate")
        else:
            seen.add(tid)
        if (
            not isinstance(role, str)
            or role not in ROLES
            or not isinstance(voice, str)
            or not voice.strip()
            or voice in REJECTED
        ):
            fail.append(f"take {i} role or rejected voice invalid")
        if (
            not isinstance(rel, str)
            or not rel.startswith(audio_root)
            or ".." in Path(rel).parts
        ):
            fail.append(f"take {i} audio path unsafe")
            path = root / "__missing__"
        else:
            path = root / rel
        audio_ok = False
        if (
            type(take.get("audio_bytes")) is int
            and 0 < take["audio_bytes"] <= MAX_BYTES
            and isinstance(take.get("audio_sha256"), str)
            and SHA.fullmatch(take["audio_sha256"])
        ):
            try:
                raw, _ = _read_bounded(path.absolute(), take["audio_bytes"])
                audio_ok = (
                    len(raw) == take["audio_bytes"]
                    and hashlib.sha256(raw).hexdigest() == take["audio_sha256"]
                )
            except (OSError, ValueError):
                pass
        if not audio_ok:
            fail.append(f"take {i} audio file/hash/bytes mismatch or unsafe input")
        if not isinstance(take.get("audition_text_sha256"), str) or not SHA.fullmatch(
            take.get("audition_text_sha256", "")
        ):
            fail.append(f"take {i} text hash invalid")
        if not all(
            isinstance(take.get(k), str) and take[k].strip()
            for k in (
                "language",
                "engine",
                "model_or_checkpoint",
                "consent_state",
                "commercial_rights_state",
            )
        ) or not isinstance(take.get("settings"), dict):
            fail.append(f"take {i} reproducibility metadata incomplete")
        if take.get("owner_decision") not in reg.get("owner_decisions", []):
            fail.append(f"take {i} owner decision invalid")
        if take.get("owner_decision") == "EXACT_TAKE_SELECTED":
            if (
                isinstance(role, str)
                and roles.get(role, {}).get("identity_state") in OWNER_LOCKED_STATES
                and voice != roles[role].get("identity_voice_id")
            ):
                fail.append(f"take {i} exact selection changes locked speaker identity")
            if (
                take.get("consent_state") != "VERIFIED"
                or take.get("commercial_rights_state") != "VERIFIED"
            ):
                fail.append(f"take {i} exact selection lacks rights/consent")
            role_record = roles.get(role, {}) if isinstance(role, str) else {}
            if (
                not isinstance(role, str)
                or role not in ROLES
                or not isinstance(tid, str)
                or role_record.get("exact_take_id") != tid
            ):
                fail.append(f"take {i} exact selection is not bound to the role's active exact_take_id")
            else:
                exact_take_ids_by_role[role].add(tid)
        verified += 1

    for role in ROLES:
        registered_take_id = roles.get(role, {}).get("exact_take_id")
        if registered_take_id is not None and (
            not isinstance(registered_take_id, str)
            or registered_take_id not in exact_take_ids_by_role[role]
        ):
            fail.append(f"{role} exact_take_id is not backed by a verified exact-take record")

    verified_exact_take_roles = (
        sorted(role for role in ROLES if exact_take_ids_by_role[role]) if not fail else []
    )
    report = {
        "version": 1,
        "ok": not fail,
        "state": (
            "FULL_CAST_IDENTITY_LOCK_AUDITIONS_PENDING"
            if not takes and not fail
            else "AUDITIONS_VERIFIED" if not fail else "BLOCKED"
        ),
        "candidate_sha256": reg.get("candidate_sha256"),
        "roles": {k: v.get("identity_state") for k, v in roles.items()},
        "takes_present": len(takes),
        "takes_verified": verified if not fail else 0,
        "verified_exact_take_roles": verified_exact_take_roles,
        "rejected_voice_ids": sorted(REJECTED),
        "final_voice_score": None,
        "failures": fail,
        "truth": "This gate proves preservation metadata and owner-selection boundaries only. It cannot select a speaker, recreate a lost take, establish performance quality or authorize cloning/publishing.",
    }
    return report, fail


def main():
    r, f = evaluate()
    print(json.dumps(r, indent=2, ensure_ascii=False))
    return 1 if f else 0


if __name__ == "__main__":
    sys.exit(main())
