"""Design-only interfaces. Implementations must be security-reviewed before live use.

These types intentionally do not import cloud SDKs or hold secret values.
"""
from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class ApprovedJob:
    job_id: str
    channel_id: str
    media_sha256: str
    topic_key: str
    title: str
    publish_at_utc: str

@dataclass(frozen=True)
class VerifiedSchedule:
    video_id: str
    channel_id: str
    privacy_status: str
    publish_at_utc: str

class DurableLedger(Protocol):
    def claim(self, job: ApprovedJob, run_id: str) -> bool:
        """Atomic claim on durable shared backend. Reject duplicates/ambiguous states."""
    def record_session(self, job_id: str, run_id: str, encrypted_ref: str) -> None:
        """Persist protected session reference, never log session URL."""
    def mark_unknown(self, job_id: str, run_id: str) -> None:
        """Uncertain outcome blocks new uploads until reconciliation."""
    def mark_scheduled(self, job_id: str, run_id: str, result: VerifiedSchedule) -> None:
        """Save independently verified YouTube ID and private schedule."""

class MediaSource(Protocol):
    def materialize_and_verify(self, job: ApprovedJob) -> str:
        """Retrieve approved media privately, verify SHA-256, return local file path."""

class YouTubeAdapter(Protocol):
    def verify_channel(self, expected_channel_id: str) -> None:
        """Match authenticated identity to expected channel or raise."""
    def upload_private_scheduled(self, job: ApprovedJob, path: str) -> str:
        """Return API video ID; ambiguity must never initiate a fresh session."""
    def verify_schedule(self, video_id: str, job: ApprovedJob) -> VerifiedSchedule:
        """Read back channel, privacy and publishAt; fail closed on mismatch."""
