#!/usr/bin/env python3
"""Collect collaboration telemetry, dispatch unaudited Codex session audits, and run `collab-weekly`.

 Subcommands:
- `facts`: Layer 1 deterministic collector (`collab-weekly.facts.v2`, 0 tokens): per-message raw JSONL
  windowing across Antigravity/Codex/Claude, read-only runtime ledgers, and Top 10-15 anomaly slices.
- `weekly`: Scheduled collaboration report: generates `collab-weekly.facts.v2` (plus optional Layer 2
  bounded Jev denoising when configured), dispatches a Codex Run by `automations/collab-weekly.md`,
  and sends `## 私信摘要` to the user via `larkbot me`.
- `scan` / `dispatch`: Per-message human correction/nudge scan and unaudited Codex audit dispatcher.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_usage  # noqa: E402
import collab_weekly_facts as cwf  # noqa: E402

CLI = "session-corrections"
COMMANDS = ["facts", "scan", "dispatch", "weekly", "usage"]
SCAN_SCHEMA = "session-corrections.scan.v1"
DISPATCH_SCHEMA = "session-corrections.dispatch.v1"
WEEKLY_SCHEMA = "session-corrections.weekly.v2"
TZ = cwf.TZ
SCRIPTS = Path(__file__).resolve().parent
AUDIT_RS = SCRIPTS / "save-context-audit-rs"
REPO = SCRIPTS.parent
WEEKLY_RULES = REPO / "automations/collab-weekly.md"
# The Run's workspace must be a git checkout and its writable path workspace-relative; tmp/collab-weekly is un-ignored.
WEEKLY_STAGING = "tmp/collab-weekly"

CORRECTION = re.compile(
    r"不对|错了|搞错|弄错|写错|改错|理解错|看错|有误|不准确|"
    r"不是(?:这个|这样|我要|要你|让你)|我说的是|我是说|我的意思是|我要的是|没让你|谁让你|"
    r"跑偏|偏了|方向不对|答非所问|"
    r"漏了|漏掉|遗漏|没改全|没改完|还有[^，。\n]{0,8}没(?:改|做|处理|提交|推|跑|验证|删|加)|你忘了|"
    r"重做|重来|返工|改回去|"
    r"还是不行|还是没|又错|又没|又忘|怎么又|没生效|不生效|"
    r"\b(?:wrong|incorrect|you missed)\b",
    re.I,
)
MAX_CORRECTION_CHARS = 150
NUDGE = re.compile(r"^(?:继续|接着|接着做|继续做|然后呢|好了吗|好了没|怎么样了|进展呢?|还没好|别停|为什么停了?)[。!！?？~～]*$")
DONE = re.compile(r"^(?:执行了|执行完了?|已执行|跑了|跑完了?|跑好了|好了|弄好了|搞定了?|装好了|改好了)[。!！~～]*$")
SELF = re.compile(r"不好意思|打错|说错|我写错|我记错|我看错|点错|按错|口误")

Message = tuple[str, bool]


def classify(messages: list[Message]) -> list[dict[str, Any]]:
    hits = []
    kept = [
        (t, counted)
        for t, counted in ((cwf.clean_user_text(raw), counted) for raw, counted in messages)
        if t and not cwf.INJECTED_RE.match(t) and not t.startswith("/")
    ]
    for index, (text, counted) in enumerate(kept[1:], start=1):
        if not counted:
            continue
        if NUDGE.match(text):
            hits.append({"turn": index, "kind": "nudge", "term": text, "excerpt": text})
            continue
        if DONE.match(text):
            hits.append({"turn": index, "kind": "done", "term": text, "excerpt": text})
            continue
        found = CORRECTION.search(text) if len(text) <= MAX_CORRECTION_CHARS else None
        if found and not SELF.search(text):
            start_pos = max(0, found.start() - 25)
            hits.append({
                "turn": index,
                "kind": "correction",
                "term": found.group(0),
                "excerpt": text[start_pos : found.end() + 35].replace("\n", " "),
            })
    return hits


def _trace_to_scan_session(trace: cwf.SessionTrace) -> dict[str, Any]:
    messages: list[Message] = [(t.user_text, t.in_window) for t in trace.turns]
    asks = sum(1 for t in trace.turns if t.asked_question_in_window)
    short = 0
    for idx in range(1, len(trace.turns)):
        if trace.turns[idx].in_window and trace.turns[idx - 1].asked_question:
            short += len(trace.turns[idx].user_text) <= 12
    extra: dict[str, Any] = {
        "transcript": trace.transcript_path,
        "idle_seconds": trace.idle_seconds,
        "load_route": trace.load_route,
        "decision_asks": asks,
        "short_replies": short,
    }
    if trace.client == "codex":
        extra["rollout"] = trace.transcript_path
    return {
        "client": trace.client,
        "id": trace.session_id,
        "title": trace.title,
        "cwd": trace.cwd,
        "human_turns": len(trace.window_turns),
        "hits": classify(messages),
        **extra,
    }


READERS = {
    "codex": cwf.parse_codex_sessions,
    "claude": cwf.parse_claude_sessions,
    "antigravity": cwf.parse_antigravity_sessions,
}


def window(args: argparse.Namespace) -> tuple[datetime, datetime]:
    today = datetime.now(TZ).date()
    since = args.since or today - timedelta(days=2)
    until = args.until or today + timedelta(days=1)
    if since >= until:
        raise ValueError("--since must be earlier than --until")
    return datetime.combine(since, datetime.min.time(), TZ), datetime.combine(until, datetime.min.time(), TZ)


def collect(clients: list[str], home: Path, start: datetime, end: datetime) -> tuple[list[dict[str, Any]], dict[str, str]]:
    sessions: list[dict[str, Any]] = []
    gaps: dict[str, str] = {}
    for client in clients:
        try:
            traces, c_gaps = READERS[client](home, start, end)
            sessions.extend(_trace_to_scan_session(tr) for tr in traces if tr.window_turns)
            if c_gaps:
                gaps[client] = "; ".join(c_gaps[:3])
        except (OSError, sqlite3.Error) as exc:
            gaps[client] = f"{type(exc).__name__}: {exc}"
    return sessions, gaps


def counts(sessions: list[dict[str, Any]]) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for item in sessions:
        row = result.setdefault(
            item["client"],
            {
                "sessions": 0,
                "with_corrections": 0,
                "corrections": 0,
                "nudges": 0,
                "done_reports": 0,
                "decision_asks": 0,
                "short_replies": 0,
            },
        )
        row["sessions"] += 1
        hits = item.get("hits") or []
        corrections = sum(hit["kind"] == "correction" for hit in hits)
        row["with_corrections"] += corrections > 0
        row["corrections"] += corrections
        row["nudges"] += sum(hit["kind"] == "nudge" for hit in hits)
        row["done_reports"] += sum(hit["kind"] == "done" for hit in hits)
        row["decision_asks"] += item.get("decision_asks", 0)
        row["short_replies"] += item.get("short_replies", 0)
    return result


def registered_sessions(home: Path) -> set[str]:
    """Sessions with a friction occurrence; `agent-frictions add/hit` writes them from all three clients."""
    path = home / ".ai/frictions/occurrences.jsonl"
    sessions = set()
    if path.is_file():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                session_id = json.loads(line).get("session")
            except (ValueError, AttributeError):
                continue
            if session_id:
                sessions.add(str(session_id))
    return sessions


def scan(args: argparse.Namespace) -> dict[str, Any]:
    start, end = window(args)
    sessions, gaps = collect(args.client or list(READERS), args.home, start, end)
    registered = registered_sessions(args.home)
    for item in sessions:
        item["friction_registered"] = item["id"] in registered
    return {
        "schema": SCAN_SCHEMA,
        "kind": "data",
        "window": [start.isoformat(), end.isoformat()],
        "counts": counts(sessions),
        "gaps": gaps,
        "sessions": [item for item in sessions if item.get("hits") or item.get("gap")],
    }


def facts(args: argparse.Namespace) -> dict[str, Any]:
    start, end = window(args)
    max_slices = max(1, min(int(args.max_slices), 15))
    packet = cwf.collect_facts(
        args.home,
        start,
        end,
        max_slices=max_slices,
        runtime_db=args.runtime_db,
        tandem_db=args.tandem_db,
        jev_mode=args.jev,
        repo_root=REPO,
    )
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        encoded = json.dumps(packet, ensure_ascii=False, indent=1) + "\n"
        args.out.write_text(encoded, encoding="utf-8")
        return {
            "schema": cwf.FACTS_SCHEMA,
            "kind": "receipt",
            "out": str(args.out),
            "bytes": len(encoded.encode("utf-8")),
            "window": packet["window"],
            "clients": {k: {"status": v["status"], "active_sessions": v["active_sessions"]} for k, v in packet["clients"].items()},
            "ledgers": {k: v["status"] for k, v in packet["ledgers"].items()},
            "anomaly_funnel": packet["anomaly_funnel"],
            "denoise_status": packet["denoise"]["status"],
            "gaps": packet["gaps"],
        }
    return packet


def audited_threads(audit_root: Path) -> set[str]:
    threads = set()
    for receipt in audit_root.glob("*/receipt.json"):
        try:
            threads.add(json.loads(receipt.read_text(encoding="utf-8")).get("thread_id"))
        except (OSError, ValueError):
            continue
    return threads


def resolve_route(item: dict[str, Any], gtd: str) -> tuple[str | None, str, str | None]:
    """Return (route, source, project cwd) for the audit."""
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
        row = {
            "thread_id": item["id"],
            "cwd": item["cwd"],
            "corrections": len(corrections),
            "excerpts": [hit["excerpt"] for hit in corrections[:3]],
        }
        if item["id"] in audited:
            skipped.append({**row, "reason": "already_audited"})
        elif item["id"] in registered:
            skipped.append({**row, "reason": "friction_registered"})
        elif item["idle_seconds"] < args.quiet_minutes * 60:
            skipped.append({**row, "reason": "still_active"})
        else:
            candidates.append((item, row))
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
        command = [
            str(AUDIT_RS),
            "dispatch",
            "--thread-id",
            row["thread_id"],
            "--cwd",
            row["project_cwd"],
            "--route",
            row["route"],
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            row.update(result="failed", error="save-context-audit-rs dispatch timed out after 600 s")
            continue
        if result.returncode:
            row.update(
                result="failed",
                exit_code=result.returncode,
                error=(result.stderr.strip() or result.stdout.strip())[-600:],
            )
            continue
        try:
            receipt = json.loads(result.stdout)
        except ValueError:
            row.update(result="failed", error="save-context-audit-rs printed no JSON")
            continue
        row.update(result="dispatched", **{key: receipt.get(key) for key in ("run_id", "receipt_path", "status")})
    failed = sum(row.get("result") == "failed" for row in planned)
    return {
        "schema": DISPATCH_SCHEMA,
        "kind": "result",
        "dry_run": args.dry_run,
        "window": [start.isoformat(), end.isoformat()],
        "max": args.max,
        "planned": planned,
        "skipped": skipped,
        "failed": failed,
    }


def summary_section(report: Path) -> str:
    text = report.read_text(encoding="utf-8")
    match = re.search(r"^## 私信摘要\s*\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    return (match.group(1).strip() if match else text.strip())[:1500]


def weekly(args: argparse.Namespace) -> dict[str, Any]:
    today = args.date or datetime.now(TZ).date()
    start = datetime.combine(today - timedelta(days=7), datetime.min.time(), TZ)
    end = datetime.combine(today, datetime.min.time(), TZ)
    max_slices = max(1, min(int(args.max_slices), 15))
    packet = cwf.collect_facts(
        args.home,
        start,
        end,
        max_slices=max_slices,
        runtime_db=args.runtime_db,
        tandem_db=args.tandem_db,
        jev_mode="off" if args.dry_run else args.jev,
        repo_root=REPO,
    )
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"weekly-{today.isoformat()}"
    facts_path = args.out_dir / f"{stem}.facts.json"
    report = args.out_dir / f"{stem}.md"
    facts_path.write_text(json.dumps(packet, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    earlier = sorted(p for p in args.out_dir.glob("weekly-????-??-??.md") if p.stem < stem)
    previous = earlier[-1] if earlier else None
    result: dict[str, Any] = {
        "schema": WEEKLY_SCHEMA,
        "kind": "result",
        "dry_run": args.dry_run,
        "window": packet["window"],
        "clients": packet["clients"],
        "ledgers": {k: v["status"] for k, v in packet["ledgers"].items()},
        "anomaly_funnel": packet["anomaly_funnel"],
        "denoise": packet["denoise"]["status"],
        "gaps": packet["gaps"],
        "facts": str(facts_path),
        "scan": str(facts_path),
        "previous": str(previous) if previous else None,
        "report": str(report),
        "failed": 0,
    }
    if args.dry_run:
        return result

    draft = REPO / WEEKLY_STAGING / f"{stem}.md"
    draft.parent.mkdir(parents=True, exist_ok=True)
    draft.unlink(missing_ok=True)
    run_id, error = None, None
    try:
        started = subprocess.run(
            [
                str(args.rs),
                "run",
                "start",
                "--direct",
                "--worker",
                "codex",
                "--id",
                f"collab-{stem}-{os.environ.get('ROLLERSKATE_WORKFLOW_REQUEST_ID', int(time.time()))}",
                "--workspace",
                REPO.as_uri(),
                "--effect",
                "change",
                "--writable",
                WEEKLY_STAGING,
                "--timeout",
                str(args.timeout),
                "--objective",
                f"按 {WEEKLY_RULES} 完成去噪与周报撰写。本周事实包（collab-weekly.facts.v2）：{facts_path}。"
                f"上周报告：{previous or '无'}。输出路径：{draft}。",
                "--acceptance",
                f"{draft} 存在，严格按规则包含「私信摘要」及规定的 3 个拍板小节，无多余填充小节",
                "--acceptance",
                "除输出路径外没有修改任何文件，没有发送消息",
            ],
            capture_output=True,
            text=True,
            timeout=120,
        )
        body = json.loads(started.stdout or "{}")
        run = body.get("run") if isinstance(body.get("run"), dict) else body
        run_id = run.get("runId")
        if started.returncode or not run_id:
            error = f"rs run start exit {started.returncode}: {(started.stderr or started.stdout).strip()[-400:]}"
        else:
            waited = subprocess.run(
                [str(args.rs), "run", "wait", run_id, "--timeout", str(args.timeout + 300)],
                capture_output=True,
                text=True,
                timeout=args.timeout + 600,
            )
            if waited.returncode or not draft.is_file():
                error = f"Run {run_id} did not finish with a report (rs run wait exit {waited.returncode})"
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        error = f"{type(exc).__name__}: {exc}"

    if error is None:
        shutil.move(str(draft), report)
        message = f"协作周报 {today.isoformat()}\n\n{summary_section(report)}\n\n全文：{report}"
    else:
        message = f"协作周报 {today.isoformat()} 没生成：{error[:300]}\n事实包：{facts_path}"
    sent = subprocess.run([str(args.larkbot), "me", message], capture_output=True, text=True, timeout=120)
    result.update(
        run_id=run_id,
        error=error,
        delivered=sent.returncode == 0,
        failed=int(error is not None or sent.returncode != 0),
    )
    if sent.returncode:
        result["delivery_error"] = (sent.stderr or sent.stdout).strip()[-400:]
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--since", type=date.fromisoformat, help="first local day (default: two days ago)")
        sub.add_argument("--until", type=date.fromisoformat, help="exclusive local day (default: tomorrow)")
        sub.add_argument("--home", type=Path, default=Path.home())

    def facts_opts(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--runtime-db", type=Path, default=None, help="override ~/.rollerskate/runtime.db path")
        sub.add_argument("--tandem-db", type=Path, default=None, help="override ~/.tandem/tandem.db path")
        sub.add_argument("--max-slices", type=int, default=12, help="top anomaly slices emitted (1..15, default 12)")

    fcmd = commands.add_parser("facts", help="build Layer 1 deterministic collab-weekly.facts.v2 packet; 0 tokens")
    common(fcmd)
    facts_opts(fcmd)
    fcmd.add_argument("--jev", choices=["off", "auto"], default="off", help="optional bounded Jev denoise pass")
    fcmd.add_argument("--out", type=Path, default=None, help="write facts JSON to file and print receipt")
    fcmd.set_defaults(handler=facts)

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

    week = commands.add_parser("weekly", help="write the weekly collaboration report and send its summary to the user")
    week.add_argument("--date", type=date.fromisoformat, help="report day; the window is the 7 days before it")
    week.add_argument("--home", type=Path, default=Path.home())
    week.add_argument("--out-dir", type=Path, default=Path.home() / ".ai/amt/runtime/collab")
    week.add_argument("--timeout", type=int, default=1800, help="seconds the Codex Run may take")
    week.add_argument("--dry-run", action="store_true", help="write the fact packet only; start no Run, send nothing")
    week.add_argument("--jev", choices=["off", "auto"], default="auto", help="run Jev denoise on host if configured")
    facts_opts(week)
    week.add_argument("--rs", default=str(Path.home() / "Documents/me/Projects/rollerskate/scripts/rs"))
    week.add_argument("--larkbot", default=str(Path.home() / "Documents/me/Projects/larkbot/larkbot"))
    week.set_defaults(handler=weekly)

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
