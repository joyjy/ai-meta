#!/usr/bin/env python3
"""Regression tests for agent_frictions.py."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

MODULE_PATH = Path(__file__).with_name("agent_frictions.py")
SPEC = importlib.util.spec_from_file_location("agent_frictions", MODULE_PATH)
assert SPEC and SPEC.loader
agent_frictions = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(agent_frictions)


class AgentFrictionsTest(unittest.TestCase):

    def setUp(self) -> None:
        self.now = datetime(2026, 7, 13, 8, 0, tzinfo=timezone.utc)

    def write_rollout(self, root: Path) -> Path:
        rollout = root / "rollout-thread-1.jsonl"
        events = [
            {"timestamp": "2026-07-13T01:00:00Z", "type": "session_meta",
             "payload": {"session_id": "thread-1", "cwd": "/repo"}},
            {"timestamp": "2026-07-13T01:01:00Z", "type": "event_msg",
             "payload": {"type": "turn_aborted", "turn_id": "turn-abort",
                         "reason": "interrupted", "duration_ms": 1000}},
            {"timestamp": "2026-07-13T01:03:00Z", "type": "response_item",
             "payload": {"type": "message", "role": "user",
                         "content": [{"type": "input_text", "text": "SECRET-PROMPT"}]}},
            {"timestamp": "2026-07-13T01:04:00Z", "type": "response_item",
             "payload": {"type": "custom_tool_call_output",
                         "output": [{"type": "text", "text": "SECRET-TOOL-OUTPUT"}]}},
            {"timestamp": "2026-07-13T01:06:00Z", "type": "event_msg",
             "payload": {"type": "patch_apply_end", "turn_id": "turn-3",
                         "call_id": "call-fail", "success": False,
                         "changes": {"/repo/b.md": {"kind": "update"}}}},
        ]
        for turn, call, minute in [(1, 1, 2), (2, 2, 5), (4, 3, 7), (5, 4, 8)]:
            events.append({
                "timestamp": f"2026-07-13T01:{minute:02d}:00Z", "type": "event_msg",
                "payload": {"type": "patch_apply_end", "turn_id": f"turn-{turn}",
                            "call_id": f"call-{call}", "success": True,
                            "changes": {"/repo/a.md": {"kind": "update"}}},
            })
        events.sort(key=lambda event: event["timestamp"])
        rollout.write_text("".join(json.dumps(event) + "\n" for event in events),
                           encoding="utf-8")
        return rollout

    def all_events(self, root: Path) -> list[dict]:
        return [
            agent_frictions.read_event(path)
            for path in agent_frictions.iter_event_paths(root)
        ]

    def test_collect_is_idempotent_and_does_not_copy_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            store = temp / "store"
            rollout = self.write_rollout(temp)

            first = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                   self.now)
            second = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                    self.now)

            self.assertEqual(3, len(first["created_event_ids"]))
            self.assertEqual([], second["created_event_ids"])
            self.assertEqual(first["created_event_ids"],
                             second["existing_event_ids"])
            events = self.all_events(store)
            self.assertEqual(
                {
                    "task_aborted", "patch_failure",
                    "repeated_file_edit_candidate"
                }, {event["event_type"] for event in events})
            repeated = next(
                event for event in events
                if event["event_type"] == "repeated_file_edit_candidate")
            self.assertEqual("a.md", repeated["facts"]["path"])
            self.assertEqual(4, repeated["facts"]["distinct_turn_count"])
            persisted = "\n".join(
                path.read_text(encoding="utf-8")
                for path in agent_frictions.iter_event_paths(store))
            self.assertNotIn("SECRET-PROMPT", persisted)
            self.assertNotIn("SECRET-TOOL-OUTPUT", persisted)
            self.assertNotIn('"message"', persisted)
            self.assertNotIn('"output"', persisted)
            cursor = json.loads((store / "cursors" /
                                 "thread-1.json").read_text(encoding="utf-8"))
            self.assertEqual(9, cursor["last_line"])

    def run_cli(self, root: Path, *args: str, env: dict[str, str] | None = None) -> dict:
        command = ["python3", str(MODULE_PATH), "--root", str(root), *args]
        clean = {key: value for key, value in os.environ.items()
                 if key not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID")}
        result = subprocess.run(command, capture_output=True, text=True,
                                env={**clean, "AI_META_USAGE_DIR": str(root / "usage"), **(env or {})})
        if result.returncode:
            raise AssertionError(result.stderr)
        return json.loads(result.stdout)

    def write_settlement(self, root: Path, name: str, thread_id: str,
                         durable_ref: str = "agent-frictions:example.signature",
                         project: str = "/workspace/project") -> Path:
        settlement = root / f"{name}.json"
        settlement.write_text(json.dumps({
            "schema": "save-context.audit-settlement.v1",
            "audit_id": name,
            "status": "settled",
            "items": [{"lane": "execution_friction", "audit_id": "candidate-a", "disposition": "promoted",
                       "destination": "global_friction", "signature": "example.signature",
                       "durable_ref": durable_ref}],
            "occurrence": {"kind": "codex_thread_project",
                           "key": agent_frictions.codex_thread_project_occurrence_key(thread_id, project),
                           "thread_id": thread_id, "project_cwd": project},
        }), encoding="utf-8")
        return settlement

    def test_register_counts_each_session_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fields = ["--signature", "example.signature", "--title", "Example", "--scene", "s",
                      "--obstacle", "o。more", "--fallback", "f", "--impact", "i", "--fix", "x",
                      "--project", "/workspace/project"]
            claude = {"CLAUDE_CODE_SESSION_ID": "claude-1"}
            self.assertEqual(1, self.run_cli(root, "add", *fields, env=claude)["occurrence_count"])
            with self.assertRaisesRegex(AssertionError, "exists"):
                self.run_cli(root, "add", *fields, env=claude)
            hit = ["hit", "--signature", "example.signature", "--project", "/workspace/project"]
            self.assertFalse(self.run_cli(root, *hit, env=claude)["updated"])
            with self.assertRaisesRegex(AssertionError, "several session ids"):
                self.run_cli(root, *hit, env={**claude, "CODEX_THREAD_ID": "thread-1"})
            self.assertTrue(self.run_cli(root, *hit, env={"ANTIGRAVITY_CONVERSATION_ID": "agy-1"})["updated"])

            # An audit of a Codex session that already registered itself does not count twice.
            self.run_cli(root, *hit, env={"CODEX_THREAD_ID": "thread-1"})
            settled = self.write_settlement(root, "audit-1", "thread-1")
            self.assertFalse(self.run_cli(root, "record-occurrence", "--settlement", str(settled),
                                          "--signature", "example.signature")["updated"])
            audited = self.run_cli(root, "record-occurrence", "--signature", "example.signature",
                                   "--settlement", str(self.write_settlement(root, "audit-2", "thread-2")))
            self.assertEqual(4, audited["occurrence_count"])
            with self.assertRaisesRegex(AssertionError, "durable_ref"):
                self.run_cli(root, "record-occurrence", "--signature", "example.signature", "--settlement",
                             str(self.write_settlement(root, "audit-3", "thread-3", "/old/agent-frictions.md#x")))

            listed = self.run_cli(root, "list")["frictions"][0]
            self.assertEqual((4, ["antigravity", "claude", "codex"], "o。"),
                             (listed["occurrence_count"], listed["clients"], listed["summary"]))
            with self.assertRaisesRegex(AssertionError, "freeze-reason"):
                self.run_cli(root, "update", "--signature", "example.signature", "--status", "frozen")
            self.run_cli(root, "update", "--signature", "example.signature", "--status", "frozen",
                         "--freeze-reason", "client bug", "--revisit-trigger", "seen again")
            with self.assertRaisesRegex(AssertionError, "is frozen"):
                self.run_cli(root, *hit, env={"CODEX_THREAD_ID": "thread-9"})
            self.assertEqual(0, self.run_cli(root, "list")["count"])

    def test_subdirectory_registration_and_audit_name_one_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "repo"
            (repo / "sub").mkdir(parents=True)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            fields = ["--signature", "example.signature", "--title", "Example", "--scene", "s", "--obstacle", "o",
                      "--fallback", "f", "--impact", "i", "--fix", "x", "--project", str(repo / "sub")]
            self.run_cli(root, "add", *fields, env={"CODEX_THREAD_ID": "thread-1"})
            audited = self.run_cli(root, "record-occurrence", "--signature", "example.signature", "--settlement",
                                   str(self.write_settlement(root, "audit-1", "thread-1", project=str(repo))))
            self.assertEqual((False, 1), (audited["updated"], audited["occurrence_count"]))

    def test_concurrent_hits_from_one_session_record_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent_frictions.add_entry(root, {"signature": "example.signature", "title": "t", "scene": "s",
                                             "obstacle": "o", "fallback": "f", "impact": "i", "fix": "x"},
                                      "/p", None, self.now)
            first_write_ready, release_first = threading.Event(), threading.Event()
            original_append = agent_frictions.append_occurrence

            def paused_append(path: Path, row: dict) -> None:
                if not first_write_ready.is_set():
                    first_write_ready.set()
                    if not release_first.wait(5):
                        raise RuntimeError("concurrent writer fixture timed out")
                original_append(path, row)

            hit = lambda: agent_frictions.record_hit(root, "example.signature", "codex", "thread-1", "/p",
                                                     "self", self.now)
            with patch.object(agent_frictions, "append_occurrence", paused_append):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first = pool.submit(hit)
                    self.assertTrue(first_write_ready.wait(5))
                    second = pool.submit(hit)
                    with self.assertRaises(FutureTimeout):  # the second writer waits on the lock
                        second.result(timeout=0.5)
                    release_first.set()
                    results = sorted(item.result(timeout=5)["updated"] for item in (first, second))
            self.assertEqual([False, True], results)
            self.assertEqual(1, len(agent_frictions.load_store(root)[1]))

    def test_checkpoint_claim_and_owner_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            store = temp / "store"
            rollout = self.write_rollout(temp)
            result = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                    self.now)
            first, second, _ = result["created_event_ids"]

            agent_frictions.checkpoint(store, [first], "context:amt:mainline",
                                       self.now)
            agent_frictions.checkpoint(store, [second], "context:amt:other",
                                       self.now)
            contract = temp / "contract.json"
            contract.write_text("{}\n", encoding="utf-8")
            claimed = agent_frictions.claim(store, "context:amt:mainline",
                                            str(contract), self.now)

            self.assertEqual([first], claimed["claimed_event_ids"])
            _, first_event = agent_frictions.find_event(store, first)
            _, second_event = agent_frictions.find_event(store, second)
            self.assertEqual("ll_contract", first_event["owner"]["kind"])
            self.assertEqual("context", first_event["claimed_from"]["kind"])
            self.assertEqual({
                "kind": "context",
                "id": "amt:other"
            }, second_event["owner"])
            status = agent_frictions.status_events(store, "context:amt:other")
            self.assertEqual(1, status["actionable_count"])
            self.assertEqual(1, sum(status["by_event_type"].values()))
            self.assertNotIn("facts", status)

    def test_new_aggregate_does_not_supersede_owned_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            store = temp / "store"
            rollout = self.write_rollout(temp)
            first = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                   self.now)
            aggregate_id = next(
                event_id for event_id in first["created_event_ids"]
                if agent_frictions.find_event(store, event_id)[1]["event_type"]
                == "repeated_file_edit_candidate")
            agent_frictions.checkpoint(store, [aggregate_id],
                                       "context:amt:mainline", self.now)
            with rollout.open("a", encoding="utf-8") as handle:
                handle.write(
                    json.dumps({
                        "timestamp": "2026-07-13T01:07:00Z",
                        "type": "event_msg",
                        "payload": {
                            "type": "patch_apply_end",
                            "turn_id": "turn-6",
                            "call_id": "call-5",
                            "success": True,
                            "changes": {
                                "/repo/a.md": {
                                    "kind": "update"
                                }
                            },
                        },
                    }) + "\n")

            second = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                    self.now)
            _, owned = agent_frictions.find_event(store, aggregate_id)
            self.assertEqual("context", owned["owner"]["kind"])
            self.assertEqual("deferred", owned["lifecycle"])
            self.assertEqual(0, second["superseded_events"])
            candidates = [
                event for event in self.all_events(store)
                if event["event_type"] == "repeated_file_edit_candidate"
            ]
            self.assertEqual(2, len(candidates))

    def test_settle_requires_explicit_resolution_and_writes_rollup(
            self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            store = temp / "store"
            rollout = self.write_rollout(temp)
            event_id = agent_frictions.collect_events(
                rollout, store, "unclaimed", self.now)["created_event_ids"][0]
            agent_frictions.checkpoint(store, [event_id],
                                       "context:amt:mainline", self.now)

            with self.assertRaisesRegex(ValueError,
                                        "belongs to context:amt:mainline"):
                agent_frictions.settle(store, event_id, "resolved", True, None,
                                       None, "human", False,
                                       "context:amt:other", self.now)

            preview = agent_frictions.settle(store, event_id, "resolved", True,
                                             "requirement_change", "用户主动迭代",
                                             "human", False,
                                             "context:amt:mainline", self.now)
            _, unchanged = agent_frictions.find_event(store, event_id)
            self.assertTrue(preview["dry_run"])
            self.assertNotEqual("resolved", unchanged["lifecycle"])

            result = agent_frictions.settle(store, event_id, "resolved", False,
                                            "requirement_change", "用户主动迭代",
                                            "human", False,
                                            "context:amt:mainline", self.now)
            _, settled = agent_frictions.find_event(store, event_id)
            self.assertEqual("resolved", settled["lifecycle"])
            self.assertEqual({
                "kind": "unclaimed",
                "id": None
            }, settled["owner"])
            self.assertEqual("context", settled["settled_from"]["kind"])
            rollup = Path(result["rollup_path"])
            self.assertEqual(
                1, len(rollup.read_text(encoding="utf-8").splitlines()))
            with self.assertRaisesRegex(ValueError, "already settled"):
                agent_frictions.checkpoint(store, [event_id],
                                           "context:amt:mainline", self.now)

    def test_cleanup_is_dry_run_and_separates_orphans(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            temp = Path(tmp)
            store = temp / "store"
            rollout = self.write_rollout(temp)
            ids = agent_frictions.collect_events(rollout, store, "unclaimed",
                                                 self.now)["created_event_ids"]
            settled_id, orphan_id, incident_id = ids
            agent_frictions.settle(store, settled_id, "resolved", False, None,
                                   None, "human", False, "unclaimed", self.now)
            agent_frictions.settle(store, incident_id, "ignored", False, None,
                                   None, "human", True, "unclaimed", self.now)

            _, orphan = agent_frictions.find_event(store, orphan_id)
            orphan["last_owner_seen_at"] = agent_frictions.isoformat(
                self.now - timedelta(days=31))
            orphan_path, _ = agent_frictions.find_event(store, orphan_id)
            agent_frictions.atomic_write_json(orphan_path, orphan)

            report = agent_frictions.cleanup_dry_run(
                store, temp / "ai-home", self.now + timedelta(days=31))
            settled_path, _ = agent_frictions.find_event(store, settled_id)
            incident_path, _ = agent_frictions.find_event(store, incident_id)
            self.assertIn(str(settled_path), report["delete_paths"])
            self.assertNotIn(str(incident_path), report["delete_paths"])
            self.assertIn(str(orphan_path), report["orphan_review_paths"])
            self.assertTrue(settled_path.exists())

            contract = temp / "active-contract.json"
            contract.write_text(
                json.dumps({"ll_contract": {
                    "exit": {
                        "state": "active"
                    }
                }}) + "\n",
                encoding="utf-8")
            agent_frictions.checkpoint(store, [orphan_id],
                                       f"ll-contract:{contract}", self.now)
            protected = agent_frictions.cleanup_dry_run(
                store, temp / "ai-home", self.now + timedelta(days=31))
            self.assertIn(str(orphan_path), protected["protected_paths"])
            self.assertNotIn(str(orphan_path), protected["orphan_review_paths"])


if __name__ == "__main__":
    unittest.main()
