# FULL INVENTORY — KHATTRI EMPIRE ONE ROOF

Generated from the repository by `scripts/full_inventory.py`. Read-only: no publishing, no network, no secrets.

**240 modules** · **165 LIVE** · **75 BUILT-IDLE** · **0 DESIGNED** · **34 workflows**

| Status | Meaning |
|---|---|
| **LIVE** | a GitHub Actions workflow executes it |
| **BUILT-IDLE** | real code plus a unit test, nothing calls it in production |
| **DESIGNED** | file exists, no workflow, no test |

## CH1 · Unfortunately Human (YouTube) — 35 modules (24 live / 11 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `build_ep01_active_package.py` | Build production revision 4 for the selected EP01 Version B script. | **LIVE** | workflow runs it: `control-plane.yml` |
| 2 | `build_ep01_cues.py` | Build deterministic recording cues from the current approved-for-review EP01 script. | **BUILT-IDLE** | unit-tested in `test_toonbaazi.py`, nothing executes it |
| 3 | `build_ep01_rough_timing_player.py` | Build a browser-playable rough timing board without claiming a rendered animatic. | **LIVE** | workflow runs it: `control-plane.yml` |
| 4 | `ch1_continuity.py` | Local-only CH1 continuity checks. No cloud access, mutation, or publishing. | **BUILT-IDLE** | unit-tested in `test_ch1_ch2_worker.py`, nothing executes it |
| 5 | `ch1_control_gate.py` | Read-only CH1 owner-control readiness gate. | **LIVE** | workflow runs it: `control-plane.yml` |
| 6 | `ch1_ctr_doctor.py` | 3-Hour CTR Auto-Rescue Doctor for CH1 (YouTube) — Stage 1 prep, report-only. | **LIVE** | imported and called by `ch1_stage1_autorun.py` |
| 7 | `ch1_daily_autopilot.py` | CH1 daily autopilot -- the only thing that chains script -> voice -> | **LIVE** | workflow runs it: `ch1-daily-produce.yml`, `ch1-produce-diag.yml` |
| 8 | `ch1_dispatch_continuity_gate.py` | Compare staged copies of both CH1 journals without discovering live paths. | **BUILT-IDLE** | unit-tested in `test_ch1_dispatch_continuity_gate.py`, nothing executes it |
| 9 | `ch1_exif_scrubber.py` | EXIF / Owner-leak scrubber + False-Strike SHA-256 counter-proof — Stage 1. | **LIVE** | imported and called by `ch1_stage1_autorun.py` |
| 10 | `ch1_igfb_prep.py` | IG / FB God-Tier Pre-GO Prep — Stage 1 prep, report-only. | **LIVE** | imported and called by `ch1_stage1_autorun.py` |
| 11 | `ch1_launch_schedule_gate.py` | Fail-closed validator for CH1 live YouTube setup, unlist & schedule config. | **LIVE** | workflow runs it: `control-plane.yml` |
| 12 | `ch1_materialize_owner_state.py` | Materialize the CH1 owner-control state files from GitHub Actions secrets. | **LIVE** | workflow runs it: `ch1-daily-produce.yml`, `ch1-publish-approved.yml` |
| 13 | `ch1_metadata_builder.py` | CH1 metadata builder -- topic + script -> YouTube title/description/tags. | **LIVE** | imported and called by `ch1_daily_autopilot.py` |
| 14 | `ch1_owner_control_handoff.py` | Phone handoff for the one-time CH1 owner-control proof. | **BUILT-IDLE** | unit-tested in `test_ch1_owner_control_handoff.py`, nothing executes it |
| 15 | `ch1_owner_receipt_gate.py` | Validate privacy-minimal CH1 read-only owner-control evidence without OAuth access. | **LIVE** | workflow runs it: `control-plane.yml` |
| 16 | `ch1_pillar_package.py` | 3-Word Idea -> 10x Pillar Package generator — Stage 1 prep, report-only. | **LIVE** | imported and called by `ch1_stage1_autorun.py` |
| 17 | `ch1_policy_result.py` | Strictly ingest or verify privacy-minimal CH1 Policy Diagnostic V1 output. | **LIVE** | workflow runs it: `control-plane.yml` |
| 18 | `ch1_provider_observations.py` | Compare caller-supplied CH1 provider metadata with the local selection pins. | **BUILT-IDLE** | unit-tested in `test_ch1_provider_observations.py`, nothing executes it |
| 19 | `ch1_publish_quota.py` | CH1 YouTube Data API daily-quota guard. | **LIVE** | imported and called by `ch1_daily_autopilot.py` |
| 20 | `ch1_script_writer.py` | CH1 script writer -- turns one topic-bank entry into real narration text. | **LIVE** | imported and called by `ch1_daily_autopilot.py` |
| 21 | `ch1_secrets_dropbox_sync.py` | Push CH1 secret files from a local folder into GitHub Actions secrets. | **BUILT-IDLE** | unit-tested in `test_ch1_secrets_dropbox_sync.py`, nothing executes it |
| 22 | `ch1_session_observer.py` | Session-only observer for the existing read-only CH1 local watcher. | **BUILT-IDLE** | unit-tested in `test_ch1_observer_context.py`, nothing executes it |
| 23 | `ch1_stage1_autorun.py` | CH1 Stage-1 autorun -- runs every --produce cycle automatically, zero gate. | **LIVE** | imported and called by `ch1_daily_autopilot.py` |
| 24 | `ch1_telegram_publish_gate.py` | Per-video Telegram approval gate for CH1 publishing. | **LIVE** | imported and called by `ch1_daily_autopilot.py`, `ch1_youtube_publish.py` |
| 25 | `ch1_telegram_unlist_gate.py` | Telegram 1-Tap Unlist Approval Gate for Underperforming Videos. | **BUILT-IDLE** | unit-tested in `test_ch1_telegram_unlist_gate.py`, nothing executes it |
| 26 | `ch1_v10_package_gate.py` | Verify portable CH1 V10 package safety and deterministic preflight. | **LIVE** | workflow runs it: `control-plane.yml` |
| 27 | `ch1_video_assembler.py` | CH1 video assembler -- studio voice audio + dark-psychology script -> cinematic MP4. | **LIVE** | imported and called by `ch1_daily_autopilot.py`, `empire_premium_grade_gate.py` |
| 28 | `ch1_voiceover.py` | CH1 voiceover synthesis -- narration_text -> studio-mastered mp3. | **LIVE** | imported and called by `ch1_daily_autopilot.py`, `ch1_youtube_publish.py` |
| 29 | `ch1_workflow_status.py` | Read allowlisted CH1 GitHub Actions run metadata without touching CH1 data. | **BUILT-IDLE** | unit-tested in `test_ch1_workflow_status.py`, nothing executes it |
| 30 | `ch1_youtube_consent_handoff.py` | Phone handoff for the one-time CH1 YouTube consent. | **BUILT-IDLE** | unit-tested in `test_ch1_consent_handoff.py`, nothing executes it |
| 31 | `ch1_youtube_oauth_consent.py` | One-time, owner-run helper to get a YouTube upload refresh token -- | **BUILT-IDLE** | unit-tested in `test_ch1_consent_handoff.py`, nothing executes it |
| 32 | `ch1_youtube_publish.py` | The ONLY script in this repository that may call YouTube's upload endpoint. | **LIVE** | imported and called by `ch1_daily_autopilot.py` |
| 33 | `ep01_active_preflight.py` | Fail-closed validation for the active EP01 selected-Version-B package. | **LIVE** | workflow runs it: `control-plane.yml` |
| 34 | `ep01_stage3_preflight.py` | Deterministic internal originality and policy preflight for active EP01. | **LIVE** | workflow runs it: `control-plane.yml` |
| 35 | `ep01_stage_score.py` | Verify EP01 exact-candidate page scores and fail-closed stage state. | **LIVE** | workflow runs it: `control-plane.yml` |

