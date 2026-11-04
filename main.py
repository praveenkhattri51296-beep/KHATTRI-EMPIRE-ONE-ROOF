#!/usr/bin/env python3
"""Fail-closed, dry-run-only preflight. No YouTube API or upload mode."""
from __future__ import annotations

import argparse
import re

SLUG_PATTERN = re.compile(r"[a-z0-9](?:[a-z0-9_-]{0,78}[a-z0-9])?\Z")


def validate_slug(value: str) -> str:
    if not isinstance(value, str) or not SLUG_PATTERN.fullmatch(value):
        raise ValueError(
            "slug must be 1-80 lowercase letters, digits, underscores, or hyphens; "
            "it must start and end with a letter or digit"
        )
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dry-run-only preflight")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not args.dry_run:
        parser.error("Dry-run only; pass --dry-run. Upload is not implemented.")

    try:
        slug = validate_slug(args.slug)
    except ValueError as exc:
        parser.error(str(exc))

    print("SAFE PREFLIGHT — DRY RUN ONLY")
    print(f"Candidate slug: {slug}")
    print("No YouTube API request, credential access, or upload was made.")
    print("Input-format validation only; video/QC/rights gates are not implemented yet.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
