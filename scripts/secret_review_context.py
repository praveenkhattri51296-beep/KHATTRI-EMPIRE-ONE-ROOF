#!/usr/bin/env python3
"""Add narrow, non-suppressing context to a secret-scanner candidate.

A match proves only that a candidate equals the digest of supplied bytes. It
is not an authorization, scanner exclusion, or proof that other values in the
same file are safe. Callers must provide an independently reviewed artifact.
"""
import hashlib
import hmac

MAX_ARTIFACT_BYTES = 2_000_000
ALGORITHMS = {'sha256': 64, 'md5': 32}


def digest_context(candidate: str, artifact: bytes, algorithm: str) -> str:
    if (not isinstance(candidate, str) or not isinstance(artifact, bytes) or not isinstance(algorithm, str)
            or len(artifact) > MAX_ARTIFACT_BYTES or algorithm not in ALGORITHMS
            or len(candidate) != ALGORITHMS.get(algorithm, 0)
            or any(char not in '0123456789abcdef' for char in candidate)):
        return 'REVIEW_REQUIRED'
    digest = hashlib.new(algorithm, artifact).hexdigest()
    return 'MATCHES_SUPPLIED_ARTIFACT_DIGEST' if hmac.compare_digest(candidate, digest) else 'REVIEW_REQUIRED'
