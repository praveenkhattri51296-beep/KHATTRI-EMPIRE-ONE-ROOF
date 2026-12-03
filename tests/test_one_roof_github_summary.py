import unittest

from scripts.one_roof_github_summary import build_summary


class OneRoofGitHubSummaryTests(unittest.TestCase):
    def _report(self):
        channels = []
        for name, holds in (("CH2", 6), ("Facebook", 4), ("CH3", 7), ("Instagram", 4)):
            channels.append({
                "channel": name,
                "state": "BLOCKED_OPERATIONAL",
                "preparation_state": "PREPARED_FOR_PLATFORM_SETUP",
                "activation_state": "NOT_LIVE",
                "kit_issues": [],
                "implementation_gaps": [],
                "operational_blockers": [f"private hold {index}" for index in range(holds)],
            })
        queues = [
            ("CH1", "STATUS_ONLY_NO_QUEUE"),
            ("CH2", "INPUT_DIRECTORY_ABSENT"),
            ("FACEBOOK", "LOCAL_QUEUE_DIRECTORY_ABSENT"),
            ("INSTAGRAM", "LOCAL_QUEUE_DIRECTORY_ABSENT"),
            ("CH3", "NO_QUEUE_DESIGNATED_NOT_IMPLEMENTED"),
            ("TRADING", "LOCKED_NO_QUEUE"),
        ]
        return {
            "state": "TARGET_NOT_OPERATIONAL",
            "ok": True,
            "failures": [],
            "implementation_gaps": [],
            "canon_conflicts": [],
            "readiness_achieved": False,
            "external_network_calls": 0,
            "publishing_performed": False,
            "trading_executed": False,
            "owner_credentials_read": False,
            "ch1_write_attempted": False,
            "pillar_security": {
                "readiness_achieved": False,
                "trading_unlocked": False,
                "publishing_performed": False,
            },
            "channel_preparation": {
                "state": "PREPARED_FOR_PLATFORM_SETUP",
                "activation_state": "NOT_LIVE",
            },
            "cloud_preparation": {
                "state": "CLOUD_ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED",
                "live_24_7_runtime_attested": False,
            },
            "master_control_panel": {
                "vault_state": "REFERENCE_NAMES_ONLY_MANAGED_VAULTS_NOT_PROVISIONED",
                "signature_state": "PER_UNIT_RULES_PRESENT_ASSETS_NOT_SELECTED",
                "extension_state": "DECLARATIVE_HOOKS_ONLY_NO_PLUGINS_ENABLED",
                "cloud_state": "ROLES_DEFINED_NOT_OPERATIONALLY_CONNECTED",
                "live_24_7_verified": False,
                "publishing_enabled": False,
                "trading_unlocked": False,
            },
            "non_ch1_operations": {
                "contracts_valid": True,
                "state": "BLOCKED_OPERATIONAL",
                "activation_state": "NOT_LIVE",
                "preparation_state": "PREPARED_FOR_PLATFORM_SETUP",
                "operationally_ready_channels": [],
                "channels": channels,
            },
            "workflow_topology": {
                "queue_inventory": {
                    "schema": "KHATTRI_ONE_ROOF_QUEUE_INVENTORY_V1",
                    "state": "ISOLATED_QUEUE_PATHS_INVENTORIED",
                    "queue_paths_are_separate": True,
                    "queue_contents_read": False,
                    "external_network_calls": 0,
                    "publishing_performed": False,
                    "queues": [
                        {
                            "pillar": pillar,
                            "path": f"private/{pillar}/queue",
                            "state": state,
                            "contents_read": False,
                            "publishing_performed": False,
                        }
                        for pillar, state in queues
                    ],
                },
            },
        }

    def _ready_report(self):
        report = self._report()
        report["state"] = "READY"
        report["readiness_achieved"] = True
        report["channel_preparation"]["activation_state"] = "CHECKS_PASS_NOT_LIVE"
        report["non_ch1_operations"]["activation_state"] = "CHECKS_PASS_NOT_LIVE"
        report["cloud_preparation"]["live_24_7_runtime_attested"] = True
        report["pillar_security"]["readiness_achieved"] = True
        report["master_control_panel"]["live_24_7_verified"] = True
        report["non_ch1_operations"]["operationally_ready_channels"] = [
            "CH2", "Facebook", "CH3", "Instagram",
        ]
        report["non_ch1_operations"]["state"] = "READY"
        for row in report["non_ch1_operations"]["channels"]:
            row["state"] = "READY"
            row["activation_state"] = "CHECKS_PASS_NOT_LIVE"
            row["operational_blockers"] = []
        return report

    def test_summary_shows_per_kit_counts_without_blocker_or_queue_details(self):
        report = self._report()
        summary = build_summary(report)
        self.assertIn("CH2: PREPARED_FOR_PLATFORM_SETUP / NOT_LIVE; 6 operational holds; 0 code gaps", summary)
        self.assertIn("Facebook: PREPARED_FOR_PLATFORM_SETUP / NOT_LIVE; 4 operational holds; 0 code gaps", summary)
        self.assertIn("CH3: PREPARED_FOR_PLATFORM_SETUP / NOT_LIVE; 7 operational holds; 0 code gaps", summary)
        self.assertIn("Instagram: PREPARED_FOR_PLATFORM_SETUP / NOT_LIVE; 4 operational holds; 0 code gaps", summary)
        self.assertIn("TRADING: LOCKED_NO_QUEUE", summary)
        self.assertIn(
            "Local non-CH1 preparation (not live readiness): **100% (4/4 kits prepared; 0 code gaps; 21 operational holds)**.",
            summary,
        )
        self.assertIn(
            "Non-CH1 operational readiness (not live-publish proof): **0% (0/4 kits operationally ready)**.",
            summary,
        )
        self.assertNotIn("private hold", summary)
        self.assertNotIn("private/", summary)
        self.assertIn("Readiness achieved: **False**", summary)
        self.assertIn("24/7 heartbeat fields (report only): **NOT_ATTESTED**", summary)
        self.assertIn("GitHub schedules are best-effort", summary)
        self.assertIn("or prove a persistent runtime", summary)

    def test_repository_gap_count_is_separate_sanitized_and_fail_closed(self):
        report = self._report()
        report["implementation_gaps"] = ["missing workflow: private-path-a", "private-path-b"]
        summary = build_summary(report)
        self.assertIn(
            "Repository-wide implementation gaps (not included in kit-prep count): **2**.",
            summary,
        )
        self.assertIn("0 code gaps; 21 operational holds", summary)
        self.assertNotIn("private-path-a", summary)
        self.assertNotIn("private-path-b", summary)

        report["implementation_gaps"] = ["untrusted gap", None]
        self.assertIn(
            "Repository-wide implementation gaps (not included in kit-prep count): **UNKNOWN**.",
            build_summary(report),
        )
        report["implementation_gaps"] = []
        report["ok"] = False
        self.assertIn(
            "Repository-wide implementation gaps (not included in kit-prep count): **UNKNOWN**.",
            build_summary(report),
        )

    def test_operational_progress_requires_matching_rows_and_ready_channel_list(self):
        report = self._ready_report()
        summary = build_summary(report)
        self.assertIn(
            "Non-CH1 operational readiness (not live-publish proof): **100% (4/4 kits operationally ready)**.",
            summary,
        )

        report = self._ready_report()
        report["non_ch1_operations"]["operationally_ready_channels"] = ["CH2"]
        self.assertIn(
            "Non-CH1 operational readiness (not live-publish proof): **UNKNOWN**.",
            build_summary(report),
        )

        report = self._ready_report()
        report["non_ch1_operations"]["channels"][0]["state"] = "BLOCKED_OPERATIONAL"
        self.assertIn(
            "Non-CH1 operational readiness (not live-publish proof): **UNKNOWN**.",
            build_summary(report),
        )

        for invalid in ([], {}, None):
            with self.subTest(invalid_state=type(invalid).__name__):
                report = self._ready_report()
                report["non_ch1_operations"]["channels"][0]["state"] = invalid
                self.assertIn(
                    "Non-CH1 operational readiness (not live-publish proof): **UNKNOWN**.",
                    build_summary(report),
                )

    def test_runtime_heartbeat_report_state_is_consistent_and_never_inferred(self):
        report = self._ready_report()
        summary = build_summary(report)
        self.assertIn("24/7 heartbeat fields (report only): **REPORTED_ATTESTED**", summary)

        report["master_control_panel"]["live_24_7_verified"] = False
        self.assertIn(
            "24/7 heartbeat fields (report only): **UNKNOWN**",
            build_summary(report),
        )

        report = self._report()
        report["cloud_preparation"].pop("live_24_7_runtime_attested")
        self.assertIn(
            "24/7 heartbeat fields (report only): **UNKNOWN**",
            build_summary(report),
        )

    def test_missing_or_non_boolean_readiness_is_unknown(self):
        report = self._report()
        del report["readiness_achieved"]
        self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

        for invalid in ("false", 0, [], {}, None):
            with self.subTest(value_type=type(invalid).__name__):
                report = self._report()
                report["readiness_achieved"] = invalid
                self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

    def test_readiness_claim_must_match_the_audit_state(self):
        report = self._report()
        report["readiness_achieved"] = True
        self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

        report = self._report()
        report["state"] = "READY"
        report["readiness_achieved"] = True
        self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

        report = self._ready_report()
        self.assertIn("Readiness achieved: **True**", build_summary(report))
        report["readiness_achieved"] = False
        self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

        report["state"] = "TARGET_NOT_OPERATIONAL"
        self.assertIn("Readiness achieved: **False**", build_summary(report))

        report["state"] = "AUDIT_INVALID"
        self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

    def test_readiness_true_requires_independent_runtime_security_and_channel_evidence(self):
        mutations = (
            ("audit not ok", lambda r: r.update(ok=False)),
            ("audit failures", lambda r: r.update(failures=["failure"])),
            ("repository implementation gap", lambda r: r.update(implementation_gaps=["missing workflow"])),
            ("missing repository gap field", lambda r: r.pop("implementation_gaps")),
            ("canon conflict", lambda r: r.update(canon_conflicts=[{"pillar": "TRADING"}])),
            ("cloud runtime absent", lambda r: r["cloud_preparation"].update(live_24_7_runtime_attested=False)),
            ("security not ready", lambda r: r["pillar_security"].update(readiness_achieved=False)),
            ("security unlocks trading", lambda r: r["pillar_security"].update(trading_unlocked=True)),
            ("security claims publishing", lambda r: r["pillar_security"].update(publishing_performed=True)),
            ("panel runtime absent", lambda r: r["master_control_panel"].update(live_24_7_verified=False)),
            ("panel enables trading", lambda r: r["master_control_panel"].update(trading_unlocked=True)),
            ("panel enables publishing", lambda r: r["master_control_panel"].update(publishing_enabled=True)),
            ("wrong ready channel set", lambda r: r["non_ch1_operations"].update(operationally_ready_channels=["CH2"])),
            ("operations state mismatch", lambda r: r["non_ch1_operations"].update(state="BLOCKED_OPERATIONAL")),
            ("operations activation mismatch", lambda r: r["non_ch1_operations"].update(activation_state="NOT_LIVE")),
            ("preparation activation mismatch", lambda r: r["channel_preparation"].update(activation_state="NOT_LIVE")),
            ("channel activation mismatch", lambda r: r["non_ch1_operations"]["channels"][0].update(activation_state="NOT_LIVE")),
            ("channel row not ready", lambda r: r["non_ch1_operations"]["channels"][0].update(state="BLOCKED_OPERATIONAL")),
            ("channel has kit issue", lambda r: r["non_ch1_operations"]["channels"][0].update(kit_issues=["issue"])),
            ("channel has code gap", lambda r: r["non_ch1_operations"]["channels"][0].update(implementation_gaps=["gap"])),
            ("channel has hold", lambda r: r["non_ch1_operations"]["channels"][0].update(operational_blockers=["hold"])),
            ("network count is boolean", lambda r: r.update(external_network_calls=False)),
            ("trading effect claimed", lambda r: r.update(trading_executed=True)),
        )
        for label, mutate in mutations:
            with self.subTest(evidence=label):
                report = self._ready_report()
                mutate(report)
                self.assertIn("Readiness achieved: **UNKNOWN**", build_summary(report))

    def test_malformed_channel_details_are_hidden(self):
        report = self._report()
        channel = next(row for row in report["non_ch1_operations"]["channels"] if row["channel"] == "CH2")
        channel["operational_blockers"] = [{"token": "do-not-print"}]
        summary = build_summary(report)
        self.assertIn("CH2: UNKNOWN", summary)
        self.assertIn("Local non-CH1 preparation (not live readiness): **UNKNOWN**.", summary)
        self.assertNotIn("do-not-print", summary)

    def test_partial_preparation_percentage_is_scoped_and_counted(self):
        report = self._report()
        ch3 = next(row for row in report["non_ch1_operations"]["channels"] if row["channel"] == "CH3")
        ch3["preparation_state"] = "PREPARATION_IN_PROGRESS"
        ch3["implementation_gaps"] = ["unfinished local gate"]
        report["channel_preparation"]["state"] = "PREPARATION_IN_PROGRESS"
        report["non_ch1_operations"]["preparation_state"] = "PREPARATION_IN_PROGRESS"
        summary = build_summary(report)
        self.assertIn(
            "Local non-CH1 preparation (not live readiness): **75% (3/4 kits prepared; 1 code gap; 21 operational holds)**.",
            summary,
        )

    def test_preparation_percent_fails_closed_on_conflicting_rows(self):
        report = self._report()
        ch3 = next(row for row in report["non_ch1_operations"]["channels"] if row["channel"] == "CH3")
        ch3["kit_issues"] = ["manifest mismatch"]
        summary = build_summary(report)
        self.assertIn("CH3: UNKNOWN", summary)
        self.assertIn("Local non-CH1 preparation (not live readiness): **UNKNOWN**.", summary)

        report = self._report()
        ch3 = next(row for row in report["non_ch1_operations"]["channels"] if row["channel"] == "CH3")
        ch3["preparation_state"] = "PREPARATION_IN_PROGRESS"
        summary = build_summary(report)
        self.assertIn("CH3: UNKNOWN", summary)
        self.assertIn("Local non-CH1 preparation (not live readiness): **UNKNOWN**.", summary)

    def test_preparation_percent_requires_matching_top_level_state(self):
        report = self._report()
        report["channel_preparation"]["state"] = "PREPARATION_IN_PROGRESS"
        summary = build_summary(report)
        self.assertIn("Local non-CH1 preparation (not live readiness): **UNKNOWN**.", summary)

        report = self._report()
        report["non_ch1_operations"]["preparation_state"] = "PREPARATION_IN_PROGRESS"
        summary = build_summary(report)
        self.assertIn("Local non-CH1 preparation (not live readiness): **UNKNOWN**.", summary)

    def test_duplicate_or_untrusted_queue_state_is_hidden(self):
        report = self._report()
        queue_rows = report["workflow_topology"]["queue_inventory"]["queues"]
        queue_rows[0]["state"] = "secret queue name"
        queue_rows.append(dict(queue_rows[0]))
        summary = build_summary(report)
        self.assertIn("CH1: UNKNOWN", summary)
        self.assertNotIn("secret queue name", summary)
        self.assertNotIn("private/", summary)

    def test_untrusted_top_level_state_is_not_rendered(self):
        report = self._report()
        report["state"] = "bearer-token-value"
        summary = build_summary(report)
        self.assertIn("Repository contract audit: **UNKNOWN**", summary)
        self.assertNotIn("bearer-token-value", summary)

    def test_non_object_input_fails_closed(self):
        summary = build_summary(["unexpected"])
        self.assertIn("Repository contract audit: **UNKNOWN**", summary)
        self.assertIn("CH2: UNKNOWN", summary)
        self.assertNotIn("unexpected", summary)


if __name__ == "__main__":
    unittest.main()