## CH2 · Toonbaazi (YouTube) — 35 modules (27 live / 8 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `build_ch2_prevoice_board.py` | Build the line-wise CH2 blueprint-to-voice-entry truth board. | **LIVE** | workflow runs it: `control-plane.yml` |
| 2 | `ch2_2d_rig_engine.py` | CH2 Toonbaazi 2.5D Keyframe Motion-Comic Fallback Engine (V2, Honest CPU Tier). | **LIVE** | imported and called by `ch2_video_assembler.py` |
| 3 | `ch2_3d_blender_rig.py` | CH2 Toonbaazi Blender 3D & Blender+Cutout Rig Engine (V3). | **LIVE** | imported and called by `ch2_video_assembler.py` |
| 4 | `ch2_asset_provenance_ledger.py` | Automated provenance ledger for assets generated INSIDE this tool's own | **BUILT-IDLE** | unit-tested in `test_ch2_asset_provenance_ledger.py`, nothing executes it |
| 5 | `ch2_automated_animatic_qc.py` | Deterministic CH2 EP01 automated animatic blueprint & timing QC. | **LIVE** | imported and called by `ch2_quality_gate_runner.py` |
| 6 | `ch2_automated_table_read.py` | Automated (non-human) table-read timing QC for a CH2 episode. | **LIVE** | imported and called by `ch2_quality_gate_runner.py` |
| 7 | `ch2_control_gate.py` | Read-only CH2 (Toonbaazi) owner-control / autonomy readiness gate. | **LIVE** | imported and called by `ch2_daily_autopilot.py`, `ch2_youtube_publish.py` |
| 8 | `ch2_daily_autopilot.py` | CH2 (Toonbaazi) autopilot -- chains the pieces of the publish pipeline | **LIVE** | imported and called by `ch2_quality_gate_runner.py`, `ch2_video_assembler.py` |
| 9 | `ch2_master_ingest.py` | Bring the owner's finished CH2 master into the pipeline — the one missing link. | **LIVE** | workflow runs it: `ch2-master-release.yml` |
| 10 | `ch2_metadata_builder.py` | CH2 (Toonbaazi) metadata builder -- episode package -> title/description/tags | **LIVE** | imported and called by `ch2_daily_autopilot.py` |
| 11 | `ch2_neural_animate.py` | CH2 Toonbaazi Neural Face / Lip-Sync Animation Engine (LivePortrait + MuseTalk + RIFE). | **LIVE** | imported and called by `ch2_quality_gate_runner.py` |
| 12 | `ch2_prevoice_board_gate.py` | Verify the line-wise CH2 blueprint-to-voice board without score inflation. | **LIVE** | workflow runs it: `control-plane.yml` |
| 13 | `ch2_publish_authority_gate.py` | Fail-closed CH2 publishing authority check for this local gate only. | **BUILT-IDLE** | unit-tested in `test_ch2_publish_authority_gate.py`, nothing executes it |
| 14 | `ch2_quality_gate_runner.py` | Self-healing CH2 fresh-episode renderer + strict pre-Telegram quality gate. | **LIVE** | workflow runs it: `ch2-daily-produce.yml` |
| 15 | `ch2_render_technical_qc.py` | Deterministic CH2 render technical QC. | **LIVE** | workflow runs it: `ch3-daily-produce.yml`, `instagram-daily-produce.yml` |
| 16 | `ch2_review_board.py` | Read-only CH2 review board: counts and pending checks from the episode review file. | **BUILT-IDLE** | unit-tested in `test_ch2_review_board.py`, nothing executes it |
| 17 | `ch2_shorts_extractor.py` | CH2 Toonbaazi Vertical 9:16 Shorts Extractor & Canon Lock Validator. | **BUILT-IDLE** | unit-tested in `test_ch2_shorts_extractor.py`, nothing executes it |
| 18 | `ch2_telegram_clip_gate.py` | One-time CH2 sample-clip Telegram approval gate -> permanent autonomy switch. | **LIVE** | imported and called by `ch2_control_gate.py`, `ch2_daily_autopilot.py` |
| 19 | `ch2_telegram_publish_gate.py` | CH2 per-episode publish-approval record, for episodes AFTER the one-time | **LIVE** | imported and called by `ch2_daily_autopilot.py`, `ch2_youtube_publish.py` |
| 20 | `ch2_upload_scheduler.py` | Deterministic best-time-to-upload scheduler for CH2 (Toonbaazi). | **LIVE** | imported and called by `ch2_daily_autopilot.py` |
| 21 | `ch2_video_assembler.py` | CH2 Toonbaazi cinema motion-comic & animatic MP4 assembler (V5). | **LIVE** | imported and called by `ch2_3d_blender_rig.py`, `ch2_neural_animate.py` |
| 22 | `ch2_youtube_publish.py` | The ONLY script in this repository that may call YouTube's upload endpoint | **LIVE** | imported and called by `ch2_daily_autopilot.py` |
| 23 | `season1_upgrade_lock.py` | Verify Season 1 remains active, EP01-first and honest about unknowable performance. | **LIVE** | workflow runs it: `control-plane.yml` |
| 24 | `season2_treatment_lock.py` | Verify the non-canon Season 2 treatment lab stays original, balanced and fail-closed. | **LIVE** | workflow runs it: `control-plane.yml` |
| 25 | `season_evolution_lock.py` | Verify EP01 registry truth and fail-closed future-season evolution rules. | **LIVE** | workflow runs it: `control-plane.yml` |
| 26 | `series_blueprint_score.py` | Verify the scoped Toonbaazi blueprint ambition score. | **LIVE** | workflow runs it: `control-plane.yml` |
| 27 | `toonbaazi_backtest.py` | — | **BUILT-IDLE** | unit-tested in `test_toonbaazi_backtest.py`, nothing executes it |
| 28 | `toonbaazi_battle.py` | Run an evidence-honest 100-200 option structural battle for one episode. | **BUILT-IDLE** | unit-tested in `test_toonbaazi_battle.py`, nothing executes it |
| 29 | `toonbaazi_channel_lock.py` | Verify the Toonbaazi identity and protected-cloud-folder lock. | **LIVE** | workflow runs it: `control-plane.yml` |
| 30 | `toonbaazi_sources.py` | Offline, immutable import/verification for owner-exported Drive canon files. | **BUILT-IDLE** | unit-tested in `test_toonbaazi.py`, nothing executes it |
| 31 | `toonbaazi_truth.py` | Fast, read-only verifier for Toonbaazi's single repository truth index. | **LIVE** | workflow runs it: `control-plane.yml` |
| 32 | `toonbaazi_validate.py` | Validate versioned Toonbaazi canon and production inventory without network access. | **BUILT-IDLE** | unit-tested in `test_toonbaazi_validate.py`, nothing executes it |
| 33 | `viseme_timing_engine.py` | Audio -> mouth-shape (viseme) timing engine. A CPU-only, no-API-key, | **LIVE** | imported and called by `ch2_neural_animate.py`, `ch2_video_assembler.py` |
| 34 | `voice_audition_registry_gate.py` | Verify owner-gated voice audition preservation and rejected-ID boundaries. | **LIVE** | workflow runs it: `control-plane.yml` |
| 35 | `voice_system_gate.py` | Verify Toonbaazi voice research and reproducible casting boundaries. | **LIVE** | workflow runs it: `control-plane.yml` |

