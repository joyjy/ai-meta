#!/usr/bin/env python3
"""Workflow tests for the save-context checkpoint orchestrator."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from save_context_orchestrator import (  # noqa: E402
    Commands,
    SESSION_ENV_VARS,
    SESSION_RETIRE_TIMEOUT_SECONDS,
    orchestrate,
    parse_admission,
)


class RecordingRetireRunner:
    def __init__(self, results: list[subprocess.CompletedProcess[str]]) -> None:
        self.results = results
        self.calls: list[tuple[list[str], float]] = []

    def __call__(
        self, command: list[str], timeout: float
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((command, timeout))
        return self.results.pop(0)


def isolated_env(home: str | Path, **extra: str) -> dict[str, str]:
    env = os.environ.copy()
    for name in (*SESSION_ENV_VARS, "SAVE_CONTEXT_RS_BIN", "RS_BIN"):
        env.pop(name, None)
    env["HOME"] = str(home)
    env["AI_META_USAGE_DIR"] = str(home)
    env.update(extra)
    return env


def write_fake_rs(directory: Path, log_path: Path, exit_code: int = 0, stderr: str = "") -> Path:
    script = directory / "fake-rs"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        f"with open({str(log_path)!r}, 'a', encoding='utf-8') as fh:\n"
        "    fh.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        f"if {stderr!r}:\n"
        f"    sys.stderr.write({stderr!r})\n"
        f"raise SystemExit({exit_code})\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


class RecordingRunner:
    def __init__(self, results: list[subprocess.CompletedProcess[str]]) -> None:
        self.results = results
        self.calls: list[tuple[list[str], str | None]] = []

    def __call__(
        self, command: list[str], input_text: str | None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((command, input_text))
        return self.results.pop(0)


def completed(code: int = 0, stdout: str = "", stderr: str = ""):
    return subprocess.CompletedProcess([], code, stdout, stderr)


def arguments(**overrides: object) -> argparse.Namespace:
    values = {
        "abbr": "amt:work",
        "audit_thread_id": "thread-1",
        "audit_rollout": None,
        "audit_cwd": "/project",
        "audit_ll": None,
        "pause_override": False,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


COMMANDS = Commands(("audit",), ("context",))
SCRIPT = Path(__file__).with_name("save_context_orchestrator.py")
READY_ADMISSION = {
    "schema": "save-context.admission.v1",
    "decision": "checkpoint_ready",
    "checked": ["task:no-actionable-work"],
    "actionable": [],
    "recall": {"skipped": "transcript_unavailable: synthetic workflow fixture"},
}
CONTINUE_ADMISSION = {
    "schema": "save-context.admission.v1",
    "decision": "continue_work",
    "checked": ["gitlab:pipeline:792714=failed"],
    "actionable": ["diagnose pipeline 792714 before checkpoint"],
    "recall": {"skipped": "transcript_unavailable: synthetic workflow fixture"},
}
MAINLINE_CONTEXT = """---
# context: project=amt; mainline=active; workstreams=0()
schema: context.v3
project: amt
goal: Test context.
mainline:
  state: active
  summary: null
  doing: []
  blocked: []
  next_steps: []
workstreams: {}
updated: 2026-09-04
---

