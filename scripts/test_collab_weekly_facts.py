#!/usr/bin/env python3
"""Regression tests for `collab-weekly.facts.v2` (Layer 1 collector and CLI integration)."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collab_weekly_facts as cwf  # noqa: E402

ENTRY = Path(__file__).with_name("session-corrections")


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def _seed_runtime_db(db_path: Path, agy_sid: str) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE agents (principal_id TEXT, handle TEXT, agent_client TEXT);
            CREATE TABLE agent_runs (
                run_id TEXT, owner_request_id TEXT, series_key TEXT, steward_agent_id TEXT,
                status TEXT, mandate_snapshot_json TEXT, origin_json TEXT,
                terminal_summary TEXT, created_at TEXT, updated_at TEXT
            );
            CREATE TABLE executions (
                execution_id TEXT, handler TEXT, started_at TEXT, completed_at TEXT
            );
            CREATE TABLE chat_mailbox_entries (
                entry_id TEXT, recipient_client TEXT, recipient_handle TEXT, recipient_session_id TEXT,
                sender_handle TEXT, sender_session TEXT, status TEXT, doorbell_status TEXT,
                doorbell_detail TEXT, owner_notified_at TEXT, owner_notify_reason TEXT,
                body TEXT, created_at TEXT, claimed_at TEXT
            );
            """
        )
        conn.execute("INSERT INTO agents VALUES ('ag_codex', 'codex', 'codex'), ('ag_pi', 'pi-ds', 'pi')")
        conn.executemany(
            "INSERT INTO agent_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "run_ok_1", "td-triage-v14-1", None, "ag_codex", "succeeded",
                    '{"objective":"triage"}', '{}', "ok",
                    "2026-12-15T02:00:00Z", "2026-12-15T02:00:25Z",
                ),
                (
                    "run_fail_spend", "bench88-review", None, "ag_pi", "failed",
                    '{"objective":"bench review"}', '{}', "Agent Run provider spend could not be settled",
                    "2026-12-18T06:54:00Z", "2026-12-18T06:55:00Z",
                ),
                (
                    "run_fail_sleep", "td-triage-v14-2", None, "ag_codex", "failed",
                    '{"objective":"triage"}', '{}', "Agent Run deadline exhausted；期间电脑睡眠 196.4 分钟",
                    "2026-12-19T22:00:00Z", "2026-12-20T01:30:00Z",
                ),
            ],
        )
        # Two overlapping 1-hour agent executions -> 2.0h compute, 1.5h wall => avg concurrency 1.33x, peak 2
        conn.executemany(
            "INSERT INTO executions VALUES (?, ?, ?, ?)",
            [
                ("ex1", "agent_steward", "2026-12-16T02:00:00Z", "2026-12-16T03:00:00Z"),
                ("ex2", "agent_steward", "2026-12-16T02:30:00Z", "2026-12-16T03:30:00Z"),
            ],
        )
        conn.executemany(
            "INSERT INTO chat_mailbox_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "mbx_rej_1", "antigravity", "antigravity", agy_sid, "codex", "codex:1",
                    "claimed", "rejected", "pre_check_prompt_not_empty: > draft",
                    "2026-12-17T05:16:00Z", "unread_timeout", "请跟进预算门禁生效",
                    "2026-12-17T05:10:00Z", "2026-12-17T05:16:30Z",
                ),
                (
                    "mbx_codex_none", "codex", "codex", "codex-s1", "antigravity", f"antigravity:{agy_sid}",
                    "claimed", "none", "", None, None, "顾问回答：方案可行",
                    "2026-12-17T06:00:00Z", "2026-12-17T06:10:00Z",
                ),
            ],
        )