## CH3 · DeepTrace / Research Desk — 10 modules (7 live / 3 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `ch3_asset_render_engine.py` | CH3's real, end-to-end asset render engine: script draft -> playable MP4. | **LIVE** | workflow runs it: `ch3-daily-produce.yml` |
| 2 | `ch3_decision_engine.py` | CH3 decision engine — turns the already-decided content direction into a | **BUILT-IDLE** | unit-tested in `test_ch3_asset_render_integration.py`, nothing executes it |
| 3 | `ch3_fact_check_gate.py` | CH3 source-evidence and citation-coverage gate (not a truth oracle). | **LIVE** | imported and called by `ch3_live_feed.py`, `ch3_youtube_publish.py` |
| 4 | `ch3_independent_review_handoff.py` | Prepare a claim-to-source packet for an independent CH3 fact reviewer. | **BUILT-IDLE** | unit-tested in `test_ch3_independent_review_handoff.py`, nothing executes it |
| 5 | `ch3_live_feed.py` | CH3 (DeepTrace) live primary-source RSS/API fetcher & daily Short draft builder. | **LIVE** | workflow runs it: `ch3-daily-produce.yml` |
| 6 | `ch3_publish_authority_gate.py` | Read-only guard that keeps CH3 publishing disabled until real setup exists. | **LIVE** | workflow runs it: `ch3-daily-produce.yml` |
| 7 | `ch3_quality_gate.py` | CH3 automated quality gate — rejects low-quality/desi-cheap drafts before | **LIVE** | imported and called by `ch3_live_feed.py`, `ch3_youtube_publish.py` |
| 8 | `ch3_readiness_gate.py` | CH3 readiness gate — independent, evidence-only score out of 100. | **LIVE** | workflow runs it: `ch3-daily-produce.yml` |
| 9 | `ch3_trend_research.py` | CH3 trend-research engine — ranks whatever real trend signal exists. | **BUILT-IDLE** | unit-tested in `test_ch3_live_feed_and_publish.py`, nothing executes it |
| 10 | `ch3_youtube_publish.py` | Fail-closed YouTube Shorts publisher for CH3 (Research Desk). | **LIVE** | workflow runs it: `ch3-daily-produce.yml` |

## Instagram + Facebook (Meta) — 13 modules (12 live / 1 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `facebook_asset_render_engine.py` | Render a CH2 clip into a distinct Facebook-native vertical variant. | **LIVE** | workflow runs it: `facebook-daily-produce.yml` |
| 2 | `facebook_content_pipeline.py` | Facebook content pipeline — turns the already-decided cross-post strategy | **BUILT-IDLE** | unit-tested in `test_facebook_content_pipeline.py`, nothing executes it |
| 3 | `facebook_crosspost_engine.py` | Read-only verifier for Facebook's separately released CH2 source assets. | **LIVE** | workflow runs it: `facebook-daily-produce.yml` |
| 4 | `facebook_graph_publish.py` | Fail-closed Meta Facebook Page Graph API Video/Reels publisher. | **LIVE** | workflow runs it: `facebook-daily-produce.yml` |
| 5 | `facebook_posting_automation.py` | Fail-closed local queue for Facebook-native variants. | **LIVE** | workflow runs it: `facebook-daily-produce.yml` |
| 6 | `facebook_quality_gate.py` | Facebook automated quality gate — rejects low-quality or non-compliant | **LIVE** | imported and called by `empire_premium_grade_gate.py`, `facebook_asset_render_engine.py` |
| 7 | `facebook_readiness_gate.py` | Facebook readiness gate — independent, evidence-only score out of 100. | **LIVE** | workflow runs it: `facebook-daily-produce.yml` |
| 8 | `instagram_asset_render_engine.py` | Instagram's real, end-to-end asset render engine: draft -> playable MP4. | **LIVE** | workflow runs it: `instagram-daily-produce.yml` |
| 9 | `instagram_content_pipeline.py` | Instagram content pipeline — turns the already-decided persona strategy | **LIVE** | workflow runs it: `instagram-daily-produce.yml` |
| 10 | `instagram_graph_publish.py` | Fail-closed Meta Instagram Graph API Reels publisher (RULE 15 Air-Gapped). | **LIVE** | workflow runs it: `instagram-daily-produce.yml` |
| 11 | `instagram_posting_automation.py` | Instagram posting-automation engine — queues QC-passed drafts locally; | **LIVE** | workflow runs it: `instagram-daily-produce.yml` |
| 12 | `instagram_quality_gate.py` | Instagram automated quality gate — rejects low-quality or non-compliant | **LIVE** | imported and called by `empire_premium_grade_gate.py`, `instagram_graph_publish.py` |
| 13 | `instagram_readiness_gate.py` | Instagram readiness gate — independent, evidence-only score out of 100. | **LIVE** | workflow runs it: `instagram-daily-produce.yml` |

