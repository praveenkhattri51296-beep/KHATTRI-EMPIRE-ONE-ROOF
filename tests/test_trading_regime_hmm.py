"""Tests for scripts/trading_regime_hmm.py (paper-only reel-derived kit).

Covers: HMM fit + label mapping,80% entry gate, Half-Kelly math + safety cap,
the advise() contract (paper_only=True, live_orders always0), determinism, and a
static safety scan (no network/credential imports).
"""

from __future__ import annotations

import random
import unittest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import trading_regime_hmm as kit  # noqa: E402


def _synthetic_regimes(seed: int = 11) -> list:
    """Four concatenated segments with known drift/vol signatures."""
    rng = random.Random(seed)
    segs = [
        (0.020, 0.004),   # TREND_UP
        (0.000, 0.010),   # CHOP
        (0.000, 0.001),   # SQUEEZE
        (-0.020, 0.004),  # TREND_DOWN
    ]
    out = []
    for mean, sd in segs:
        for _ in range(150):
            out.append(rng.gauss(mean, sd))
    return out


class TestFitAndLabels(unittest.TestCase):
    def test_fit_returns_contract(self):
        model = kit.fit_hmm(_synthetic_regimes(), iters=15)
        self.assertEqual(model["n_states"], kit.N_STATES)
        self.assertEqual(len(model["means"]), kit.N_STATES)
        self.assertTrue(all(v > 0 for v in model["vars"]))
        # Rows of the transition matrix sum to ~1.
        for row in model["trans"]:
            self.assertAlmostEqual(sum(row), 1.0, places=6)

    def test_labels_cover_four_reel_states(self):
        model = kit.fit_hmm(_synthetic_regimes(), iters=15)
        labels = kit.label_states(model)
        self.assertEqual(len(labels), kit.N_STATES)
        self.assertEqual(set(labels.values()), set(kit.STATE_LABELS))

    def test_trend_up_beats_trend_down_on_uptrend_data(self):
        rng = random.Random(3)
        uptrend = [rng.gauss(0.03, 0.002) for _ in range(200)]
        model = kit.fit_hmm(uptrend, n_states=2, iters=15)
        labels = kit.label_states(model)
        post = kit.posteriors(uptrend, model)
        # Aggregate final posterior over labels; the positive-drift label must dominate.
        agg = {lab: 0.0 for lab in kit.STATE_LABELS}
        for j, lab in labels.items():
            agg[lab] += post[-1][int(j)]
        self.assertEqual(max(agg, key=agg.get), "TREND_UP")

    def test_too_short_raises(self):
        with self.assertRaises(ValueError):
            kit.fit_hmm([0.0, 0.1, 0.2])


class TestEntryGate(unittest.TestCase):
    def test_pass_at_threshold(self):
        ok, reason = kit.entry_gate(0.80, 0.80)
        self.assertTrue(ok)
        self.assertIn("PASSED_AT_ENTRY", reason)

    def test_hold_below_threshold(self):
        ok, reason = kit.entry_gate(0.7999)
        self.assertFalse(ok)
        self.assertIn("HELD", reason)

    def test_confidence_bounds_validated(self):
        with self.assertRaises(ValueError):
            kit.entry_gate(1.5)
        with self.assertRaises(ValueError):
            kit.entry_gate(-0.1)


class TestHalfKelly(unittest.TestCase):
    def test_math_matches_half_of_full_kelly(self):
        # p=0.6, b=2.0 -> full kelly = (0.6*2 - 0.4)/2 = 0.4 -> half = 0.20
        self.assertAlmostEqual(kit.half_kelly(0.6, 2.0, max_fraction=0.5), 0.20, places=9)
        # p=0.55, b=1.0 (even money) -> full = (0.55 - 0.45)/1 = 0.10 -> half = 0.05
        self.assertAlmostEqual(kit.half_kelly(0.55, 1.0, max_fraction=0.5), 0.05, places=9)

    def test_cap_enforced(self):
        # Uncapped half-kelly would be0.10; default cap is1% of bankroll.
        self.assertEqual(kit.half_kelly(0.6, 2.0), kit.DEFAULT_MAX_KELLY_FRACTION)
        self.assertLessEqual(kit.half_kelly(0.9, 9.0), 0.01)

    def test_negative_edge_returns_zero(self):
        # "The AI knows when NOT to trade."
        self.assertEqual(kit.half_kelly(0.4, 1.5), 0.0)
        self.assertEqual(kit.half_kelly(0.5, 1.0), 0.0)

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            kit.half_kelly(0.0, 2.0)
        with self.assertRaises(ValueError):
            kit.half_kelly(0.6, 0.0)
        with self.assertRaises(ValueError):
            kit.half_kelly(0.6, 2.0, max_fraction=0.0)


class TestAdviseContract(unittest.TestCase):
    def test_paper_only_and_zero_live_orders(self):
        out = kit.advise(_synthetic_regimes())
        self.assertIs(out["paper_only"], True)
        self.assertEqual(out["live_orders"], 0)
        self.assertIn(out["action"], ("PASS", "SKIP"))
        self.assertIn(out["regime"], list(kit.STATE_LABELS) + ["UNKNOWN"])

    def test_short_window_holds(self):
        out = kit.advise([0.01, -0.01, 0.02] * 2)  #6 points <16
        self.assertEqual(out["action"], "SKIP")
        self.assertIn("HELD", out["gate_reason"])
        self.assertEqual(out["size_fraction"], 0.0)
        self.assertEqual(out["live_orders"], 0)

    def test_size_fraction_never_exceeds_cap(self):
        out = kit.advise(_synthetic_regimes(), win_prob=0.95, win_loss_ratio=4.0)
        self.assertLessEqual(out["size_fraction"], kit.DEFAULT_MAX_KELLY_FRACTION)
        self.assertGreaterEqual(out["size_fraction"], 0.0)

    def test_deterministic_given_seed(self):
        data = _synthetic_regimes()
        a = kit.advise(data, win_prob=0.6)
        b = kit.advise(data, win_prob=0.6)
        self.assertEqual(a, b)

    def test_no_edge_estimate_means_no_size(self):
        out = kit.advise(_synthetic_regimes())  # win_prob omitted
        self.assertEqual(out["size_fraction"], 0.0)


class TestStaticSafety(unittest.TestCase):
    def test_module_source_has_no_network_or_credentials(self):
        src = Path(kit.__file__).read_text(encoding="utf-8")
        for banned in ("import socket", "import requests", "import urllib",
                       "http://", "https://", "api_key", "API_KEY",
                       "secret", "SECRET", "token(", "Telegram", "hyperliquid"):
            self.assertNotIn(banned, src, f"banned pattern {banned!r} found in module")

    def test_module_never_mentions_order_placement(self):
        src = Path(kit.__file__).read_text(encoding="utf-8")
        # The only occurrences should be in the safety docstring saying it does NOT.
        self.assertIn("never places", src.replace("  ", " "))
        self.assertNotIn("place_order", src)
        self.assertNotIn("submit_order", src)


if __name__ == "__main__":
    unittest.main()
