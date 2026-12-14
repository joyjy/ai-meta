#!/usr/bin/env python3
"""Wait for the answer to an RS chat consult request; when none comes in time, report claim and doorbell state.

The asking session runs this in the background right after `rs chat post`, with the `mailboxEntries[].id` it
printed. Exit 0: an answer replying to the request arrived. Exit 4: no answer within the timeout; the output says
whether the other session claimed the request and what its doorbell reported, for the asker to tell the user.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_usage  # noqa: E402

CLI = "consult-wait"
COMMANDS = ["wait", "usage"]
SCHEMA = "consult-wait.v1"
NO_ANSWER = 4


def rs_json(rs: str, *args: str) -> dict[str, Any]:
    result = subprocess.run([rs, *args], capture_output=True, text=True, timeout=60)
    if result.returncode:
        raise RuntimeError(f"rs {' '.join(args[:3])} exit {result.returncode}: "
                           f"{(result.stderr or result.stdout).strip()[-300:]}")
    return json.loads(result.stdout)


def answer_to(rs: str, event_id: str) -> dict[str, Any] | None:
    for item in rs_json(rs, "chat", "history", "--limit", "200").get("items") or []:
        if item.get("replyToEventId") == event_id:
            return item
    return None


def wait(args: argparse.Namespace) -> dict[str, Any]:
    entry = rs_json(args.rs, "chat", "inbox", "inspect", args.entry)
    event_id = entry.get("eventId")
    if not event_id:
        raise RuntimeError(f"mailbox entry {args.entry} has no eventId")
    started = time.monotonic()
    while True:
        answer = answer_to(args.rs, event_id)
        waited = int(time.monotonic() - started)
        if answer or waited >= args.timeout:
            break
        time.sleep(min(args.interval, max(1, args.timeout - waited)))
    if answer is None:
        entry = rs_json(args.rs, "chat", "inbox", "inspect", args.entry)
    result = {"schema": SCHEMA, "kind": "result", "status": "answered" if answer else "no_answer",
              "entry": args.entry, "event": event_id, "recipient": entry.get("recipient"),
              "waited_seconds": waited, "claimed": entry.get("status") == "claimed",
              "claimed_at": entry.get("claimedAt"), "doorbell": entry.get("doorbell")}
    if answer:
        result["answer_event"] = answer.get("eventId")
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("wait", help="wait for the answer to one consult request; read-only")
    run.add_argument("entry", help="mailbox entry id (mbx_...) printed by `rs chat post`")
    run.add_argument("--timeout", type=int, default=900, help="seconds to wait for the answer (default 900)")
    run.add_argument("--interval", type=int, default=30, help="seconds between checks (default 30)")
    run.add_argument("--rs", default=str(Path.home() / "Documents/me/Projects/rollerskate/scripts/rs"))
    run.set_defaults(handler=wait)
    usage = commands.add_parser("usage", help="local call statistics")
    usage.set_defaults(handler=lambda _args: cli_usage.summarize(CLI, COMMANDS))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started, code = time.monotonic(), 0
    try:
        result = args.handler(args)
        print(json.dumps(result, ensure_ascii=False))
        code = NO_ANSWER if result.get("status") == "no_answer" else 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        code = 2
    cli_usage.record(CLI, args.command, started, code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