## Empire-wide orchestration + One Roof — 38 modules (29 live / 9 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `control_plane_coverage_gate.py` | Meta-audit the scheduled workflow and bounded verifier queue. | **LIVE** | workflow runs it: `control-plane.yml` |
| 2 | `empire_10x_quality_audit.py` | 10X Theme-Matched Quality Auditor across CH1, CH2, CH3, Instagram, and Facebook. | **BUILT-IDLE** | unit-tested in `test_empire_10x_quality_audit.py`, nothing executes it |
| 3 | `empire_24x7_watchdog.py` | Khattri Empire 24/7 Auto-Heal Watchdog & Sci-Fi Sovereign HUD Notifier. | **LIVE** | workflow runs it: `brain-chain-proof.yml`, `empire-24x7-watchdog.yml` |
| 4 | `empire_ai_brain_proof.py` | Ask the AI chain one real question and record who actually answered. | **LIVE** | workflow runs it: `empire-ai-brain-proof.yml` |
| 5 | `empire_analytics_sync.py` | Read-only Multi-Channel Performance Collector & Self-Improvement Bridge. | **BUILT-IDLE** | unit-tested in `test_empire_analytics_sync.py`, nothing executes it |
| 6 | `empire_auto_advance_engine.py` | All-5-Channel Overall Improvement & Auto-Advance Orchestrator. | **BUILT-IDLE** | unit-tested in `test_empire_auto_advance_engine.py`, nothing executes it |
| 7 | `empire_auto_fix.py` | Auto-fix the failures that are safe to fix without a human. | **LIVE** | workflow runs it: `empire-auto-ops.yml` |
| 8 | `empire_auto_merge.py` | Auto-merge a green, scoped, owner-branch pull request. | **LIVE** | workflow runs it: `empire-auto-ops.yml` |
| 9 | `empire_auto_updater.py` | Khattri Empire 24/7 Autonomous Auto-Clean + Auto-Test + Auto-Audit + Auto-Update Engine. | **LIVE** | workflow runs it: `empire-auto-update.yml` |
| 10 | `empire_clone_to_hf.py` | Lifetime clone job — copy the things that cannot be regenerated into a | **LIVE** | workflow runs it: `empire-lifetime-clone.yml` |
| 11 | `empire_env_attest.py` | Record which required secrets exist in the runtime environment. | **LIVE** | workflow runs it: `empire-env-attest.yml` |
| 12 | `empire_event_notifier.py` | Dual-Channel Instant Empire Event Notifier (Telegram + Gmail). | **LIVE** | workflow runs it: `ch1-daily-produce.yml`, `ch3-daily-produce.yml` |
| 13 | `empire_free_gpu_bridge.py` | Unified Free GPU Auto-Wire Bridge (All 5 Channels). | **LIVE** | workflow runs it: `ch3-daily-produce.yml`, `instagram-daily-produce.yml` |
| 14 | `empire_full_sync_audit.py` | Strict Fail-Closed Full Tight-Sync Auditor across ALL 5 Channels. | **BUILT-IDLE** | unit-tested in `test_empire_full_sync_audit.py`, nothing executes it |
| 15 | `empire_growth_self_repair_loop.py` | Khattri Empire 5-Channel Growth/Retention QC + Auto-Repair & Trash-Purge Loop. | **BUILT-IDLE** | unit-tested in `test_empire_growth_self_repair_loop.py`, nothing executes it |
| 16 | `empire_premium_grade_gate.py` | Premium Grade Gate -- the LAST auto quality step before any channel video | **LIVE** | imported and called by `ch1_daily_autopilot.py`, `ch2_daily_autopilot.py` |
| 17 | `empire_studio_assets.py` | Unified Studio Visuals, Local Neural Voice (Kokoro-ONNX + Edge-TTS) & Viral Captions. | **LIVE** | imported and called by `ch1_video_assembler.py`, `ch1_voiceover.py` |
| 18 | `empire_supermax_gpu_team.py` | Supermax Fast GPU Render & Publish-Progression Team Pod (All 5 Channels). | **BUILT-IDLE** | unit-tested in `test_empire_supermax_gpu_team.py`, nothing executes it |
| 19 | `empire_token_lifecycle.py` | 24/7 Lifetime Token Auto-Renewal & Multi-Platform Health Heartbeat. | **LIVE** | workflow runs it: `empire-token-lifecycle.yml` |
| 20 | `main_scoped_audit.py` | Fail-closed verifier for the shallow, sparse ``scoped_main`` push audit lane. | **LIVE** | workflow runs it: `control-plane.yml` |
| 21 | `next_episode_autopilot.py` | Verify the evidence-gated Toonbaazi next-episode pipeline. | **LIVE** | workflow runs it: `control-plane.yml` |
| 22 | `one_roof_cloud_sync.py` | Push a finished render to Dropbox and/or Google Drive from a runner. | **LIVE** | workflow runs it: `one-roof-drive-sync.yml`, `one-roof-dropbox-sync.yml` |
| 23 | `one_roof_github_summary.py` | Render a sanitized GitHub Actions summary from the local One Roof audit. | **LIVE** | workflow runs it: `non-ch1-channel-kit-operations.yml` |
| 24 | `one_roof_gmail_notifier.py` | One Roof Gmail Daily Digest & Critical Alert Notifier (fail-closed, zero-spam). | **LIVE** | imported and called by `empire_24x7_watchdog.py` |
| 25 | `one_roof_keepalive.py` | Probe the One Roof container and record exactly what answered. | **LIVE** | workflow runs it: `one-roof-cloud-keepalive.yml` |
| 26 | `one_roof_lane_status.py` | One Roof lane status: a read-only roll-up of lane-local checks and fixed markers. | **LIVE** | workflow runs it: `non-ch1-channel-kit-operations.yml` |
| 27 | `one_roof_live_snapshot.py` | Write the single owner-facing truth file from the live One Roof probe. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 28 | `one_roof_publish_outbox.py` | Local durable outbox/idempotency ledger for One Roof publisher intents. | **LIVE** | imported and called by `ch3_youtube_publish.py`, `facebook_graph_publish.py` |
| 29 | `one_roof_safe_paths.py` | Repository-boundary checks for One Roof report destinations. | **BUILT-IDLE** | unit-tested in `test_one_roof_ch1_isolation.py`, nothing executes it |
| 30 | `production_scoreboard.py` | Generate ONE owner-facing production scoreboard. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 31 | `sovereign_empire_vault_audit.py` | Master Zero-Friction Sovereign Empire Vault Audit. | **BUILT-IDLE** | unit-tested in `test_sovereign_empire_vault_audit.py`, nothing executes it |
| 32 | `sovereign_treasury_ledger.py` | 100-Layer Sovereign Treasury Vault Verifier & Hash-Chained Hisaab-Kitaab Ledger. | **LIVE** | workflow runs it: `brain-chain-proof.yml` |
| 33 | `strict_line_progression_gate.py` | Lock active execution to CH1, preserve downstream work, laptop ordering and CH2 voice state. | **LIVE** | workflow runs it: `control-plane.yml` |
| 34 | `supreme_v1_system_audit.py` | Read-only inventory of the KHATTRI SUPREME V1 target and repo evidence. | **LIVE** | workflow runs it: `non-ch1-channel-kit-operations.yml` |
| 35 | `team_scorecard.py` | Generate an evidence-only Toonbaazi team accountability report. | **LIVE** | workflow runs it: `control-plane.yml` |
| 36 | `trinetra_sovereign_mesh_gate.py` | Verify the future TRINETRA architecture remains non-deployed and fail-closed. | **BUILT-IDLE** | unit-tested in `test_trinetra_sovereign_mesh_gate.py`, nothing executes it |
| 37 | `ultimate_status.py` | Generate the ULTIMATE EXTREME GOD-TIER zero-to-current control report. | **LIVE** | workflow runs it: `control-plane.yml` |
| 38 | `ultimate_workboard_gate.py` | Verify parent workboard score arithmetic, continuity and fail-closed boundaries. | **LIVE** | workflow runs it: `control-plane.yml` |

