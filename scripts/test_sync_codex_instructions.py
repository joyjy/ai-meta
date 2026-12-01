#!/usr/bin/env python3
"""Smoke test for sync-codex-instructions through its real command entry."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest

ENTRY = Path(__file__).with_name("sync-codex-instructions")


class SyncCodexInstructionsTest(unittest.TestCase):

    def run_entry(self, root: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([str(ENTRY), "sync", "--source", str(root / "codex.md"),
                               "--config", str(root / "config.toml"), *args],
                              capture_output=True, text=True,
                              env={**os.environ, "AI_META_USAGE_DIR": str(root / "usage")})

    def test_sync_keeps_other_settings_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "codex.md").write_text("# Codex\n\n- rule with `code` and \"quotes\"\n", encoding="utf-8")
            original = 'model = "gpt-6.2-sol"\n\n[features]\ngoals = true\n'
            config = root / "config.toml"
            config.write_text(original, encoding="utf-8")

            self.assertTrue(json.loads(self.run_entry(root, "--dry-run").stdout)["changed"])
            self.assertEqual(original, config.read_text(encoding="utf-8"))

            first = self.run_entry(root)
            self.assertEqual(0, first.returncode, first.stderr)
            parsed = tomllib.loads(config.read_text(encoding="utf-8"))
            self.assertEqual("# Codex\n\n- rule with `code` and \"quotes\"\n", parsed["developer_instructions"])
            self.assertEqual(("gpt-6.2-sol", True), (parsed["model"], parsed["features"]["goals"]))
            self.assertFalse(json.loads(self.run_entry(root).stdout)["changed"])

            # A hand-written key outside the block is the user's; refuse rather than shadow it.
            config.write_text('developer_instructions = "mine"\n' + original, encoding="utf-8")
            refused = self.run_entry(root)
            self.assertEqual(2, refused.returncode)
            self.assertIn("outside the ai-meta block", refused.stderr)


if __name__ == "__main__":
    unittest.main()
