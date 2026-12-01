#!/usr/bin/env python3
"""Regression test for the personal preferences synchronizer."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "sync-conventions.sh"


class SyncConventionsTest(unittest.TestCase):

    def test_personal_parent_only_includes_default_preferences(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            projects = home / "Documents" / "projects"
            projects.mkdir(parents=True)
            agents = projects / "AGENTS.md"
            agents.write_text(
                "# Projects\n\n"
                "<!-- coding-conventions:begin preferences -->\n"
                "stale\n"
                "<!-- coding-conventions:end preferences -->\n",
                encoding="utf-8",
            )

            proc = subprocess.run(
                [str(SYNC)],
                cwd=ROOT,
                env={**os.environ, "HOME": str(home)},
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(0, proc.returncode, proc.stderr)
            content = agents.read_text(encoding="utf-8")
            self.assertTrue(content.startswith("# Projects\n\n"))
            self.assertIn("# 通用个人偏好", content)
            self.assertIn("# Java 个人偏好", content)
            self.assertIn("# Review 个人偏好", content)
            self.assertNotIn("# Pitfall Watch", content)
            self.assertNotIn("# Temporary Pitfalls", content)
            self.assertNotIn("stale", content)


if __name__ == "__main__":
    unittest.main()