## Analytics + self-improvement — 4 modules (1 live / 3 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `analytics_import.py` | Import an explicitly selected YouTube Analytics CSV without network access. | **BUILT-IDLE** | unit-tested in `test_analytics_import.py`, nothing executes it |
| 2 | `autocut.py` | Conservatively tighten a video with auto-editor. | **BUILT-IDLE** | unit-tested in `test_autocut.py`, nothing executes it |
| 3 | `vertical_text_video.py` | Render a local, silent, text-only 9:16 preview from supplied scene copy. | **BUILT-IDLE** | unit-tested in `test_vertical_text_video.py`, nothing executes it |
| 4 | `video_performance_self_improver.py` | Video Performance Self-Improvement Grader & Underperformer Unlist-Staging Gate. | **LIVE** | workflow runs it: `brain-chain-proof.yml` |

## Backend · safety, owner control, gates, evidence — 105 modules (65 live / 40 idle / 0 designed)

| # | Module | What it does | Status | Proof |
|---|---|---|---|---|
| 1 | `adhura_audit.py` | Find what is incomplete in what ALREADY EXISTS. | **BUILT-IDLE** | unit-tested in `test_adhura_audit.py`, nothing executes it |
| 2 | `agent_authority_gate.py` | Fail if any agent has been given a right the empire forbids it. | **LIVE** | workflow runs it: `empire-auto-ops.yml` |
| 3 | `agent_guard.py` | Exact allowlist guard for current and retired agent families. | **LIVE** | workflow runs it: `control-plane.yml` |
| 4 | `agent_hiring_board.py` | Strict Fail-Closed Agent Vetting & Workload-Driven Hiring Board. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 5 | `animatic_preflight.py` | Validate the EP01 animatic blueprint and build its rights-honest asset manifest. | **LIVE** | workflow runs it: `control-plane.yml` |
| 6 | `animatic_qc_review_gate.py` | Validate rendered, human-observed exact-candidate animatic QC evidence. | **LIVE** | workflow runs it: `control-plane.yml` |
| 7 | `archive_provenance_gate.py` | Check a historical archive receipt without accessing Drive or asserting a restore. | **LIVE** | workflow runs it: `control-plane.yml` |
| 8 | `autonomous_unlist_quorum.py` | 200-Team Unlist-vs-Keep quorum evaluator — dry-run only. | **BUILT-IDLE** | unit-tested in `test_autonomous_unlist_quorum.py`, nothing executes it |
| 9 | `autonomy_control_gate.py` | Verify adopted autonomy controls and evidence-based deferrals fail closed. | **LIVE** | workflow runs it: `control-plane.yml` |
| 10 | `brain_chain_proof.py` | Prove the 4-hop brain chain from a live runner, and print a 3-line table. | **LIVE** | workflow runs it: `brain-chain-proof.yml` |
| 11 | `build_active_animatic_review.py` | Build the active Selected-Version-B no-asset EP01 review surface. | **LIVE** | workflow runs it: `control-plane.yml` |
| 12 | `build_active_table_read.py` | Build a consent-gated table-read packet for active Selected Version B. | **LIVE** | workflow runs it: `control-plane.yml` |
| 13 | `build_animatic_retention_packet.py` | Build an exact-input, fail-closed EP01 animatic retention review packet. | **LIVE** | workflow runs it: `control-plane.yml` |
| 14 | `build_animatic_review.py` | Build a self-contained, no-asset EP01 animatic review surface. | **LIVE** | workflow runs it: `control-plane.yml` |
| 15 | `build_asset_board.py` | Build a deterministic EP01 asset-production board from the shot blueprint. | **LIVE** | workflow runs it: `control-plane.yml` |
| 16 | `build_dialogue_timing.py` | Build deterministic scratch timing for every EP01 dialogue cue. | **LIVE** | workflow runs it: `control-plane.yml` |
| 17 | `build_master_workboard.py` | Build one line-wise, evidence-scoped Toonbaazi project/team/backend workboard. | **LIVE** | workflow runs it: `control-plane.yml` |
| 18 | `build_owner_control_pages.py` | Build read-only owner control pages from repository truth. | **LIVE** | workflow runs it: `control-plane.yml` |
| 19 | `build_rights_intake_board.py` | Build exact-candidate rights-intake routing without manufacturing clearance. | **BUILT-IDLE** | unit-tested in `test_build_rights_intake_board.py`, nothing executes it |
| 20 | `build_scratch_subtitles.py` | Build review-only Hinglish subtitles from deterministic scratch dialogue timing. | **LIVE** | workflow runs it: `control-plane.yml` |
| 21 | `build_ultimate_workboard.py` | Build the parent-project workboard across CH1, CH2, backend and recovery. | **LIVE** | workflow runs it: `control-plane.yml` |
| 22 | `canon_continuity_gate.py` | Validate the canonical continuity index against existing authority, without activating work. | **LIVE** | workflow runs it: `control-plane.yml` |
| 23 | `channel_kit_lane_gate.py` | Read-only lane gate for one non-CH1 channel kit (Facebook, CH2, CH3, Instagram). | **BUILT-IDLE** | unit-tested in `test_channel_kit_lane_gate.py`, nothing executes it |
| 24 | `channel_kit_operations_gate.py` | Read-only operations gate for the non-CH1 channel kits. | **BUILT-IDLE** | unit-tested in `test_channel_kit_operations_gate.py`, nothing executes it |
| 25 | `ci_artifact_secret_gate.py` | Scan exact job-controlled status inputs; never print candidate material. | **LIVE** | workflow runs it: `control-plane.yml` |
| 26 | `ci_billing_recovery_watch.py` | Read-only observation of historical billing-blocked pull_request CI for PR184. | **BUILT-IDLE** | unit-tested in `test_ci_billing_recovery_watch.py`, nothing executes it |
| 27 | `ci_digest_evidence.py` | Independent, bounded derivations for exact job-controlled agent-report digests. | **LIVE** | imported and called by `ci_artifact_secret_gate.py` |
| 28 | `cinematic_scene_engine.py` | Shared cinematic scene layer -- real camera motion over real stills. | **LIVE** | imported and called by `ch3_asset_render_engine.py` |
| 29 | `content_safety_checks.py` | Pure, channel-neutral text checks shared by the content quality gates. | **BUILT-IDLE** | unit-tested in `test_content_safety_checks.py`, nothing executes it |
| 30 | `creative_lineage_preflight.py` | Validate score scopes, lineage totals and active-candidate honesty. | **LIVE** | workflow runs it: `control-plane.yml` |
| 31 | `design_brief_preflight.py` | Validate EP01 P0 design briefs against the derived production board. | **LIVE** | workflow runs it: `control-plane.yml` |
| 32 | `disaster_recovery_drill.py` | Owner-gated Disaster-Recovery (DR) plan validator and isolated synthetic drill. | **LIVE** | workflow runs it: `control-plane.yml` |
| 33 | `disaster_recovery_gate.py` | Validate the owner-gated isolated disaster-recovery rehearsal plan. | **LIVE** | workflow runs it: `control-plane.yml` |
| 34 | `evidence_readiness.py` | Validate active EP01 evidence packets without turning preparation into approval. | **LIVE** | workflow runs it: `control-plane.yml` |
| 35 | `exact_head_control_review.py` | Fail-closed consistency review of candidate source and control metadata. | **BUILT-IDLE** | unit-tested in `test_exact_head_control_review.py`, nothing executes it |
| 36 | `free_llm_adapter.py` | Free LLM adapters — the door, not the receipt. | **LIVE** | imported and called by `brain_chain_proof.py`, `ch1_script_writer.py` |
| 37 | `free_local_preflight.py` | Run curated offline-safe tests and one local, publish-locked worker cycle. | **BUILT-IDLE** | unit-tested in `test_free_local_preflight.py`, nothing executes it |
| 38 | `free_tool_fallback_chains.py` | Free-tool fallback chains — declared, probed, proven. No invention. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 39 | `full_inventory.py` | Full inventory: every module, every workflow, and an honest status per row. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 40 | `git_persist_state.py` | Conflict-safe cross-run state persistence with JSON union merging. | **LIVE** | workflow runs it: `ch1-daily-produce.yml`, `ch1-produce-diag.yml` |
| 41 | `git_transport_preflight.py` | Bounded protocol-v2 capability preflight; never fetch Git objects. | **BUILT-IDLE** | unit-tested in `test_git_transport_preflight.py`, nothing executes it |
| 42 | `heartbeat_watchdog.py` | Legacy read-only heartbeat observation; not V1 KeepAlive authority. | **BUILT-IDLE** | unit-tested in `test_heartbeat_watchdog.py`, nothing executes it |
| 43 | `hf_storage_adapter.py` | Hugging Face Hub storage adapter — the free lifetime storage hop. | **BUILT-IDLE** | unit-tested in `test_hf_storage_adapter.py`, nothing executes it |
| 44 | `hygiene_gate.py` | Fail-closed repository retention gate. | **LIVE** | workflow runs it: `control-plane.yml` |
| 45 | `laptop_bridge_contract_gate.py` | Fail closed on laptop-bridge backdoor, secret, persistence, and deletion drift. | **BUILT-IDLE** | unit-tested in `test_guardian_fixture_runner.py`, nothing executes it |
| 46 | `laptop_secret_candidates.py` | HELD prototype for owner-local filename inventory; not a laptop connection. | **BUILT-IDLE** | unit-tested in `test_agent_guard.py`, nothing executes it |
| 47 | `laptop_wipe_readiness_gate.py` | Evaluate wipe prerequisites without implementing any wipe operation. | **BUILT-IDLE** | unit-tested in `test_guardian_fixture_runner.py`, nothing executes it |
| 48 | `legacy_package_verifier.py` | Bounded reconstruction for synthetic legacy-package fixtures. | **BUILT-IDLE** | unit-tested in `test_ch1_policy_diagnostic.py`, nothing executes it |
| 49 | `locked_work_ledger.py` | Verify permanent locked-work recall and pending-chain integrity. | **LIVE** | workflow runs it: `control-plane.yml` |
| 50 | `master_control_panel_gate.py` | Read-only integrity gate for the KHATTRI SUPREME V1 One Roof panel. | **BUILT-IDLE** | unit-tested in `test_master_control_panel_gate.py`, nothing executes it |
| 51 | `nonarchive_verification.py` | Bounded, verification-only support for selected historical non-archive builders. | **BUILT-IDLE** | unit-tested in `test_nonarchive_verification.py`, nothing executes it |
| 52 | `originality_review_gate.py` | Validate independent exact-candidate originality evidence without self-review. | **LIVE** | workflow runs it: `control-plane.yml` |
| 53 | `overall_ceiling.py` | What is the highest overall score reachable WITHOUT owner action? | **BUILT-IDLE** | unit-tested in `test_overall_ceiling.py`, nothing executes it |
| 54 | `overall_empire_score.py` | ONE overall number for the empire, with every cell of the grid visible. | **BUILT-IDLE** | unit-tested in `test_ch1_workflow_status.py`, nothing executes it |
| 55 | `owner_control_center.py` | Read-only owner-facing view of existing gates; never performs external actions. | **LIVE** | workflow runs it: `control-plane.yml` |
| 56 | `owner_doctor.py` | Read-only watchdog and auto-doctor for the owner control plane. | **LIVE** | workflow runs it: `control-plane.yml` |
| 57 | `owner_intervention_gate.py` | Enforce the no-manual-routine-work, approval-only owner boundary. | **BUILT-IDLE** | unit-tested in `test_owner_intervention_gate.py`, nothing executes it |
| 58 | `owner_memory_lock.py` | Verify the persistent owner operating-memory and dangerous-action lock. | **LIVE** | workflow runs it: `control-plane.yml` |
| 59 | `owner_priority_loyalty_gate.py` | Fail-Closed Owner KHATTRI Priority & Loyalty Enforcement Gate. | **BUILT-IDLE** | unit-tested in `test_owner_priority_loyalty_gate.py`, nothing executes it |
| 60 | `owner_status.py` | Build one privacy-minimal, read-only owner status report. | **LIVE** | workflow runs it: `control-plane.yml` |
| 61 | `owner_validation_authorization.py` | Verify the owner's detached PR authorization and bind it to a checkout. | **LIVE** | workflow runs it: `control-plane.yml` |
| 62 | `owner_voice_theme_heal.py` | Owner-approval-gated voice-lock verification and bounded repair primitive. | **LIVE** | imported and called by `ch1_daily_autopilot.py`, `ch1_voiceover.py` |
| 63 | `packaging_preflight.py` | Validate the EP01 title/thumbnail page tournament without inventing audience results. | **LIVE** | workflow runs it: `control-plane.yml` |
| 64 | `pillar_approval_nonce_store.py` | Small local, fail-closed replay store for non-CH1 owner approvals. | **BUILT-IDLE** | unit-tested in `test_pillar_approval_nonce_store.py`, nothing executes it |
| 65 | `pillar_control_plane_report.py` | Build a sanitized, read-only six-pillar GitHub Actions run report. | **LIVE** | workflow runs it: `non-ch1-channel-kit-operations.yml` |
| 66 | `pillar_owner_approval.py` | Fail-closed Ed25519 verifier for one-artifact, non-CH1 owner approvals. | **BUILT-IDLE** | unit-tested in `test_master_control_panel_gate.py`, nothing executes it |
| 67 | `pillar_owner_approval_cli.py` | Prepare, assemble, or verify one offline Ed25519 non-CH1 approval. | **BUILT-IDLE** | unit-tested in `test_pillar_owner_approval.py`, nothing executes it |
| 68 | `pillar_security_contract_gate.py` | Read-only validation of non-CH1 security provisioning boundaries. | **LIVE** | workflow runs it: `non-ch1-channel-kit-operations.yml` |
| 69 | `platform_policy_review_gate.py` | Validate dated official platform-policy evidence for the exact EP01 candidate. | **LIVE** | workflow runs it: `control-plane.yml` |
| 70 | `pr_change_metadata.py` | Verify exact-PR changed-path metadata without reading repository history. | **BUILT-IDLE** | unit-tested in `test_ci_checkout_scope.py`, nothing executes it |
| 71 | `pre_ch2_line_gate.py` | Verify every safe pre-CH2 process is complete without inflating readiness evidence. | **BUILT-IDLE** | unit-tested in `test_pre_ch2_line_gate.py`, nothing executes it |
| 72 | `pre_voice_readiness.py` | Verify exact-candidate preparation before any scratch voice test. | **LIVE** | workflow runs it: `control-plane.yml` |
| 73 | `presentation_confusion_scan.py` | Fail closed on active-surface naming, lock-screen and presentation drift. | **LIVE** | workflow runs it: `control-plane.yml` |
| 74 | `production_gate.py` | Validate privacy-minimal EP01 production receipts without manufacturing evidence. | **LIVE** | workflow runs it: `control-plane.yml` |
| 75 | `protected_checkout_scope.py` | Current-tree metadata preflight; this does not authorize a checkout. | **BUILT-IDLE** | unit-tested in `test_ci_checkout_scope.py`, nothing executes it |
| 76 | `qwen_local_brain.py` | Verify the 4th brain's weights exist before anyone claims they do. | **LIVE** | workflow runs it: `brain-chain-proof.yml` |
| 77 | `recovery_delta_gate.py` | Measure the committed backup-to-HEAD delta without disclosing its contents. | **LIVE** | workflow runs it: `control-plane.yml` |
| 78 | `release_gate.py` | Fail-closed legacy release gate. It never uploads anything. | **BUILT-IDLE** | unit-tested in `test_ch2_master_ingest.py`, nothing executes it |
| 79 | `render_owner_voice_theme_preview.py` | Render deterministic, offline side-by-side owner-review frames. | **BUILT-IDLE** | unit-tested in `test_owner_voice_theme_preference_proposal.py`, nothing executes it |
| 80 | `resume_brief.py` | One page the owner and every new agent reads first. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 81 | `resume_ledger_gate.py` | Validate a bounded non-secret, append-only historical checkpoint ledger. | **LIVE** | workflow runs it: `control-plane.yml` |
| 82 | `reviewed_checkout.py` | Verify only reviewed, exact-HEAD source in a sparse disposable checkout. | **BUILT-IDLE** | unit-tested in `test_git_transport_preflight.py`, nothing executes it |
| 83 | `rights_clearance_gate.py` | Fail-closed exact-asset rights clearance gate for active EP01. | **LIVE** | workflow runs it: `control-plane.yml` |
| 84 | `rights_intake_board_gate.py` | Verify rights-intake routing while preserving all missing-evidence nulls. | **LIVE** | workflow runs it: `control-plane.yml` |
| 85 | `run_bounded_tests.py` | Run the reviewed unit suite with a bounded external log and deadline. | **LIVE** | workflow runs it: `control-plane.yml` |
| 86 | `safe_improvement_runner.py` | Run the bounded allowlisted safe improvement queue sequentially. | **LIVE** | workflow runs it: `control-plane.yml` |
| 87 | `scoped_pr_validation.py` | Revalidate the owner-authorized, non-protected PR test checkout. | **LIVE** | workflow runs it: `control-plane.yml` |
| 88 | `secret_review_context.py` | Add narrow, non-suppressing context to a secret-scanner candidate. | **BUILT-IDLE** | unit-tested in `test_secret_review_context.py`, nothing executes it |
| 89 | `secret_review_scope.py` | Fail-closed path authorization primitives for *explicitly scoped* secret review. | **BUILT-IDLE** | unit-tested in `test_secret_review_scope.py`, nothing executes it |
| 90 | `snapshot_budget_gate.py` | Estimate cumulative workspace patch size without reading contents or deleting files. | **LIVE** | workflow runs it: `control-plane.yml` |
| 91 | `status_proof_manifest.py` | Build a deterministic SHA-256 manifest for bounded CI status inputs. | **LIVE** | workflow runs it: `control-plane.yml` |
| 92 | `storage_hygiene_gate.py` | Detect exact reproducible cache residue without deleting protected data. | **LIVE** | workflow runs it: `control-plane.yml` |
| 93 | `table_read_review_gate.py` | Validate consented, recorded and human-listened exact-candidate table-read evidence. | **LIVE** | workflow runs it: `control-plane.yml` |
| 94 | `telegram_render_dedup.py` | Fail-closed Telegram render deduplication & base-asset reuse guard. | **LIVE** | workflow runs it: `ch3-daily-produce.yml`, `instagram-daily-produce.yml` |
| 95 | `test_guardian_fixtures.py` | Run a fixed safety regression selection in a disposable source fixture. | **BUILT-IDLE** | unit-tested in `test_fixture_runners.py`, nothing executes it |
| 96 | `test_personal_vault_fixtures.py` | Run selected personal-vault tests on explicit disposable synthetic inputs. | **BUILT-IDLE** | unit-tested in `test_fixture_runners.py`, nothing executes it |
| 97 | `unattended_safety_gate.py` | Fail closed if scheduled automation gains unattended mutation capability. | **LIVE** | workflow runs it: `control-plane.yml` |
| 98 | `v1_delete_audit.py` | V1 Master §17: classify supplied metadata; never open, move or delete an item. | **BUILT-IDLE** | unit-tested in `test_scoped_pr_validation.py`, nothing executes it |
| 99 | `v1_release_evidence.py` | Eight release-evidence checkpoints; not a publisher, runner or health probe. | **BUILT-IDLE** | unit-tested in `test_dashboard_ch1_quickstart.py`, nothing executes it |
| 100 | `v1_vision_prep.py` | Read-only bounded V1 vision projection, never a runtime or approval gate. | **BUILT-IDLE** | unit-tested in `test_v1_release_evidence.py`, nothing executes it |
| 101 | `validate_project.py` | Bounded validation definitions with a fail-closed checkout guard. | **BUILT-IDLE** | unit-tested in `test_ci_checkout_scope.py`, nothing executes it |
| 102 | `vault_control.py` | Owner-only local secret-vault control. Secret values are never printed. | **BUILT-IDLE** | unit-tested in `test_secret_vault.py`, nothing executes it |
| 103 | `viral_caption_seo_framework.py` | Deterministic, channel-bound caption and SEO packaging. | **LIVE** | imported and called by `ch3_live_feed.py`, `facebook_asset_render_engine.py` |
| 104 | `workflow_heartbeat.py` | How much of the empire really runs without the owner, measured honestly. | **LIVE** | workflow runs it: `one-roof-live-snapshot.yml` |
| 105 | `youtube_unlist_executor.py` | Fail-closed, single-video YouTube unlisting for the two authorized IDs. | **LIVE** | workflow runs it: `unlist-approval.yml` |

