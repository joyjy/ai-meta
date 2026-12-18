#!/usr/bin/env python3
"""Regression for status line errors: malformed fields must not leak errors or a non-zero exit."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ENTRY = Path(__file__).with_name("claude-statusline")


class StatuslineTest(unittest.TestCase):

    def test_malformed_fields_are_hidden_and_quota_is_cached(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            beacon = Path(tmp) / "Library/Application Support/agent-pulse/beacon"
            beacon.mkdir(parents=True)
            payload = {"cwd": tmp, "context_window": {"used_percentage": "abc"}, "cost": {"total_cost_usd": "n/a"},
                       "rate_limits": {"seven_day": {"used_percentage": 95.4, "resets_at": int(time.time()) + 7200}}}
            proc = subprocess.run([str(ENTRY)], input=json.dumps(payload), text=True, capture_output=True,
                                  env={**os.environ, "HOME": tmp}, timeout=10)
            self.assertEqual((0, ""), (proc.returncode, proc.stderr))
            self.assertIn("7d:", proc.stdout)
            self.assertNotIn("ctx:", proc.stdout)
            cache = json.loads((beacon / "claude-quota.json").read_text())
            self.assertEqual(("beacon.claude-quota.v1", 95), (cache["schema"], cache["used_percent"]))

    def test_permission_mode_badge_rendered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            payload = {"cwd": tmp, "permission_mode": "bypassPermissions"}
            proc = subprocess.run([str(ENTRY)], input=json.dumps(payload), text=True, capture_output=True,
                                  env={**os.environ, "HOME": tmp}, timeout=10)
            self.assertEqual((0, ""), (proc.returncode, proc.stderr))
            self.assertIn("[bypass]", proc.stdout)
            self.assertIn("\x1b[31m[bypass]\x1b[0m", proc.stdout)


if __name__ == "__main__":
    unittest.main()
