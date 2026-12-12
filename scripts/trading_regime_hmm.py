"""Paper-only regime/confidence/sizing kit derived from the owner's reference reel.

Reel: @seb.ai "Claude AI Trading Desk" (instagram.com/reel/Dgbq5-DPTv_/) describes a
Hidden-Markov regime switcher with four market states, an 80% confidence threshold
before any trade is considered, and Half-Kelly position sizing.  This module
implements that *research* logic for the paper lane only.

Safety invariants (enforced here and asserted in tests):
  * Pure functions, standard library only -- no network, no credentials, no keys.
  * It never places, routes, or simulates an exchange order; it returns a
    recommendation dict.  The existing paper book owns any fill simulation.
  * `live_orders` is always 0 for this module (documented contract).
  * Half-Kelly output is capped (default 1% of bankroll) and floored at 0:
    non-positive edge never receives a size.

Roadmap alignment (ULTIMATE_ROADMAP.md Level 6 -- adaptive shadow competition):
regime-conditioned allocation with fixed safety limits, no self-modifying code.
"""

from __future__ import annotations

import math
import random
from typing import Dict, List, Optional, Sequence, Tuple

# Reel-stated threshold: "uses an 80% confidence threshold before considering a trade".
DEFAULT_CONFIDENCE_THRESHOLD = 0.80
# Safety cap: fractional Kelly must never exceed this share of bankroll.
DEFAULT_MAX_KELLY_FRACTION = 0.01
# Four latent states, labelled after classification (reel: TREND UP / TREND DOWN / CHOP / SQUEEZE).
STATE_LABELS = ("TREND_UP", "TREND_DOWN", "CHOP", "SQUEEZE")
N_STATES = 4

_EPS = 1e-12


# ---------------------------------------------------------------------------
# Gaussian HMM (Baum-Welch with scaled forward-backward), pure stdlib
# ---------------------------------------------------------------------------

def _gauss_logpdf(x: float, mean: float, var: float) -> float:
    var = max(var, 1e-8)
    return -0.5 * math.log(2.0 * math.pi * var) - (x - mean) ** 2 / (2.0 * var)


def _forward_scaled(obs: Sequence[float], means: List[float], vars_: List[float],
                    trans: List[List[float]], priors: List[float]) -> Tuple[List[List[float]], List[float], float]:
    """Scaled forward pass. Returns (alpha, scale, log_likelihood)."""
    n = len(obs)
    k = len(means)
    alpha = [[0.0] * k for _ in range(n)]
    scale = [0.0] * n
    for j in range(k):
        alpha[0][j] = priors[j] * math.exp(_gauss_logpdf(obs[0], means[j], vars_[j]))
    scale[0] = sum(alpha[0]) or _EPS
    for j in range(k):
        alpha[0][j] /= scale[0]
    for t in range(1, n):
        for j in range(k):
            s = 0.0
            for i in range(k):
                s += alpha[t - 1][i] * trans[i][j]
            alpha[t][j] = s * math.exp(_gauss_logpdf(obs[t], means[j], vars_[j]))
        scale[t] = sum(alpha[t]) or _EPS
        for j in range(k):
            alpha[t][j] /= scale[t]
    loglik = sum(math.log(max(s, _EPS)) for s in scale)
    return alpha, scale, loglik


def _backward_scaled(obs: Sequence[float], means: List[float], vars_: List[float],
                     trans: List[List[float]], scale: List[float]) -> List[List[float]]:
    n = len(obs)
    k = len(means)
    beta = [[0.0] * k for _ in range(n)]
    for j in range(k):
        beta[n - 1][j] = 1.0
    for t in range(n - 2, -1, -1):
        for i in range(k):
            s = 0.0
            for j in range(k):
                s += trans[i][j] * math.exp(_gauss_logpdf(obs[t + 1], means[j], vars_[j])) * beta[t + 1][j]
            beta[t][i] = s / scale[t + 1]
    return beta