## Workflows — 23 files, all wired to real code

| Workflow | Runs | Executes |
|---|---|---|
| `brain-chain-proof.yml` | `43 5 * * *` | `brain_chain_proof.py`, `empire_24x7_watchdog.py`, `qwen_local_brain.py`, `sovereign_treasury_ledger.py` +1 more |
| `ch1-channel-id-lookup.yml` | owner click only | no python module (pure shell/gate) |
| `ch1-consent-handoff.yml` | owner click only | no python module (pure shell/gate) |
| `ch1-daily-produce.yml` | `0 */6 * * *` | `ch1_daily_autopilot.py`, `ch1_materialize_owner_state.py`, `empire_event_notifier.py`, `git_persist_state.py` |
| `ch1-owner-control-handoff.yml` | owner click only | no python module (pure shell/gate) |
| `ch1-produce-artifact-inspect.yml` | owner click only | no python module (pure shell/gate) |
| `ch1-produce-diag.yml` | owner click only | `ch1_daily_autopilot.py`, `git_persist_state.py` |
| `ch1-publish-approved.yml` | `*/10 * * * *` | `ch1_daily_autopilot.py`, `ch1_materialize_owner_state.py`, `git_persist_state.py` |
| `ch1-telegram-diagnostic.yml` | owner click only | no python module (pure shell/gate) |
| `ch2-daily-produce.yml` | `0 */6 * * *` | `ch2_quality_gate_runner.py`, `git_persist_state.py` |
| `ch2-master-release.yml` | owner click only | `ch2_master_ingest.py` |
| `ch2-scope-widen.yml` | owner click only | no python module (pure shell/gate) |
| `ch3-daily-produce.yml` | `15 */3 * * *` | `ch2_render_technical_qc.py`, `ch3_asset_render_engine.py`, `ch3_live_feed.py`, `ch3_publish_authority_gate.py` +6 more |
| `channel-readiness-notify.yml` | `*/15 * * * *` | no python module (pure shell/gate) |
| `control-plane.yml` | `17 */6 * * *` | `agent_guard.py`, `animatic_preflight.py`, `animatic_qc_review_gate.py`, `archive_provenance_gate.py` +70 more |
| `empire-24x7-watchdog.yml` | `*/15 * * * *` | `empire_24x7_watchdog.py`, `git_persist_state.py` |
| `empire-ai-brain-proof.yml` | `30 */6 * * *` | `empire_ai_brain_proof.py`, `git_persist_state.py` |
| `empire-auto-ops.yml` | `*/30 * * * *` | `agent_authority_gate.py`, `empire_auto_fix.py`, `empire_auto_merge.py`, `empire_event_notifier.py` |
| `empire-auto-update.yml` | `20 */6 * * *` | `empire_auto_updater.py`, `empire_event_notifier.py`, `git_persist_state.py` |
| `empire-env-attest.yml` | `5 * * * *` | `empire_env_attest.py`, `git_persist_state.py` |
| `empire-lifetime-clone.yml` | `17 4 * * *` | `empire_clone_to_hf.py` |
| `empire-token-lifecycle.yml` | `30 */12 * * *` | `empire_token_lifecycle.py`, `git_persist_state.py` |
| `envcheck.yml` | owner click only | no python module (pure shell/gate) |
| `facebook-daily-produce.yml` | `50 */6 * * *` | `empire_event_notifier.py`, `facebook_asset_render_engine.py`, `facebook_crosspost_engine.py`, `facebook_graph_publish.py` +3 more |
| `instagram-daily-produce.yml` | `45 */3 * * *` | `ch2_render_technical_qc.py`, `empire_event_notifier.py`, `empire_free_gpu_bridge.py`, `git_persist_state.py` +6 more |
| `non-ch1-channel-kit-operations.yml` | `0 */6 * * *` | `one_roof_github_summary.py`, `one_roof_lane_status.py`, `pillar_control_plane_report.py`, `pillar_security_contract_gate.py` +1 more |
| `one-roof-cloud-keepalive.yml` | `*/10 * * * *` | `git_persist_state.py`, `one_roof_keepalive.py` |
| `one-roof-drive-sync.yml` | `15 */6 * * *` | `one_roof_cloud_sync.py` |
| `one-roof-dropbox-sync.yml` | `45 */6 * * *` | `one_roof_cloud_sync.py` |
| `one-roof-live-snapshot.yml` | `*/10 * * * *` | `agent_hiring_board.py`, `free_tool_fallback_chains.py`, `full_inventory.py`, `git_persist_state.py` +4 more |
| `unlist-approval.yml` | owner click only | `git_persist_state.py`, `youtube_unlist_executor.py` |
| `unlist-lane-doctor.yml` | owner click only | no python module (pure shell/gate) |
| `upload.yml` | owner click only | no python module (pure shell/gate) |
| `v1-proof-precheck.yml` | owner click only | no python module (pure shell/gate) |


## Reality check — code vs. what actually happened

Code being LIVE does not mean output was produced. These are separate facts:

| Channel | Gate score | Real outcome so far |
|---|---|---|
| CH1 Unfortunately Human | owner control **ATTENTION**, not ready | **2 videos public** (2026-12-07), publish loop proven |
| CH2 Toonbaazi | **BLOCKED** | 0 episodes published; renders only on new script/asset |
| CH3 DeepTrace | readiness **100/100** | 0 Shorts published; publisher refuses: `VIDEO_UNSAFE_OR_MISSING` |
| Instagram | readiness **100/100** | 0 posts; publisher refuses: quality gate (no renderable shots) |
| Facebook | readiness **80/100** IN_PROGRESS | 0 posts; publisher refuses: `0 eligible verified CH2 sources` |
| Trading | **LOCKED_CANON** | permanently locked, no agent access |

So: **5 of 6 channels are code-ready and publish-gated, 1 channel really publishes.**
The gap is content + credentials + owner clicks, not missing modules.

