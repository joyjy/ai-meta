#!/usr/bin/env python3
"""Smoke tests for check-docs-hygiene plan filtering, branch matching, and orphan review notes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-docs-hygiene")


class CheckDocsHygieneTest(unittest.TestCase):

    def test_splits_matched_stale_future_plans_and_detects_orphan_notes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "docs" / "plan" / "dispatch").mkdir(parents=True)
            (repo / "docs" / "plan" / "future").mkdir(parents=True)
            subprocess.run(["git", "init", "-b", "feat/cool-widget", str(repo)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True)

            # Ignored navigation and future plans
            (repo / "docs" / "plan" / "index.md").write_text("# index\n", encoding="utf-8")
            (repo / "docs" / "plan" / "future-vision.md").write_text("# future\n", encoding="utf-8")
            (repo / "docs" / "plan" / "future" / "later.md").write_text("# later\n", encoding="utf-8")
            (repo / "docs" / "plan" / "tagged.md").write_text("---\nstatus: future\n---\n# tagged\n", encoding="utf-8")

            # Actionable tracked plans: one matching branch slug, one stale
            matched = repo / "docs" / "plan" / "cool-widget.md"
            matched.write_text("# cool widget\n", encoding="utf-8")
            stale = repo / "docs" / "plan" / "dispatch" / "old-task.md"
            stale.write_text("# old task\n", encoding="utf-8")

            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

            # Set stale plan mtime to 10 days ago
            old_ts = time.time() - 10 * 86400
            os.utime(stale, (old_ts, old_ts))

            # Add an untracked dispatch plan (changed in working tree -> matched & tracked=False)
            untracked = repo / "docs" / "plan" / "dispatch" / "draft-run.md"
            untracked.write_text("# draft\n", encoding="utf-8")

            # Prepare doc-review store with one alive file and one missing file
            alive_doc = Path(tmp) / "alive.html"
            alive_doc.write_text("<h1>alive</h1>", encoding="utf-8")
            missing_doc = Path(tmp) / "gone.html"
            store = Path(tmp) / "notes.json"
            store.write_text(json.dumps({
                "version": 1,
                "files": {
                    str(alive_doc): {"path": str(alive_doc), "notes": [{"id": "1", "comment": "keep"}]},
                    str(missing_doc): {"path": str(missing_doc), "notes": [{"id": "2", "comment": "orphan"}]},
                },
            }), encoding="utf-8")

            env = dict(os.environ)
            env["DOC_REVIEW_STORE"] = str(store)
            proc = subprocess.run([sys.executable, str(SCRIPT), str(repo)],
                                  capture_output=True, text=True, check=False, env=env)
            self.assertEqual(0, proc.returncode, proc.stderr)
            data = json.loads(proc.stdout)

            self.assertEqual(3, data["future_plans_total"])
            self.assertEqual(3, data["pending_plans_total"])
            matched_by_path = {item["path"]: item for item in data["matched_plans"]}
            self.assertEqual({"docs/plan/cool-widget.md", "docs/plan/dispatch/draft-run.md"}, set(matched_by_path))
            self.assertTrue(matched_by_path["docs/plan/cool-widget.md"]["tracked"])
            self.assertFalse(matched_by_path["docs/plan/dispatch/draft-run.md"]["tracked"])
            self.assertEqual(["docs/plan/dispatch/old-task.md"], [item["path"] for item in data["stale_plans"]])
            self.assertEqual([{"path": str(missing_doc), "notes": 1}], data["orphan_review_notes"])
            self.assertIn("doc-arch-review", data["triggers"])


if __name__ == "__main__":
    unittest.main()