def _seed_tandem_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE bench_items (
                id TEXT PRIMARY KEY, source TEXT, repo TEXT, url TEXT, title TEXT,
                stage TEXT, detail TEXT, gone_at TEXT
            );
            CREATE TABLE bench_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT, at TEXT, author TEXT,
                kind TEXT, from_stage TEXT, to_stage TEXT, text TEXT, data TEXT
            );
            CREATE TABLE case_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT, work_id TEXT, kind TEXT,
                text TEXT, source TEXT, author TEXT, created_at TEXT
            );
            CREATE TABLE case_drafts (
                id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT, created_at TEXT
            );
            """
        )
        conn.executemany(
            "INSERT INTO bench_items VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("gtd:88", "gtd-plan", "example-org/auth-api", "", "接入 OpenAPI 发布链路", "in_review", "{}", None),
                ("cand:1", "intent", "example-org/amp-ui", "", "就绪候选", "candidate", "{}", None),
                ("cand:2", "intent", "", "", "缺仓库候选", "candidate", "{}", None),
            ],
        )
        conn.executemany(
            "INSERT INTO bench_events (item_id, at, author, kind, from_stage, to_stage, text, data) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("gtd:88", "2026-12-18T14:40:00+08:00", "owner", "approved", "candidate", "approved", "", '{"tier":"light"}'),
                ("gtd:88", "2026-12-18T14:45:00+08:00", "codex:1", "stage", "approved", "dispatched", "", None),
                ("gtd:88", "2026-12-18T15:10:00+08:00", "codex:1", "stage", "dispatched", "in_review", "", None),
            ],
        )
        conn.execute(
            "INSERT INTO case_notes (work_id, kind, text, source, author, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            ("work:1", "finding", "领取", "auto-claim", "antigravity:g1", "2026-12-16T10:00:00+08:00"),
        )
        conn.execute(
            "INSERT INTO case_drafts (author, created_at) VALUES (?, ?)",
            ("antigravity:g1", "2026-12-16T10:05:00+08:00"),
        )


class CollabWeeklyFactsTest(unittest.TestCase):

    def _run_cli(self, home: Path, *extra: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(ENTRY), *extra],
            capture_output=True,
            text=True,
            env={**os.environ, "AI_META_USAGE_DIR": str(home / "usage")},
        )

    def test_three_client_windowing_slices_and_ledgers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            agy_sid = "4ac8e22b-3f33-4e0d-b93f-2dbae00198f0"
            agy_log = home / f".gemini/antigravity-cli/brain/{agy_sid}/.system_generated/logs/transcript.jsonl"
            annot = home / f".gemini/antigravity-cli/annotations/{agy_sid}.pbtxt"
            annot.parent.mkdir(parents=True, exist_ok=True)
            annot.write_text('title:"[amt][1217] 双协调器测试"\n', encoding="utf-8")

            # Pre-window turn (12-10) has `/learn` & errors: MUST NOT leak into [12-14, 12-21)!
            # In-window turn (12-17) has sandbox error -> BypassSandbox + mailbox doorbell rejection!
            _write_jsonl(
                agy_log,
                [
                    {
                        "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                        "created_at": "2026-12-10T02:00:00Z",
                        "content": "<USER_REQUEST>\n/learn 旧窗口不应混入\n</USER_REQUEST>",
                    },
                    {
                        "step_index": 1, "source": "MODEL", "type": "GENERIC", "status": "ERROR",
                        "created_at": "2026-12-10T02:00:05Z", "error": "Old pre-window error",
                    },
                    {
                        "step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                        "created_at": "2026-12-17T05:00:00Z",
                        "content": "<USER_REQUEST>\n（自动门铃：RS 信箱有新的会话消息，内容随本轮注入。这一句不是用户输入。）\n</USER_REQUEST>",
                    },
                    {
                        "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-17T05:00:02Z",
                        "tool_calls": [{"name": "run_command", "args": {"CommandLine": "rs status"}}],
                    },
                    {
                        "step_index": 4, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                        "created_at": "2026-12-17T05:12:00Z",
                        "content": "<USER_REQUEST>\n跑一下 gtd 单测并修复 closeout\n</USER_REQUEST>",
                    },
                    {
                        "step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-17T05:12:05Z",
                        "tool_calls": [{"name": "run_command", "args": {"CommandLine": "npm test"}}],
                    },
                    {
                        "step_index": 6, "source": "MODEL", "type": "GENERIC", "status": "DONE",
                        "created_at": "2026-12-17T05:12:08Z",
                        "content": "Command exited with code 127.\n\nCommand output:\nzsh:1: command not found: node\n",
                    },
                    {
                        "step_index": 7, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-17T05:12:12Z",
                        "content": "沙箱屏蔽了 ~/.asdf，已提权跑通测试。",
                        "tool_calls": [{"name": "run_command", "args": {"BypassSandbox": "true", "CommandLine": "PATH=~/.asdf/bin:$PATH npm test"}}],
                    },
                ],
            )

            # Subagent transcript (no USER_EXPLICIT turns) -> must be ignored completely
            sub_log = home / ".gemini/antigravity-cli/brain/subagent-0001/.system_generated/logs/transcript.jsonl"
            _write_jsonl(
                sub_log,
                [
                    {
                        "step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
                        "created_at": "2026-12-17T06:00:00Z", "content": "[Message] sender=parent task",
                    }
                ],
            )

            # Codex session with rapid stall pings ("怎么样了" -> "还没好？") + non-zero CommandExecution
            codex_rollout = home / ".codex/sessions/2026/12/16/rollout-codex-s1.jsonl"
            _write_jsonl(
                codex_rollout,
                [
                    {"timestamp": "2026-12-16T02:55:00Z", "type": "session_meta", "payload": {"session_id": "codex-s1", "cwd": str(home), "thread_source": "user"}},
                    {"timestamp": "2026-12-16T02:55:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "$load-context partner:cli"}]}},
                    {"timestamp": "2026-12-16T02:55:10Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": 'tools.exec_command({cmd:"rs run pipeline", sandbox_permissions:"require_escalated"})'}},
                    {"timestamp": "2026-12-16T02:55:12Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "e1", "exit_code": 1, "status": "failed", "aggregated_output": "Error: RUNTIME_NOT_FRESH"}}},
                    {"timestamp": "2026-12-16T02:57:00Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "怎么样了"}]}},
                    {"timestamp": "2026-12-16T02:58:30Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "还没好？"}]}},
                ],
            )
            with sqlite3.connect(home / ".codex/state_5.sqlite") as cdb:
                cdb.execute(
                    "CREATE TABLE threads (id TEXT, title TEXT, cwd TEXT, rollout_path TEXT, "
                    "first_user_message TEXT, thread_source TEXT, created_at_ms INTEGER, updated_at_ms INTEGER)"
                )
                cdb.execute(
                    "INSERT INTO threads VALUES ('codex-s1', 'partner:cli', ?, ?, '$load-context partner:cli', 'user', 1797389700000, 1797390000000)",
                    (str(home), str(codex_rollout)),
                )

            # Claude session with `/learn` slash command + sdk-cli worker session (must skip worker)
            claude_user = home / ".claude/projects/proj/claude-u1.jsonl"
            _write_jsonl(
                claude_user,
                [
                    {"type": "user", "turnOrigin": "human", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-u1", "cwd": str(home), "timestamp": "2026-12-15T03:00:00Z", "message": {"role": "user", "content": "开始排查"}},
                    {"type": "user", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-u1", "timestamp": "2026-12-15T03:01:00Z", "toolUseResult": [{"type": "text", "text": "list-shaped toolUseResult"}], "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "is_error": False, "content": "ok"}]}},
                    {"type": "user", "turnOrigin": "human", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-u1", "cwd": str(home), "timestamp": "2026-12-15T03:05:00Z", "message": {"role": "user", "content": "<command-message>learn</command-message>\n<command-name>/learn</command-name>\n<command-args>记住这个边界</command-args>"}},
                ],
            )
            claude_worker = home / ".claude/projects/proj/claude-sdk.jsonl"
            _write_jsonl(
                claude_worker,
                [
                    {"type": "user", "turnOrigin": "human", "isMeta": False, "entrypoint": "sdk-cli", "sessionId": "claude-sdk", "timestamp": "2026-12-15T04:00:00Z", "message": {"role": "user", "content": "/learn headless should be ignored"}},
                ],
            )

            _seed_runtime_db(home / ".rollerskate/runtime.db", agy_sid)
            _seed_tandem_db(home / ".tandem/tandem.db")
            _write_jsonl(
                home / ".ai/usage/consult-wait.jsonl",
                [
                    {"command": "wait", "time": "2026-12-16T12:00:00+08:00", "duration_ms": 94000, "exit_code": 0},
                    {"command": "usage", "time": "2026-12-16T12:01:00+08:00", "duration_ms": 2, "exit_code": 0},
                ],
            )

            out_file = home / "out/facts.v2.json"
            res = self._run_cli(
                home, "facts", "--since", "2026-12-14", "--until", "2026-12-21",
                "--home", str(home), "--out", str(out_file),
            )
            self.assertEqual(0, res.returncode, res.stderr)
            receipt = json.loads(res.stdout)
            self.assertEqual("collab-weekly.facts.v2", receipt["schema"])
            self.assertEqual("receipt", receipt["kind"])

            packet = json.loads(out_file.read_text(encoding="utf-8"))
            # Antigravity: only 1 active session (subagent skipped), only 1 in-window human turn (12-10 pre-window & doorbell skipped!)
            agy = packet["clients"]["antigravity"]
            self.assertEqual(1, agy["active_sessions"])
            self.assertEqual(1, agy["human_turns"])
            self.assertEqual(1, agy["doorbell_wakes"])
            self.assertEqual(1, agy["tool_errors"])
            self.assertEqual(1, agy["sandbox_bypasses"])
            self.assertNotIn("learn_anchor", agy["anchors"])  # 12-10 /learn strictly excluded!

            # Claude: sdk-cli worker skipped, user `/learn` captured
            self.assertEqual(1, packet["clients"]["claude"]["active_sessions"])
            self.assertEqual(1, packet["clients"]["claude"]["anchors"].get("learn_anchor"))

            # Ledgers accuracy
            rs_cur = packet["ledgers"]["rollerskate"]["current"]
            self.assertEqual(3, rs_cur["runs"]["total"])
            self.assertEqual(1, rs_cur["runs"]["failure_clusters"]["provider_spend_unsettled"]["count"])
            self.assertEqual(1, rs_cur["runs"]["failure_clusters"]["deadline_during_host_sleep"]["count"])
            self.assertEqual(2, rs_cur["concurrency"]["peak_concurrency"])
            self.assertAlmostEqual(1.33, rs_cur["concurrency"]["avg_concurrency_when_active"], places=2)

            td_bench = packet["ledgers"]["tandem"]["bench"]
            self.assertEqual({"ready_unpicked": 1, "no_repo": 1}, td_bench["candidates_by_hold_reason"])
            self.assertEqual(30.0, td_bench["stage_latency_auto_dispatched_min"]["approve_to_review"]["p50"])
            self.assertEqual(1, len(td_bench["in_review_unmerged_backlog"]))
            self.assertEqual(1, packet["ledgers"]["consult_wait"]["wait_calls"])
            self.assertEqual(94.0, packet["ledgers"]["consult_wait"]["roundtrip_duration_s"]["p50"])

            # Slices carry exact file:line, error summary, and mailbox cross-link
            slices_by_client = {s["client"]: s for s in packet["anomaly_slices"]}
            self.assertEqual(f"{agy_log}:5", slices_by_client["antigravity"]["file_line"])
            self.assertIn("fail_then_sandbox_bypass", slices_by_client["antigravity"]["anchor_kinds"])
            self.assertIn("mailbox_doorbell_or_timeout", slices_by_client["antigravity"]["anchor_kinds"])
            self.assertEqual("mbx_rej_1", slices_by_client["antigravity"]["mailbox_anomalies"][0]["entry_id"])
            self.assertIn("rapid_stall_ping", [k for s in packet["anomaly_slices"] if s["client"] == "codex" for k in s["anchor_kinds"]])

    def test_missing_ledgers_degrade_and_claude_zero_sessions_fold(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            out_dir = home / "collab"
            # Empty home: no runtime.db, no tandem.db, no frictions, no consult-wait, 0 Claude sessions
            res = self._run_cli(
                home, "weekly", "--dry-run", "--date", "2026-12-21",
                "--home", str(home), "--out-dir", str(out_dir),
            )
            self.assertEqual(0, res.returncode, res.stderr)
            weekly_res = json.loads(res.stdout)
            self.assertEqual("session-corrections.weekly.v2", weekly_res["schema"])
            self.assertEqual(
                {"rollerskate": "unavailable", "tandem": "unavailable", "frictions": "unavailable", "consult_wait": "unavailable"},
                weekly_res["ledgers"],
            )
            self.assertEqual("inactive_folded", weekly_res["clients"]["claude"]["status"])
            self.assertTrue((out_dir / "weekly-2026-12-21.facts.json").is_file())

            usage_res = self._run_cli(home, "usage")
            self.assertEqual(0, usage_res.returncode, usage_res.stderr)
            usage_json = json.loads(usage_res.stdout)
            self.assertIn("facts", usage_json.get("commands") or {})

    def test_cross_week_tool_event_timestamps_across_three_clients(self) -> None:
        """Tool calls, errors, bypasses, and asks must window by their own event timestamps (with turn fallback)."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            # Window: [2026-12-14 00:00+08:00, 2026-12-21 00:00+08:00)
            # Pre-window:  2026-12-13T15:58:00Z (23:58+08) & 15:59:00Z (23:59+08)
            # In-window 1: 2026-12-13T16:02:00Z (12-14 00:02+08)
            # In-window 2: 2026-12-20T15:58:00Z (12-20 23:58+08) + event without timestamp
            # Post-window: 2026-12-20T16:03:00Z (12-21 00:03+08)

            # 1) Antigravity
            agy_log = home / ".gemini/antigravity-cli/brain/agy-cross-1/.system_generated/logs/transcript.jsonl"
            _write_jsonl(
                agy_log,
                [
                    {
                        "step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                        "created_at": "2026-12-13T15:58:00Z",
                        "content": "<USER_REQUEST>\n/learn 跨周前轮次\n</USER_REQUEST>",
                    },
                    {
                        "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-13T15:59:00Z",
                        "tool_calls": [{"name": "run_command", "args": {"BypassSandbox": "true", "CommandLine": "pre"}}],
                    },
                    {
                        "step_index": 2, "source": "MODEL", "type": "ERROR_MESSAGE",
                        "created_at": "2026-12-13T15:59:10Z", "error": "pre-window error",
                    },
                    {
                        "step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-13T16:02:00Z",
                        "tool_calls": [{"name": "run_command", "args": {"CommandLine": "in-win-1"}}],
                    },
                    {
                        "step_index": 4, "source": "MODEL", "type": "ERROR_MESSAGE",
                        "created_at": "2026-12-13T16:02:05Z", "error": "Operation not permitted",
                    },
                    {
                        "step_index": 5, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-13T16:02:10Z",
                        "tool_calls": [{"name": "run_command", "args": {"BypassSandbox": "true", "CommandLine": "in-win-2"}}],
                    },
                    {
                        "step_index": 6, "source": "USER_EXPLICIT", "type": "USER_INPUT",
                        "created_at": "2026-12-20T15:58:00Z",
                        "content": "<USER_REQUEST>\n周日晚收尾\n</USER_REQUEST>",
                    },
                    {
                        # Missing event timestamp -> falls back to active_turn timestamp (in-window!)
                        "step_index": 7, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "tool_calls": [{"name": "run_command", "args": {"CommandLine": "fallback-ts"}}],
                    },
                    {
                        "step_index": 8, "source": "MODEL", "type": "PLANNER_RESPONSE",
                        "created_at": "2026-12-20T16:03:00Z",
                        "content": "下周才跑完，要你决定？",
                        "tool_calls": [{"name": "run_command", "args": {"BypassSandbox": "true", "CommandLine": "post"}}],
                    },
                    {
                        "step_index": 9, "source": "MODEL", "type": "ERROR_MESSAGE",
                        "created_at": "2026-12-20T16:03:05Z", "error": "post-window error",
                    },
                ],
            )

            # 2) Codex
            codex_rollout = home / ".codex/sessions/2026/12/13/rollout-codex-cross.jsonl"
            _write_jsonl(
                codex_rollout,
                [
                    {"timestamp": "2026-12-13T15:58:00Z", "type": "session_meta", "payload": {"session_id": "codex-cross", "cwd": str(home), "thread_source": "user"}},
                    {"timestamp": "2026-12-13T15:58:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "/learn 跨周前轮次"}]}},
                    {"timestamp": "2026-12-13T15:59:00Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "require_escalated pre"}},
                    {"timestamp": "2026-12-13T15:59:05Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "pre1", "exit_code": 1, "status": "failed", "aggregated_output": "pre err"}}},
                    {"timestamp": "2026-12-13T16:02:00Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "cmd1"}},
                    {"timestamp": "2026-12-13T16:02:05Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "in1", "exit_code": 1, "status": "failed", "aggregated_output": "Permission denied"}}},
                    {"timestamp": "2026-12-13T16:02:10Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "require_escalated cmd2"}},
                    {"timestamp": "2026-12-20T15:58:00Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "周日晚收尾"}]}},
                    {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": "fallback-ts"}},
                    {"timestamp": "2026-12-20T16:03:00Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "request_user_input_async", "input": "require_escalated post"}},
                    {"timestamp": "2026-12-20T16:03:05Z", "type": "event_msg", "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "id": "post1", "exit_code": 1, "status": "failed", "aggregated_output": "post err"}}},
                ],
            )
            with sqlite3.connect(home / ".codex/state_5.sqlite") as cdb:
                cdb.execute(
                    "CREATE TABLE threads (id TEXT, title TEXT, cwd TEXT, rollout_path TEXT, "
                    "first_user_message TEXT, thread_source TEXT, created_at_ms INTEGER, updated_at_ms INTEGER)"
                )
                cdb.execute(
                    "INSERT INTO threads VALUES ('codex-cross', 'cross-week', ?, ?, '/learn 跨周前轮次', 'user', ?, ?)",
                    (
                        str(home),
                        str(codex_rollout),
                        int(cwf.parse_ts("2026-12-13T15:58:00Z").timestamp() * 1000),
                        int(cwf.parse_ts("2026-12-20T16:03:05Z").timestamp() * 1000),
                    ),
                )

            # 3) Claude
            claude_log = home / ".claude/projects/proj/claude-cross.jsonl"
            _write_jsonl(
                claude_log,
                [
                    {"type": "user", "turnOrigin": "human", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-cross", "cwd": str(home), "timestamp": "2026-12-13T15:58:00Z", "message": {"role": "user", "content": "<command-name>/learn</command-name>"}},
                    {"type": "assistant", "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-13T15:59:00Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "pre", "dangerouslyDisableSandbox": True}}]}},
                    {"type": "user", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-13T15:59:05Z", "message": {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "pre error"}]}},
                    {"type": "assistant", "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-13T16:02:00Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "in1"}}]}},
                    {"type": "user", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-13T16:02:05Z", "message": {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "Operation not permitted"}]}},
                    {"type": "assistant", "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-13T16:02:10Z", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "in2", "dangerouslyDisableSandbox": True}}]}},
                    {"type": "user", "turnOrigin": "human", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-cross", "cwd": str(home), "timestamp": "2026-12-20T15:58:00Z", "message": {"role": "user", "content": "周日晚收尾"}},
                    {"type": "assistant", "entrypoint": "cli", "sessionId": "claude-cross", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "fallback-ts"}}]}},
                    {"type": "assistant", "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-20T16:03:00Z", "message": {"role": "assistant", "content": [{"type": "text", "text": "要你决定？"}, {"type": "tool_use", "name": "Bash", "input": {"command": "post", "dangerouslyDisableSandbox": True}}]}},
                    {"type": "user", "isMeta": False, "entrypoint": "cli", "sessionId": "claude-cross", "timestamp": "2026-12-20T16:03:05Z", "message": {"role": "user", "content": [{"type": "tool_result", "is_error": True, "content": "post error"}]}},
                ],
            )

            res = self._run_cli(home, "facts", "--since", "2026-12-14", "--until", "2026-12-21", "--home", str(home))
            self.assertEqual(0, res.returncode, res.stderr)
            packet = json.loads(res.stdout)

            for client in ("antigravity", "codex", "claude"):
                summary = packet["clients"][client]
                self.assertEqual(1, summary["active_sessions"], client)
                self.assertEqual(1, summary["human_turns"], client)
                self.assertEqual(3, summary["tool_calls"], client)
                self.assertEqual(1, summary["tool_errors"], client)
                self.assertEqual(1, summary["sandbox_bypasses"], client)
                self.assertEqual(0, summary["overreach_or_decision_asks"], client)
                self.assertNotIn("learn_anchor", summary["anchors"], client)
                self.assertEqual(1, summary["anchors"].get("fail_then_sandbox_bypass"), client)

            slices_by_client = {s["client"]: s for s in packet["anomaly_slices"]}
            for client in ("antigravity", "codex", "claude"):
                self.assertEqual("2026-12-14T00:02:00+08:00", slices_by_client[client]["timestamp"], client)

    @unittest.skipIf(os.geteuid() == 0, "chmod 000 does not block root")
    def test_frictions_permission_error_degrades_to_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            occ = home / ".ai/frictions/occurrences.jsonl"
            _write_jsonl(
                occ,
                [{"signature": "sig-1", "client": "codex", "session": "s1", "timestamp": "2026-12-16T03:00:00Z"}],
            )
            os.chmod(occ, 0o000)
            try:
                res = self._run_cli(home, "facts", "--since", "2026-12-14", "--until", "2026-12-21", "--home", str(home))
                self.assertEqual(0, res.returncode, res.stderr)
                packet = json.loads(res.stdout)
                self.assertEqual("unavailable", packet["ledgers"]["frictions"]["status"])
                self.assertTrue(any("frictions_unreadable" in g for g in packet["gaps"]), packet["gaps"])
            finally:
                os.chmod(occ, 0o644)

    def test_jev_recursive_redaction_size_cap_and_response_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            home = root / "home"
            repo = root / "repo"
            captured = root / "captured_stdin.json"
            resp_file = root / "mock_response.txt"
            exit_file = root / "mock_exit.txt"

            jev_script = repo / "skills/jev-evaluation/scripts/jev-evaluate"
            jev_script.parent.mkdir(parents=True, exist_ok=True)
            jev_script.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                f"pathlib.Path({str(captured)!r}).write_text(sys.stdin.read(), encoding='utf-8')\n"
                f"code = int(pathlib.Path({str(exit_file)!r}).read_text().strip())\n"
                f"sys.stdout.write(pathlib.Path({str(resp_file)!r}).read_text(encoding='utf-8'))\n"
                "raise SystemExit(code)\n",
                encoding="utf-8",
            )
            os.chmod(jev_script, 0o755)
            env_file = home / ".ai/jev.env"
            env_file.parent.mkdir(parents=True, exist_ok=True)
            env_file.write_text("TYPESAFE_API_KEY=ts_dummy_key_for_mock_test\n", encoding="utf-8")

            fake_bearer = "".join(("err_secret_token_", "1234567890"))
            fake_mbx_token = "".join(("mbx_secret_value_", "abcdef123456"))
            fake_sk = "".join(("sk-", "liveToken", "Abcdef1234567890"))
            fake_phone = "".join(("138", "0013", "8000"))
            fake_access_token = "".join(("abcdefghi", "123456"))
            fake_api_key = "".join(("assistant_secret_key_", "987654321"))

            slices = [
                {
                    "slice_id": "S01",
                    "client": "antigravity",
                    "anchor_kinds": ["mailbox_doorbell_or_timeout"],
                    "metrics": {"turn_tool_calls": 3, "turn_tool_errors": 1, "turn_sandbox_bypasses": 1},
                    "error_summary": [f"Authorization: Bearer {fake_bearer}"],
                    "mailbox_anomalies": [
                        {
                            "entry_id": "mbx_1",
                            "detail": (
                                f"pre_check_prompt_not_empty: token={fake_mbx_token} "
                                f"and {fake_sk} phone {fake_phone}"
                            ),
                            "nested": {
                                "owner_email": "owner@corp.example.com",
                                "access_token": fake_access_token,
                            },
                        }
                    ],
                    "context_turns": [
                        {
                            "offset": 0,
                            "user": "超长中文上下文测试" * 1200,
                            "assistant_tail": f"api_key={fake_api_key!r}",
                            "tool_errors": 1,
                            "sandbox_bypasses": 1,
                        }
                    ],
                }
            ]

            # 1) Valid response + recursive redaction + strict byte/char cap
            exit_file.write_text("0\n", encoding="utf-8")
            resp_file.write_text(
                json.dumps({
                    "answers": {
                        "category": {
                            "choice": "tool_or_env_friction",
                            "confidence": 0.87,
                            "probabilities": {
                                "tool_or_env_friction": 0.87,
                                "rule_or_model_friction": 0.08,
                                "benign_discussion_or_typo": 0.05,
                            },
                        }
                    }
                }),
                encoding="utf-8",
            )
            ok = cwf.denoise_slices_with_jev(slices, home=home, repo_root=repo, mode="auto")
            self.assertEqual("jev", ok["mode"])
            self.assertEqual("completed", ok["status"])
            self.assertEqual("tool_or_env_friction", ok["verdicts"]["S01"]["choice"])

            raw_req_bytes = captured.read_bytes()
            self.assertLessEqual(len(raw_req_bytes), cwf.JEV_MAX_REQUEST_BYTES)
            req_obj = json.loads(raw_req_bytes.decode("utf-8"))
            self.assertLessEqual(len(req_obj["state"]), cwf.JEV_MAX_STATE_CHARS)
            for leaked in (
                fake_bearer,
                fake_mbx_token,
                fake_sk,
                "owner@corp.example.com",
                fake_phone,
                fake_access_token,
            ):
                self.assertNotIn(leaked, req_obj["state"])
            self.assertIn("[REDACTED_TOKEN]", req_obj["state"])
            self.assertIn("[REDACTED_EMAIL]", req_obj["state"])
            self.assertIn("[REDACTED_PHONE]", req_obj["state"])

            # 2) Invalid responses with exit 0 (empty `{}`, bad choice, bool/out-of-range confidence, malformed JSON)
            for bad_body in (
                "{}",
                "",
                "not-json",
                json.dumps({"answers": {"category": {"choice": "unknown_choice", "confidence": 0.9}}}),
                json.dumps({"answers": {"category": {"choice": "tool_or_env_friction", "confidence": True}}}),
                json.dumps({"answers": {"category": {"choice": "tool_or_env_friction", "confidence": 1.5}}}),
                json.dumps({"answers": {"category": {"choice": "tool_or_env_friction", "confidence": None}}}),
            ):
                resp_file.write_text(bad_body, encoding="utf-8")
                bad_res = cwf.denoise_slices_with_jev(slices, home=home, repo_root=repo, mode="auto")
                self.assertEqual("agent_first_step", bad_res["mode"], bad_body)
                self.assertEqual("fallback_invalid_response", bad_res["status"], bad_body)

            # 3) Non-zero exit code -> fallback_jev_error
            exit_file.write_text("4\n", encoding="utf-8")
            resp_file.write_text('{"error":{"code":"network_error"}}\n', encoding="utf-8")
            err_res = cwf.denoise_slices_with_jev(slices, home=home, repo_root=repo, mode="auto")
            self.assertEqual("agent_first_step", err_res["mode"])
            self.assertEqual("fallback_jev_error", err_res["status"])

    def test_bench_backlog_cap_and_week_over_week_ledgers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            td_path = home / ".tandem/tandem.db"
            _seed_tandem_db(td_path)
            with sqlite3.connect(td_path) as conn:
                # Add 24 more standalone in_review items (total 25 > BENCH_BACKLOG_LIMIT=20) + 1 previous-week item
                for idx in range(1, 25):
                    iid = f"gtd:{100 + idx}"
                    conn.execute(
                        "INSERT INTO bench_items VALUES (?, 'gtd-plan', 'example-org/repo', '', ?, 'in_review', '{}', NULL)",
                        (iid, f"积压任务 {idx}"),
                    )
                    conn.execute(
                        "INSERT INTO bench_events (item_id, at, author, kind, from_stage, to_stage, text, data) "
                        "VALUES (?, ?, 'codex:1', 'stage', 'dispatched', 'in_review', '', NULL)",
                        (iid, f"2026-12-15T{(idx % 20):02d}:00:00+08:00"),
                    )
                conn.execute(
                    "INSERT INTO bench_items VALUES ('gtd:prev', 'gtd-plan', 'example-org/repo', '', '上周单', 'merged', '{}', NULL)"
                )
                conn.executemany(
                    "INSERT INTO bench_events (item_id, at, author, kind, from_stage, to_stage, text, data) VALUES (?, ?, 'codex:1', ?, ?, ?, '', '{}')",
                    [
                        ("gtd:prev", "2026-12-10T10:00:00+08:00", "approved", "candidate", "approved"),
                        ("gtd:prev", "2026-12-10T10:10:00+08:00", "stage", "approved", "dispatched"),
                        ("gtd:prev", "2026-12-10T10:40:00+08:00", "stage", "dispatched", "in_review"),
                    ],
                )

            _write_jsonl(
                home / ".ai/usage/consult-wait.jsonl",
                [
                    {"command": "wait", "time": "2026-12-10T12:00:00+08:00", "duration_ms": 50000, "exit_code": 0},
                    {"command": "wait", "time": "2026-12-11T12:00:00+08:00", "duration_ms": 300000, "exit_code": 4},
                    {"command": "wait", "time": "2026-12-16T12:00:00+08:00", "duration_ms": 80000, "exit_code": 0},
                ],
            )

            res = self._run_cli(home, "facts", "--since", "2026-12-14", "--until", "2026-12-21", "--home", str(home))
            self.assertEqual(0, res.returncode, res.stderr)
            packet = json.loads(res.stdout)

            bench = packet["ledgers"]["tandem"]["bench"]
            self.assertEqual(25, bench["in_review_unmerged_backlog_total"])
            self.assertTrue(bench["in_review_unmerged_backlog_truncated"])
            self.assertEqual(cwf.BENCH_BACKLOG_LIMIT, len(bench["in_review_unmerged_backlog"]))
            waits = [item["waiting_hours_at_window_end"] for item in bench["in_review_unmerged_backlog"]]
            self.assertEqual(sorted(waits, reverse=True), waits)
            self.assertEqual(1, bench["previous"]["standalone_progressed_in_window"])
            self.assertEqual(40.0, bench["previous"]["stage_latency_auto_dispatched_min"]["approve_to_review"]["p50"])

            cw = packet["ledgers"]["consult_wait"]
            self.assertEqual(1, cw["current"]["wait_calls"])
            self.assertEqual(2, cw["previous"]["wait_calls"])
            self.assertEqual(1, cw["previous"]["timeouts_exit4"])


if __name__ == "__main__":
    unittest.main()
