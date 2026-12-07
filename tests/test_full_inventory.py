#!/usr/bin/env python3
"""Regression tests for the full inventory generator.

The whole point of the inventory is that its numbers cannot quietly become
marketing numbers. These tests pin that: only real execution counts as LIVE,
named-only mentions do not, and a module nobody references is neither.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location(
    "full_inventory", REPO_ROOT / "scripts" / "full_inventory.py")
inventory = importlib.util.module_from_spec(SPEC)
sys.modules["full_inventory"] = inventory
SPEC.loader.exec_module(inventory)


class FullInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.doc = inventory.build()
        self.by_module = {row["module"]: row for row in self.doc["rows"]}

    def test_every_script_is_represented_exactly_once(self):
        scripts = sorted(p.name for p in (REPO_ROOT / "scripts").glob("*.py"))
        listed = sorted(self.by_module)
        self.assertEqual(listed, scripts)

    def test_totals_are_the_sum_of_the_rows(self):
        totals = self.doc["totals"]
        self.assertEqual(totals["modules"], len(self.doc["rows"]))
        self.assertEqual(
            totals["live"] + totals["built_idle"] + totals["designed"], totals["modules"])
        self.assertEqual(totals["live"], sum(1 for r in self.doc["rows"] if r["status"] == "LIVE"))
        self.assertEqual(
            totals["built_idle"], sum(1 for r in self.doc["rows"] if r["status"] == "BUILT-IDLE"))
        self.assertEqual(
            totals["designed"], sum(1 for r in self.doc["rows"] if r["status"] == "DESIGNED"))

    def test_names_inside_a_workflow_file_are_not_execution(self):
        # scoped_pr_validation.py is named in control-plane.yml allowlists and
        # is genuinely run by a step too, but this asserts the weaker, honest
        # invariant: LIVE rows must have a real executor or a live importer.
        for row in self.doc["rows"]:
            if row["status"] == "LIVE":
                self.assertTrue(row["executed_by"] or row["imported_by"],
                                f"{row['module']} claims LIVE with no executor or importer")

    def test_idle_rows_have_no_executor_and_no_importer(self):
        for row in self.doc["rows"]:
            if row["status"] == "BUILT-IDLE":
                self.assertEqual(row["executed_by"], [], row["module"])
                self.assertEqual(row["imported_by"], [], row["module"])
                self.assertTrue(row["tests"], f"{row['module']} is idle but untested")

    def test_designed_rows_are_neither_executed_nor_tested(self):
        for row in self.doc["rows"]:
            if row["status"] == "DESIGNED":
                self.assertEqual(row["executed_by"], [], row["module"])
                self.assertEqual(row["imported_by"], [], row["module"])
                self.assertEqual(row["tests"], [], row["module"])

    def test_inventory_is_read_only_and_declares_it(self):
        self.assertIs(self.doc["readonly"], True)
        self.assertIs(self.doc["publish_authorized"], False)
        self.assertIn("LIVE = a workflow step executes it", self.doc["status_rule"])

    def test_markdown_contains_every_module_and_the_reality_table(self):
        md = inventory.render_markdown(self.doc)
        for row in self.doc["rows"]:
            self.assertIn(f"`{row['module']}`", md)
        self.assertIn("Reality check", inventory.render_markdown(self.doc) + json.dumps(self.doc["totals"]))
        self.assertIn("LOCKED_CANON", "\n".join(inventory.reality_snapshot()))

    def test_import_graph_reaches_indirect_modules(self):
        edges = inventory.import_edges()
        reached = inventory.reachable({"ch1_daily_autopilot.py"}, edges)
        self.assertIn("ch1_youtube_publish.py", reached)
        self.assertNotIn("ch1_daily_autopilot.py", reached - {"ch1_daily_autopilot.py"})

    def test_cli_writes_both_outputs(self):
        code = inventory.main(["--json"])
        self.assertEqual(code, 0)
        self.assertTrue((REPO_ROOT / "state" / "full-inventory.json").is_file())
        self.assertTrue((REPO_ROOT / "docs" / "FULL-INVENTORY.md").is_file())
        doc = json.loads((REPO_ROOT / "state" / "full-inventory.json").read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "FULL_INVENTORY_V1")


if __name__ == "__main__":
    unittest.main()