def fit_hmm(observations: Sequence[float], n_states: int = N_STATES, iters: int = 30,
            seed: int = 7) -> Dict[str, object]:
    """Fit a diagonal-free1-D Gaussian HMM via Baum-Welch. Deterministic given seed."""
    if len(observations) < n_states * 4:
        raise ValueError("need at least4x n_states observations to fit")
    rng = random.Random(seed)
    obs = [float(x) for x in observations]
    n, k = len(obs), n_states

    # Deterministic init: quantile means, pooled variance, sticky transitions.
    ordered = sorted(obs)
    means = [ordered[int((i + 0.5) * n / k)] for i in range(k)]
    var = max(sum((x - sum(obs) / n) ** 2 for x in obs) / n, 1e-6)
    vars_ = [var] * k
    trans = [[0.85 if i == j else 0.15 / (k - 1) for j in range(k)] for i in range(k)]
    priors = [1.0 / k] * k

    prev_ll = -math.inf
    for _ in range(iters):
        alpha, scale, ll = _forward_scaled(obs, means, vars_, trans, priors)
        beta = _backward_scaled(obs, means, vars_, trans, scale)

        # Gammas
        gamma = [[alpha[t][j] * beta[t][j] for j in range(k)] for t in range(n)]
        for t in range(n):
            tot = sum(gamma[t]) or _EPS
            gamma[t] = [g / tot for g in gamma[t]]

        # Xis
        xi_sum = [[0.0] * k for _ in range(k)]
        for t in range(n - 1):
            denom = 0.0
            for i in range(k):
                for j in range(k):
                    denom += (alpha[t][i] * trans[i][j]
                              * math.exp(_gauss_logpdf(obs[t + 1], means[j], vars_[j]))
                              * beta[t + 1][j])
            denom = max(denom, _EPS)
            for i in range(k):
                for j in range(k):
                    xi_sum[i][j] += (alpha[t][i] * trans[i][j]
                                     * math.exp(_gauss_logpdf(obs[t + 1], means[j], vars_[j]))
                                     * beta[t + 1][j]) / denom

        # M-step
        for j in range(k):
            g = sum(gamma[t][j] for t in range(n))
            g = max(g, _EPS)
            means[j] = sum(gamma[t][j] * obs[t] for t in range(n)) / g
            vars_[j] = max(sum(gamma[t][j] * (obs[t] - means[j]) ** 2 for t in range(n)) / g, 1e-8)
        for i in range(k):
            tot = sum(xi_sum[i])
            tot = max(tot, _EPS)
            trans[i] = [xi_sum[i][j] / tot for j in range(k)]
        priors = [g / n for g in gamma[0]]

        if abs(ll - prev_ll) < 1e-8:
            break
        prev_ll = ll

    alpha, _, ll = _forward_scaled(obs, means, vars_, trans, priors)
    return {"means": means, "vars": vars_, "trans": trans, "priors": priors,
            "loglik": ll, "n_states": k, "n_obs": n}


def posteriors(observations: Sequence[float], model: Dict[str, object]) -> List[List[float]]:
    """State posteriors gamma[t][j] for each observation."""
    obs = [float(x) for x in observations]
    alpha, scale, _ = _forward_scaled(obs, model["means"], model["vars"],
                                      model["trans"], model["priors"])
    beta = _backward_scaled(obs, model["means"], model["vars"], model["trans"], scale)
    out = []
    for t in range(len(obs)):
        row = [alpha[t][j] * beta[t][j] for j in range(model["n_states"])]
        tot = sum(row) or _EPS
        out.append([r / tot for r in row])
    return out


def label_states(model: Dict[str, object]) -> Dict[str, str]:
    """Deterministically map raw HMM state indices to the reel's four labels.

    Ordering rule (stable, documented):
      means descending  -> positive-drift state is TREND_UP, negative is TREND_DOWN;
      among remaining (drift near zero), lower variance is SQUEEZE (contraction),
      higher variance is CHOP (sideways churn).
    """
    means = model["means"]
    vars_ = model["vars"]
    k = model["n_states"]
    idx = list(range(k))
    # Split by drift sign: top mean = TREND_UP, bottom = TREND_DOWN (k>=2).
    by_mean = sorted(idx, key=lambda i: (-means[i], i))
    up, down = by_mean[0], by_mean[-1]
    rest = [i for i in idx if i not in (up, down)]
    labels: Dict[str, str] = {str(up): "TREND_UP", str(down): "TREND_DOWN"}
    if rest:
        by_var = sorted(rest, key=lambda i: (vars_[i], i))
        labels[str(by_var[0])] = "SQUEEZE"      # tightest = contraction
        for i in by_var[1:]:
            labels[str(i)] = "CHOP"
    elif k == 2:
        # Degenerate two-state fit: remaining capacity is unused; map both trend labels only.
        pass
    return labels


# ---------------------------------------------------------------------------
# Entry gate (reel:80% confidence before considering a trade)
# ---------------------------------------------------------------------------

