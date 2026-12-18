#!/usr/bin/env python3
"""Integration tests for consult_wait.py read-only SQLite + kqueue wake-up."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
CONSULT_WAIT_PY = SCRIPTS_DIR / "consult_wait.py"


def _init_runtime_db(db_path: Path, *, question_event: str, topic_id: str = "topic_main") -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
            CREATE TABLE events (
              event_id TEXT PRIMARY KEY,
              type TEXT NOT NULL,
              payload_json TEXT,
              created_at TEXT NOT NULL
            );
            CREATE INDEX events_chat_topic_cursor
              ON events(
                json_extract(payload_json, '$.topicId'),
                created_at DESC,
                event_id DESC
              )
              WHERE type = 'chat.message';
            CREATE TABLE chat_mailbox_entries (
              entry_id TEXT PRIMARY KEY,
              event_id TEXT NOT NULL,
              recipient_client TEXT NOT NULL,
              recipient_session_id TEXT NOT NULL,
              status TEXT NOT NULL,
              claimed_at TEXT,
              claimed_by_session TEXT
            );
            """
        )
        conn.execute(
            "INSERT INTO events (event_id, type, payload_json, created_at) VALUES (?, 'chat.message', ?, ?)",
            (
                question_event,
                json.dumps({"topicId": topic_id, "body": "@codex 顾问请求：测试"}),
                "2026-12-17T07:00:00.000Z",
            ),
        )
        conn.execute(
            "INSERT INTO chat_mailbox_entries VALUES (?, ?, 'codex', 'sess-peer', 'queued', NULL, NULL)",
            ("mbx_req_1", question_event),
        )
        conn.commit()
    finally:
        conn.close()


def _write_fake_rs(script_path: Path, state_path: Path, calls_log: Path) -> None:
    script = f"""#!/usr/bin/env python3
import json, sys
from pathlib import Path

calls_log = Path({str(calls_log)!r})
state = json.loads(Path({str(state_path)!r}).read_text(encoding="utf-8"))
args = sys.argv[1:]
with calls_log.open("a", encoding="utf-8") as fh:
    fh.write(json.dumps(args) + "\\n")

if args[:3] == ["chat", "inbox", "inspect"]:
    inspect_calls = state.get("inspect_calls", [])
    idx = min(state.get("inspect_count", 0), len(inspect_calls) - 1)
    state["inspect_count"] = state.get("inspect_count", 0) + 1
    Path({str(state_path)!r}).write_text(json.dumps(state), encoding="utf-8")
    print(json.dumps(inspect_calls[idx]))
    raise SystemExit(0)

if args[:2] == ["chat", "history"]:
    print(json.dumps({{"items": state.get("history_items", [])}}))
    raise SystemExit(0)

print("unexpected args: " + " ".join(args), file=sys.stderr)
raise SystemExit(1)
"""
    script_path.write_text(script, encoding="utf-8")
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)


