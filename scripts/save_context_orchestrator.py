#!/usr/bin/env python3
"""Compose save-context helpers into one checkpoint invocation."""

from __future__ import annotations

import argparse
from collections.abc import Mapping
from dataclasses import dataclass
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Callable


SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import cli_usage  # noqa: E402
from save_context_recall import recall_stage, validate_recall  # noqa: E402

CLI = "save-context"
COMMANDS = ["save", "orchestrate", "usage"]
HELP_FLAGS = {"-h", "--help"}
RunCommand = Callable[[list[str], str | None], subprocess.CompletedProcess[str]]
RetireRunner = Callable[[list[str], float], subprocess.CompletedProcess[str]]
ADMISSION_SCHEMA = "save-context.admission.v1"
ADMISSION_DECISIONS = {"checkpoint_ready", "continue_work"}
MAX_ADMISSION_BYTES = 16 * 1024
MAX_ADMISSION_ITEMS = 20
MAX_ADMISSION_ITEM_LENGTH = 500
SESSION_ENV_VARS = (
    "ANTIGRAVITY_CONVERSATION_ID",
    "CODEX_THREAD_ID",
    "CLAUDE_CODE_SESSION_ID",
)
RS_BIN_ENV_VARS = ("SAVE_CONTEXT_RS_BIN", "RS_BIN")
SESSION_RETIRE_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class Commands:
    audit: tuple[str, ...] = (
        sys.executable,
        str(SCRIPT_DIR / "save_context_audit_rs.py"),
    )
    context: tuple[str, ...] = (
        sys.executable,
        str(SCRIPT_DIR / "save_context.py"),
    )