def entry_gate(max_posterior: float, threshold: float = DEFAULT_CONFIDENCE_THRESHOLD) -> Tuple[bool, str]:
    """PASS only when the strongest regime posterior meets the threshold."""
    if not (0.0 <= max_posterior <= 1.0):
        raise ValueError("max_posterior must lie in [0, 1]")
    if max_posterior >= threshold:
        return True, f"PASSED_AT_ENTRY: confidence {max_posterior:.3f} >= {threshold:.2f}"
    return False, f"HELD: confidence {max_posterior:.3f} < {threshold:.2f}"


# ---------------------------------------------------------------------------
# Half-Kelly sizing (reel: "mathematical position-sizing method called Half-Kelly")
# ---------------------------------------------------------------------------

def half_kelly(win_prob: float, win_loss_ratio: float,
               max_fraction: float = DEFAULT_MAX_KELLY_FRACTION) -> float:
    """Fractional Kelly stake, floored at 0 and capped at `max_fraction`.

    Kelly fraction f* = (p*b - q) / b for odds b (average win / average loss).
    We stake half of that (Half-Kelly) and never exceed the safety cap.
    Negative or zero edge -> 0.0 (no trade), per "the AI knows when NOT to trade".
    """
    if not (0.0 < win_prob < 1.0):
        raise ValueError("win_prob must lie in (0, 1)")
    if win_loss_ratio <= 0.0:
        raise ValueError("win_loss_ratio must be > 0")
    if not (0.0 < max_fraction <= 1.0):
        raise ValueError("max_fraction must lie in (0, 1]")
    p, q = win_prob, 1.0 - win_prob
    b = win_loss_ratio
    full = (p * b - q) / b
    # Epsilon floor: float dust from an exactly-zero edge (e.g. p=0.4, b=1.5)
    # must count as "no edge", not as a microscopic positive size.
    if full <= 1e-12:
        return 0.0
    return min(0.5 * full, max_fraction)


# ---------------------------------------------------------------------------
# One-call paper advisor
# ---------------------------------------------------------------------------

def advise(price_returns: Sequence[float],
           win_prob: Optional[float] = None,
           win_loss_ratio: float = 1.5,
           confidence_threshold: float = DEFAULT_CONFIDENCE_THRESHOLD,
           max_kelly_fraction: float = DEFAULT_MAX_KELLY_FRACTION,
           seed: int = 7) -> Dict[str, object]:
    """Return a paper-only recommendation dict. Never places an order.

    Fields:
      regime            -- one of STATE_LABELS (or "UNKNOWN" if fit impossible)
      confidence        -- strongest regime posterior on the latest bar
      action            -- "PASS" (gate met) or "SKIP" (held)
      gate_reason       -- human-readable gate line
      size_fraction     -- half-Kelly share of bankroll, capped;0.0 when held
      live_orders       -- always0 (module contract)
      paper_only        -- True (safety marker consumed by callers/tests)
    """
    result: Dict[str, object] = {
        "regime": "UNKNOWN",
        "confidence": 0.0,
        "action": "SKIP",
        "gate_reason": "HELD: insufficient data",
        "size_fraction": 0.0,
        "live_orders": 0,
        "paper_only": True,
    }
    obs = [float(x) for x in price_returns]
    if len(obs) < 16:
        result["gate_reason"] = "HELD: window too short for regime fit"
        return result

    model = fit_hmm(obs, n_states=min(N_STATES, max(2, len(obs) // 4)), seed=seed)
    labels = label_states(model)
    post = posteriors(obs, model)
    last = post[-1]
    # Aggregate posteriors across raw states that share a label.
    agg: Dict[str, float] = {lab: 0.0 for lab in STATE_LABELS}
    for j, lab in labels.items():
        agg[lab] += last[int(j)]
    best_label = max(agg, key=agg.get)
    confidence = agg[best_label]

    passed, reason = entry_gate(confidence, confidence_threshold)
    result["regime"] = best_label
    result["confidence"] = round(confidence, 4)
    result["gate_reason"] = reason

    if passed and win_prob is not None:
        size = half_kelly(win_prob, win_loss_ratio, max_kelly_fraction)
        result["action"] = "PASS" if size > 0.0 else "SKIP"
        if size <= 0.0:
            result["gate_reason"] = reason + " | half_kelly=0 (no positive edge)"
        result["size_fraction"] = size
    elif passed:
        result["action"] = "PASS"
        result["gate_reason"] = reason + " | size withheld: no edge estimate supplied"
        result["size_fraction"] = 0.0
    return result
