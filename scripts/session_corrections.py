#!/usr/bin/env python3
"""Find human sessions in Codex, Claude Code and Antigravity where the user corrected or nudged the agent.

Rules match user messages only; no agent is called. A hit is a sampled signal with known false positives
(clarifications such as "我的意思是" also match), not a verdict. `dispatch` sends unaudited Codex sessions
with corrections to the save-context agent audit; Claude and Antigravity hits are reported, not audited,
because the audit packet is built from Codex rollouts.
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import subprocess
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_usage  # noqa: E402

CLI = "session-corrections"
COMMANDS = ["scan", "dispatch", "usage"]
SCAN_SCHEMA = "session-corrections.scan.v1"
DISPATCH_SCHEMA = "session-corrections.dispatch.v1"
TZ = timezone(timedelta(hours=8))
SCRIPTS = Path(__file__).resolve().parent
AUDIT_RS = SCRIPTS / "save-context-audit-rs"

CORRECTION = re.compile(
    r"不对|错了|搞错|弄错|写错|改错|理解错|看错|有误|不准确|"
    r"不是(?:这个|这样|我要|要你|让你)|我说的是|我是说|我的意思是|我要的是|没让你|谁让你|"
    r"跑偏|偏了|方向不对|答非所问|"
    r"漏了|漏掉|遗漏|没改全|没改完|还有[^，。\n]{0,8}没(?:改|做|处理|提交|推|跑|验证|删|加)|你忘了|"
    r"重做|重来|返工|改回去|"
    r"还是不行|还是没|又错|又没|又忘|怎么又|没生效|不生效|"
    r"\b(?:wrong|incorrect|you missed)\b", re.I)
MAX_CORRECTION_CHARS = 150  # longer messages are mostly pasted material or new instructions
NUDGE = re.compile(r"^(?:继续|接着|接着做|继续做|然后呢|好了吗|好了没|怎么样了|进展呢?|还没好|别停|为什么停了?|"
                   r"go on|continue|keep going)[。!！?？~～]*$", re.I)
SELF = re.compile(r"不好意思|打错|说错|我写错|我记错|口误")
INJECTED = re.compile(r"^(?:<|# AGENTS\.md instructions|# Instructions for|RS 外部消息|Automation:|Automation ID:|"
                      r"You are handling one fixed-schema Rollerskate|The following is the Codex agent history|"
                      r"Caveat:|\[Request interrupted|Base directory for this skill|"
                      r"This session is being continued from a previous conversation)")
# `$load-context td:alert` or the Desktop link form `[$load-context](…/SKILL.md) td:alert`.
LOAD_ROUTE = re.compile(r"\$load-context\]?(?:\([^)]*\))?\s+([a-z0-9][a-z0-9-]*(?::[a-z0-9][a-z0-9-]*)?)\b")


def clean(text: str) -> str:
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    text = re.sub(r"<image[^>]*>|</image>|\[Image #\d+\]", "", text)
    # Codex wraps a request typed after history or annotations; only the part after the marker is the user's.
    if "## My request:" in text:
        text = text.split("## My request:", 1)[1]
    return text.strip()


# (text, counted): a message is counted only inside the window and only in the first file that holds it.
Message = tuple[str, bool]


def within(stamp: Any, start: datetime, end: datetime) -> bool:
    try:
        moment = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return False
    return start <= moment < end


def classify(messages: list[Message]) -> list[dict[str, Any]]:
    hits = []
    # The opening request states the task; only later turns can correct or nudge. Uncounted turns still
    # take part here, so an old opening request is not mistaken for a correction.
    kept = [(t, counted) for t, counted in ((clean(raw), counted) for raw, counted in messages)
            if t and not INJECTED.match(t) and not t.startswith("/")]
    for index, (text, counted) in enumerate(kept[1:], start=1):
        if not counted:
            continue
        if NUDGE.match(text):
            hits.append({"turn": index, "kind": "nudge", "term": text, "excerpt": text})
            continue
        found = CORRECTION.search(text) if len(text) <= MAX_CORRECTION_CHARS else None
        if found and not SELF.search(text):
            start = max(0, found.start() - 25)
            hits.append({"turn": index, "kind": "correction", "term": found.group(0),
                         "excerpt": text[start:found.end() + 35].replace("\n", " ")})
    return hits


def session(client: str, sid: str, title: Any, cwd: Any, messages: list[Message], **extra: Any) -> dict[str, Any]:
    return {"client": client, "id": sid, "title": title, "cwd": cwd,
            "human_turns": sum(counted for _, counted in messages),
            "hits": classify(messages), **extra}


def codex(home: Path, start: datetime, end: datetime) -> list[dict[str, Any]]:
    db = home / ".codex/state_5.sqlite"
    with sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True) as conn:
        rows = conn.execute("SELECT id, title, cwd, rollout_path, first_user_message FROM threads "
                            "WHERE thread_source='user' AND created_at_ms < ? AND updated_at_ms >= ?",
                            (int(end.timestamp() * 1000), int(start.timestamp() * 1000))).fetchall()
    out = []
    for thread_id, title, cwd, path, first in rows:
        rollout = Path(path) if path else None
        if rollout is None or not rollout.is_file():
            out.append({"client": "codex", "id": thread_id, "gap": "rollout_missing"})
            continue
        messages, seen = [], set()
        with rollout.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                payload = item.get("payload") or {}
                if item.get("type") != "response_item" or payload.get("type") != "message" \
                        or payload.get("role") != "user":
                    continue
                text = "\n".join(c.get("text", "") for c in payload.get("content", [])
                                 if c.get("type") == "input_text")
                key = (item.get("timestamp"), text)
                if key in seen or INJECTED.match(clean(text)):
                    continue
                seen.add(key)
                messages.append((text, within(item.get("timestamp"), start, end)))
        route = LOAD_ROUTE.search(f"{first or ''}\n{title or ''}")
        out.append(session("codex", thread_id, title, cwd, messages, rollout=str(rollout),
                           idle_seconds=int(time.time() - rollout.stat().st_mtime),
                           load_route=route.group(1) if route else None))
    return out


def claude_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    return "\n".join(b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")


def claude(home: Path, start: datetime, end: datetime) -> list[dict[str, Any]]:
    # A resumed or forked session copies earlier turns into a new file; count each turn once.
    out, copied = [], set()
    for path in sorted((home / ".claude/projects").glob("*/*.jsonl")):
        if path.stat().st_mtime < start.timestamp():
            continue
        messages, entry, title, cwd, first = [], set(), None, None, None
        with path.open(encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    item = json.loads(line)
                except ValueError:
                    continue
                entry.add(item.get("entrypoint"))
                cwd = cwd or item.get("cwd")
                if item.get("type") == "ai-title":
                    title = item.get("aiTitle")
                stamp = item.get("timestamp")
                if stamp and first is None:
                    first = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if item.get("type") == "user" and item.get("turnOrigin") == "human" and not item.get("isMeta"):
                    text = claude_text(item.get("message") or {})
                    messages.append((text, within(stamp, start, end) and (stamp, text) not in copied))
                    copied.add((stamp, text))
        # sdk-cli sessions are headless workers (for example Rollerskate runs), not the user.
        if "sdk-cli" in entry or first is None or first >= end:
            continue
        out.append(session("claude", path.stem, title, cwd, messages))
    return out


DOORBELL = "（自动门铃："


def antigravity(home: Path, start: datetime, end: datetime) -> list[dict[str, Any]]:
    db = home / ".gemini/antigravity-cli/conversation_summaries.db"
    # immutable=1: the CLI keeps the database open in WAL mode, which a plain read-only open refuses.
    with sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True) as conn:
        convs = conn.execute("SELECT conversation_id, title, workspace_uris FROM conversation_summaries "
                             "WHERE nesting_depth=0 AND last_user_input_time >= ? AND last_user_input_time < ?",
                             (start.astimezone(timezone.utc).isoformat(" "),
                              end.astimezone(timezone.utc).isoformat(" "))).fetchall()
        out = []
        for conv_id, title, workspace in convs:
            chunks = conn.execute("SELECT c13, c8 FROM conversations_fts_content WHERE c0=? AND c1>=0 ORDER BY c1",
                                  (conv_id,)).fetchall()
            messages = []
            for body, offsets in chunks:
                data = (body or "").encode("utf-8")
                points = [offset for _, offset in json.loads(offsets or "[]")]
                for a, b in zip(points, points[1:] + [len(data)]):
                    piece = data[a:b].decode("utf-8", errors="replace").strip()
                    # The RS mailbox doorbell is pasted into agy's input but is not a human turn.
                    if piece and not piece.startswith(DOORBELL):
                        # No per-message time here; the conversation-level window above applies.
                        messages.append((piece, True))
            out.append(session("antigravity", conv_id, title, workspace, messages))
    return out


READERS = {"codex": codex, "claude": claude, "antigravity": antigravity}


def window(args: argparse.Namespace) -> tuple[datetime, datetime]:
    today = datetime.now(TZ).date()
    since = args.since or today - timedelta(days=2)
    until = args.until or today + timedelta(days=1)
    if since >= until:
        raise ValueError("--since must be earlier than --until")
    return datetime.combine(since, datetime.min.time(), TZ), datetime.combine(until, datetime.min.time(), TZ)


def collect(clients: list[str], home: Path, start: datetime, end: datetime) -> tuple[list, dict]:
    sessions, gaps = [], {}
    for client in clients:
        try:
            sessions.extend(READERS[client](home, start, end))
        except (OSError, sqlite3.Error) as exc:
            gaps[client] = f"{type(exc).__name__}: {exc}"
    return sessions, gaps


def counts(sessions: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for item in sessions:
        row = result.setdefault(item["client"], {"sessions": 0, "with_corrections": 0, "corrections": 0,
                                                 "nudges": 0})
        row["sessions"] += 1
        hits = item.get("hits") or []
        corrections = sum(hit["kind"] == "correction" for hit in hits)
        row["with_corrections"] += corrections > 0
        row["corrections"] += corrections
        row["nudges"] += len(hits) - corrections
    return result


def registered_sessions(home: Path) -> set[str]:
    """Sessions with a friction occurrence; `agent-frictions add/hit` writes them from all three clients."""
    path = home / ".ai/frictions/occurrences.jsonl"
    sessions = set()
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                session_id = json.loads(line).get("session")
            except (ValueError, AttributeError):
                continue
            if session_id:
                sessions.add(session_id)
    return sessions


def scan(args: argparse.Namespace) -> dict[str, Any]:
    start, end = window(args)
    sessions, gaps = collect(args.client or list(READERS), args.home, start, end)
    registered = registered_sessions(args.home)
    for item in sessions:
        item["friction_registered"] = item["id"] in registered
    return {"schema": SCAN_SCHEMA, "kind": "data", "window": [start.isoformat(), end.isoformat()],
            "counts": counts(sessions), "gaps": gaps,
            "sessions": [item for item in sessions if item.get("hits") or item.get("gap")]}


def audited_threads(audit_root: Path) -> set[str]:
    threads = set()
    for receipt in audit_root.glob("*/receipt.json"):
        try:
            threads.add(json.loads(receipt.read_text(encoding="utf-8")).get("thread_id"))
        except (OSError, ValueError):
            continue
    return threads


def resolve_route(item: dict[str, Any], gtd: str) -> tuple[str | None, str, str | None]:
    """Return (route, source, project cwd) for the audit.

    An exact `$load-context <route>` from the opening request wins; otherwise one project for the cwd.
    Most Codex sessions start in a parent folder of many projects, so a cwd outside the routed project
    is replaced by the project's own directory (the folder of its index.md).
    """
    def resolve(*flag: str) -> list[dict[str, Any]]:
        try:
            result = subprocess.run([gtd, "project", "resolve", *flag], capture_output=True, text=True, timeout=60)
            data = json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return []
        return list(data.get("projects") or []) if data.get("status") == "OK" else []

    cwd = item.get("cwd") or ""
    if item.get("load_route"):
        route = item["load_route"]
        abbr = route.split(":", 1)[0]
        routed = resolve("--abbr", abbr)
        if len(routed) != 1 or not routed[0].get("entry"):
            return None, f"load-context route {route} does not resolve", None
        if any(project.get("abbr") == abbr for project in resolve("--cwd", cwd)):
            return route, "load_context", cwd
        return route, "load_context", str(Path(routed[0]["entry"]).parent)
    projects = resolve("--cwd", cwd)
    if len(projects) == 1:
        return projects[0]["abbr"], "cwd", cwd
    return None, f"cwd resolves to {len(projects)} projects", None


def dispatch(args: argparse.Namespace) -> dict[str, Any]:
    start, end = window(args)
    sessions, gaps = collect(["codex"], args.home, start, end)
    if gaps:
        raise OSError(f"Codex sessions unreadable: {gaps['codex']}")
    audited = audited_threads(args.audit_root)
    registered = registered_sessions(args.home)
    candidates, skipped = [], []
    for item in sessions:
        corrections = [hit for hit in item.get("hits") or [] if hit["kind"] == "correction"]
        if not corrections:
            continue
        row = {"thread_id": item["id"], "cwd": item["cwd"], "corrections": len(corrections),
               "excerpts": [hit["excerpt"] for hit in corrections[:3]]}
        if item["id"] in audited:
            skipped.append({**row, "reason": "already_audited"})
        elif item["id"] in registered:
            skipped.append({**row, "reason": "friction_registered"})
        elif item["idle_seconds"] < args.quiet_minutes * 60:
            skipped.append({**row, "reason": "still_active"})
        else:
            candidates.append((item, row))
    # Most corrections first, then the most recently idle; the cap bounds the audit token spend.
    candidates.sort(key=lambda pair: (-pair[1]["corrections"], pair[0]["idle_seconds"]))
    planned = []
    for item, row in candidates:
        if len(planned) >= args.max:
            skipped.append({**row, "reason": "over_max"})
            continue
        route, source, project_cwd = resolve_route(item, args.gtd)
        if route is None:
            skipped.append({**row, "reason": "route_unresolved", "detail": source})
            continue
        planned.append({**row, "route": route, "route_source": source, "project_cwd": project_cwd})
    for row in planned:
        if args.dry_run:
            row["result"] = "dry_run"
            continue
        command = [str(AUDIT_RS), "dispatch", "--thread-id", row["thread_id"], "--cwd", row["project_cwd"],
                   "--route", row["route"]]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            row.update(result="failed", error="save-context-audit-rs dispatch timed out after 600 s")
            continue
        if result.returncode:
            row.update(result="failed", exit_code=result.returncode,
                       error=(result.stderr.strip() or result.stdout.strip())[-600:])
            continue
        try:
            receipt = json.loads(result.stdout)
        except ValueError:
            row.update(result="failed", error="save-context-audit-rs printed no JSON")
            continue
        row.update(result="dispatched", **{key: receipt.get(key) for key in ("run_id", "receipt_path", "status")})
    failed = sum(row.get("result") == "failed" for row in planned)
    return {"schema": DISPATCH_SCHEMA, "kind": "result", "dry_run": args.dry_run,
            "window": [start.isoformat(), end.isoformat()], "max": args.max,
            "planned": planned, "skipped": skipped, "failed": failed}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--since", type=date.fromisoformat, help="first local day (default: two days ago)")
        sub.add_argument("--until", type=date.fromisoformat, help="exclusive local day (default: tomorrow)")
        sub.add_argument("--home", type=Path, default=Path.home())

    run = commands.add_parser("scan", help="list sessions with corrections or nudges; read-only")
    common(run)
    run.add_argument("--client", action="append", choices=list(READERS))
    run.set_defaults(handler=scan)

    send = commands.add_parser("dispatch", help="send unaudited Codex sessions with corrections to the agent audit")
    common(send)
    send.add_argument("--max", type=int, default=3, help="audits started per run (default 3)")
    send.add_argument("--quiet-minutes", type=int, default=60, help="skip sessions active more recently")
    send.add_argument("--dry-run", action="store_true", help="plan only; start no audit")
    send.add_argument("--audit-root", type=Path, default=Path.home() / ".ai/audits/save-context")
    send.add_argument("--gtd", default=str(Path.home() / ".ai/scripts/gtd"))
    send.set_defaults(handler=dispatch)

    usage = commands.add_parser("usage", help="local call statistics")
    usage.set_defaults(handler=lambda _args: cli_usage.summarize(CLI, COMMANDS))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started, code = time.monotonic(), 0
    try:
        result = args.handler(args)
        print(json.dumps(result, ensure_ascii=False, indent=1))
        code = 1 if isinstance(result, dict) and result.get("failed") else 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        code = 2
    cli_usage.record(CLI, args.command, started, code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
