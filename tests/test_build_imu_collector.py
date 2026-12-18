"""Tests for standalone Collector build provenance."""

import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.build_imu_collector import _build_commit


class BuildCollectorProvenanceTests(unittest.TestCase):
    def test_clean_worktree_uses_git_head(self) -> None:
        with patch(
            "scripts.build_imu_collector.subprocess.run",
            side_effect=[
                subprocess.CompletedProcess([], 0, "a" * 40 + "\n", ""),
                subprocess.CompletedProcess([], 0, "", ""),
            ],
        ):
            self.assertEqual(_build_commit(Path(".")), "a" * 40)

    def test_dirty_worktree_marks_git_head_dirty(self) -> None:
        with patch(
            "scripts.build_imu_collector.subprocess.run",
            side_effect=[
                subprocess.CompletedProcess([], 0, "b" * 40 + "\n", ""),
                subprocess.CompletedProcess([], 0, " M collector/imu_collector/cli.py\n", ""),
            ],
        ):
            self.assertEqual(_build_commit(Path(".")), "b" * 40 + "-dirty")

    def test_explicit_commit_also_reflects_dirty_worktree_without_duplicate_suffix(self) -> None:
        with patch(
            "scripts.build_imu_collector.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, "?? untracked.py\n", ""),
        ):
            self.assertEqual(_build_commit(Path("."), "c" * 40), "c" * 40 + "-dirty")
        with patch(
            "scripts.build_imu_collector.subprocess.run",
            return_value=subprocess.CompletedProcess([], 0, " M modified.py\n", ""),
        ):
            self.assertEqual(_build_commit(Path("."), "d" * 40 + "-dirty"), "d" * 40 + "-dirty")


if __name__ == "__main__":
    unittest.main()
