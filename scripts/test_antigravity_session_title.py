#!/usr/bin/env python3
"""Main-path regression for updating an Antigravity session title annotation."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "antigravity-session-title"


class AntigravitySessionTitleTest(unittest.TestCase):
    def run_cli(
        self,
        app_data: Path,
        session_id: str,
        *extra_args: str,
    ) -> subprocess.CompletedProcess[str]:
        env = dict(
            os.environ,
            ANTIGRAVITY_CONVERSATION_ID=session_id,
            ANTIGRAVITY_APP_DATA_DIR=str(app_data),
            AI_META_USAGE_DIR=str(app_data / "usage"),
        )
        return subprocess.run(
            [str(SCRIPT), *extra_args],
            capture_output=True,
            text=True,
            env=env,
        )

    def test_updates_exact_annotation_preserves_other_fields_and_records_usage(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            app_data = Path(temporary)
            (app_data / "conversations").mkdir()
            (app_data / "conversations" / "abc-123.db").write_bytes(b"")
            ann_dir = app_data / "annotations"
            ann_dir.mkdir()
            target = ann_dir / "abc-123.pbtxt"
            other = ann_dir / "other.pbtxt"
            target.write_text('title:"Old Title"\ncustom_flag:true\n', encoding="utf-8")
            other.write_text('title:"Keep Me"\n', encoding="utf-8")

            dry = self.run_cli(app_data, "abc-123", "set", "--title", "Preview", "--dry-run")
            self.assertEqual(0, dry.returncode, dry.stderr)
            self.assertTrue(json.loads(dry.stdout)["dry_run"])
            self.assertIn('title:"Old Title"', target.read_text(encoding="utf-8"))

            result = self.run_cli(app_data, "abc-123", "set", "--title", '[amt][1120]  接入 "AGY" \\ 测试')
            self.assertEqual(0, result.returncode, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual("matched", payload["readback"])
            self.assertEqual('[amt][1120] 接入 "AGY" \\ 测试', payload["title"])

            content = target.read_text(encoding="utf-8")
            self.assertIn('title:"[amt][1120] 接入 \\"AGY\\" \\\\ 测试"', content)
            self.assertIn("custom_flag:true", content)
            self.assertEqual('title:"Keep Me"\n', other.read_text(encoding="utf-8"))

            missing = self.run_cli(app_data, "missing-session", "set", "--title", "x")
            self.assertNotEqual(0, missing.returncode)
            self.assertEqual("session_not_found", json.loads(missing.stderr)["category"])

            usage = self.run_cli(app_data, "abc-123", "usage")
            self.assertEqual(0, usage.returncode, usage.stderr)
            usage_log = (app_data / "usage" / "antigravity-session-title.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("AGY", usage_log)
            self.assertEqual(3, json.loads(usage.stdout)["commands"]["set"]["calls"])


if __name__ == "__main__":
    unittest.main()
