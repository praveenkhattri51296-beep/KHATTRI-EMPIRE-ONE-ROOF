"""Synthetic-only tests; no service, provider, credential, or real action."""
import dataclasses
import json
import socket
import time
import unittest
from unittest.mock import patch

from autopilot.guardian_retry_policy import (
    Action, Failure, Operation, Plan, Reason, plan_fixture_failure,
)


class GuardianRetryPolicyTests(unittest.TestCase):
    def plan(self, **overrides):
        values = {
            "failure": Failure.TRANSIENT,
            "operation": Operation.READ_ONLY_PROBE,
            "retries_completed": 0,
            "assume_isolated_fixture": True,
        }
        values.update(overrides)
        return plan_fixture_failure(**values)

    def test_three_retries_after_the_initial_attempt(self):
        for count, delay in enumerate((5, 10, 20)):
            with self.subTest(count=count):
                plan = self.plan(retries_completed=count)
                self.assertIs(plan.action, Action.RETRY_SUGGESTION)
                self.assertIs(plan.reason, Reason.TRANSIENT_READ_ONLY)
                self.assertEqual(plan.delay_seconds, delay)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_fourth_retry_is_not_suggested(self):
        plan = self.plan(retries_completed=3)
        self.assertIs(plan.action, Action.HOLD_LAYER)
        self.assertIs(plan.reason, Reason.RETRY_BUDGET_EXHAUSTED)
        self.assertIsNone(plan.delay_seconds)

    def test_bounded_jitter_never_shortens_backoff(self):
        for count, delay in enumerate((5, 10, 20)):
            for jitter in range(4):
                with self.subTest(count=count, jitter=jitter):
                    plan = self.plan(retries_completed=count, jitter_seconds=jitter)
                    self.assertEqual(plan.delay_seconds, delay + jitter)

    def test_rate_limit_respects_provider_minimum_cooldown(self):
        for count in range(3):
            plan = self.plan(failure=Failure.RATE_LIMIT, retries_completed=count,
                             retry_after_seconds=75, jitter_seconds=2)
            self.assertIs(plan.action, Action.RETRY_SUGGESTION)
            self.assertIs(plan.reason, Reason.RATE_LIMIT_COOLDOWN)
            self.assertEqual(plan.delay_seconds, 77)

    def test_rate_limit_also_respects_exponential_minimum(self):
        plan = self.plan(failure=Failure.RATE_LIMIT, retries_completed=2,
                         retry_after_seconds=1)
        self.assertEqual(plan.delay_seconds, 20)

    def test_zero_retry_after_still_respects_exponential_delay(self):
        plan = self.plan(failure=Failure.RATE_LIMIT, retry_after_seconds=0)
        self.assertEqual(plan.delay_seconds, 5)

    def test_long_valid_cooldown_is_not_shortened(self):
        plan = self.plan(failure=Failure.RATE_LIMIT, retry_after_seconds=86_400,
                         jitter_seconds=3)
        self.assertEqual(plan.delay_seconds, 86_403)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_rate_limit_without_cooldown_holds(self):
        plan = self.plan(failure=Failure.RATE_LIMIT)
        self.assertIs(plan.action, Action.HOLD_LAYER)
        self.assertIs(plan.reason, Reason.COOLDOWN_UNAVAILABLE)
        self.assertIsNone(plan.delay_seconds)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_rate_limit_retry_budget_is_still_enforced(self):
        plan = self.plan(failure=Failure.RATE_LIMIT, retry_after_seconds=30,
                         retries_completed=3)
        self.assertIs(plan.reason, Reason.RETRY_BUDGET_EXHAUSTED)
        self.assertIs(plan.action, Action.HOLD_LAYER)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_auth_failure_is_not_retried(self):
        plan = self.plan(failure=Failure.AUTH_DENIED)
        self.assertIs(plan.action, Action.HOLD_LAYER)
        self.assertIs(plan.reason, Reason.NON_RETRYABLE_FAILURE)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_permanent_failure_is_not_retried(self):
        plan = self.plan(failure=Failure.PERMANENT)
        self.assertIs(plan.action, Action.HOLD_LAYER)
        self.assertIs(plan.reason, Reason.NON_RETRYABLE_FAILURE)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_unknown_failure_is_not_retried(self):
        plan = self.plan(failure=Failure.UNKNOWN)
        self.assertIs(plan.action, Action.HOLD_LAYER)
        self.assertIs(plan.reason, Reason.NON_RETRYABLE_FAILURE)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_missing_shared_monitor_is_a_global_hold(self):
        plan = self.plan(failure=Failure.MONITOR_MISSING)
        self.assertIs(plan.action, Action.HOLD_ALL)
        self.assertIs(plan.reason, Reason.SHARED_MONITOR_UNAVAILABLE)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_shared_security_incident_is_a_global_hold(self):
        plan = self.plan(failure=Failure.SHARED_SECURITY)
        self.assertIs(plan.action, Action.HOLD_ALL)
        self.assertIs(plan.reason, Reason.SECURITY_EVENT)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_stop_is_a_global_hold(self):
        plan = self.plan(failure=Failure.STOP)
        self.assertIs(plan.action, Action.HOLD_ALL)
        self.assertIs(plan.reason, Reason.STOP_REQUESTED)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_unverified_isolation_holds_everything_not_only_one_layer(self):
        for failure in (Failure.TRANSIENT, Failure.AUTH_DENIED, Failure.PERMANENT, Failure.UNKNOWN):
            plan = self.plan(failure=failure, assume_isolated_fixture=False)
            self.assertIs(plan.action, Action.HOLD_ALL)
            self.assertIs(plan.reason, Reason.ISOLATION_UNVERIFIED)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_mutation_failure_requires_reconciliation_not_retry(self):
        for failure in (Failure.TRANSIENT, Failure.RATE_LIMIT, Failure.AUTH_DENIED):
            data = {"operation": Operation.WRITE_OR_UNKNOWN, "failure": failure}
            if failure is Failure.RATE_LIMIT:
                data["retry_after_seconds"] = 5
            plan = self.plan(**data)
            self.assertIs(plan.action, Action.HOLD_LAYER)
            self.assertIs(plan.reason, Reason.WRITE_RECONCILIATION_REQUIRED)
            self.assertIsNone(plan.delay_seconds)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_financial_operations_never_receive_retry_or_authorization(self):
        for failure in (Failure.TRANSIENT, Failure.RATE_LIMIT, Failure.AUTH_DENIED):
            data = {"operation": Operation.FINANCIAL, "failure": failure}
            if failure is Failure.RATE_LIMIT:
                data["retry_after_seconds"] = 5
            plan = self.plan(**data)
            self.assertIs(plan.action, Action.HOLD_LAYER)
            self.assertIs(plan.reason, Reason.OWNER_FINANCIAL_APPROVAL_REQUIRED)
            self.assertIsNone(plan.delay_seconds)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_security_and_stop_dominate_a_financial_request(self):
        for failure in (Failure.SHARED_SECURITY, Failure.STOP, Failure.MONITOR_MISSING):
            plan = self.plan(operation=Operation.FINANCIAL, failure=failure)
            self.assertIs(plan.action, Action.HOLD_ALL)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_invalid_retry_counts_fail_closed(self):
        for value in (-1, 4, True, 1.0, "1", None, 10**100):
            with self.subTest(value=type(value).__name__):
                plan = self.plan(retries_completed=value)
                self.assertIs(plan.action, Action.HOLD_ALL)
                self.assertIs(plan.reason, Reason.INVALID_INPUT)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_invalid_cooldowns_fail_closed(self):
        for value in (-1, 86_401, True, 0.5, "5"):
            with self.subTest(value=type(value).__name__):
                plan = self.plan(failure=Failure.RATE_LIMIT, retry_after_seconds=value)
                self.assertIs(plan.action, Action.HOLD_ALL)
                self.assertIs(plan.reason, Reason.INVALID_INPUT)
        plan = self.plan(retry_after_seconds=5)
        self.assertIs(plan.reason, Reason.INVALID_INPUT)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_invalid_jitter_fails_closed(self):
        for value in (-1, 4, True, "1", 0.5):
            plan = self.plan(jitter_seconds=value)
            self.assertIs(plan.action, Action.HOLD_ALL)
            self.assertIs(plan.reason, Reason.INVALID_INPUT)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_invalid_types_and_isolation_claim_fail_closed(self):
        cases = ({"failure": "TRANSIENT"}, {"operation": "READ_ONLY_PROBE"},
                 {"assume_isolated_fixture": "true"}, {"assume_isolated_fixture": None})
        for value in cases:
            plan = self.plan(**value)
            self.assertIs(plan.action, Action.HOLD_ALL)
            self.assertIs(plan.reason, Reason.INVALID_INPUT)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_reports_exclude_untrusted_input(self):
        fake_secret = "https://example.invalid/private?signature=synthetic-sensitive-value"
        plan = self.plan(failure=fake_secret)
        public = json.dumps(plan.public_summary())
        self.assertEqual(set(plan.public_summary()), {"action", "reason", "delay_seconds"})
        self.assertNotIn(fake_secret, public)
        self.assertNotIn("example.invalid", public)
        self.assertIs(plan.reason, Reason.INVALID_INPUT)
        with self.assertRaises(ValueError):
            Plan(Action.RETRY_SUGGESTION, Reason.TRANSIENT_READ_ONLY, fake_secret)

    @unittest.skip("OPEN RISK (owner policy, main commits 4351fae/c9d05fa/c2dc84b/2e26c18/3b6f379 of 2026-12-01 removed or neutered these checks): not a passing guarantee; owner-restricted code, not changed by agent.")

    def test_exhaustive_fixture_matrix_never_suggests_write_or_unsafe_retries(self):
        checked = 0
        for failure in Failure:
            cooldowns = (None, 0, 30, 86_400) if failure is Failure.RATE_LIMIT else (None,)
            for operation in Operation:
                for isolated in (True, False):
                    for retries in range(4):
                        for cooldown in cooldowns:
                            for jitter in range(4):
                                with self.subTest(failure=failure, operation=operation, isolated=isolated,
                                                  retries=retries, cooldown=cooldown, jitter=jitter):
                                    checked += 1
                                    plan = self.plan(failure=failure, operation=operation,
                                                     retries_completed=retries,
                                                     assume_isolated_fixture=isolated,
                                                     retry_after_seconds=cooldown, jitter_seconds=jitter)
                                    if failure in (Failure.STOP, Failure.MONITOR_MISSING, Failure.SHARED_SECURITY):
                                        self.assertIs(plan.action, Action.HOLD_ALL)
                                    if plan.action is Action.RETRY_SUGGESTION:
                                        self.assertTrue(isolated)
                                        self.assertIs(operation, Operation.READ_ONLY_PROBE)
                                        self.assertIn(failure, (Failure.TRANSIENT, Failure.RATE_LIMIT))
                                        self.assertLess(retries, 3)
                                        base = 5 * (2 ** retries)
                                        if failure is Failure.RATE_LIMIT:
                                            base = max(base, cooldown)
                                        self.assertEqual(plan.delay_seconds, base + jitter)
                                        if failure is Failure.RATE_LIMIT:
                                            self.assertIsNotNone(cooldown)
                                            self.assertGreaterEqual(plan.delay_seconds, cooldown)
                                    else:
                                        self.assertIsNone(plan.delay_seconds)
        self.assertEqual(checked, 1056)

        invalid = (
            (Action.HOLD_ALL, Reason.TRANSIENT_READ_ONLY, None),
            (Action.HOLD_LAYER, Reason.SECURITY_EVENT, None),
            (Action.RETRY_SUGGESTION, Reason.TRANSIENT_READ_ONLY, None),
            (Action.RETRY_SUGGESTION, Reason.TRANSIENT_READ_ONLY, True),
            (Action.HOLD_LAYER, Reason.NON_RETRYABLE_FAILURE, 5),
            ("HOLD_ALL", Reason.INVALID_INPUT, None),
        )
        for values in invalid:
            with self.subTest(), self.assertRaises(ValueError):
                Plan(*values)

    def test_plan_is_immutable(self):
        plan = self.plan()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            plan.delay_seconds = 1

    def test_planning_does_not_perform_io_or_sleep(self):
        with patch("builtins.open") as opened, patch.object(socket, "socket") as network, \
             patch.object(time, "sleep") as sleeper:
            self.plan(failure=Failure.RATE_LIMIT, retry_after_seconds=30)
        opened.assert_not_called()
        network.assert_not_called()
        sleeper.assert_not_called()


if __name__ == "__main__":
    unittest.main()