# amt Context
"""


class OrchestratorWorkflowTest(unittest.TestCase):
    def test_success_runs_fixed_order_and_returns_compact_receipt(self) -> None:
        audit = json.dumps({
            "status": "pending",
            "receipt_path": "/audit/receipt.json",
            "output_path": "/audit/agent-audit.yaml",
        })
        runner = RecordingRunner([
            completed(stdout="validation succeeded\n"),
            completed(stdout=audit),
            completed(stdout="wrote /context\nappended /daily: - [09:00] done\n"),
        ])

        code, receipt = orchestrate(
            arguments(),
            ["amt:work", "--context-stdin", "--timeline", "[09:00] done"],
            "context payload",
            READY_ADMISSION,
            COMMANDS,
            runner,
            env={},
        )

        self.assertEqual(0, code)
        self.assertEqual("succeeded", receipt["status"])
        self.assertEqual(["context", "audit", "context"], [call[0][0] for call in runner.calls])
        self.assertIn("--validate-only", runner.calls[0][0])
        self.assertNotIn("--validate-only", runner.calls[2][0])
        self.assertEqual("context payload", runner.calls[0][1])
        self.assertEqual("context payload", runner.calls[2][1])

    def test_audit_failure_is_reported_without_blocking_checkpoint(self) -> None:
        runner = RecordingRunner([
            completed(stdout="validation succeeded\n"),
            completed(1, stderr="audit unavailable"),
            completed(stdout="wrote /context\ntimeline skipped\n"),
        ])

        code, receipt = orchestrate(
            arguments(),
            ["amt:work", "--context-file", "/tmp/context", "--skip-timeline"],
            None,
            READY_ADMISSION,
            COMMANDS,
            runner,
            env={},
        )

        self.assertEqual(0, code)
        self.assertEqual("degraded", receipt["status"])
        self.assertEqual("failed", receipt["stages"]["audit"]["status"])
        self.assertEqual("succeeded", receipt["stages"]["context"]["status"])
        self.assertEqual(3, len(runner.calls))

    def test_context_failure_is_fail_closed(self) -> None:
        runner = RecordingRunner([completed(2, stderr="invalid context")])

        code, receipt = orchestrate(
            arguments(),
            ["amt:work", "--context-stdin", "--skip-timeline"],
            "malformed",
            READY_ADMISSION,
            COMMANDS,
            runner,
        )

        self.assertEqual(2, code)
        self.assertEqual("failed", receipt["status"])
        self.assertEqual("failed", receipt["stages"]["preflight"]["status"])
        self.assertEqual("preflight_failed", receipt["stages"]["audit"]["reason"])
        self.assertEqual(1, len(runner.calls))

    def test_continue_work_skips_every_output_stage(self) -> None:
        runner = RecordingRunner([])

        code, receipt = orchestrate(
            arguments(),
            ["amt:work", "--context-file", "/tmp/context"],
            None,
            CONTINUE_ADMISSION,
            COMMANDS,
            runner,
        )

        self.assertEqual(3, code)
        self.assertEqual("continue_work", receipt["status"])
        self.assertEqual("blocked", receipt["stages"]["admission"]["status"])
        self.assertEqual([], runner.calls)
        self.assertEqual(
            {"recall", "preflight", "audit", "context"},
            {
                name
                for name, stage in receipt["stages"].items()
                if stage.get("reason") == "continue_work"
            },
        )

    def test_explicit_pause_override_allows_checkpoint(self) -> None:
        runner = RecordingRunner([
            completed(stdout="validation succeeded\n"),
            completed(stdout="wrote /context\ntimeline skipped\n"),
        ])

        code, receipt = orchestrate(
            arguments(
                audit_thread_id=None,
                audit_cwd=None,
                pause_override=True,
            ),
            ["amt:work", "--context-file", "/tmp/context", "--skip-timeline"],
            None,
            CONTINUE_ADMISSION,
            COMMANDS,
            runner,
            env={},
        )

        self.assertEqual(0, code)
        self.assertEqual("succeeded", receipt["status"])
        self.assertEqual("overridden", receipt["stages"]["admission"]["status"])
        self.assertEqual(["context", "context"], [call[0][0] for call in runner.calls])

    def test_admission_rejects_inconsistent_decision(self) -> None:
        with self.assertRaisesRegex(ValueError, "cannot contain actionable"):
            parse_admission(json.dumps({
                **READY_ADMISSION,
                "actionable": ["pipeline failed"],
            }))

    def test_real_entry_keeps_repeated_timeline_checkpoint_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = isolated_env(tmp)
            admission_path = Path(tmp) / "admission.json"
            admission_path.write_text(
                json.dumps(READY_ADMISSION), encoding="utf-8"
            )
            command = [
                sys.executable,
                str(SCRIPT),
                "--orchestrate",
                "--admission-file",
                str(admission_path),
                "amt",
                "--timeline-only",
                "--timeline",
                "[09:00-09:10] orchestrator smoke",
            ]

            first = subprocess.run(
                command, text=True, capture_output=True, check=False, env=env
            )
            second = subprocess.run(
                command, text=True, capture_output=True, check=False, env=env
            )

            self.assertEqual(0, first.returncode, first.stderr)
            self.assertEqual(0, second.returncode, second.stderr)
            self.assertEqual("appended", json.loads(first.stdout)["stages"]["context"]["timeline"])
            self.assertEqual("unchanged", json.loads(second.stdout)["stages"]["context"]["timeline"])
            daily_notes = list(
                (Path(tmp) / "Documents" / "me" / "Daily Notes").glob("*/*.md")
            )
            self.assertEqual(1, len(daily_notes))
            self.assertEqual(
                1,
                daily_notes[0].read_text(encoding="utf-8").count("orchestrator smoke"),
            )

            # A repeated save from the same session rewrites its entry instead of adding one.
            session = [*command[:-2], "--session-id", "s-1", "--timeline"]
            third = subprocess.run([*session, "[09:00-09:20] session first"], text=True,
                                   capture_output=True, check=False, env=env)
            fourth = subprocess.run([*session, "[09:00-09:40] session again"], text=True,
                                    capture_output=True, check=False, env=env)

            self.assertEqual("appended", json.loads(third.stdout)["stages"]["context"]["timeline"])
            self.assertEqual("replaced", json.loads(fourth.stdout)["stages"]["context"]["timeline"])
            note = daily_notes[0].read_text(encoding="utf-8")
            self.assertEqual(1, note.count("<!-- session:s-1 -->"))
            self.assertNotIn("session first", note)

    def test_real_entry_accepts_mainline_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = isolated_env(tmp)
            admission_path = Path(tmp) / "admission.json"
            context_path = Path(tmp) / "context.md"
            admission_path.write_text(
                json.dumps(READY_ADMISSION), encoding="utf-8"
            )
            context_path.write_text(MAINLINE_CONTEXT, encoding="utf-8")

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--orchestrate",
                 "--admission-file", str(admission_path), "amt",
                 "--context-file", str(context_path), "--skip-timeline"],
                text=True, capture_output=True, check=False, env=env,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual("succeeded", json.loads(result.stdout)["status"])
            self.assertEqual(
                MAINLINE_CONTEXT,
                (Path(tmp) / ".ai" / "contexts" / "amt.md").read_text(
                    encoding="utf-8"
                ),
            )

    def test_real_entry_rejects_invalid_context_before_audit_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = isolated_env(tmp)
            admission_path = Path(tmp) / "admission.json"
            context_path = Path(tmp) / "context.md"
            admission_path.write_text(
                json.dumps(READY_ADMISSION), encoding="utf-8"
            )
            context_path.write_text("invalid context", encoding="utf-8")

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--orchestrate",
                    "--admission-file", str(admission_path),
                    "--audit-thread-id", "thread-that-must-not-dispatch",
                    "--audit-cwd", "/project",
                    "amt",
                    "--context-file", str(context_path),
                    "--skip-timeline",
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )

            self.assertEqual(2, result.returncode)
            receipt = json.loads(result.stdout)
            self.assertEqual("failed", receipt["stages"]["preflight"]["status"])
            self.assertEqual(
                "preflight_failed", receipt["stages"]["audit"]["reason"]
            )
            self.assertFalse((Path(tmp) / ".ai" / "audits").exists())

    def test_real_entry_help_exits_before_any_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = isolated_env(tmp)
            admission_path = Path(tmp) / "admission.json"
            admission_path.write_text(
                json.dumps(READY_ADMISSION), encoding="utf-8"
            )

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--orchestrate",
                    "--admission-file", str(admission_path),
                    "--audit-thread-id", "thread-that-must-not-dispatch",
                    "--audit-cwd", "/project",
                    "amt",
                    "--help",
                ],
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )

            self.assertEqual(0, result.returncode)
            self.assertIn("save-context --orchestrate <abbr>", result.stdout)
            self.assertNotIn("save-context.checkpoint.v1", result.stdout)
            self.assertFalse((Path(tmp) / ".ai" / "audits").exists())

    def test_session_retire_reports_ended_after_successful_write(self) -> None:
        for env_name in SESSION_ENV_VARS:
            with self.subTest(env_name=env_name):
                runner = RecordingRunner([
                    completed(stdout="validation succeeded\n"),
                    completed(stdout="wrote /context\ntimeline skipped\n"),
                ])
                retire_runner = RecordingRetireRunner([completed()])
                code, receipt = orchestrate(
                    arguments(audit_thread_id=None, audit_cwd=None),
                    ["amt", "--context-file", "/tmp/context", "--skip-timeline"],
                    None,
                    READY_ADMISSION,
                    COMMANDS,
                    runner,
                    retire_runner=retire_runner,
                    env={env_name: "sess-123"},
                    rs_bin="/fake/rs",
                )

                self.assertEqual(0, code)
                self.assertEqual("succeeded", receipt["status"])
                self.assertEqual("ended", receipt["session_retire"])
                self.assertEqual(
                    [(
                        ["/fake/rs", "session", "report", "--state", "ended", "--event", "save-context"],
                        SESSION_RETIRE_TIMEOUT_SECONDS,
                    )],
                    retire_runner.calls,
                )
                self.assertLessEqual(retire_runner.calls[0][1], 5.0)

    def test_session_retire_edge_cases_never_fail_save_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            admission_path = root / "admission.json"
            context_path = root / "context.md"
            admission_path.write_text(json.dumps(READY_ADMISSION), encoding="utf-8")
            context_path.write_text(MAINLINE_CONTEXT, encoding="utf-8")

            # 1. Default real CLI write triggers rs session report --state ended --event save-context.
            log_default = root / "rs-default.log"
            rs_ok = write_fake_rs(root, log_default, exit_code=0)
            res = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    root / "home-default",
                    ANTIGRAVITY_CONVERSATION_ID="conv-1",
                    SAVE_CONTEXT_RS_BIN=str(rs_ok),
                ),
            )
            self.assertEqual(0, res.returncode, res.stderr)
            receipt = json.loads(res.stdout)
            self.assertEqual("ended", receipt["session_retire"])
            self.assertEqual(
                [["session", "report", "--state", "ended", "--event", "save-context"]],
                [json.loads(line) for line in log_default.read_text(encoding="utf-8").splitlines()],
            )

            # 2. --keep-live does not report ended and ignores failing session status --clear.
            log_keep = root / "rs-keep.log"
            rs_keep = write_fake_rs(
                root, log_keep, exit_code=1, stderr="Unknown session subcommand: status\n"
            )
            res_keep = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate", "--keep-live",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    root / "home-keep",
                    CODEX_THREAD_ID="thread-1",
                    SAVE_CONTEXT_RS_BIN=str(rs_keep),
                ),
            )
            self.assertEqual(0, res_keep.returncode, res_keep.stderr)
            self.assertEqual("kept_live", json.loads(res_keep.stdout)["session_retire"])
            keep_calls = [json.loads(line) for line in log_keep.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([["session", "status", "--clear"]], keep_calls)

            # 3. --dry-run skips write and skips rs completely.
            log_dry = root / "rs-dry.log"
            rs_dry = write_fake_rs(root, log_dry, exit_code=0)
            home_dry = root / "home-dry"
            res_dry = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate", "--dry-run",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    home_dry,
                    CLAUDE_CODE_SESSION_ID="claude-1",
                    SAVE_CONTEXT_RS_BIN=str(rs_dry),
                ),
            )
            self.assertEqual(0, res_dry.returncode, res_dry.stderr)
            dry_receipt = json.loads(res_dry.stdout)
            self.assertTrue(dry_receipt["dry_run"])
            self.assertEqual("skipped_dry_run", dry_receipt["session_retire"])
            self.assertFalse((home_dry / ".ai" / "contexts" / "amt.md").exists())
            self.assertFalse(log_dry.exists())

            # 4. No session env skips rs cleanly.
            log_noenv = root / "rs-noenv.log"
            rs_noenv = write_fake_rs(root, log_noenv, exit_code=0)
            res_noenv = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    root / "home-noenv",
                    SAVE_CONTEXT_RS_BIN=str(rs_noenv),
                ),
            )
            self.assertEqual(0, res_noenv.returncode, res_noenv.stderr)
            self.assertEqual("skipped_no_session_env", json.loads(res_noenv.stdout)["session_retire"])
            self.assertFalse(log_noenv.exists())

            # 5. Multiple conflicting session envs skip rs cleanly.
            log_multi = root / "rs-multi.log"
            rs_multi = write_fake_rs(root, log_multi, exit_code=0)
            res_multi = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    root / "home-multi",
                    ANTIGRAVITY_CONVERSATION_ID="conv-1",
                    CODEX_THREAD_ID="thread-1",
                    SAVE_CONTEXT_RS_BIN=str(rs_multi),
                ),
            )
            self.assertEqual(0, res_multi.returncode, res_multi.stderr)
            self.assertEqual(
                "skipped_ambiguous_session_env",
                json.loads(res_multi.stdout)["session_retire"],
            )
            self.assertFalse(log_multi.exists())

            # 6. rs failure records warning without breaking save-context exit code.
            log_fail = root / "rs-fail.log"
            rs_fail = write_fake_rs(root, log_fail, exit_code=2, stderr="daemon unavailable\n")
            res_fail = subprocess.run(
                [
                    sys.executable, str(SCRIPT), "--orchestrate",
                    "--admission-file", str(admission_path),
                    "amt", "--context-file", str(context_path), "--skip-timeline",
                ],
                text=True, capture_output=True, check=False,
                env=isolated_env(
                    root / "home-fail",
                    ANTIGRAVITY_CONVERSATION_ID="conv-1",
                    SAVE_CONTEXT_RS_BIN=str(rs_fail),
                ),
            )
            self.assertEqual(0, res_fail.returncode)
            fail_receipt = json.loads(res_fail.stdout)
            self.assertEqual("succeeded", fail_receipt["status"])
            self.assertEqual("failed", fail_receipt["session_retire"])
            self.assertIn("daemon unavailable", fail_receipt["session_retire_warning"])
            self.assertIn("warning: session_retire failed", res_fail.stderr)

    def test_session_retire_skipped_on_write_failure_and_works_in_legacy_mode(self) -> None:
        runner = RecordingRunner([
            completed(stdout="validation succeeded\n"),
            completed(1, stderr="disk full"),
        ])
        retire_runner = RecordingRetireRunner([])
        code, receipt = orchestrate(
            arguments(audit_thread_id=None, audit_cwd=None),
            ["amt", "--context-file", "/tmp/context", "--skip-timeline"],
            None,
            READY_ADMISSION,
            COMMANDS,
            runner,
            retire_runner=retire_runner,
            env={"ANTIGRAVITY_CONVERSATION_ID": "conv-1"},
            rs_bin="/fake/rs",
        )
        self.assertEqual(1, code)
        self.assertEqual("skipped_not_written", receipt["session_retire"])
        self.assertEqual([], retire_runner.calls)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            context_path = root / "context.md"
            context_path.write_text(MAINLINE_CONTEXT, encoding="utf-8")
            log_legacy = root / "rs-legacy.log"
            rs_ok = write_fake_rs(root, log_legacy, exit_code=0)

            res_dry = subprocess.run(
                [sys.executable, str(SCRIPT), "amt", "--context-file", str(context_path), "--skip-timeline", "--dry-run"],
                text=True, capture_output=True, check=False,
                env=isolated_env(root / "home-legacy", ANTIGRAVITY_CONVERSATION_ID="conv-1", SAVE_CONTEXT_RS_BIN=str(rs_ok)),
            )
            self.assertEqual(0, res_dry.returncode, res_dry.stderr)
            self.assertIn("session_retire: skipped_dry_run", res_dry.stdout)
            self.assertFalse(log_legacy.exists())

            res_save = subprocess.run(
                [sys.executable, str(SCRIPT), "amt", "--context-file", str(context_path), "--skip-timeline"],
                text=True, capture_output=True, check=False,
                env=isolated_env(root / "home-legacy", ANTIGRAVITY_CONVERSATION_ID="conv-1", SAVE_CONTEXT_RS_BIN=str(rs_ok)),
            )
            self.assertEqual(0, res_save.returncode, res_save.stderr)
            self.assertIn("session_retire: ended", res_save.stdout)
            self.assertEqual(
                [["session", "report", "--state", "ended", "--event", "save-context"]],
                [json.loads(line) for line in log_legacy.read_text(encoding="utf-8").splitlines()],
            )


if __name__ == "__main__":
    unittest.main()
