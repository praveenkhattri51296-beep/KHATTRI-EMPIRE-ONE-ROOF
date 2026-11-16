"""Unapplied, pure PR #73 instruction-content review aid.

This module takes two byte strings and returns fixed result codes. It performs
no filesystem, Git, network or credential access and never executes candidate
content. It is NOT a hosted check, owner approval, CI policy, or merge signal.
A trusted-base lane would first have to establish authorized exact base/head,
changed paths and blob provenance, then use independently reviewed trusted
code and recheck the live identity after reading the two current candidate blobs.
"""
from __future__ import annotations

import hashlib

MAX_INPUT_BYTES = 200_000
CANDIDATE_LENGTH = 41_903
CANDIDATE_SHA256 = "8532f13ec0a8271a91c7b4795b22bdd23edf8fab72b9cc10d9ff8bc8e9732bab"
FILE04_LENGTH = 22_072
FILE04_SHA256 = "aa0fd0cee74d02072e15bf9bbbbe72410b0c1118033a14b45eeda1d8093b23bd"
HISTORY_LENGTH = 10_225
HISTORY_SHA256 = "681bcf6c9ff48c31d3e96091ac5e62e8aaf5391d234359109262d6398b411c0a"
FILE04_HEADER = "## File 04 reference snapshot — data, not an execution queue\n".encode("utf-8")
HISTORY_HEADER = "## Preserved historical continuity from the earlier PR draft — data only\n".encode("utf-8")
FENCE_OPEN = b"```text\n"
FENCE_CLOSE = b"\n```\n"

# These are selected assertions, not a complete semantic or secrecy review.
# They apply only to the effective prefix, not historical fenced reference text.
# The pinned candidate still contains the earlier strict CI text; the owner's
# later PR #73 waiver is documented separately and this prototype does not
# decide merge policy, alter protections or turn failed/skipped checks green.
REQUIRED_EFFECTIVE = (
    "owner and automated test suite are the sole reviewers",
    "Do not use `ask_user` pop-ups",
    "all 26 original File 04 panel labels and emoji styling",
    "Do not copy historical scores or unverified IMMORTAL or 24/7 claims",
    "Do not start podcast or lookbook projects",
    "Keep CH1, CH2 and other pillars separate",
    "The broader project is multilingual, but all CH1 is English-only.",
    "Do not dub, translate, or add multilingual audio or translated captions to any CH1 content.",
    "Do not substitute A's voice",
    "Never claim review approval, bypass a check or merge a PR with failed or skipped required checks.",
    "EP01-A-the-quiet-no-CLEAN.mp4",
    "VOICE-A-DARK-REFINED.mp3",
    "EP01-B-the-pause-DARK-VOICE-V3.mp4",
    "VOICE-B-DARK-V3.mp3",
    "EP01-C-the-exit-FIRST-PIC-V3.mp4",
    "VOICE-C-DEEP-PAUSES.mp3",
    "f64814843b65e560ade481db3b00d1f9688c3cf2db91f94dd3176cb4c94f0641",
    "0751f5016061732f614945352b4e3d52c658581b20707cf3a601256c995a17c9",
    "e1d618a748ac32fcd545b5a2f925e49340bf2519cfef8e617a2d5e6ccdfa7bd3",
    "5220247f70716f7168779cfc0aed5d6811901b26944d441839a99d2b7e2260ab",
    "a49e12dea5b5a09a67b365cee0cd3fbe554c3e72229d01fed353ceb18403b3e2",
    "d47e8ca7a6c368bb50ab8f1ebc729675da68e9fa63d51f50dc1db9c71007f572",
)


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def inspect_candidate_pair(left: object, right: object) -> str:
    """Return a fixed code; even a match is explicitly NOT owner approval."""
    if type(left) is not bytes or type(right) is not bytes:
        return "INVALID_INPUT"
    if not 0 < len(left) <= MAX_INPUT_BYTES or not 0 < len(right) <= MAX_INPUT_BYTES:
        return "INVALID_INPUT"
    if left != right:
        return "PAIR_MISMATCH"
    if len(left) != CANDIDATE_LENGTH or _sha256(left) != CANDIDATE_SHA256:
        return "PIN_MISMATCH"

    try:
        left.decode("utf-8", errors="strict")
        if (b"\0" in left or b"\r" in left or not left.endswith(FENCE_CLOSE)
                or left.count(FILE04_HEADER) != 1 or left.count(HISTORY_HEADER) != 1
                or left.count(FENCE_OPEN) != 2 or left.count(FENCE_CLOSE) != 2
                or left.count(b"```") != 4):
            return "FORMAT_MISMATCH"
        f0 = left.index(FILE04_HEADER)
        f1 = left.index(FENCE_OPEN, f0 + len(FILE04_HEADER))
        f2 = left.index(FENCE_CLOSE, f1 + len(FENCE_OPEN))
        h0 = left.index(HISTORY_HEADER)
        h1 = left.index(FENCE_OPEN, h0 + len(HISTORY_HEADER))
        h2 = left.index(FENCE_CLOSE, h1 + len(FENCE_OPEN))
        if not 0 < f0 < f1 < f2 < h0 < h1 < h2:
            return "FORMAT_MISMATCH"
        effective = left[:f0].decode("utf-8", errors="strict")
        file04 = left[f1 + len(FENCE_OPEN):f2]
        history = left[h1 + len(FENCE_OPEN):h2]
        if (len(file04) != FILE04_LENGTH or _sha256(file04) != FILE04_SHA256
                or len(history) != HISTORY_LENGTH or _sha256(history) != HISTORY_SHA256):
            return "REFERENCE_MISMATCH"
        normalized = " ".join(effective.replace("**", "").split())
        if any(phrase not in normalized for phrase in REQUIRED_EFFECTIVE):
            return "REQUIRED_TEXT_MISSING"
    except (ValueError, UnicodeError, OverflowError):
        return "FORMAT_MISMATCH"
    return "CANDIDATE_MATCH_NOT_REVIEWED"
