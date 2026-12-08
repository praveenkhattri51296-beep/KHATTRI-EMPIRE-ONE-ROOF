#!/usr/bin/env python3
"""Verify the 4th brain's weights exist before anyone claims they do.

The owner asked for `strata-engine/Qwen4-35B-A3B-Strata` as a local fallback
brain on free Kaggle/Colab T4. Nobody should write "wired" until two separate
facts are checked, and this script checks exactly those two:

  1. **The weights are real and fetchable** — the Hugging Face model repo
     resolves and its file list is readable with the owner's token.
  2. **A free GPU can actually run it** — the total weight size is compared
     against the ~11.5 GB the owner was told, and against a T4's usable VRAM.

What it deliberately does NOT do
--------------------------------
* it does not download the weights (that belongs on Colab, not in CI);
* it does not launch a tunnel or claim a GPU exists (only the owner's Colab
  runtime can attest that, via `QWEN_TUNNEL_PROOF`);
* it never prints a token.

Exit codes: 0 = verified, 1 = could not verify (reason printed), 2 = weights
real but too big for the stated free GPU.

    python -B scripts/qwen_local_brain.py --verify
    python -B scripts/qwen_local_brain.py --verify --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from typing import Any

ROOT_REPO = "strata-engine/Qwen4-35B-A3B-Strata"
HUB = "https://huggingface.co"
EXPECTED_GB = 11.49          # owner-stated compact pack
T4_USABLE_VRAM_GB = 15.0     # free Colab/Kaggle T4 usable budget after overhead
T4_TOTAL_VRAM_GB = 16.0
PARAM_COUNT = 35_000_000_000   # Qwen "35B" (MoE, ~3B active)
Q4_TARGET_BITS = 4.0           # 4-bit quantisation is the usual free-GPU fit

# Filename hints for the precision a pack was saved in. Only a hint: the real
# answer is bytes-per-parameter, which is computed below and reported.
_PRECISION_HINTS = (
    ("fp8", 8.0), ("f8", 8.0), ("e4m3", 8.0),
    ("bf16", 16.0), ("f16", 16.0), ("fp16", 16.0), ("float16", 16.0),
    ("fp32", 32.0), ("f32", 32.0),
    ("q8", 8.0), ("q6", 6.0), ("q5", 5.0), ("q4", 4.0), ("q3", 3.0), ("q2", 2.0),
)


def _token() -> str | None:
    for name in ("HF_TOKEN", "HUGGINGFACE_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def _get(path: str, token: str | None, *, timeout: float = 30.0) -> Any:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(HUB + path, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def verify(repo: str = ROOT_REPO, *, token: str | None = None) -> dict[str, Any]:
    """Return an honest verdict. Never raises for expected network failures."""
    token = token if token is not None else _token()
    result: dict[str, Any] = {
        "repo": repo,
        "token_present": bool(token),
        "weights_exist": False,
        "weights_supported": False,
        "files": 0,
        "total_bytes": 0,
        "total_gb": 0.0,
        "matches_stated_size": False,
        "fits_free_t4": False,
        "gpu_attested": bool(os.environ.get("QWEN_TUNNEL_PROOF")),
        "verdict": "UNVERIFIED",
        "reasons": [],
        "paid_service_used": False,
    }
    try:
        info = _get(f"/api/models/{repo}", token)
    except urllib.error.HTTPError as exc:
        result["reasons"].append(f"repo_http_{exc.code}")
        return result
    except (urllib.error.URLError, OSError, ValueError) as exc:
        result["reasons"].append(f"repo_unreachable:{type(exc).__name__}")
        return result

    if isinstance(info, dict) and info.get("error"):
        result["reasons"].append(f"repo_error:{str(info['error'])[:80]}")
        return result
    result["weights_exist"] = True
    result["license"] = (info or {}).get("cardData", {}).get("license") or info.get("license")
    result["gated"] = bool((info or {}).get("gated"))

    try:
        tree = _get(f"/api/models/{repo}/tree/main", token)
    except urllib.error.HTTPError as exc:
        result["reasons"].append(f"tree_http_{exc.code}")
        return result
    except (urllib.error.URLError, OSError, ValueError) as exc:
        result["reasons"].append(f"tree_unreachable:{type(exc).__name__}")
        return result

    weight_suffixes = (".safetensors", ".bin", ".gguf", ".pt", ".pth", ".onnx")
    total = 0
    files = 0
    weight_names: list[str] = []
    for row in tree if isinstance(tree, list) else []:
        if not isinstance(row, dict) or row.get("type") != "file":
            continue
        path = str(row.get("path") or "")
        if not path.lower().endswith(weight_suffixes):
            continue
        files += 1
        weight_names.append(path)
        total += int(row.get("size") or 0)
    result["files"] = files
    result["weight_names"] = weight_names
    result["total_bytes"] = total
    result["total_gb"] = round(total / 1_000_000_000, 2)
    result["weights_supported"] = files > 0
    if files == 0:
        result["reasons"].append("no_weight_files_listed")

    # Compact-pack claim: within 20% of the stated 11.49 GB.
    if total:
        result["matches_stated_size"] = abs(result["total_gb"] - EXPECTED_GB) <= EXPECTED_GB * 0.2
    if not result["matches_stated_size"]:
        result["reasons"].append("size_differs_from_stated_11.49GB")

    # A 35B-A3B MoE at ~11.5 GB of weights can *stream* on 16 GB, but the KV
    # cache and activation headroom are what actually decide it. Be strict.
    result["fits_free_t4"] = 0 < result["total_gb"] <= T4_USABLE_VRAM_GB

    if result["weights_exist"] and result["weights_supported"] and result["fits_free_t4"]:
        result["verdict"] = "WEIGHTS_VERIFIED"
    elif result["weights_exist"] and result["weights_supported"]:
        result["verdict"] = "TOO_BIG_FOR_FREE_T4"
        result["reasons"].append(f"{result['total_gb']}GB_weights_vs_{T4_USABLE_VRAM_GB}GB_budget")
    else:
        result["verdict"] = "WEIGHTS_NOT_FOUND"
    return result


def quant_plan(result: dict[str, Any], *, params: int = PARAM_COUNT) -> dict[str, Any]:
    """What would a 4-bit pack of this model weigh, and would it fit a free T4?

    This is arithmetic on measured bytes, not a guess: bits-per-weight is derived
    from the real file sizes and the model's parameter count, then the Q4 size is
    that same byte count scaled to 4 bits. The answer says FITS only when the
    scaled number is inside the T4 budget, and it always reports the inputs so a
    wrong assumption is visible instead of hidden.
    """
    plan: dict[str, Any] = {
        "params": params,
        "measured_gb": result.get("total_gb") or 0.0,
        "inferred_bits": None,
        "precision_hint": None,
        "q8_gb_estimate": None,
        "q4_gb_estimate": None,
        "q3_gb_estimate": None,
        "bits_that_fit_t4": None,
        "fits_free_t4_q4": False,
        "fits_free_t4_q3": False,
        "verdict": "UNKNOWN",
        "method": "bytes_per_param = total_bytes / params; q4 = total * (4 / bits)",
        "paid_service_used": False,
    }
    total_bytes = int(result.get("total_bytes") or 0)
    if total_bytes <= 0 or not result.get("weights_supported"):
        plan["verdict"] = "NO_WEIGHTS"
        return plan

    plan["inferred_bits"] = round(total_bytes * 8 / params, 2)
    names = " ".join(str(name).lower() for name in result.get("weight_names") or [])
    for hint, bits in _PRECISION_HINTS:
        if hint in names:
            plan["precision_hint"] = f"{hint}={bits:g}bit"
            break

    bits = plan["inferred_bits"] or 0.0
    if not 1.0 <= bits <= 40.0:
        plan["verdict"] = "IMPLAUSIBLE_BITS_PER_WEIGHT"
        return plan

    def _scaled(target_bits: float) -> float:
        return round(total_bytes * (target_bits / bits) / 1_000_000_000, 2)

    plan["q8_gb_estimate"] = _scaled(8.0)
    plan["q4_gb_estimate"] = _scaled(Q4_TARGET_BITS)
    plan["q3_gb_estimate"] = _scaled(3.0)
    plan["fits_free_t4_q4"] = 0 < plan["q4_gb_estimate"] <= T4_USABLE_VRAM_GB
    plan["fits_free_t4_q3"] = 0 < plan["q3_gb_estimate"] <= T4_USABLE_VRAM_GB
    # The honest inverse question: how many bits per weight would fit the card?
    plan["bits_that_fit_t4"] = round(bits * T4_USABLE_VRAM_GB / plan["measured_gb"], 2)
    if plan["fits_free_t4_q4"]:
        plan["verdict"] = "Q4_FITS_FREE_T4"
    elif plan["fits_free_t4_q3"]:
        plan["verdict"] = "Q3_FITS_FREE_T4"
    else:
        plan["verdict"] = "STILL_TOO_BIG_EVEN_Q3"
    return plan


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--repo", default=ROOT_REPO)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--quant", action="store_true",
                        help="also print the 4-bit size plan (arithmetic on measured bytes)")
    args = parser.parse_args(argv)

    doc = verify(args.repo)
    if args.quant:
        doc["quant"] = quant_plan(doc)
    if args.json:
        print(json.dumps(doc, indent=2, sort_keys=True))
    else:
        print(f"QWEN_VERIFY repo={doc['repo']} verdict={doc['verdict']} "
              f"files={doc['files']} gb={doc['total_gb']} fits_t4={doc['fits_free_t4']}")
        for reason in doc["reasons"]:
            print("  reason:", reason)
        plan = doc.get("quant")
        if plan:
            print(f"QWEN_Q4 measured_gb={plan['measured_gb']} "
                  f"bits_per_weight={plan['inferred_bits']} "
                  f"q4_gb={plan['q4_gb_estimate']} q3_gb={plan['q3_gb_estimate']} "
                  f"fits_t4_q4={plan['fits_free_t4_q4']} fits_t4_q3={plan['fits_free_t4_q3']} "
                  f"bits_that_fit={plan['bits_that_fit_t4']} verdict={plan['verdict']}")
            print("  method:", plan["method"])
    return 0 if doc["verdict"] == "WEIGHTS_VERIFIED" else (2 if doc["verdict"] == "TOO_BIG_FOR_FREE_T4" else 1)


if __name__ == "__main__":
    sys.exit(main())
