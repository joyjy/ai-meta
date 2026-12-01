#!/usr/bin/env python3
"""Smoke test for `session-corrections dispatch --dry-run`, the path that decides which audits spend tokens."""

from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
import unittest

ENTRY = Path(__file__).with_name("session-corrections")
STUB_GTD = """#!/usr/bin/env python3
import json, sys
args, root = sys.argv[1:], {root!r}
project = {{"abbr": "amt", "entry": root + "/work/proj/index.md"}}
hit = args[-2:] == ["--abbr", "amt"] or args[-2:] == ["--cwd", root + "/work/proj"]
print(json.dumps({{"status": "OK", "projects": [project] if hit else []}}))
"""


class DispatchDryRunTest(unittest.TestCase):

    def test_dispatch_skips_settled_sessions_and_caps_audits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            (home / "work/proj").mkdir(parents=True)
            gtd = home / "gtd"
            gtd.write_text(STUB_GTD.format(root=str(home)), encoding="utf-8")
            gtd.chmod(0o755)
            now_ms, old = int(time.time() * 1000), time.time() - 3 * 3600
            threads = {
                # thread: (cwd, opening request, later user messages, idle, days ago)
                "t-audited": ("work/proj", "task", ["不对"], True, 0),
                "t-registered": ("work/proj", "task", ["不对"], True, 0),
                "t-active": ("work/proj", "task", ["不对"], False, 0),
                "t-planned": ("work", "$load-context amt", ["不对", "又错了"], True, 0),
                "t-capped": ("work/proj", "task", ["不对"], True, 0),
                # Still updated now, but its correction is older than the window: not a candidate at all.
                "t-old": ("work/proj", "task", ["不对"], True, 5),
            }
            (home / ".codex").mkdir()
            with sqlite3.connect(home / ".codex/state_5.sqlite") as db:
                db.execute("CREATE TABLE threads (id TEXT, title TEXT, cwd TEXT, rollout_path TEXT, "
                           "first_user_message TEXT, thread_source TEXT, created_at_ms INTEGER, "
                           "updated_at_ms INTEGER)")
                for thread_id, (cwd, opening, later, idle, days_ago) in threads.items():
                    rollout = home / f"{thread_id}.jsonl"
                    stamp = (datetime.now(timezone.utc) - timedelta(days=days_ago)).isoformat()
                    rollout.write_text("".join(json.dumps({
                        "type": "response_item", "timestamp": stamp,
                        "payload": {"type": "message", "role": "user",
                                    "content": [{"type": "input_text", "text": text}]},
                    }) + "\n" for index, text in enumerate([opening, *later])), encoding="utf-8")
                    if idle:
                        os.utime(rollout, (old, old))
                    db.execute("INSERT INTO threads VALUES (?, ?, ?, ?, ?, 'user', ?, ?)",
                               (thread_id, thread_id, str(home / cwd), str(rollout), opening, now_ms, now_ms))
            audit_root = home / "audits"
            (audit_root / "a1").mkdir(parents=True)
            (audit_root / "a1/receipt.json").write_text(json.dumps({"thread_id": "t-audited"}), encoding="utf-8")
            (home / ".ai/frictions").mkdir(parents=True)
            (home / ".ai/frictions/occurrences.jsonl").write_text(
                json.dumps({"signature": "x", "session": "t-registered"}) + "\n", encoding="utf-8")

            result = subprocess.run(
                [str(ENTRY), "dispatch", "--dry-run", "--max", "1", "--home", str(home),
                 "--audit-root", str(audit_root), "--gtd", str(gtd)],
                capture_output=True, text=True, env={**os.environ, "AI_META_USAGE_DIR": str(home / "usage")})
            self.assertEqual(0, result.returncode, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(
                {"t-audited": "already_audited", "t-registered": "friction_registered",
                 "t-active": "still_active", "t-capped": "over_max"},
                {row["thread_id"]: row["reason"] for row in payload["skipped"]})
            # Opened in a parent folder, the session is audited in its routed project's directory.
            [planned] = payload["planned"]
            self.assertEqual(("t-planned", "amt", str(home / "work/proj"), "dry_run"),
                             (planned["thread_id"], planned["route"], planned["project_cwd"], planned["result"]))


if __name__ == "__main__":
    unittest.main()