def run_command(
    command: list[str], input_text: str | None
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError as error:
        return subprocess.CompletedProcess(
            command,
            126,
            "",
            f"cannot start helper {command[0]}: {error}",
        )


def compact_detail(completed: subprocess.CompletedProcess[str]) -> str:
    detail = completed.stderr.strip() or completed.stdout.strip()
    return detail[-500:]


def default_rs_path() -> Path:
    return Path.home() / "Documents/me/Projects/rollerskate/scripts/rs"


def resolve_rs_command(
    env: Mapping[str, str],
    rs_bin: str | Path | None = None,
) -> tuple[Path, bool]:
    if rs_bin is not None:
        return Path(rs_bin).expanduser(), True
    for name in RS_BIN_ENV_VARS:
        value = (env.get(name) or "").strip()
        if value:
            return Path(value).expanduser(), True
    return default_rs_path(), False


def run_retire_command(
    command: list[str],
    timeout: float = SESSION_RETIRE_TIMEOUT_SECONDS,
) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            command,
            text=True,
            capture_output=True,
            check=False,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(
            command,
            124,
            "",
            f"timed out after {timeout:g}s",
        )
    except OSError as error:
        return subprocess.CompletedProcess(
            command,
            126,
            "",
            f"cannot start {command[0]}: {error}",
        )


def retire_session(
    *,
    keep_live: bool = False,
    dry_run: bool = False,
    env: Mapping[str, str] | None = None,
    rs_bin: str | Path | None = None,
    runner: RetireRunner = run_retire_command,
    timeout: float = SESSION_RETIRE_TIMEOUT_SECONDS,
) -> tuple[str, str | None]:
    """Best-effort Rollerskate session retirement after a successful save."""
    if dry_run:
        return "skipped_dry_run", None

    active_env = os.environ if env is None else env
    present_envs = [
        name for name in SESSION_ENV_VARS if (active_env.get(name) or "").strip()
    ]
    rs_path, configured = resolve_rs_command(active_env, rs_bin)
    rs_available = True if runner is not run_retire_command else rs_path.exists()

    if keep_live:
        if len(present_envs) == 1 and rs_available:
            try:
                runner([str(rs_path), "session", "status", "--clear"], timeout)
            except Exception:
                pass
        return "kept_live", None

    if not present_envs:
        return "skipped_no_session_env", None
    if len(present_envs) > 1:
        return "skipped_ambiguous_session_env", None
    if not configured and not rs_available:
        return "skipped_rs_unavailable", None

    command = [
        str(rs_path),
        "session",
        "report",
        "--state",
        "ended",
        "--event",
        "save-context",
    ]
    try:
        completed = runner(command, timeout)
    except Exception as error:
        warning = f"session_retire failed: {error}"
        print(f"warning: {warning}", file=sys.stderr)
        return "failed", warning

    if completed.returncode != 0:
        detail = compact_detail(completed) or f"exit code {completed.returncode}"
        warning = f"session_retire failed: {detail}"
        print(f"warning: {warning}", file=sys.stderr)
        return "failed", warning

    return "ended", None


def parse_admission(content: str) -> dict[str, Any]:
    if len(content.encode("utf-8")) > MAX_ADMISSION_BYTES:
        raise ValueError("admission exceeds 16 KiB")
    try:
        admission = json.loads(content)
    except json.JSONDecodeError as error:
        raise ValueError(f"admission returned invalid JSON: {error}") from error
    if not isinstance(admission, dict):
        raise ValueError("admission must be a JSON object")
    if admission.get("schema") != ADMISSION_SCHEMA:
        raise ValueError(f"admission schema must be {ADMISSION_SCHEMA}")
    decision = admission.get("decision")
    if decision not in ADMISSION_DECISIONS:
        raise ValueError(
            "admission decision must be checkpoint_ready or continue_work"
        )
    checked = admission.get("checked")
    actionable = admission.get("actionable")
    if (
        not isinstance(checked, list)
        or not checked
        or len(checked) > MAX_ADMISSION_ITEMS
        or not all(
            isinstance(item, str)
            and item.strip()
            and len(item) <= MAX_ADMISSION_ITEM_LENGTH
            for item in checked
        )
    ):
        raise ValueError("admission checked must be a non-empty string list")
    if (
        not isinstance(actionable, list)
        or len(actionable) > MAX_ADMISSION_ITEMS
        or not all(
            isinstance(item, str)
            and item.strip()
            and len(item) <= MAX_ADMISSION_ITEM_LENGTH
            for item in actionable
        )
    ):
        raise ValueError("admission actionable must be a string list")
    if decision == "checkpoint_ready" and actionable:
        raise ValueError("checkpoint_ready admission cannot contain actionable items")
    if decision == "continue_work" and not actionable:
        raise ValueError("continue_work admission requires actionable items")
    validate_recall(admission.get("recall"))
    return admission


def read_admission(path: str) -> dict[str, Any]:
    try:
        admission_path = Path(path).expanduser()
        if admission_path.stat().st_size > MAX_ADMISSION_BYTES:
            raise ValueError("admission exceeds 16 KiB")
        content = admission_path.read_text(encoding="utf-8")
    except OSError as error:
        raise ValueError(f"cannot read admission file {path}: {error}") from error
    return parse_admission(content)


def admission_stage(
    admission: dict[str, Any], pause_override: bool
) -> tuple[dict[str, Any], bool]:
    decision = admission["decision"]
    actionable = admission["actionable"]
    if pause_override and decision != "continue_work":
        raise ValueError(
            "--pause-override requires admission decision continue_work"
        )
    if decision == "continue_work" and not pause_override:
        return ({
            "status": "blocked",
            "decision": decision,
            "checked_count": len(admission["checked"]),
            "actionable": actionable,
        }, False)
    return ({
        "status": "overridden" if pause_override else "succeeded",
        "decision": decision,
        "checked_count": len(admission["checked"]),
        **({"actionable": actionable} if actionable else {}),
    }, True)


def audit_stage(
    args: argparse.Namespace,
    commands: Commands,
    runner: RunCommand,
) -> dict[str, Any]:
    source = args.audit_thread_id or args.audit_rollout
    if not source:
        return {"status": "skipped", "reason": "not_requested"}

    command = [*commands.audit, "dispatch"]
    if args.audit_thread_id:
        command.extend(["--thread-id", args.audit_thread_id])
    else:
        command.extend(["--rollout", args.audit_rollout])
    command.extend(["--cwd", args.audit_cwd, "--route", args.abbr])
    if args.audit_ll:
        command.extend(["--ll", args.audit_ll])

    completed = runner(command, None)
    if completed.returncode != 0:
        return {
            "status": "failed",
            "exit_code": completed.returncode,
            "detail": compact_detail(completed),
        }
    try:
        receipt = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        return {
            "status": "failed",
            "exit_code": 1,
            "detail": f"audit returned invalid JSON: {error}",
        }
    if not isinstance(receipt, dict):
        return {
            "status": "failed",
            "exit_code": 1,
            "detail": "audit returned JSON that is not an object",
        }
    return {
        "status": receipt.get("status", "pending"),
        **{
            key: receipt[key]
            for key in (
                "run_id", "receipt_path", "output_path", "participant_policy"
            )
            if key in receipt
        },
    }


def context_stage(
    context_args: list[str],
    input_text: str | None,
    commands: Commands,
    runner: RunCommand,
) -> tuple[dict[str, Any], subprocess.CompletedProcess[str]]:
    completed = runner([*commands.context, *context_args], input_text)
    if completed.returncode != 0:
        return ({
            "status": "failed",
            "exit_code": completed.returncode,
            "detail": compact_detail(completed),
        }, completed)
    lines = [line for line in completed.stdout.splitlines() if line.strip()]
    return ({
        "status": "succeeded",
        "timeline": next(
            (line.split(" ", 1)[0] for line in lines
             if line.startswith(("appended ", "replaced "))),
            "unchanged",
        ),
        "output": lines[-3:],
    }, completed)


def context_preflight_stage(
    context_args: list[str],
    input_text: str | None,
    commands: Commands,
    runner: RunCommand,
) -> tuple[dict[str, Any], subprocess.CompletedProcess[str]]:
    completed = runner(
        [*commands.context, *context_args, "--validate-only"], input_text
    )
    if completed.returncode != 0:
        return ({
            "status": "failed",
            "exit_code": completed.returncode,
            "detail": compact_detail(completed),
        }, completed)
    return ({"status": "succeeded"}, completed)


def option_value(arguments: list[str], name: str) -> str:
    for index, argument in enumerate(arguments):
        if argument == name and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith(f"{name}="):
            return argument.split("=", 1)[1]
    return ""


def orchestrate(
    args: argparse.Namespace,
    context_args: list[str],
    input_text: str | None,
    admission: dict[str, Any],
    commands: Commands = Commands(),
    runner: RunCommand = run_command,
    *,
    retire_runner: RetireRunner = run_retire_command,
    env: Mapping[str, str] | None = None,
    rs_bin: str | Path | None = None,
) -> tuple[int, dict[str, Any]]:
    stages: dict[str, Any] = {}
    dry_run = bool(getattr(args, "dry_run", False) or "--validate-only" in context_args)
    keep_live = bool(getattr(args, "keep_live", False))
    stages["admission"], admitted = admission_stage(
        admission, args.pause_override
    )
    if not admitted:
        for name in ("recall", "preflight", "audit", "context"):
            stages[name] = {"status": "skipped", "reason": "continue_work"}
        stages["recall"]["count"] = 0
        return 3, {
            "schema": "save-context.checkpoint.v1",
            "status": "continue_work",
            "stages": stages,
            "session_retire": "skipped_not_written",
        }
    stages["recall"] = recall_stage(admission.get("recall"))
    if stages["recall"]["status"] == "failed":
        for name in ("preflight", "audit", "context"):
            stages[name] = {"status": "skipped", "reason": "recall_failed"}
        return 1, {
            "schema": "save-context.checkpoint.v1",
            "status": "failed",
            "stages": stages,
            "session_retire": "skipped_not_written",
        }
    stages["preflight"], preflight_result = context_preflight_stage(
        context_args, input_text, commands, runner
    )
    if preflight_result.returncode != 0:
        for name in ("audit", "context"):
            stages[name] = {"status": "skipped", "reason": "preflight_failed"}
        return preflight_result.returncode, {
            "schema": "save-context.checkpoint.v1",
            "status": "failed",
            "stages": stages,
            "session_retire": "skipped_not_written",
        }

    if dry_run:
        for name in ("audit", "context"):
            stages[name] = {"status": "skipped", "reason": "dry_run"}
        return 0, {
            "schema": "save-context.checkpoint.v1",
            "status": "succeeded",
            "dry_run": True,
            "stages": stages,
            "session_retire": "skipped_dry_run",
        }

    stages["audit"] = audit_stage(args, commands, runner)
    stages["context"], context_result = context_stage(
        context_args, input_text, commands, runner
    )
    if context_result.returncode != 0:
        return context_result.returncode, {
            "schema": "save-context.checkpoint.v1",
            "status": "failed",
            "stages": stages,
            "session_retire": "skipped_not_written",
        }

    retire_status, retire_warning = retire_session(
        keep_live=keep_live,
        dry_run=False,
        env=env,
        rs_bin=rs_bin,
        runner=retire_runner,
    )
    degraded = any(
        stage["status"] == "failed"
        for name, stage in stages.items()
        if name != "context"
    )
    receipt: dict[str, Any] = {
        "schema": "save-context.checkpoint.v1",
        "status": "degraded" if degraded else "succeeded",
        "stages": stages,
        "session_retire": retire_status,
    }
    if retire_warning:
        receipt["session_retire_warning"] = retire_warning
    return 0, receipt


def orchestration_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="save-context --orchestrate",
        usage=(
            "save-context --orchestrate <abbr> --admission-file FILE "
            "[audit options] [context options]"
        ),
        add_help=False,
    )
    parser.add_argument("--orchestrate", action="store_true")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--audit-thread-id")
    source.add_argument("--audit-rollout")
    parser.add_argument("--audit-cwd")
    parser.add_argument("--audit-ll")
    parser.add_argument("--admission-file")
    parser.add_argument("--pause-override", action="store_true")
    parser.add_argument(
        "--keep-live",
        action="store_true",
        help="Keep the current Rollerskate session live instead of reporting ended",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate without writing context/timeline, dispatching audit, or retiring the session",
    )
    return parser