class ConsultWaitTest(unittest.TestCase):
    def _make_env(self, tmpdir: Path, *, set_runtime_dir: bool = True) -> dict[str, str]:
        env = os.environ.copy()
        env["AI_META_USAGE_DIR"] = str(tmpdir / "usage")
        if set_runtime_dir:
            env["ROLLERSKATE_RUNTIME_DIR"] = str(tmpdir)
        else:
            env.pop("ROLLERSKATE_RUNTIME_DIR", None)
        return env

    def test_wakes_subsecond_on_wal_reply_without_claiming_mailbox(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "runtime.db"
            _init_runtime_db(db_path, question_event="evt_q1")

            state_path = root / "rs_state.json"
            calls_log = root / "rs_calls.jsonl"
            rs_path = root / "fake-rs"
            state_path.write_text(
                json.dumps(
                    {
                        "inspect_calls": [
                            {
                                "id": "mbx_req_1",
                                "eventId": "evt_q1",
                                "recipient": "codex:sess-peer",
                                "status": "queued",
                                "claimedAt": None,
                                "doorbell": {"status": "sent", "attempts": 1},
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            _write_fake_rs(rs_path, state_path, calls_log)

            reply_written_at: list[float] = []

            def insert_reply_later() -> None:
                time.sleep(0.35)
                conn = sqlite3.connect(db_path)
                try:
                    conn.execute(
                        "INSERT INTO events (event_id, type, payload_json, created_at) "
                        "VALUES (?, 'chat.message', ?, ?)",
                        (
                            "evt_a1",
                            json.dumps(
                                {
                                    "topicId": "topic_main",
                                    "replyToEventId": "evt_q1",
                                    "body": "结论：可行",
                                }
                            ),
                            "2026-12-17T07:00:01.000Z",
                        ),
                    )
                    conn.execute(
                        "INSERT INTO chat_mailbox_entries "
                        "VALUES ('mbx_ans_1', 'evt_a1', 'antigravity', 'sess-asker', 'queued', NULL, NULL)"
                    )
                    conn.commit()
                    reply_written_at.append(time.monotonic())
                finally:
                    conn.close()

            writer = threading.Thread(target=insert_reply_later, daemon=True)
            started = time.monotonic()
            writer.start()
            proc = subprocess.run(
                [
                    sys.executable,
                    str(CONSULT_WAIT_PY),
                    "wait",
                    "mbx_req_1",
                    "--timeout",
                    "10",
                    "--interval",
                    "30",
                    "--rs",
                    str(rs_path),
                ],
                capture_output=True,
                text=True,
                env=self._make_env(root, set_runtime_dir=True),
                timeout=15,
            )
            finished = time.monotonic()
            writer.join(timeout=5)

            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["schema"], "consult-wait.v1")
            self.assertEqual(payload["kind"], "result")
            self.assertEqual(payload["status"], "answered")
            self.assertEqual(payload["entry"], "mbx_req_1")
            self.assertEqual(payload["event"], "evt_q1")
            self.assertEqual(payload["answer_event"], "evt_a1")
            self.assertEqual(payload["recipient"], "codex:sess-peer")
            self.assertFalse(payload["claimed"])
            self.assertEqual(payload["doorbell"], {"status": "sent", "attempts": 1})

            self.assertTrue(reply_written_at, "writer thread should have committed reply")
            wake_latency = finished - reply_written_at[0]
            self.assertLess(wake_latency, 2.0, f"expected wake latency < 2s, got {wake_latency:.3f}s")
            self.assertLess(finished - started, 3.0)

            # Verify zero rs chat history polling calls.
            calls = [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines() if line]
            self.assertEqual(calls, [["chat", "inbox", "inspect", "mbx_req_1"]])

            # Verify zero mailbox claims: every entry stays queued and unclaimed.
            conn = sqlite3.connect(db_path)
            try:
                rows = conn.execute(
                    "SELECT entry_id, status, claimed_at, claimed_by_session "
                    "FROM chat_mailbox_entries ORDER BY entry_id"
                ).fetchall()
            finally:
                conn.close()
            self.assertEqual(
                rows,
                [
                    ("mbx_ans_1", "queued", None, None),
                    ("mbx_req_1", "queued", None, None),
                ],
            )

    def test_timeout_exits_4_and_refreshes_claim_and_doorbell(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db_path = root / "runtime.db"
            _init_runtime_db(db_path, question_event="evt_q2")

            state_path = root / "rs_state.json"
            calls_log = root / "rs_calls.jsonl"
            rs_path = root / "fake-rs"
            state_path.write_text(
                json.dumps(
                    {
                        "inspect_calls": [
                            {
                                "id": "mbx_req_1",
                                "eventId": "evt_q2",
                                "recipient": "codex:sess-peer",
                                "status": "queued",
                                "claimedAt": None,
                                "doorbell": None,
                            },
                            {
                                "id": "mbx_req_1",
                                "eventId": "evt_q2",
                                "recipient": "codex:sess-peer",
                                "status": "claimed",
                                "claimedAt": "2026-12-17T07:00:00.500Z",
                                "doorbell": {"status": "sent", "attempts": 1},
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            _write_fake_rs(rs_path, state_path, calls_log)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(CONSULT_WAIT_PY),
                    "wait",
                    "mbx_req_1",
                    "--timeout",
                    "1",
                    "--interval",
                    "30",
                    "--rs",
                    str(rs_path),
                ],
                capture_output=True,
                text=True,
                env=self._make_env(root, set_runtime_dir=True),
                timeout=10,
            )

            self.assertEqual(proc.returncode, 4, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "no_answer")
            self.assertNotIn("answer_event", payload)
            self.assertTrue(payload["claimed"])
            self.assertEqual(payload["claimed_at"], "2026-12-17T07:00:00.500Z")
            self.assertEqual(payload["doorbell"], {"status": "sent", "attempts": 1})

            calls = [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines() if line]
            self.assertEqual(
                calls,
                [
                    ["chat", "inbox", "inspect", "mbx_req_1"],
                    ["chat", "inbox", "inspect", "mbx_req_1"],
                ],
            )

    def test_falls_back_to_rs_history_when_no_runtime_db(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            state_path = root / "rs_state.json"
            calls_log = root / "rs_calls.jsonl"
            rs_path = root / "fake-rs"
            state_path.write_text(
                json.dumps(
                    {
                        "inspect_calls": [
                            {
                                "id": "mbx_req_3",
                                "eventId": "evt_q3",
                                "recipient": "codex:sess-peer",
                                "status": "claimed",
                                "claimedAt": "2026-12-17T07:00:00.000Z",
                                "doorbell": {"status": "sent", "attempts": 1},
                            }
                        ],
                        "history_items": [
                            {"eventId": "evt_a3", "replyToEventId": "evt_q3"},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            _write_fake_rs(rs_path, state_path, calls_log)

            proc = subprocess.run(
                [
                    sys.executable,
                    str(CONSULT_WAIT_PY),
                    "wait",
                    "mbx_req_3",
                    "--timeout",
                    "5",
                    "--interval",
                    "1",
                    "--rs",
                    str(rs_path),
                ],
                capture_output=True,
                text=True,
                env=self._make_env(root, set_runtime_dir=False),
                timeout=10,
            )

            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            payload = json.loads(proc.stdout)
            self.assertEqual(payload["status"], "answered")
            self.assertEqual(payload["answer_event"], "evt_a3")


if __name__ == "__main__":
    unittest.main()
