from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from one_roof_safe_paths import safe_report_output_path  # noqa: E402


class SafeReportOutputPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name).resolve()
        self.repo = base / "repo"
        self.repo.mkdir()
        self.outside = base / "outside"
        self.outside.mkdir()

    def _accepts(self, path: Path) -> Path:
        return safe_report_output_path(path, repository_root=self.repo)

    def _rejects(self, path: Path) -> None:
        with self.assertRaises(ValueError):
            self._accepts(path)

    def test_external_file_is_accepted_and_returned_absolute(self) -> None:
        target = self.outside / "report.json"
        result = self._accepts(target)
        self.assertTrue(result.is_absolute())
        self.assertEqual(result, target)

    def test_nonexistent_nested_external_path_is_accepted_without_creating_it(self) -> None:
        target = self.outside / "deep" / "er" / "report.json"
        self.assertEqual(self._accepts(target), target)
        self.assertFalse((self.outside / "deep").exists())

    def test_direct_repository_file_is_rejected(self) -> None:
        self._rejects(self.repo / "report.json")

    def test_nested_repository_file_is_rejected(self) -> None:
        self._rejects(self.repo / "state" / "report.json")

    def test_repository_root_itself_is_rejected(self) -> None:
        self._rejects(self.repo)

    def test_relative_path_resolving_into_repository_is_rejected(self) -> None:
        cwd = os.getcwd()
        self.addCleanup(os.chdir, cwd)
        os.chdir(self.repo)
        self._rejects(Path("report.json"))

    def test_symlinked_file_pointing_into_repository_is_rejected(self) -> None:
        link = self.outside / "link.json"
        try:
            link.symlink_to(self.repo / "report.json")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self._rejects(link)

    def test_symlinked_directory_pointing_into_repository_is_rejected(self) -> None:
        link_dir = self.outside / "linked-dir"
        try:
            link_dir.symlink_to(self.repo, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self._rejects(link_dir / "report.json")

    def test_repository_path_reached_through_repo_symlink_root_is_rejected(self) -> None:
        alias_root = self.outside / "repo-alias"
        try:
            alias_root.symlink_to(self.repo, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self._rejects(alias_root / "report.json")

    def test_symlinked_repository_root_still_guards_direct_paths(self) -> None:
        repo_alias = self.outside / "repo-root-alias"
        try:
            repo_alias.symlink_to(self.repo, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        result = safe_report_output_path(
            self.outside / "report.json", repository_root=repo_alias
        )
        self.assertEqual(result, self.outside / "report.json")
        with self.assertRaises(ValueError):
            safe_report_output_path(self.repo / "report.json", repository_root=repo_alias)

    def test_lexically_repository_named_link_to_external_target_is_rejected(self) -> None:
        # Policy is conservative: any destination spelled inside the checkout is refused,
        # even if it is a symlink whose target lies outside.
        link = self.repo / "external-link.json"
        try:
            link.symlink_to(self.outside / "report.json")
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"symlinks unavailable: {exc}")
        self._rejects(link)


if __name__ == "__main__":
    unittest.main()