def print_orchestrated_help(parser: argparse.ArgumentParser) -> int:
    parser.print_help()
    print("\nContext options after <abbr> are forwarded to save_context.py:\n", flush=True)
    return subprocess.run(
        [sys.executable, str(SCRIPT_DIR / "save_context.py"), "--help"], check=False
    ).returncode


def main() -> int:
    argv = sys.argv[1:]
    command = "usage" if argv == ["usage"] else "orchestrate" if "--orchestrate" in argv else "save"
    started = time.monotonic()
    code = 1
    try:
        if command == "usage":
            print(json.dumps(cli_usage.summarize(CLI, COMMANDS), ensure_ascii=False, indent=2))
            code = 0
        else:
            code = run_cli()
    except SystemExit as exit_:
        code = exit_.code if isinstance(exit_.code, int) else 1
        raise
    finally:
        cli_usage.record(CLI, command, started, code)
    return code


def run_cli() -> int:
    parser = orchestration_parser()
    args, context_args = parser.parse_known_args()
    # Help must exit before admission, audit dispatch or context writes, never as a checkpoint receipt.
    if sys.argv[1:] in (["--help"], ["-h"]) or (args.orchestrate and HELP_FLAGS & set(context_args)):
        return print_orchestrated_help(parser)
    if not args.orchestrate:
        if HELP_FLAGS & set(context_args):
            return subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "save_context.py"), *context_args],
                check=False,
            ).returncode
        forwarded = list(context_args)
        is_dry_run = bool(args.dry_run or "--validate-only" in forwarded)
        if args.dry_run and "--validate-only" not in forwarded:
            forwarded.append("--validate-only")
        returncode = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "save_context.py"), *forwarded],
            check=False,
        ).returncode
        if returncode != 0:
            return returncode
        retire_status, _ = retire_session(
            keep_live=args.keep_live,
            dry_run=is_dry_run,
        )
        print(f"session_retire: {retire_status}")
        return 0
    if not context_args or context_args[0].startswith("-"):
        parser.error("orchestrated save requires <abbr> before context options")
    if not args.admission_file:
        parser.error("orchestrated save requires --admission-file")
    if "--validate-only" in context_args:
        parser.error("--validate-only is reserved for orchestrator preflight")
    args.abbr = context_args[0]
    if (args.audit_thread_id or args.audit_rollout) and not args.audit_cwd:
        parser.error("--audit-cwd is required with an audit source")
    if args.audit_cwd and not (args.audit_thread_id or args.audit_rollout):
        parser.error("--audit-cwd requires --audit-thread-id or --audit-rollout")

    needs_stdin = "--context-stdin" in context_args or (
        option_value(context_args, "--context-file") == "-"
    )
    input_text = sys.stdin.read() if needs_stdin else None
    try:
        admission = read_admission(args.admission_file)
        exit_code, receipt = orchestrate(
            args, context_args, input_text, admission
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
