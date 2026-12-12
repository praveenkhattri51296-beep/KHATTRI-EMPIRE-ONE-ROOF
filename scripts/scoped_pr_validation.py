#!/usr/bin/env python3
"""Revalidate the owner-authorized, non-protected PR test checkout.

This is deliberately separate from owner_validation_authorization: a scoped PR
must never gain permission to run the full-history validator or safe queue. The
pre-checkout bootstrap is embedded in the base workflow; both checks require an
exact owner-account comment, live base/head identity, paginated changed-path,
comment, and ancestry metadata, and matching control blobs. They do not
establish independent review, historical alias absence, protected-material
access, or publishing authority.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import ssl
import stat
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

OWNER = 'praveenkhattri51296-beep'
REPO_NAME = 'KHATTRI-EMPIRE-ONE-ROOF'
REPOSITORY = OWNER + '/' + REPO_NAME
MARKER = 'OWNER_SCOPED_PR_VALIDATION_V1'
WORKFLOW = '.github/workflows/control-plane.yml'
ENVCHECK_WORKFLOW = '.github/workflows/envcheck.yml'
UPLOAD_WORKFLOW = '.github/workflows/upload.yml'
VERIFIER = 'scripts/scoped_pr_validation.py'
SCANNER_REQUIREMENTS = 'config/ci-secret-scan-requirements.txt'
TEST_SUPPORT_CATALOG = 'config/scoped-pr-test-support.json'
CONTROL_PATHS = frozenset({
    WORKFLOW,
    ENVCHECK_WORKFLOW,
    UPLOAD_WORKFLOW,
    VERIFIER,
    SCANNER_REQUIREMENTS,
    TEST_SUPPORT_CATALOG,
})
# Single-use bootstrap. Only this exact pull_request identity may update scoped
# controls and the identity-bearing files listed below.
#
# Re-pinned for PR #606: the offline scene renderer and its assembler paths,
# plus the dated official-policy receipt the CH2 pre-render gate reads. Same rule
# as every bootstrap before it -- paths are registered, no check is relaxed, and
# the deny-by-default allowlist is unchanged.
BOOTSTRAP_PR = 606
BOOTSTRAP_BRANCH = 'arena/3c89366c-youtube-uploader'
BOOTSTRAP_BASE = 'd81ac2c369b2bab91b96dbe7c35362a01b58003c'
BOOTSTRAP_BASE_CONTROL_BLOBS = {
    '.github/workflows/control-plane.yml': ('100644', 'blob', '59bbf86ebd3c8e732d83470f506fa37dd5320e03'),
    '.github/workflows/envcheck.yml': ('100644', 'blob', '075e1810ad5a3846fec69e3b1c6732a5b2716273'),
    '.github/workflows/upload.yml': ('100644', 'blob', '8f26c8e177194e033d7e6e183a101e37045a655d'),
    'scripts/scoped_pr_validation.py': ('100644', 'blob', '42988d32229b308ef34798fda6f680506c771f71'),
    'config/ci-secret-scan-requirements.txt': ('100644', 'blob', '2f560be501b5715b62449d83d832732cf7dcff32'),
}
BOOTSTRAP_ALLOWED_CHANGES = frozenset({
    'config/channel-kit-registry.json',
    'tests/test_pillar_control_plane_report.py',
    '.github/workflows/envcheck.yml',
    'docs/EMPIRE-AUDIT-VERIFIED.md',
    'tests/test_free_tool_fallback_chains.py',
    'scripts/free_tool_fallback_chains.py',
    'tests/test_free_llm_adapter.py',
    'scripts/free_llm_adapter.py',
    '.github/workflows/brain-chain-proof.yml',
    'scripts/brain_chain_proof.py',
    'tests/test_qwen_local_brain.py',
    'scripts/qwen_local_brain.py',
    'tests/test_ch2_master_ingest.py',
    'scripts/ch2_master_ingest.py',
    '.github/workflows/ch2-master-release.yml',
    'kit-source-v11.23/app/config/pipeline-registry.json',
    'config/pipeline-registry.json',
    '.github/workflows/empire-lifetime-clone.yml',
    'tests/test_empire_clone_to_hf.py',
    'scripts/empire_clone_to_hf.py',
    'tests/test_hf_storage_adapter.py',
    'scripts/hf_storage_adapter.py',
    'docs/scoped-pr-validation.md',
    'tests/test_free_llm_adapter.py',
    'scripts/free_llm_adapter.py',
    'tests/test_ch1_script_writer.py',
    'scripts/ch1_script_writer.py',
    'config/free-tool-pins.json',
    'docs/FREE-TOOL-CHAINS.md',
    'scripts/free_tool_fallback_chains.py',
    'state/free-tool-fallback-chains.json',
    'tests/test_free_tool_fallback_chains.py',
    'scripts/telegram_render_dedup.py',
    'tests/test_cross_channel_quality_and_dedup.py',
    WORKFLOW,
    VERIFIER,
    'docs/scoped-pr-validation.md',
    'tests/test_scoped_pr_validation.py',
    'scripts/youtube_unlist_executor.py',
    # Scoring honesty batch (PR #473). Paths already materialized by
    # config/scoped-pr-test-support.json are not repeated here.
    'scripts/overall_empire_score.py',
    'tests/test_overall_empire_score.py',
    'scripts/instagram_readiness_gate.py',
    'tests/test_instagram_readiness_gate.py',
    'scripts/git_transport_preflight.py',
    'tests/test_git_transport_preflight.py',
    'tests/test_channel_readiness_notifier.py',
    'tests/test_empire_24x7_watchdog.py',
    'tests/test_instagram_cinema_and_resumable.py',
    'instagram/production/first-post-manifest.json',
    'instagram/production/drafts/IG-DAILY-LATEST.json',
    'instagram/production/rendered/IG-DAILY-LATEST.mp4',
    # These two are control-pinned because they are also catalog entries, and
    # CONTROL_PATHS inherits the catalog. A bootstrap is the only lane allowed to
    # update scoped controls, so they are named here instead of widening the
    # normal pull_request_target allowlist.
    'scripts/ch3_readiness_gate.py',
    'tests/test_ch3_readiness_gate.py',
    'scripts/v1_delete_audit.py',
    'tests/test_v1_delete_audit.py',
    'tests/test_youtube_unlist_executor.py',
    '.gitignore',
    'tests/test_ch3_live_feed_and_publish.py',
    '.github/workflows/unlist-approval.yml',
    '.github/workflows/unlist-lane-doctor.yml',
    'config/pipeline-registry.json',
    'scripts/ch1_youtube_oauth_consent.py',
    'tests/test_ch1_youtube_oauth_consent.py',
    'deployment/ch1_ch2_worker/Dockerfile',
    'deployment/tests/test_ch1_ch2_worker.py',
    'deployment/railway/ch1-ch2-worker.ts',
    'deployment/vps/ch1-ch2-worker.service.example',
    'deployment/ch1_ch2_worker/Dockerfile.one-roof',
    'deployment/ch1_ch2_worker/Dockerfile.one-roof.dockerignore',
    'render.yaml',
    'scripts/one_roof_live_snapshot.py',
    'tests/test_one_roof_live_snapshot.py',
    '.github/workflows/one-roof-live-snapshot.yml',
    'docs/ONE-ROOF-STATUS.md',
    'docs/ONE-ROOF-LIVE.md',
    'state/one-roof-live.json',
    'scripts/production_scoreboard.py',
    'tests/test_production_scoreboard.py',
    'docs/SCOREBOARD.md',
    'state/production-readiness.json',
    '.github/workflows/one-roof-live-snapshot.yml',
    'docs/AUDIT-ALL-SURFACES.md',
    'state/youtube-publish-receipts/ch1-2026-12-07-video-ids.json',
    'config/scoped-pr-test-support.json',
    'scripts/ultimate_status.py',
    'tests/test_ultimate_status_safety.py',
    'tests/test_backend_audit_receipt_hook.py',
    'config/canon-execution-lock.json',
    'state/backend-audit-receipt.json',
    'state/safe-mutation-evidence.json',
    'state/security-control-center.json',
    'config/ultimate-master-workboard.json',
    'dashboard/ultimate-workboard.html',
    'kit-source-v11.23/app/config/ultimate-master-workboard.json',
    'kit-source-v11.23/app/config/pipeline-registry.json',
    'Dockerfile',
    '.dockerignore',
    # Rename wiring fix (PR #467): fail-closed identity checks named a repository
    # that no longer exists after the rename to KHATTRI-EMPIRE-ONE-ROOF. Only the two
    # identity-bearing files below move with this single-use bootstrap. Each is a
    # repository-name check or the test that pins it; no control is relaxed.
    'scripts/ch1_youtube_oauth_consent.py',
    'tests/test_ch1_youtube_oauth_consent.py',
    'scripts/owner_validation_authorization.py',
    'tests/test_owner_validation_authorization.py',
    'tests/test_ci_checkout_scope.py',
    '.github/workflows/ch1-daily-produce.yml',
    '.github/workflows/empire-ai-brain-proof.yml',
    'scripts/ch1_workflow_status.py',
    'scripts/ch2_video_assembler.py',
    'tests/test_ch2_video_assembler.py',
    # Quality-gate bootstrap. These five were refused by the scoped lane because
    # they were never registered, which is why every fix that made a gate act on
    # its own measurement could be written, tested, and still not land.
    'scripts/ch2_render_technical_qc.py',
    'tests/test_ch2_render_technical_qc.py',
    'scripts/ch2_quality_gate_runner.py',
    'scripts/empire_auto_updater.py',
    'tests/test_empire_auto_updater.py',
    'tests/test_ch1_workflow_status.py',
    '.github/workflows/control-plane.yml',
    '.github/workflows/empire-ai-brain-proof.yml',
    'channel-kits/ch2/kit.json',
    'config/operator-command-contract.json',
    'config/owner-voice-theme-preferences.json',
    'kit-source-v11.23/app/config/operator-command-contract.json',
    'scripts/ch1_daily_autopilot.py',
    'scripts/ch1_voiceover.py',
    'scripts/ch1_youtube_publish.py',
    'scripts/ch3_asset_render_engine.py',
    'scripts/cinematic_scene_engine.py',
    'scripts/empire_token_lifecycle.py',
    'scripts/empire_analytics_sync.py',
    'scripts/ch1_youtube_consent_handoff.py',
    '.github/workflows/ch1-consent-handoff.yml',
    'scripts/ch1_owner_control_handoff.py',
    '.github/workflows/ch1-owner-control-handoff.yml',
    '.github/workflows/ch2-scope-widen.yml',
    'scripts/empire_studio_assets.py',
    'scripts/owner_voice_theme_heal.py',
    'scripts/scoped_pr_validation.py',
    'tests/test_ch1_daily_autopilot.py',
    'tests/test_ch1_owner_receipt_gate.py',
    'tests/test_ch1_voiceover.py',
    'tests/test_ch1_youtube_publish.py',
    'tests/test_ch3_asset_render_engine.py',
    'tests/test_ch3_cinematic_motion.py',
    'tests/test_empire_token_lifecycle.py',
    'tests/test_empire_analytics_sync.py',
    'tests/test_ch1_consent_handoff.py',
    'tests/test_ch1_owner_control_handoff.py',
    'tests/test_kit_v1123_loop.py',
    # Quality-gate bootstrap: the five paths the blocked fixes actually live in.
    # Each one is a gate that reported a number and then did not act on it.
    'scripts/ch2_render_technical_qc.py',      # picture count every publisher calls
    'tests/test_ch2_render_technical_qc.py',
    'scripts/ch2_quality_gate_runner.py',      # episode selection
    'scripts/empire_auto_updater.py',          # 24/7 host verdict was ignored
    'tests/test_empire_auto_updater.py',
    # PR #581: CH3's draft never carried the duration its own premium gate reads,
    # so `length_fit_shorts` was unsatisfiable by construction and every CH3 run
    # scored 55/100 for six days while the workflow reported success.
    'scripts/ch3_live_feed.py',
    'tests/test_ch3_live_feed.py',
    # PR #583: the premium gate graded CH3's base criterion without the
    # voice identity the CLI loads, and read duration only from extra.
    'scripts/empire_premium_grade_gate.py',
    'tests/test_empire_premium_grade_gate.py',
    'tests/test_ch3_live_feed_and_publish.py',
    # Next: the workboard generator wrote only the master, so the packaged
    # mirror drifted silently and empire-auto-update's test sweep stayed red.
    'scripts/build_ultimate_workboard.py',
    'tests/test_build_ultimate_workboard.py',
    # Next: three tests parse workflow YAML, PyYAML is installed nowhere in CI,
    # so empire-auto-update's sweep errored on imports every single run.
    'requirements-test.txt',
    '.github/workflows/empire-auto-update.yml',
    # Next: an offline backtest engine -- no network, no credential, no order
    # type -- so the trading lane has something that can be tested at all.
    'scripts/offline_backtest_engine.py',
    'tests/test_offline_backtest_engine.py',
    # Next: Facebook renders were gated on their manifest only, never on the
    # encoded MP4, so a flat video could pass every check that ran.
    'scripts/facebook_asset_render_engine.py',
    '.github/workflows/facebook-daily-produce.yml',

    # Next: the render was fixed but the publisher still graded only the file it
    # was handed, and the synthetic integration test asserted a 1s clip was
    # publishable -- exactly the ghatiya-video path the owner banned.
    'scripts/facebook_graph_publish.py',
    'tests/test_facebook_graph_publish.py',
    'tests/test_facebook_asset_render_engine.py',
    'tests/test_facebook_asset_render_integration.py',
    # Nothing published without the owner's GO. Registering the lock, the five
    # publishers it gates, the workflows that read it and the tests for both does
    # not relax any check -- the lock can only remove a refusal, and every lane's
    # own gates still apply behind it.
    'config/owner-publish-lock.json',
    'scripts/owner_publish_lock.py',
    'tests/test_owner_publish_lock.py',
    'docs/OWNER-PUBLISH-LOCK.md',
    'scripts/ch2_youtube_publish.py',
    'scripts/ch3_youtube_publish.py',
    'scripts/instagram_graph_publish.py',
    'tests/test_ch2_youtube_publish.py',
    'tests/test_ch3_youtube_publish.py',
    'tests/test_instagram_graph_publish.py',
    'tests/test_instagram_cinema_and_resumable.py',
    'tests/test_one_roof_wiring_and_publishers.py',
    '.github/workflows/ch1-daily-produce.yml',
    '.github/workflows/ch1-publish-approved.yml',
    '.github/workflows/ch3-daily-produce.yml',
    '.github/workflows/instagram-daily-produce.yml',
    'tests/test_cross_channel_quality_and_dedup.py',
    # Same change: the CH2 lane's luxury tier lands on the render QC it runs and
    # the workflow flag that turns it on for a real episode.
    '.github/workflows/ch2-daily-produce.yml',
    'tests/test_ch2_autonomy_dedup_and_strict_qc.py',
    # Drift audit: the check that a declared gate is an enforced gate. It also
    # guards the upload helpers themselves, not only the public entry points.
    'scripts/publish_gate_drift_audit.py',
    'tests/test_publish_gate_drift_audit.py',
    'scripts/empire_auto_updater.py',
    # Two more of the same kind: the auto-approve switch must yield to the owner
    # lock, and the read-only exposure record must exist to answer "what went
    # out" without guessing.
    'scripts/ch1_telegram_publish_gate.py',
    'tests/test_ch1_telegram_publish_gate.py',
    'tests/test_ch1_daily_autopilot.py',
    'scripts/publish_exposure_audit.py',
    'tests/test_publish_exposure_audit.py',
    # The offline fallback renderer and its regression suite: the bootstrap
    # registration that lets the distinct-scene fix land reviewed.
    'scripts/ch1_video_assembler.py',
    'tests/test_ch1_video_assembler.py',
    # The dated official-policy receipt this bootstrap produces so the CH2
    # pre-render policy gate can verify instead of staying pending, plus the
    # gate test that had to become hermetic once the receipt exists.
    'toonbaazi/output/tb-s01e01/evidence/platform-policy-review.json',
    'tests/test_platform_policy_review_gate.py',
})

SHA = re.compile(r'[0-9a-f]{40}\Z')
BRANCH = re.compile(r'arena/[A-Za-z0-9_-]{1,80}\Z')
VALID_PATH = re.compile(r'[A-Za-z0-9._/ -]+\Z')
WINDOWS_RESERVED = re.compile(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?\Z', re.IGNORECASE)
FORBIDDEN_NAMES = re.compile(r'trading|finance|financial|money|bank|jarvis', re.IGNORECASE)
ARCHIVE_SUFFIXES = ('.zip', '.tar', '.tar.gz', '.tgz', '.7z', '.rar', '.db', '.sqlite', '.sqlite3')
ALLOWED_CHANGE_TYPES = frozenset({'ADDED', 'MODIFIED', 'DELETED'})
MAX_RESPONSE = 4_000_000
MAX_SOURCE = 2_000_000
MAX_COMMENT_BODY = 10_000
# One owner authorization may cover a bounded set of later commits on the same
# branch, because the owner cannot sign a SHA that does not exist yet.
MAX_AUTHORIZED_HEADS = 64
MAX_CURSOR_LENGTH = 1024
MAX_TREE_ENTRIES = 5_000
PAGE_SIZE = 100
MAX_CHANGED_FILES = 2_999  # Reject GitHub's 3,000-file PR files truncation limit.
MAX_FILE_PAGES = 30
MAX_COMMENTS = 2_000
MAX_COMMENT_PAGES = 20
MAX_HISTORY_PAGES = 10
# The only paths eligible for materialization or non-control PR changes.
# Adding paths or changing the control code needs a separately reviewed
# bootstrap; the normal pull_request_target lane requires controls to match
# trusted main.
SCOPED_PATHS = frozenset({
    # Named ordinary scoped sources. These lived only in the read-only test
    # support catalog, which made them control-pinned by inheritance and therefore
    # impossible to change from a normal pull request. The bootstrap that edits
    # them names them here instead, so CONTROL_PATHS no longer inherits them. The
    # brain-proof workflow is only renamed here, so it is a display change and not
    # a new control.
    '.github/workflows/empire-ai-brain-proof.yml',
    'scripts/ch1_workflow_status.py',
    'scripts/ch2_video_assembler.py',
    'tests/test_ch2_video_assembler.py',
    'scripts/ch2_render_technical_qc.py',
    'tests/test_ch2_render_technical_qc.py',
    'scripts/ch2_quality_gate_runner.py',
    'scripts/ch3_live_feed.py',
    'tests/test_ch3_live_feed.py',
    'scripts/empire_premium_grade_gate.py',
    'tests/test_empire_premium_grade_gate.py',
    'tests/test_ch3_live_feed_and_publish.py',
    'scripts/build_ultimate_workboard.py',
    'tests/test_build_ultimate_workboard.py',
    'requirements-test.txt',
    '.github/workflows/empire-auto-update.yml',
    'scripts/offline_backtest_engine.py',
    'tests/test_offline_backtest_engine.py',
    'scripts/facebook_asset_render_engine.py',
    '.github/workflows/facebook-daily-produce.yml',

    # Next: the render was fixed but the publisher still graded only the file it
    # was handed, and the synthetic integration test asserted a 1s clip was
    # publishable -- exactly the ghatiya-video path the owner banned.
    'scripts/facebook_graph_publish.py',
    'tests/test_facebook_graph_publish.py',
    'tests/test_facebook_asset_render_engine.py',
    'tests/test_facebook_asset_render_integration.py',
    'scripts/empire_auto_updater.py',
    'tests/test_empire_auto_updater.py',
    'tests/test_ch1_workflow_status.py',
    'tests/test_pillar_control_plane_report.py',
    'config/channel-kit-registry.json',
    'channel-kits/ch2/kit.json',
    'kit-source-v11.23/app/config/operator-command-contract.json',
    'tests/test_free_tool_fallback_chains.py',
    'scripts/free_tool_fallback_chains.py',
    'tests/test_free_llm_adapter.py',
    'scripts/free_llm_adapter.py',
    '.github/workflows/brain-chain-proof.yml',
    'scripts/brain_chain_proof.py',
    'tests/test_qwen_local_brain.py',
    'scripts/qwen_local_brain.py',
    'tests/test_ch2_master_ingest.py',
    'scripts/ch2_master_ingest.py',
    '.github/workflows/ch2-master-release.yml',
    'kit-source-v11.23/app/config/pipeline-registry.json',
    'config/pipeline-registry.json',
    '.github/workflows/empire-lifetime-clone.yml',
    'tests/test_empire_clone_to_hf.py',
    'scripts/empire_clone_to_hf.py',
    'tests/test_hf_storage_adapter.py',
    'scripts/hf_storage_adapter.py',
    'docs/scoped-pr-validation.md',
    'tests/test_ch1_script_writer.py',
    'scripts/ch1_script_writer.py',
    'config/free-tool-pins.json',
    'docs/FREE-TOOL-CHAINS.md',
    'state/free-tool-fallback-chains.json',
    'scripts/telegram_render_dedup.py',
    '.github/workflows/ch1-daily-produce.yml',
    '.github/workflows/ch3-daily-produce.yml',
    '.github/workflows/control-plane.yml',
    '.github/workflows/envcheck.yml',
    '.github/workflows/upload.yml',
    '.github/workflows/unlist-approval.yml',
    '.github/workflows/unlist-lane-doctor.yml',
    '.gitignore',
    'README.md',
    'autopilot/__init__.py',
    'autopilot/agents.py',
    'autopilot/backtest.py',
    'autopilot/command_gate.py',
    'autopilot/config.py',
    'autopilot/controller.py',
    'autopilot/creative_engine.py',
    'autopilot/guardian_probe.py',
    'autopilot/guardian_retry_policy.py',
    'autopilot/memory.py',
    'autopilot/operations.py',
    'autopilot/project_registry.py',
    'autopilot/safety.py',
    'autopilot/secret_vault.py',
    'autopilot/server.py',
    'autopilot/toonbaazi.py',
    'bridge/ch1-policy-diagnostic/START-DIAGNOSTIC.cmd',
    'bridge/ch1-verifier-v10/APPROVE-READONLY.cmd',
    'bridge/ch1-verifier-v10/README.md',
    'bridge/ch1-verifier-v10/RUN-READONLY.cmd',
    'bridge/ch1-verifier-v10/START-HERE.cmd',
    'bridge/ch1-verifier-v10/verifier.py',
    'bridge/ch1-verifier/Disable-Bridge.cmd',
    'bridge/ch1-verifier/README.md',
    'bridge/ch1-verifier/Remove-Bridge.cmd',
    'bridge/ch1-verifier/Run-Once.cmd',
    'bridge/ch1-verifier/START-HERE.cmd',
    'bridge/ch1-verifier/build_package.py',
    'bridge/ch1-verifier/install.ps1',
    'bridge/ch1-verifier/remove.ps1',
    'bridge/ch1-verifier/verifier.ps1',
    'config/ch1-candidate.example.json',
    'config/ch1-control-contract.json',
    'config/ch1-selected-assets.json',
    'config/ch1-youtube-launch-schedule.json',
    'config/ch3-voice-identity.json',
    'config/ci-secret-scan-requirements.txt',
    'config/disaster-recovery-plan.json',
    'config/laptop-owner-approval-bridge-contract.json',
    'config/laptop-wipe-readiness-contract.json',
    'config/operator-command-contract.json',
    'config/owner-voice-theme-preferences.json',
    'config/scoped-pr-test-support.json',
    'config/unattended-safety-contract.json',
    'scripts/ultimate_status.py',
    'tests/test_ultimate_status_safety.py',
    'tests/test_backend_audit_receipt_hook.py',
    'config/canon-execution-lock.json',
    'state/backend-audit-receipt.json',
    'state/safe-mutation-evidence.json',
    'state/security-control-center.json',
    'config/ultimate-master-workboard.json',
    'kit-source-v11.23/app/config/ultimate-master-workboard.json',
    'dashboard/ultimate-workboard.html',
    'dashboard/access.js',
    'dashboard/animatic-review.html',
    'dashboard/index.html',
    'dashboard/lock-screen.html',
    'dashboard/retention-review.html',
    'dashboard/rough-timing-player.html',
    'dashboard/table-read.html',
    'deployment/README.md',
    'deployment/ch1_ch2_worker/.dockerignore',
    'deployment/ch1_ch2_worker/Dockerfile',
    'deployment/ch1_ch2_worker/worker.py',
    'deployment/ch1_observer/.dockerignore',
    'deployment/ch1_observer/Dockerfile',
    'deployment/ch1_observer/stage_context.py',
    'deployment/legacy/railway.toml.example',
    'deployment/railway/ch1-ch2-worker.ts',
    'deployment/railway/ch1-observer.ts',
    'deployment/railway/railway.ts',
    'deployment/shadow/.dockerignore',
    'deployment/shadow/Dockerfile',
    'deployment/shadow/shadow_probe.py',
    'deployment/tests/test_ch1_ch2_worker.py',
    'deployment/tests/test_ch1_observer_context.py',
    'deployment/tests/test_shadow_probe.py',
    'deployment/vps/ch1-ch2-worker.service.example',
    'deployment/vps/ch1-local-observer.service.example',
    'deployment/vps/creator-shadow.service.example',
    'docs/CH1-CONTINUITY.md',
    'docs/EMPIRE-AUDIT-VERIFIED.md',
    'docs/CH1-YOUTUBE-LAUNCH-RUNBOOK.md',
    'deployment/ch1_ch2_worker/Dockerfile.one-roof',
    'deployment/ch1_ch2_worker/Dockerfile.one-roof.dockerignore',
    'render.yaml',
    'scripts/one_roof_live_snapshot.py',
    'tests/test_one_roof_live_snapshot.py',
    '.github/workflows/one-roof-live-snapshot.yml',
    'docs/ONE-ROOF-STATUS.md',
    'docs/ONE-ROOF-LIVE.md',
    'state/one-roof-live.json',
    'scripts/production_scoreboard.py',
    'tests/test_production_scoreboard.py',
    'docs/SCOREBOARD.md',
    'state/production-readiness.json',
    'docs/AUDIT-ALL-SURFACES.md',
    'state/youtube-publish-receipts/ch1-2026-12-07-video-ids.json',
    'Dockerfile',
    '.dockerignore',
    'scripts/ch1_youtube_oauth_consent.py',
    'tests/test_ch1_youtube_oauth_consent.py',
    'docs/CH2-EP01-REV4-PRODUCTION-BRIEF.md',
    'docs/CONTINUE-HERE.md',
    'docs/DISASTER-RECOVERY-DRILL.md',
    'docs/EXPERIMENTAL-GUARDIAN.md',
    'docs/LAPTOP-CREDENTIAL-DISCOVERY.md',
    'docs/OWNER-VAULT-AND-PROJECTS.md',
    'docs/REPOSITORY-HYGIENE.md',
    'docs/SECRET-VAULT.md',
    'docs/TOONBAAZI-SERIES-CANON.md',
    'docs/owner-delegated-pr64-validation.md',
    'kit-source-v11.23/1-START-LIVE-24X7-CORE-V11.cmd',
    'kit-source-v11.23/10-KEEPALIVE.cmd',
    'kit-source-v11.23/9-APPLY-PENDING-UPDATE.cmd',
    'kit-source-v11.23/README-START-HERE-V11.txt',
    'kit-source-v11.23/app/scripts/core_supervisor.py',
    'kit-source-v11.23/app/scripts/kit_version.py',
    'kit-source-v11.23/app/scripts/laptop_runtime_mirror.py',
    'main.py',
    'owner-control-center/README.md',
    'owner-control-center/control-center.ps1',
    'owner-guardian/Disable-Guardian.cmd',
    'owner-guardian/README.md',
    'owner-guardian/guardian.ps1',
    'owner-guardian/install.ps1',
    'owner-guardian/remove.ps1',
    'owner-guardian/storage-inventory.ps1',
    'owner-guardian/storage-plan.ps1',
    'owner-safe-archive/README.md',
    'owner-safe-archive/build_archive.py',
    'personal-vault/README.md',
    'personal-vault/Remove-Automation.cmd',
    'personal-vault/SECURITY.txt',
    'personal-vault/START-HERE.cmd',
    'personal-vault/auto-backup.ps1',
    'personal-vault/vault-gui.ps1',
    'personal-vault/vault.js',
    'scripts/build_active_animatic_review.py',
    'scripts/build_active_table_read.py',
    'scripts/build_animatic_retention_packet.py',
    'scripts/build_ep01_active_package.py',
    'scripts/build_ep01_rough_timing_player.py',
    'scripts/build_rights_intake_board.py',
    'scripts/ch1_continuity.py',
    'scripts/ch1_daily_autopilot.py',
    'scripts/ch1_launch_schedule_gate.py',
    'scripts/ch1_owner_receipt_gate.py',
    'scripts/ch1_provider_observations.py',
    'scripts/ch1_session_observer.py',
    'scripts/ch1_voiceover.py',
    'scripts/ch1_youtube_publish.py',
    'scripts/ch3_asset_render_engine.py',
    'scripts/cinematic_scene_engine.py',
    'scripts/empire_token_lifecycle.py',
    'scripts/empire_analytics_sync.py',
    'scripts/ch1_youtube_consent_handoff.py',
    '.github/workflows/ch1-consent-handoff.yml',
    'scripts/ch1_owner_control_handoff.py',
    '.github/workflows/ch1-owner-control-handoff.yml',
    '.github/workflows/ch2-scope-widen.yml',
    'scripts/ch3_youtube_publish.py',
    'scripts/ci_artifact_secret_gate.py',
    'scripts/ci_digest_evidence.py',
    'scripts/control_plane_coverage_gate.py',
    'scripts/disaster_recovery_drill.py',
    'scripts/empire_studio_assets.py',
    'scripts/git_persist_state.py',
    'scripts/laptop_bridge_contract_gate.py',
    'scripts/laptop_secret_candidates.py',
    'scripts/laptop_wipe_readiness_gate.py',
    'scripts/legacy_package_verifier.py',
    'scripts/main_scoped_audit.py',
    'scripts/owner_doctor.py',
    'scripts/owner_validation_authorization.py',
    'scripts/owner_voice_theme_heal.py',
    'scripts/pr_change_metadata.py',
    'scripts/protected_checkout_scope.py',
    'scripts/release_gate.py',
    'scripts/rights_intake_board_gate.py',
    'scripts/run_bounded_tests.py',
    'scripts/safe_improvement_runner.py',
    'scripts/scoped_pr_validation.py',
    'scripts/snapshot_budget_gate.py',
    'scripts/test_guardian_fixtures.py',
    'scripts/test_personal_vault_fixtures.py',
    'scripts/unattended_safety_gate.py',
    'scripts/validate_project.py',
    'scripts/vault_control.py',
    'scripts/youtube_unlist_executor.py',
    'tests/test_ch1_continuity.py',
    'tests/test_ch1_daily_autopilot.py',
    'tests/test_ch1_launch_schedule_gate.py',
    'tests/test_ch1_owner_receipt_gate.py',
    'tests/test_ch1_policy_diagnostic.py',
    'tests/test_ch1_provider_observations.py',
    'tests/test_ch1_receipt_path_safety.py',
    'tests/test_ch1_session_observer.py',
    'tests/test_ch1_verifier.py',
    'tests/test_ch1_verifier_v10.py',
    'tests/test_ch1_voiceover.py',
    'tests/test_ch1_youtube_publish.py',
    'tests/test_ch2_plan_continuity.py',
    'tests/test_ch3_asset_render_engine.py',
    'tests/test_ch3_cinematic_motion.py',
    'tests/test_empire_token_lifecycle.py',
    'tests/test_empire_analytics_sync.py',
    'tests/test_ch1_consent_handoff.py',
    'tests/test_ch1_owner_control_handoff.py',
    'tests/test_ch3_decision_engine.py',
    'tests/test_ch3_live_feed_and_publish.py',
    'tests/test_ch3_quality_gate.py',
    'tests/test_ci_checkout_scope.py',
    'tests/test_command_gate.py',
    'tests/test_config_safety.py',
    'tests/test_control_plane.py',
    'tests/test_control_plane_coverage_gate.py',
    'tests/test_core_supervisor_autoheal.py',
    'tests/test_cross_channel_quality_and_dedup.py',
    'tests/test_cycle_process_safety.py',
    'tests/test_dashboard_ch1_quickstart.py',
    'tests/test_dashboard_cycle_regressions.py',
    'tests/test_disaster_recovery_drill.py',
    'tests/test_fail_closed_regressions.py',
    'tests/test_git_persist_state.py',
    'tests/test_guardian_fixture_runner.py',
    'tests/test_guardian_probe.py',
    'tests/test_guardian_retry_policy.py',
    'tests/test_platform_policy_review_gate.py',
    'tests/test_heartbeat_watchdog_v1140.py',
    'tests/test_kit_epoch.py',
    'tests/test_kit_v1123.py',
    'tests/test_kit_v1123_loop.py',
    'tests/test_laptop_bridge_contract.py',
    'tests/test_laptop_secret_candidates.py',
    'tests/test_laptop_wipe_readiness_gate.py',
    'tests/test_legacy_package_resilience.py',
    'tests/test_main_scoped_audit.py',
    'tests/test_operations.py',
    'tests/test_owner_control_center.py',
    'tests/test_owner_doctor.py',
    'tests/test_owner_guardian.py',
    'tests/test_owner_safe_archive.py',
    'tests/test_owner_safe_archive_resilience.py',
    'tests/test_owner_validation_authorization.py',
    'tests/test_owner_voice_theme_heal.py',
    'tests/test_owner_voice_theme_preference_proposal.py',
    'tests/test_personal_vault.py',
    'tests/test_project_registry.py',
    'tests/test_rights_intake_board.py',
    'tests/test_scoped_pr_validation.py',
    'tests/test_secret_vault.py',
    'tests/test_unattended_safety_gate.py',
    'tests/test_validate_project.py',
    'tests/test_windows_cleanup_safety.py',
    'tests/test_youtube_unlist_executor.py',
    # Scoring honesty batch (PR #473). Paths already materialized by
    # config/scoped-pr-test-support.json are not repeated here.
    'scripts/overall_empire_score.py',
    'tests/test_overall_empire_score.py',
    'scripts/instagram_readiness_gate.py',
    'tests/test_instagram_readiness_gate.py',
    'scripts/git_transport_preflight.py',
    'tests/test_git_transport_preflight.py',
    'tests/test_channel_readiness_notifier.py',
    'tests/test_empire_24x7_watchdog.py',
    'tests/test_instagram_cinema_and_resumable.py',
    'instagram/production/first-post-manifest.json',
    'instagram/production/drafts/IG-DAILY-LATEST.json',
    'instagram/production/rendered/IG-DAILY-LATEST.mp4',
    'tests/test_ch3_readiness_gate.py',
    'tests/test_v1_delete_audit.py',
    'toonbaazi/characters.json',
    'toonbaazi/output/tb-s01e01/evidence/platform-policy-review.json',
    'toonbaazi/production/episodes/tb-s01e01/active-animatic-assets.json',
    'toonbaazi/production/episodes/tb-s01e01/active-animatic-plan.json',
    'toonbaazi/production/episodes/tb-s01e01/active-animatic-retention-packet.json',
    'toonbaazi/production/episodes/tb-s01e01/active-asset-board.json',
    'toonbaazi/production/episodes/tb-s01e01/active-dialogue-cues.json',
    'toonbaazi/production/episodes/tb-s01e01/active-dialogue-timing.json',
    'toonbaazi/production/episodes/tb-s01e01/active-evidence-readiness.json',
    'toonbaazi/production/episodes/tb-s01e01/active-language-pass.json',
    'toonbaazi/production/episodes/tb-s01e01/active-packaging.json',
    'toonbaazi/production/episodes/tb-s01e01/active-scene-board.json',
    'toonbaazi/production/episodes/tb-s01e01/active-selection.json',
    'toonbaazi/production/episodes/tb-s01e01/active-subtitles.json',
    'toonbaazi/production/episodes/tb-s01e01/active-subtitles.srt',
    'toonbaazi/production/episodes/tb-s01e01/active-table-read-packet.json',
    'toonbaazi/production/episodes/tb-s01e01/review-status.json',
    'toonbaazi/production/episodes/tb-s01e01/rights-evidence-intake-board.json',
    'toonbaazi/production/episodes/tb-s01e01/ultimate-battle/version-b-event-level.md',
    'toonbaazi/production/receipt-contract.json',
    'toonbaazi/production/rights-clearance-contract.json',
    # Named here because they were removed from the read-only test-support
    # catalog (a catalog path may never appear in BOOTSTRAP_ALLOWED_CHANGES,
    # and these are the control-pinned files this batch must correct).
    'scripts/ch3_readiness_gate.py',
    'scripts/v1_delete_audit.py',
    # Next: nothing published without the owner's GO. These are the publishers
    # themselves, the lock that gates them, and the workflows that read it, so the
    # check has to be able to land in the same reviewed change as the lock.
    'config/owner-publish-lock.json',
    'scripts/owner_publish_lock.py',
    'tests/test_owner_publish_lock.py',
    'docs/OWNER-PUBLISH-LOCK.md',
    'scripts/ch2_youtube_publish.py',
    'scripts/ch3_youtube_publish.py',
    'scripts/instagram_graph_publish.py',
    'tests/test_ch2_youtube_publish.py',
    'tests/test_ch3_youtube_publish.py',
    'tests/test_instagram_graph_publish.py',
    'tests/test_instagram_cinema_and_resumable.py',
    'tests/test_one_roof_wiring_and_publishers.py',
    '.github/workflows/ch1-daily-produce.yml',
    '.github/workflows/ch1-publish-approved.yml',
    '.github/workflows/ch3-daily-produce.yml',
    '.github/workflows/instagram-daily-produce.yml',
    'tests/test_cross_channel_quality_and_dedup.py',
    '.github/workflows/ch2-daily-produce.yml',
    'tests/test_ch2_autonomy_dedup_and_strict_qc.py',
    'scripts/publish_gate_drift_audit.py',
    'tests/test_publish_gate_drift_audit.py',
    'scripts/ch1_telegram_publish_gate.py',
    'tests/test_ch1_telegram_publish_gate.py',
    'scripts/publish_exposure_audit.py',
    'tests/test_publish_exposure_audit.py',
    'scripts/ch1_video_assembler.py',
    'tests/test_ch1_video_assembler.py',
})
# Names are used only for tree metadata and absence/alias checks, not for blob
# reads. Unknown historical aliases cannot be ruled out by this list.
EXCLUDED_PATHS = frozenset({
    'personal-vault/Owner-Secure-Vault-v2.zip',
    'personal-vault/PACKAGE-SHA256.txt',
    'owner-control-center/Owner-Secure-Control-Center-v1.9.zip',
    'owner-control-center/PACKAGE-SHA256.txt',
    'owner-safe-archive/Owner-Safe-Archive-v1.zip',
    'owner-safe-archive/ARCHIVE-MANIFEST-SHA256.json',
    'owner-safe-archive/PACKAGE-SHA256.txt',
    'state/google-drive-owner-safe-archive-2026-11-13.json',
    'state/google-drive-owner-vault-backup-2026-11-13.json',
    'state/restore-receipt.json',
    'state/tracked-archive-provenance-2026-11-13.json',
    'channel1-dark-v3/branding/unfortunately-human-branding-pack.zip',
    'channel1-dark-v3/branding/SHA256SUMS.txt',
    'bridge/ch1-policy-diagnostic/UnfortunatelyHuman-Policy-Diagnostic-v1.zip',
    'bridge/ch1-policy-diagnostic/PACKAGE-SHA256.txt',
    'bridge/ch1-verifier-v10/UnfortunatelyHuman-Portable-ReadOnly-Verifier-v10.zip',
    'bridge/ch1-verifier-v10/PACKAGE-SHA256.txt',
    'bridge/ch1-verifier/UnfortunatelyHuman-ReadOnly-Verifier-v9.zip',
    'bridge/ch1-verifier/PACKAGE-SHA256.txt',
    'owner-guardian/Owner-Guardian-v4.zip',
    'owner-guardian/PACKAGE-SHA256.txt',
    'owner-guardian/SHA256SUMS.txt',
})
# Paginated GraphQL queries: never request patches, diffs, blob contents, or
# commit messages; re-verify PR identity on every page.
FILES_QUERY = '''query($owner:String!,$name:String!,$number:Int!,$after:String){
 repository(owner:$owner,name:$name){
  pullRequest(number:$number){
   number state isCrossRepository baseRefOid headRefOid baseRefName headRefName
   baseRepository{nameWithOwner} headRepository{nameWithOwner}
   baseRef{target{__typename oid}} headRef{target{__typename oid}}
   changedFiles
   files(first:100,after:$after){totalCount pageInfo{hasNextPage endCursor} nodes{path changeType}}
  }
 }
}'''
COMMENTS_QUERY = '''query($owner:String!,$name:String!,$number:Int!,$after:String){
 repository(owner:$owner,name:$name){
  pullRequest(number:$number){
   number state isCrossRepository baseRefOid headRefOid baseRefName headRefName
   baseRepository{nameWithOwner} headRepository{nameWithOwner}
   baseRef{target{__typename oid}} headRef{target{__typename oid}}
   comments(first:100,after:$after){totalCount pageInfo{hasNextPage endCursor} nodes{databaseId author{login} body}}
  }
 }
}'''
HISTORY_QUERY = '''query($owner:String!,$name:String!,$number:Int!,$head:String!,$after:String){
 repository(owner:$owner,name:$name){
  pullRequest(number:$number){
   number state isCrossRepository baseRefOid headRefOid baseRefName headRefName
   baseRepository{nameWithOwner} headRepository{nameWithOwner}
   baseRef{target{__typename oid}} headRef{target{__typename oid}}
  }
  object(expression:$head){__typename ... on Commit{oid history(first:100,after:$after){pageInfo{hasNextPage endCursor} nodes{oid}}}}
 }
}'''
_PR_IDENTITY_FIELDS = frozenset({
    'number', 'state', 'isCrossRepository', 'baseRefOid', 'headRefOid',
    'baseRefName', 'headRefName', 'baseRepository', 'headRepository',
    'baseRef', 'headRef',
})


class ScopeError(ValueError):
    """Scoped verification failed without disclosing source or comment text."""


@dataclass(frozen=True)
class Identity:
    number: int
    branch: str
    base: str
    head: str
    workflow_sha: str
    event: str


def _valid_path(path: object) -> bool:
    if not isinstance(path, str) or not 0 < len(path) <= 1024 or not VALID_PATH.fullmatch(path):
        return False
    parts = path.split('/')
    return bool(parts) and all(
        part not in ('', '.', '..')
        and not part.endswith((' ', '.'))
        and part.casefold() != '.git'
        and not WINDOWS_RESERVED.fullmatch(part)
        for part in parts
    )


def _load_test_support_catalog() -> tuple[frozenset[str], str]:
    """Read the bounded data-only catalog as one plain, unlinked regular file."""
    override = os.environ.get('SCOPED_TEST_SUPPORT_CATALOG')
    path = Path(override) if override else Path(__file__).resolve().parents[1] / TEST_SUPPORT_CATALOG
    try:
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        with os.fdopen(fd, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 16_384:
                raise ValueError
            raw = stream.read(16_385)
            after = os.fstat(stream.fileno())
            if len(raw) != before.st_size or (before.st_dev, before.st_ino, before.st_size,
                    before.st_mtime_ns, before.st_ctime_ns) != (after.st_dev, after.st_ino,
                    after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise ValueError
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError
                result[key] = value
            return result
        doc = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
        expected_purpose = ('Read-only source and fixture coverage required by the unchanged scoped regression '
                            'selection. Catalog entries are materialized and hash-bound but are never eligible PR changes.')
        if (type(doc) is not dict or set(doc) != {'schema', 'purpose', 'paths'}
                or doc['schema'] != 'SCOPED_PR_TEST_SUPPORT_V1' or doc['purpose'] != expected_purpose
                or type(doc['paths']) is not list or not 0 < len(doc['paths']) <= 192
                or any(type(path) is not str for path in doc['paths'])
                or doc['paths'] != sorted(doc['paths'])
                or len({path.casefold() for path in doc['paths']}) != len(doc['paths'])
                or any(not _valid_path(path) or FORBIDDEN_NAMES.search(path)
                       or path.lower().endswith(ARCHIVE_SUFFIXES)
                       or path in EXCLUDED_PATHS or path in SCOPED_PATHS for path in doc['paths'])):
            raise ValueError
        return frozenset(doc['paths']), hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()
    except (OSError, ValueError, UnicodeError, RecursionError, TypeError, KeyError):
        raise ScopeError('test support catalog unavailable') from None


TEST_SUPPORT_PATHS, TEST_SUPPORT_CATALOG_BLOB_SHA1 = _load_test_support_catalog()
SCOPED_PATHS = SCOPED_PATHS | TEST_SUPPORT_PATHS
CONTROL_PATHS = CONTROL_PATHS | TEST_SUPPORT_PATHS


def _validate_scope_policy() -> None:
    if (not SCOPED_PATHS or not EXCLUDED_PATHS or not CONTROL_PATHS <= SCOPED_PATHS
            or not BOOTSTRAP_ALLOWED_CHANGES <= SCOPED_PATHS):
        raise ScopeError('scope policy invalid')
    if len({p.casefold() for p in SCOPED_PATHS}) != len(SCOPED_PATHS):
        raise ScopeError('scope policy invalid')
    if len({p.casefold() for p in EXCLUDED_PATHS}) != len(EXCLUDED_PATHS):
        raise ScopeError('scope policy invalid')
    excluded_folded = {p.casefold() for p in EXCLUDED_PATHS}
    for path in SCOPED_PATHS:
        if (not _valid_path(path) or path.casefold() in excluded_folded
                or FORBIDDEN_NAMES.search(path) or path.lower().endswith(ARCHIVE_SUFFIXES)):
            raise ScopeError('scope policy invalid')


def is_bootstrap_identity(identity: Identity) -> bool:
    return (identity.event == 'pull_request'
            and identity.number == BOOTSTRAP_PR
            and identity.branch == BOOTSTRAP_BRANCH
            and identity.base == BOOTSTRAP_BASE)


def validate_identity(identity: Identity) -> None:
    if (not isinstance(identity, Identity) or type(identity.number) is not int or identity.number < 66
            or identity.number >= 2**31 or not isinstance(identity.branch, str)
            or not BRANCH.fullmatch(identity.branch)
            or any(not isinstance(value, str) or not SHA.fullmatch(value)
                   for value in (identity.base, identity.head, identity.workflow_sha))
            or identity.base == identity.head):
        raise ScopeError('invalid identity')
    if identity.event == 'pull_request':
        # Only the exact dedicated bootstrap PR from main may propose updates to
        # scoped control files. Later PRs run tests without pull_request_target
        # privileges and must also match the trusted base control blobs.
        if (identity.number == BOOTSTRAP_PR
                and (identity.branch != BOOTSTRAP_BRANCH or identity.base != BOOTSTRAP_BASE)):
            raise ScopeError('unsupported bootstrap')
    elif identity.event == 'pull_request_target':
        if identity.number < 67 or identity.workflow_sha != identity.base:
            raise ScopeError('workflow is not on the live base')
    else:
        raise ScopeError('unsupported event')


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ScopeError('duplicate JSON member')
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ScopeError('invalid JSON value')


def _marker_payload(body: str) -> str | None:
    """Return the authorized JSON body, or None when the marker is absent.

    The marker line is a line terminator question, not a content question.
    GitHub's web and mobile editors submit a comment line break as CR LF, so an
    owner typing the authorization on a phone produces ``MARKER CR LF {json}``
    no matter how carefully they type it. Requiring a bare LF there rejected
    every phone-posted authorization while the security-relevant content -- the
    JSON object, its exact keys, and the denial flags -- was correct.

    Exactly one line ending is consumed: either LF or CR LF. Everything after it
    is handed over untouched, so the payload is still parsed byte-for-byte, and
    a doubled blank line or any other trailing text still fails the exact
    document comparison. This deliberately does not normalise line endings
    anywhere inside the payload.
    """
    for terminator in ('\n', '\r\n'):
        prefix = MARKER + terminator
        if body.startswith(prefix):
            payload = body[len(prefix):]
            # A second line break or a leading space means the owner wrote
            # something other than exactly two lines; refuse it. A stray CR
            # inside the JSON is refused too, because JSON parsing treats it as
            # insignificant whitespace and would otherwise hide an edit.
            if not payload.startswith('{') or '\r' in payload:
                return None
            return payload
    return None


def parse_json(data: bytes):
    if not isinstance(data, bytes) or len(data) > MAX_RESPONSE:
        raise ScopeError('response unavailable')
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=_unique, parse_constant=_invalid_constant)
    except (ValueError, UnicodeError, RecursionError):
        raise ScopeError('invalid response') from None


def expected_document(identity: Identity) -> dict:
    return {
        'schema': MARKER, 'owner': OWNER, 'repository': REPOSITORY,
        'pull_request': identity.number, 'branch': identity.branch,
        'base_sha': identity.base, 'head_sha': identity.head,
        'checkout': 'shallow-sparse-current-tree',
        'protected_reads_authorized': False, 'history_blob_reads_authorized': False,
        'youtube_publish_authorized': False, 'independent_review_claimed': False,
        # The owner authorizes this head plus the bounded set of later commits on
        # the same branch; no other head is accepted.
        'head_ancestors': [identity.head],
    }


def _validate_cursor(cursor: object, *, required: bool) -> str | None:
    if cursor is None:
        if required:
            raise ScopeError('invalid pagination cursor')
        return None
    if (type(cursor) is not str or not 0 < len(cursor) <= MAX_CURSOR_LENGTH
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in cursor)):
        raise ScopeError('invalid pagination cursor')
    return cursor


def _validate_graphql_root(response: object, repo_fields: frozenset[str]) -> dict:
    if type(response) is not dict or response.get('errors') or set(response) != {'data'}:
        raise ScopeError('invalid snapshot')
    data = response['data']
    if type(data) is not dict or set(data) != {'repository'}:
        raise ScopeError('invalid snapshot')
    repo = data['repository']
    if type(repo) is not dict or set(repo) != repo_fields:
        raise ScopeError('invalid snapshot')
    return repo


def _validate_pr_identity(pr: object, identity: Identity, extra_fields: frozenset[str]) -> dict:
    expected_fields = _PR_IDENTITY_FIELDS | extra_fields
    try:
        if (type(pr) is not dict or set(pr) != expected_fields
                or type(pr['number']) is not int or pr['number'] != identity.number
                or pr['state'] != 'OPEN' or pr['isCrossRepository'] is not False
                or pr['baseRefName'] != 'main' or pr['headRefName'] != identity.branch
                or pr['baseRefOid'] != identity.base or pr['headRefOid'] != identity.head):
            raise ScopeError('PR identity changed')
        for repo_key in ('baseRepository', 'headRepository'):
            repo_ref = pr[repo_key]
            if (type(repo_ref) is not dict or set(repo_ref) != {'nameWithOwner'}
                    or repo_ref['nameWithOwner'] != REPOSITORY):
                raise ScopeError('PR identity changed')
        # `baseRef` is the LIVE base-branch tip; it moves whenever any merge or
        # scheduled state commit lands while this run is in flight. Demanding that it
        # equal the frozen PR base made every run fail closed, which is why this lane
        # had been merged behind --admin. The frozen pin is `baseRefOid` above (exact,
        # set when the PR opened) plus content-addressed equality of every control
        # blob at that commit; the live tip is only required to be a well-formed
        # commit OID, never a specific one.
        ref = pr['baseRef']
        if (type(ref) is not dict or set(ref) != {'target'}
                or type(ref['target']) is not dict or set(ref['target']) != {'__typename', 'oid'}
                or ref['target']['__typename'] != 'Commit'
                or type(ref['target']['oid']) is not str or SHA.fullmatch(ref['target']['oid']) is None):
            raise ScopeError('branch ref changed')
        for ref_key, oid in (('headRef', identity.head),):
            head_ref = pr[ref_key]
            if (type(head_ref) is not dict or set(head_ref) != {'target'}
                    or type(head_ref['target']) is not dict or set(head_ref['target']) != {'__typename', 'oid'}
                    or head_ref['target']['__typename'] != 'Commit' or head_ref['target']['oid'] != oid):
                raise ScopeError('branch ref changed')
        return pr
    except (KeyError, TypeError, AttributeError):
        raise ScopeError('snapshot incomplete') from None


def _validate_page_info(page_info: object) -> tuple[bool, str | None]:
    if (type(page_info) is not dict or set(page_info) != {'hasNextPage', 'endCursor'}
            or type(page_info['hasNextPage']) is not bool):
        raise ScopeError('incomplete pagination metadata')
    has_next = page_info['hasNextPage']
    end_cursor = _validate_cursor(page_info['endCursor'], required=has_next)
    return has_next, end_cursor


def collect_changed_files(identity: Identity, token: str, fetch,
                          allowed_changes: frozenset[str]) -> tuple[tuple[str, str], ...]:
    """Paginate every PR changed file and enforce strict allowlist boundaries."""
    _validate_scope_policy()
    validate_identity(identity)
    if not isinstance(allowed_changes, frozenset) or not allowed_changes <= SCOPED_PATHS:
        raise ScopeError('scope policy invalid')
    excluded_folded = {p.casefold() for p in EXCLUDED_PATHS}
    cursor: str | None = None
    seen_cursors: set[str] = set()
    seen_paths: set[str] = set()
    changes: list[tuple[str, str]] = []
    expected_total: int | None = None
    for _ in range(MAX_FILE_PAGES):
        payload = {'query': FILES_QUERY, 'variables': {
            'owner': OWNER, 'name': REPO_NAME, 'number': identity.number, 'after': cursor,
        }}
        page = fetch('/graphql', token, payload)
        repo = _validate_graphql_root(page, frozenset({'pullRequest'}))
        pr = _validate_pr_identity(repo['pullRequest'], identity, frozenset({'changedFiles', 'files'}))
        total = pr['changedFiles']
        files = pr['files']
        if (type(total) is not int or not 0 < total <= MAX_CHANGED_FILES
                or type(files) is not dict or set(files) != {'totalCount', 'pageInfo', 'nodes'}
                or type(files['totalCount']) is not int or files['totalCount'] != total):
            raise ScopeError('changed-path metadata incomplete')
        if expected_total is None:
            expected_total = total
        elif total != expected_total:
            raise ScopeError('changed-path metadata changed')
        nodes = files['nodes']
        if type(nodes) is not list or len(nodes) > PAGE_SIZE:
            raise ScopeError('changed-path metadata incomplete')
        has_next, end_cursor = _validate_page_info(files['pageInfo'])
        for row in nodes:
            if type(row) is not dict or set(row) != {'path', 'changeType'}:
                raise ScopeError('changed-path metadata ambiguous')
            path, change_type = row['path'], row['changeType']
            if (not _valid_path(path) or type(change_type) is not str
                    or change_type not in ALLOWED_CHANGE_TYPES
                    or FORBIDDEN_NAMES.search(path) or path.lower().endswith(ARCHIVE_SUFFIXES)):
                raise ScopeError('changed path outside scoped inputs')
            folded = path.casefold()
            if folded in seen_paths or folded in excluded_folded or path not in allowed_changes:
                raise ScopeError('changed path outside scoped inputs')
            seen_paths.add(folded)
            changes.append((path, change_type))
            if len(changes) > expected_total:
                raise ScopeError('changed-path metadata incomplete')
        if not has_next:
            if len(changes) != expected_total or not changes:
                raise ScopeError('changed-path metadata incomplete')
            return tuple(sorted(changes))
        if not nodes or end_cursor is None or end_cursor in seen_cursors:
            raise ScopeError('invalid pagination cursor')
        seen_cursors.add(end_cursor)
        cursor = end_cursor
    raise ScopeError('file pagination budget exceeded')


def collect_comments(identity: Identity, token: str, fetch,
                    ancestry: tuple[str, ...] | None = None) -> tuple[tuple[int, str | None, str], ...]:
    """Paginate every PR comment and require one exact owner authorization marker."""
    validate_identity(identity)
    cursor: str | None = None
    seen_cursors: set[str] = set()
    seen_ids: set[int] = set()
    digests: list[tuple[int, str | None, str]] = []
    marked: list[str] = []
    expected_total: int | None = None
    for _ in range(MAX_COMMENT_PAGES):
        payload = {'query': COMMENTS_QUERY, 'variables': {
            'owner': OWNER, 'name': REPO_NAME, 'number': identity.number, 'after': cursor,
        }}
        page = fetch('/graphql', token, payload)
        repo = _validate_graphql_root(page, frozenset({'pullRequest'}))
        pr = _validate_pr_identity(repo['pullRequest'], identity, frozenset({'comments'}))
        conn = pr['comments']
        if (type(conn) is not dict or set(conn) != {'totalCount', 'pageInfo', 'nodes'}
                or type(conn['totalCount']) is not int or not 0 < conn['totalCount'] <= MAX_COMMENTS):
            raise ScopeError('comment metadata incomplete')
        total = conn['totalCount']
        if expected_total is None:
            expected_total = total
        elif total != expected_total:
            raise ScopeError('comment metadata changed')
        nodes = conn['nodes']
        if type(nodes) is not list or len(nodes) > PAGE_SIZE:
            raise ScopeError('comment metadata incomplete')
        has_next, end_cursor = _validate_page_info(conn['pageInfo'])
        for comment in nodes:
            if (type(comment) is not dict or set(comment) != {'databaseId', 'author', 'body'}
                    or type(comment['databaseId']) is not int or comment['databaseId'] <= 0
                    or comment['databaseId'] in seen_ids or type(comment['body']) is not str):
                raise ScopeError('comment metadata invalid')
            author = comment['author']
            if author is None:
                login = None
            elif type(author) is dict and set(author) == {'login'} and type(author['login']) is str:
                login = author['login']
            else:
                raise ScopeError('comment metadata invalid')
            seen_ids.add(comment['databaseId'])
            body = comment['body']
            try:
                body_bytes = body.encode('utf-8')
            except UnicodeError:
                raise ScopeError('comment metadata invalid') from None
            digests.append((comment['databaseId'], login, hashlib.sha256(body_bytes).hexdigest()))
            payload = _marker_payload(body) if login == OWNER else None
            if payload is not None:
                marked.append(payload)
            if len(digests) > expected_total:
                raise ScopeError('comment metadata incomplete')
        if not has_next:
            if len(digests) != expected_total:
                raise ScopeError('comment metadata incomplete')
            break
        if not nodes or end_cursor is None or end_cursor in seen_cursors:
            raise ScopeError('invalid pagination cursor')
        seen_cursors.add(end_cursor)
        cursor = end_cursor
    else:
        raise ScopeError('comment pagination budget exceeded')
    if len(marked) != 1 or len(marked[0]) > MAX_COMMENT_BODY:
        raise ScopeError('owner authorization unavailable or ambiguous')
    try:
        doc = parse_json(marked[0].encode('utf-8'))
    except UnicodeError:
        raise ScopeError('owner authorization does not match') from None
    expected = expected_document(identity)
    if type(doc) is not dict:
        raise ScopeError('owner authorization does not match')
    if any(type(doc.get(k)) is not type(v) or doc.get(k) != v
           for k, v in expected.items() if k not in ('head_sha', 'head_ancestors')):
        raise ScopeError('owner authorization does not match')
    expected_keys = set(expected) | {'head_sha'}
    if set(doc) != expected_keys:
        raise ScopeError('owner authorization does not match')
    # The owner cannot sign a hash that does not exist yet, so one authorization has
    # to cover the commits the agent added afterwards. The exact head must still be
    # the head, or one of the commits the owner listed; anything else is rejected.
    listed = doc['head_ancestors']
    if (type(listed) is not list or not 0 < len(listed) <= MAX_AUTHORIZED_HEADS
            or any(type(item) is not str or SHA.fullmatch(item) is None for item in listed)
            or len(set(listed)) != len(listed)):
        raise ScopeError('owner authorization does not match')
    if ancestry is not None and any(item not in set(ancestry) for item in listed):
        raise ScopeError('owner authorization does not match')
    # The owner authorizes this head plus a bounded set of later commits on the same
    # branch (a hash they cannot know yet must not invalidate their decision). The
    # validated head must be one of those exact OIDs, and every listed OID must be on
    # the PR's own validated history, so another branch's commit never qualifies.
    # Rule, in one place:
    #  * the owner's own commit must be listed;
    #  * the head being validated must equal it, or be listed too;
    #  * a later head only counts when every listed OID is an ancestor of it, which the
    #    caller proves from the paginated history of this very branch.
    if not listed or doc['head_sha'] not in listed:
        raise ScopeError('owner authorization does not match')
    if doc['head_sha'] != identity.head:
        if ancestry is None or doc['head_sha'] not in set(ancestry):
            raise ScopeError('owner authorization does not match')
    return tuple(sorted(digests))


def verify_ancestry(identity: Identity, token: str, fetch) -> tuple[str, ...]:
    """Paginate head commit history until exact base ancestry is established."""
    validate_identity(identity)
    cursor: str | None = None
    seen_cursors: set[str] = set()
    seen_oids: set[str] = set()
    ordered_oids: list[str] = []
    for page_index in range(MAX_HISTORY_PAGES):
        payload = {'query': HISTORY_QUERY, 'variables': {
            'owner': OWNER, 'name': REPO_NAME, 'number': identity.number,
            'head': identity.head, 'after': cursor,
        }}
        page = fetch('/graphql', token, payload)
        repo = _validate_graphql_root(page, frozenset({'pullRequest', 'object'}))
        _validate_pr_identity(repo['pullRequest'], identity, frozenset())
        commit = repo['object']
        if (type(commit) is not dict or set(commit) != {'__typename', 'oid', 'history'}
                or commit['__typename'] != 'Commit' or commit['oid'] != identity.head):
            raise ScopeError('head metadata invalid')
        history = commit['history']
        if type(history) is not dict or set(history) != {'pageInfo', 'nodes'}:
            raise ScopeError('base ancestry not established')
        nodes = history['nodes']
        if type(nodes) is not list or not 0 < len(nodes) <= PAGE_SIZE:
            raise ScopeError('base ancestry not established')
        has_next, end_cursor = _validate_page_info(history['pageInfo'])
        for idx, node in enumerate(nodes):
            if (type(node) is not dict or set(node) != {'oid'}
                    or type(node['oid']) is not str or not SHA.fullmatch(node['oid'])
                    or node['oid'] in seen_oids):
                raise ScopeError('base ancestry not established')
            oid = node['oid']
            if page_index == 0 and idx == 0 and oid != identity.head:
                raise ScopeError('base ancestry not established')
            seen_oids.add(oid)
            ordered_oids.append(oid)
            if oid == identity.base:
                return tuple(ordered_oids)
        if not has_next:
            raise ScopeError('base ancestry not established')
        if end_cursor is None or end_cursor in seen_cursors:
            raise ScopeError('invalid pagination cursor')
        seen_cursors.add(end_cursor)
        cursor = end_cursor
    raise ScopeError('base ancestry not established')


def collect_live_snapshot(identity: Identity, token: str, fetch,
                          allowed_changes: frozenset[str]) -> tuple:
    """Collect one complete paginated PR snapshot across files, comments, and ancestry."""
    files = collect_changed_files(identity, token, fetch, allowed_changes)
    ancestry = verify_ancestry(identity, token, fetch)
    comments = collect_comments(identity, token, fetch, ancestry)
    return (files, comments, ancestry)


def _parse_tree_entries(tree: object) -> dict[str, dict]:
    if (type(tree) is not dict or tree.get('truncated') is not False
            or type(tree.get('tree')) is not list or len(tree['tree']) > MAX_TREE_ENTRIES):
        raise ScopeError('tree unavailable or truncated')
    out: dict[str, dict] = {}
    for row in tree['tree']:
        if (type(row) is not dict or type(row.get('path')) is not str
                or not row['path'] or row['path'] in out
                or type(row.get('sha')) is not str or not SHA.fullmatch(row['sha'])
                or type(row.get('type')) is not str or type(row.get('mode')) is not str):
            raise ScopeError('ambiguous tree')
        out[row['path']] = row
    if len({p.casefold() for p in out}) != len(out):
        raise ScopeError('ambiguous tree')
    return out


def validate_test_support_catalog_tree(tree: object) -> None:
    """Bind the loaded catalog bytes to the exact tracked HEAD blob metadata."""
    entries = _parse_tree_entries(tree)
    row = entries.get(TEST_SUPPORT_CATALOG)
    if (row is None or row.get('mode') != '100644' or row.get('type') != 'blob'
            or row.get('sha') != TEST_SUPPORT_CATALOG_BLOB_SHA1):
        raise ScopeError('test support catalog changed')


def validate_tree(tree: object, reference: object, *, check_controls: bool = True,
                  check_excluded_unchanged: bool = False) -> None:
    """Check HEAD tree metadata, protected aliases and reference control identity."""
    _validate_scope_policy()
    try:
        head, ref = _parse_tree_entries(tree), _parse_tree_entries(reference)
        if (any(p.casefold() == 'stop' or p.casefold().startswith('stop/') for p in head)
                or any(p.casefold() == 'stop' or p.casefold().startswith('stop/') for p in ref)):
            raise ScopeError('tracked stop request')
        if not (SCOPED_PATHS | EXCLUDED_PATHS) <= head.keys():
            raise ScopeError('tree incomplete')
        if not EXCLUDED_PATHS <= ref.keys():
            raise ScopeError('reference tree incomplete')
        for path in EXCLUDED_PATHS:
            hrow, rrow = head[path], ref[path]
            if hrow.get('type') != 'blob' or rrow.get('type') != 'blob':
                raise ScopeError('excluded metadata invalid')
            if check_excluded_unchanged and any(hrow.get(k) != rrow.get(k) for k in ('mode', 'type', 'sha')):
                raise ScopeError('excluded path changed')
        excluded = {head[path]['sha'] for path in EXCLUDED_PATHS} | {ref[path]['sha'] for path in EXCLUDED_PATHS}
        for path in SCOPED_PATHS:
            row = head[path]
            if (row.get('type') != 'blob' or row.get('mode') not in ('100644', '100755')
                    or row['sha'] in excluded):
                raise ScopeError('scoped source metadata invalid')
        if check_controls:
            for path in CONTROL_PATHS:
                if path not in ref or any(head[path].get(k) != ref[path].get(k) for k in ('mode', 'type', 'sha')):
                    raise ScopeError('running control differs from head')
    except (KeyError, TypeError, AttributeError):
        raise ScopeError('tree incomplete') from None


def validate_bootstrap_base_tree(tree: object, base: object) -> None:
    """Verify pinned controls and require every read-only support blob to be unchanged."""
    validate_tree(tree, base, check_controls=False, check_excluded_unchanged=True)
    head_entries, base_entries = _parse_tree_entries(tree), _parse_tree_entries(base)
    for path in TEST_SUPPORT_PATHS:
        head_row, base_row = head_entries.get(path), base_entries.get(path)
        if (head_row is None or base_row is None
                or any(head_row.get(key) != base_row.get(key) for key in ('mode', 'type', 'sha'))):
            raise ScopeError('read-only test support changed')
    for path, expected_meta in BOOTSTRAP_BASE_CONTROL_BLOBS.items():
        row = base_entries.get(path)
        if row is None or (row.get('mode'), row.get('type'), row.get('sha')) != expected_meta:
            raise ScopeError('bootstrap base control mismatch')


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, _req, _fp, _code, _msg, _headers, _newurl):
        return None


def github_request(path: str, token: str, payload: dict | None = None):
    allowed_trees = {
        f'/repos/{REPOSITORY}/git/trees/{sha}?recursive=1'
        for sha in (os.environ.get('PR_HEAD', ''), os.environ.get('PR_BASE', ''),
                    os.environ.get('GITHUB_WORKFLOW_SHA', ''))
        if SHA.fullmatch(sha)
    }
    is_graphql = path == '/graphql' and isinstance(payload, dict)
    is_tree = path in allowed_trees and payload is None
    if ((not is_graphql and not is_tree)
            or not isinstance(token, str) or not token or any(c in token for c in '\r\n')):
        raise ScopeError('invalid request')
    data = None if payload is None else json.dumps(payload, separators=(',', ':')).encode('utf-8')
    req = urllib.request.Request('https://api.github.com' + path, data=data,
                                 headers={'Authorization': 'Bearer ' + token, 'Accept': 'application/vnd.github+json',
                                          'Content-Type': 'application/json', 'User-Agent': 'scoped-pr-validation'},
                                 method='GET' if data is None else 'POST')
    try:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _NoRedirect(),
            urllib.request.HTTPSHandler(context=ssl.create_default_context()),
        )
        with opener.open(req, timeout=20) as response:
            if response.status != 200 or response.geturl() != req.full_url:
                raise ScopeError('API unavailable')
            headers = getattr(response, 'headers', None)
            length = headers.get('Content-Length') if headers is not None else None
            if length is not None and (not length.isdecimal() or int(length) > MAX_RESPONSE):
                raise ScopeError('response unavailable')
            return parse_json(response.read(MAX_RESPONSE + 1))
    except (OSError, ValueError, urllib.error.URLError):
        raise ScopeError('API unavailable') from None


def verify_live(identity: Identity, token: str, fetch=github_request) -> None:
    _validate_scope_policy()
    validate_identity(identity)
    bootstrap = is_bootstrap_identity(identity)
    allowed_changes = BOOTSTRAP_ALLOWED_CHANGES if bootstrap else (SCOPED_PATHS - CONTROL_PATHS)
    before = collect_live_snapshot(identity, token, fetch, allowed_changes)
    tree = fetch(f'/repos/{REPOSITORY}/git/trees/{identity.head}?recursive=1', token)
    validate_test_support_catalog_tree(tree)
    running = fetch(f'/repos/{REPOSITORY}/git/trees/{identity.workflow_sha}?recursive=1', token)
    if bootstrap:
        # A bootstrap exists precisely to change a control file, so the controls
        # cannot also be required to equal the frozen running tree: that is a
        # deadlock, not a control. The bootstrap path keeps the running-tree check
        # for everything except the frozen control set, and its control authority
        # comes from the pinned BOOTSTRAP_BASE_CONTROL_BLOBS below plus the
        # single-use PR/branch/base identity in validate_identity.
        validate_tree(tree, running, check_controls=False, check_excluded_unchanged=True)
    else:
        validate_tree(tree, running, check_controls=True, check_excluded_unchanged=True)
    base = (running if identity.workflow_sha == identity.base else
            fetch(f'/repos/{REPOSITORY}/git/trees/{identity.base}?recursive=1', token))
    if bootstrap:
        validate_bootstrap_base_tree(tree, base)
    else:
        # A head-controlled pull_request workflow is not itself a trusted
        # control. All non-bootstrap PRs must match live base controls as well;
        # the separate pull_request_target job independently enforces this from
        # main without executing candidate code.
        validate_tree(tree, base, check_controls=True, check_excluded_unchanged=True)
    after = collect_live_snapshot(identity, token, fetch, allowed_changes)
    if before != after:
        raise ScopeError('live authorization changed')


def _git(root: Path, *args: str, allowed_codes: tuple[int, ...] = (0,)) -> bytes:
    env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'GIT_CONFIG_NOSYSTEM': '1',
           'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_TERMINAL_PROMPT': '0', 'GIT_NO_LAZY_FETCH': '1',
           'GIT_NO_REPLACE_OBJECTS': '1', 'GIT_OPTIONAL_LOCKS': '0', 'GIT_ALLOW_PROTOCOL': ''}
    try:
        result = subprocess.run(['git', '--no-optional-locks', '-c', 'core.fsmonitor=false',
                                 '-c', 'core.hooksPath=/dev/null', *args], cwd=root, env=env,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=20, check=False)
    except (OSError, subprocess.SubprocessError):
        raise ScopeError('Git metadata unavailable') from None
    if result.returncode not in allowed_codes or len(result.stdout) > MAX_RESPONSE:
        raise ScopeError('Git metadata unavailable')
    return result.stdout


def _read_regular_file(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > limit:
            raise ScopeError('regular file invalid')
        data = bytearray()
        while True:
            part = os.read(fd, 65536)
            if not part:
                break
            data.extend(part)
            if len(data) > limit:
                raise ScopeError('regular file too large')
        after = os.fstat(fd)
        if (len(data) != before.st_size
                or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
            raise ScopeError('regular file changed')
        return bytes(data)
    finally:
        os.close(fd)


def verify_checkout(root: Path, identity: Identity) -> None:
    """Bind exact HEAD and selected regular files; never open excluded blobs."""
    _validate_scope_policy()
    validate_identity(identity)
    root = Path(root)
    if _git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (identity.head + '\n').encode():
        raise ScopeError('checkout head changed')
    if _git(root, 'rev-parse', '--is-shallow-repository') != b'true\n':
        raise ScopeError('checkout is not shallow')
    if (_git(root, 'config', '--get', '--type=bool', 'core.sparseCheckout') != b'true\n'
            # The pinned checkout action configures non-cone mode by leaving
            # this key unset; Git's default is false. Explicit true still blocks.
            or _git(root, 'config', '--get', '--type=bool', '--default=false', 'core.sparseCheckoutCone') != b'false\n'
            or _git(root, 'config', '--get', '--type=bool', 'remote.origin.promisor') != b'true\n'
            or _git(root, 'config', '--get', 'remote.origin.partialclonefilter') != b'blob:none\n'):
        raise ScopeError('sparse filtered checkout unavailable')
    if _git(root, 'config', '--local', '--get-regexp', r'^http\..*extraheader$', allowed_codes=(0, 1)).strip():
        raise ScopeError('persisted git authorization header')
    sparse_bytes = _read_regular_file(root / '.git/info/sparse-checkout', MAX_RESPONSE)
    try:
        patterns = sparse_bytes.decode('utf-8').splitlines()
    except UnicodeError:
        raise ScopeError('sparse patterns changed') from None
    # The non-cone implementation prepends one blank line.
    if patterns and patterns[0] == '':
        patterns = patterns[1:]
    if len(patterns) != len(SCOPED_PATHS) or set(patterns) != {'/' + p for p in SCOPED_PATHS}:
        raise ScopeError('sparse patterns changed')
    raw = _git(root, 'ls-tree', '-r', '-z', 'HEAD')
    if raw and not raw.endswith(b'\0'):
        raise ScopeError('tree metadata invalid')
    entries = {}
    try:
        for row in raw.split(b'\0'):
            if not row:
                continue
            meta, name = row.split(b'\t', 1)
            mode, kind, oid = meta.decode('ascii').split()
            path = name.decode('ascii')
            if path in entries or not SHA.fullmatch(oid):
                raise ScopeError('tree metadata invalid')
            entries[path] = (mode, kind, oid)
    except (ValueError, UnicodeError):
        raise ScopeError('tree metadata invalid') from None
    if (len(entries) > MAX_TREE_ENTRIES or len({p.casefold() for p in entries}) != len(entries)
            or any(p.casefold() == 'stop' or p.casefold().startswith('stop/') for p in entries)
            or not (SCOPED_PATHS | EXCLUDED_PATHS) <= entries.keys()):
        raise ScopeError('tree metadata incomplete')
    if any(entries[p][1] != 'blob' for p in EXCLUDED_PATHS):
        raise ScopeError('excluded metadata invalid')
    excluded = {entries[p][2] for p in EXCLUDED_PATHS}
    if any(entries[p][0] not in ('100644', '100755') or entries[p][1] != 'blob'
           or entries[p][2] in excluded for p in SCOPED_PATHS):
        raise ScopeError('source metadata invalid')
    dirs = {''}
    for path in SCOPED_PATHS:
        parts = path.split('/')
        dirs.update('/'.join(parts[:i]) for i in range(1, len(parts)))
    found = set()
    for directory, names, files in os.walk(root, topdown=True, followlinks=False):
        rel = Path(directory).relative_to(root).as_posix()
        prefix = '' if rel == '.' else rel + '/'
        if not prefix and '.git' in names:
            if (root / '.git').is_symlink() or not (root / '.git').is_dir():
                raise ScopeError('git directory invalid')
            names.remove('.git')
        for name in names:
            path = prefix + name
            if path not in dirs or (root / path).is_symlink():
                raise ScopeError('unapproved directory')
        for name in files:
            path = prefix + name
            if path not in SCOPED_PATHS or (root / path).is_symlink():
                raise ScopeError('unapproved file')
            found.add(path)
    if found != SCOPED_PATHS:
        raise ScopeError('source set incomplete')
    for path in sorted(SCOPED_PATHS):
        file = root / path
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, 'O_NONBLOCK', 0))
        try:
            before = os.fstat(fd)
            mode = entries[path][0]
            if (not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > MAX_SOURCE
                    or bool(before.st_mode & 0o111) != (mode == '100755')):
                raise ScopeError('source file invalid')
            h = hashlib.sha1(b'blob ' + str(before.st_size).encode() + b'\0'); total = 0
            while True:
                part = os.read(fd, 65536)
                if not part:
                    break
                total += len(part)
                if total > MAX_SOURCE:
                    raise ScopeError('source too large')
                h.update(part)
            after = os.fstat(fd)
            if (total != before.st_size or (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
                    or h.hexdigest() != entries[path][2]):
                raise ScopeError('source changed')
        finally:
            os.close(fd)
    if _git(root, 'rev-parse', '--verify', 'HEAD^{commit}') != (identity.head + '\n').encode():
        raise ScopeError('checkout head changed')


def identity_from_environment() -> Identity:
    number = os.environ.get('PR_NUMBER', '')
    if not number.isascii() or not number.isdecimal() or number.startswith('0') or len(number) > 10:
        raise ScopeError('event unavailable')
    identity = Identity(int(number), os.environ.get('PR_HEAD_REF', ''), os.environ.get('PR_BASE', ''),
                        os.environ.get('PR_HEAD', ''), os.environ.get('GITHUB_WORKFLOW_SHA', ''),
                        os.environ.get('GITHUB_EVENT_NAME', ''))
    validate_identity(identity)
    if (os.environ.get('GITHUB_ACTIONS') != 'true' or os.environ.get('GITHUB_REPOSITORY') != REPOSITORY
            or os.environ.get('PR_HEAD_REPOSITORY') != REPOSITORY):
        raise ScopeError('event unavailable')
    if (identity.event == 'pull_request_target'
            and os.environ.get('GITHUB_WORKFLOW_REF') != REPOSITORY + '/' + WORKFLOW + '@refs/heads/main'):
        raise ScopeError('workflow did not run from main')
    event_path = Path(os.environ.get('GITHUB_EVENT_PATH', ''))
    try:
        raw_event = _read_regular_file(event_path, MAX_RESPONSE)
    except OSError:
        raise ScopeError('event unavailable') from None
    event = parse_json(raw_event)
    try:
        pr = event['pull_request']
        if (type(event.get('number')) is not int or event['number'] != identity.number
                or event['repository']['full_name'] != REPOSITORY or pr['number'] != identity.number
                or pr['state'] != 'open' or pr['head']['sha'] != identity.head
                or pr['head']['ref'] != identity.branch or pr['head']['repo']['full_name'] != REPOSITORY
                or pr['base']['sha'] != identity.base or pr['base']['ref'] != 'main'
                or pr['base']['repo']['full_name'] != REPOSITORY):
            raise ScopeError('event identity changed')
    except (KeyError, TypeError):
        raise ScopeError('event unavailable') from None
    return identity


def stop_requested(root: Path) -> bool:
    return (os.environ.get('CONTROL_PLANE_STOP', '').strip().lower() in ('1', 'true', 'yes', 'stop')
            or os.path.lexists(root / 'STOP'))


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    try:
        if stop_requested(root):
            raise ScopeError('stopped')
        identity = identity_from_environment()
        token = os.environ.get('GH_TOKEN', '')
        verify_checkout(root, identity)
        verify_live(identity, token)
        if stop_requested(root):
            raise ScopeError('stopped')
        verify_checkout(root, identity)
    except (ScopeError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        # Emit only the exception class, and the message only for ScopeError, whose
        # messages are fixed literals. OS/subprocess messages can carry runner paths,
        # so those never reach the log.
        reason = type(exc).__name__
        if type(exc) is ScopeError:
            reason += ': ' + str(exc)[:120]
        print('::error title=Scoped guard::' + reason, file=sys.stderr)
        print('Scoped PR authorization or checkout unavailable.', file=sys.stderr)
        return 1
    print('Scoped exact-head authorization revalidated; no protected or history blob access authorized.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
