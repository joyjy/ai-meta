#!/usr/bin/env python3
"""Layer 1 deterministic collector for collab-weekly (`collab-weekly.facts.v2`).

Zero-token, read-only host collector that:
1. Scans raw JSONL transcripts of Antigravity, Codex, and Claude Code strictly by per-message timestamps
   (abandoning `conversation_summaries.db` single-timestamp leakage), folding Claude cleanly when 0 active sessions.
2. Aggregates read-only runtime ledgers (`~/.rollerskate/runtime.db`, `~/.tandem/tandem.db`,
   `~/.ai/frictions/`, `~/.ai/usage/consult-wait.jsonl`) with week-over-week comparison and graceful
   `unavailable` degradation when any external database or log is missing.
3. Extracts structured tool/timing anomaly anchors (fail-then-BypassSandbox, repeated tool errors,
   single-turn tool-step outliers, 10-minute rapid human intervention bursts, mailbox doorbell rejection/timeout
   correlations, `/learn` and friction/correction tool anchors) and emits Top 10-15 high-suspicion slices
   with exact `file:line`, error summaries, and +-2 turns of context.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import stat
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

FACTS_SCHEMA = "collab-weekly.facts.v2"
TZ = timezone(timedelta(hours=8))
CLIENTS = ("antigravity", "codex", "claude")

BENCH_BACKLOG_LIMIT = 20
MAX_ANOMALY_SLICES = 15
MAX_GAPS = 50
JEV_MAX_STATE_CHARS = 4000
JEV_MAX_REQUEST_BYTES = 8192
JEV_VALID_CHOICES = frozenset({
    "tool_or_env_friction",
    "rule_or_model_friction",
    "benign_discussion_or_typo",
})

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TITLE_LINE_RE = re.compile(r'^\s*title\s*:\s*"((?:[^"\\]|\\.)*)"\s*$')
USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
ROUTE_CWD_RE = re.compile(r'"cwd"\s*:\s*"([^"]+)"')
EXIT_CODE_RE = re.compile(r"Command exited with code (\d+)")
LEARN_ANCHOR_RE = re.compile(
    r"(?:^|\s)(?:/learn|\$learn)\b|<command-name>/?learn</command-name>|skills/learn/SKILL\.md",
    re.I,
)
LOAD_ROUTE_RE = re.compile(r"(?:\$|/)load-context\]?(?:\([^)]*\))?\s+([a-z0-9][a-z0-9-]*(?::[a-z0-9][a-z0-9-]*)?)\b")
INJECTED_RE = re.compile(
    r"^(?:<system-reminder>|<SYSTEM_MESSAGE>|<CONTEXT_SUMMARY>|<skill>|# AGENTS\.md instructions|"
    r"# Instructions for|RS 外部消息|Automation:|Automation ID:|"
    r"You are handling one fixed-schema Rollerskate|The following is the Codex agent history|"
    r"Caveat:|\[Request interrupted|Base directory for this skill|"
    r"This session is being continued from a previous conversation)"
)
STALL_PING_RE = re.compile(
    r"^(?:继续|接着|然后呢|好了吗|好了没|怎么样了|进展呢?|还没好|别停|为什么停了?)[。!！?？~～]*$"
)
PURE_ACK_RE = re.compile(r"^(?:ok|okay|好|好的|可以|行|嗯|收到|同意|yes|y)[。!！~～]*$", re.I)
DOORBELL_PREFIX = "（自动门铃："
DECIDE_MARKER = "要你决定"

# Redaction patterns for optional Jev bounded classification payload
SECRET_PATTERNS = [
    (
        re.compile(
            r"\b(?:Bearer|access_token|refresh_token|api[_-]?token|auth[_-]?token|token|"
            r"api[_-]?key|secret[_-]?key|client[_-]?secret|secret|password|passwd|Authorization)"
            r"[=:\s\"']+(?:(?:Bearer|Basic)\s+)?[A-Za-z0-9._\-+/=]{6,}",
            re.I,
        ),
        "[REDACTED_TOKEN]",
    ),
    (
        re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghu|ghs|ghr|glpat|xoxb|xoxp|eyJ)[-_A-Za-z0-9.]{12,}\b"),
        "[REDACTED_TOKEN]",
    ),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
    (re.compile(r"\b\d{17}[\dXx]\b"), "[REDACTED_ID]"),
]
SENSITIVE_KEY_RE = re.compile(
    r"(?:access|refresh|auth|api|id|session|bearer)?[_-]?(?:token|secret|password|passwd|api[_-]?key|"
    r"private[_-]?key|authorization|cookie|credential)s?$",
    re.I,
)


def parse_ts(raw: Any) -> datetime | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, (int, float)):
        sec = raw / 1000.0 if raw > 1e11 else float(raw)
        try:
            return datetime.fromtimestamp(sec, tz=timezone.utc).astimezone(TZ)
        except (OSError, OverflowError, ValueError):
            return None
    text = str(raw).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif len(text) >= 5 and text[-5] in "+-" and text[-3] != ":":
        text = text[:-2] + ":" + text[-2:]
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ)


def pct(vals: list[float], q: float) -> float | None:
    if not vals:
        return None
    ordered = sorted(vals)
    idx = min(len(ordered) - 1, max(0, int(round((len(ordered) - 1) * q))))
    return round(ordered[idx], 2)


def stats(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0, "p50": None, "p90": None, "max": None, "avg": None}
    return {
        "n": len(vals),
        "p50": pct(vals, 0.5),
        "p90": pct(vals, 0.9),
        "max": round(max(vals), 2),
        "avg": round(sum(vals) / len(vals), 2),
    }


def open_ro_sqlite(path: Path) -> sqlite3.Connection:
    os.stat(path)
    last_err: Exception | None = None
    for mode in ("ro", "ro&immutable=1"):
        try:
            conn = sqlite3.connect(f"file:{path}?mode={mode}", uri=True)
            conn.row_factory = sqlite3.Row
            conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            return conn
        except sqlite3.Error as exc:
            last_err = exc
    raise sqlite3.OperationalError(str(last_err or f"Unable to open {path}"))


def clean_user_text(raw: str) -> str:
    text = raw or ""
    match = USER_REQ_RE.search(text)
    if match:
        text = match.group(1)
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S)
    text = re.sub(r"<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>", "", text, flags=re.S)
    text = re.sub(r"<command-message>.*?</command-message>", "", text, flags=re.S)
    cmd_name = re.search(r"<command-name>(.*?)</command-name>", text, flags=re.S)
    cmd_args = re.search(r"<command-args>(.*?)</command-args>", text, flags=re.S)
    if cmd_name:
        name_val = cmd_name.group(1).strip()
        args_val = cmd_args.group(1).strip() if cmd_args else ""
        text = f"{name_val} {args_val}".strip()
    text = re.sub(r"<image[^>]*>|</image>|\[Image #\d+\]", "", text)
    if "## My request:" in text:
        text = text.split("## My request:", 1)[1]
    return text.strip()


def compact_one_line(text: str, limit: int = 180) -> str:
    cleaned = re.sub(r"\s+", " ", (text or "").replace("\x1b", "")).strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1] + "…"


def classify_error_sig(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("permission denied", "operation not permitted", "eperm", "sandbox", "hardcoded system protection")):
        return "sandbox_or_permission"
    if any(k in low for k in ("command not found", "enoent", "no such file or directory", "file does not exist")):
        return "missing_file_or_binary"
    if any(k in low for k in ("target content not found", "no edits were applied")):
        return "edit_target_mismatch"
    if any(k in low for k in ("syntaxerror", "unrecognized arguments", "usage:", "jsondecodeerror")):
        return "syntax_or_cli_usage"
    if any(k in low for k in ("could not resolve hostname", "timed out", "timeout", "econnreset", "eof", "connection")):
        return "network_or_timeout"
    if "missing_scope" in low or "unauthorized" in low or "403" in low or "401" in low:
        return "auth_or_scope"
    return "tool_execution_error"


def extract_error_headline(text: str) -> str:
    raw = text or ""
    if "Command output:" in raw:
        raw = raw.split("Command output:", 1)[1]
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    for ln in lines:
        low = ln.lower()
        if any(k in low for k in ("error", "exception", "denied", "not permitted", "not found", "failed", "致命错误", "syntaxerror", "enoent", "eperm", "usage:")):
            return compact_one_line(ln, 160)
    return compact_one_line(lines[0] if lines else text, 160)


def decode_pbtxt_title(annotation_path: Path) -> str | None:
    if not annotation_path.is_file():
        return None
    try:
        for line in annotation_path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = TITLE_LINE_RE.match(line)
            if match:
                val = match.group(1)
                return val.replace('\\"', '"').replace("\\\\", "\\")
    except OSError:
        return None
    return None


@dataclass
class ToolErrorEvent:
    line: int
    signature: str
    summary: str


@dataclass
class TurnRecord:
    turn_index: int
    line: int
    timestamp: datetime | None
    in_window: bool
    user_text: str
    is_duplicate: bool = False
    raw_has_learn: bool = False
    has_window_events: bool = False
    first_window_event_line: int | None = None
    first_window_event_ts: datetime | None = None
    tool_calls_count: int = 0
    sandbox_bypasses: list[int] = field(default_factory=list)
    tool_errors: list[ToolErrorEvent] = field(default_factory=list)
    assistant_tail: str = ""
    asked_question: bool = False
    asked_question_in_window: bool = False
    friction_cmd: bool = False
    td_correction_cmd: bool = False


@dataclass
class SessionTrace:
    client: str
    session_id: str
    title: str
    cwd: str | None
    transcript_path: str
    load_route: str | None = None
    idle_seconds: int = 0
    doorbell_wakes: int = 0
    turns: list[TurnRecord] = field(default_factory=list)

    @property
    def window_turns(self) -> list[TurnRecord]:
        return [t for t in self.turns if t.in_window]

    @property
    def has_window_activity(self) -> bool:
        return bool(self.doorbell_wakes > 0 or any(t.in_window or t.has_window_events for t in self.turns))


def _event_in_window(event_ts: datetime | None, turn: TurnRecord, start: datetime, end: datetime) -> bool:
    if turn.is_duplicate:
        return False
    effective_ts = event_ts if event_ts is not None else turn.timestamp
    return bool(effective_ts is not None and (start <= effective_ts < end))


def _mark_window_event(turn: TurnRecord, lineno: int, event_ts: datetime | None) -> None:
    turn.has_window_events = True
    if turn.first_window_event_line is None:
        turn.first_window_event_line = lineno
    if turn.first_window_event_ts is None:
        turn.first_window_event_ts = event_ts if event_ts is not None else turn.timestamp


# ---------------------------------------------------------------------------
# 1. Three-Client Raw JSONL Parsers (Strictly Per-Message Timestamp Windowed)
# ---------------------------------------------------------------------------

def parse_antigravity_sessions(home: Path, start: datetime, end: datetime) -> tuple[list[SessionTrace], list[str]]:
    gaps: list[str] = []
    candidates: dict[str, tuple[Path, Path, float]] = {}
    roots = [home / ".gemini/antigravity-cli", home / ".gemini/antigravity"]
    found_any_root = False

    for app_root in roots:
        brain_root = app_root / "brain"
        try:
            entries = sorted(brain_root.iterdir())
        except FileNotFoundError:
            continue
        except OSError as exc:
            found_any_root = True
            gaps.append(f"antigravity_brain_unreadable:{brain_root}:{type(exc).__name__}: {exc}")
            continue
        found_any_root = True
        for entry in entries:
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                sid = entry.name
                if not SESSION_ID_RE.match(sid) or ".." in sid:
                    continue
                transcript = entry / ".system_generated/logs/transcript.jsonl"
                if transcript.is_symlink() or not transcript.is_file():
                    continue
                mtime = transcript.stat().st_mtime
                if mtime < start.timestamp():
                    continue
                prev = candidates.get(sid)
                if prev is None or mtime > prev[2]:
                    candidates[sid] = (transcript, app_root, mtime)
            except OSError as exc:
                gaps.append(f"antigravity_stat_error:{entry}:{type(exc).__name__}")

    if not found_any_root:
        return [], gaps

    sessions: list[SessionTrace] = []
    now_ts = datetime.now(TZ).timestamp()
    for sid, (transcript, app_root, mtime) in sorted(candidates.items()):
        turns: list[TurnRecord] = []
        active_turn: TurnRecord | None = None
        doorbell_wakes = 0
        cwd: str | None = None
        load_route: str | None = None
        try:
            with transcript.open(encoding="utf-8", errors="replace") as handle:
                for lineno, raw_line in enumerate(handle, start=1):
                    try:
                        step = json.loads(raw_line)
                    except ValueError:
                        continue
                    if not isinstance(step, dict):
                        continue
                    ts = parse_ts(step.get("created_at"))
                    stype = step.get("type")
                    source = step.get("source")
                    status = step.get("status")
                    content = str(step.get("content") or "")

                    if cwd is None and stype == "SYSTEM_MESSAGE" and '"cwd"' in content:
                        m_cwd = ROUTE_CWD_RE.search(content)
                        if m_cwd:
                            cwd = m_cwd.group(1)

                    if stype == "USER_INPUT" and source == "USER_EXPLICIT":
                        raw_learn = bool(LEARN_ANCHOR_RE.search(content))
                        text = clean_user_text(content)
                        if not text or text.startswith(DOORBELL_PREFIX) or INJECTED_RE.match(text):
                            if text.startswith(DOORBELL_PREFIX) and ts and (start <= ts < end):
                                doorbell_wakes += 1
                            active_turn = None
                            continue
                        if load_route is None:
                            m_route = LOAD_ROUTE_RE.search(text)
                            if m_route:
                                load_route = m_route.group(1)
                        in_win = bool(ts and (start <= ts < end))
                        active_turn = TurnRecord(
                            turn_index=len(turns) + 1,
                            line=lineno,
                            timestamp=ts,
                            in_window=in_win,
                            user_text=text,
                            raw_has_learn=raw_learn,
                        )
                        turns.append(active_turn)
                        continue

                    if active_turn is None:
                        continue

                    ev_in_win = _event_in_window(ts, active_turn, start, end)

                    if stype == "PLANNER_RESPONSE":
                        if content.strip():
                            stripped = content.rstrip()
                            is_q = DECIDE_MARKER in stripped or stripped.endswith(("?", "？"))
                            if ev_in_win:
                                active_turn.assistant_tail = compact_one_line(content, 240)
                                active_turn.asked_question = is_q
                                active_turn.asked_question_in_window = is_q
                                if is_q:
                                    _mark_window_event(active_turn, lineno, ts)
                            elif not active_turn.in_window and not active_turn.has_window_events:
                                active_turn.assistant_tail = compact_one_line(content, 240)
                                active_turn.asked_question = is_q
                        if ev_in_win:
                            for tc in step.get("tool_calls") or []:
                                if not isinstance(tc, dict):
                                    continue
                                _mark_window_event(active_turn, lineno, ts)
                                active_turn.tool_calls_count += 1
                                args = tc.get("args") or {}
                                if isinstance(args, dict):
                                    if str(args.get("BypassSandbox", "")).strip().lower() == "true":
                                        active_turn.sandbox_bypasses.append(lineno)
                                    cmd_str = str(args.get("CommandLine") or "")
                                    if "agent-frictions" in cmd_str and (" add " in cmd_str or " hit " in cmd_str):
                                        active_turn.friction_cmd = True
                                    if "case note" in cmd_str and "correction" in cmd_str:
                                        active_turn.td_correction_cmd = True
                    elif stype == "ERROR_MESSAGE" or status == "ERROR":
                        if ev_in_win:
                            _mark_window_event(active_turn, lineno, ts)
                            err_raw = str(step.get("error") or content or "step error")
                            active_turn.tool_errors.append(
                                ToolErrorEvent(lineno, classify_error_sig(err_raw), extract_error_headline(err_raw))
                            )
                    elif stype == "GENERIC":
                        if ev_in_win:
                            ec = step.get("exit_code")
                            if ec is None:
                                m_ec = EXIT_CODE_RE.search(content)
                                if m_ec:
                                    ec = int(m_ec.group(1))
                            if ec is not None and int(ec) != 0:
                                _mark_window_event(active_turn, lineno, ts)
                                headline = extract_error_headline(content)
                                active_turn.tool_errors.append(
                                    ToolErrorEvent(lineno, classify_error_sig(content), f"exit {ec}: {headline}")
                                )
        except OSError as exc:
            gaps.append(f"antigravity_transcript_unreadable:{transcript}:{type(exc).__name__}")
            continue

        # Subagents have 0 USER_EXPLICIT human turns; skip them deterministically.
        if not turns:
            continue
        title = decode_pbtxt_title(app_root / "annotations" / f"{sid}.pbtxt") or compact_one_line(turns[0].user_text, 60)
        trace = SessionTrace(
            client="antigravity",
            session_id=sid,
            title=title,
            cwd=cwd,
            transcript_path=str(transcript),
            load_route=load_route,
            idle_seconds=max(0, int(now_ts - mtime)),
            doorbell_wakes=doorbell_wakes,
            turns=turns,
        )
        if trace.has_window_activity:
            sessions.append(trace)
    return sessions, gaps


def _discover_codex_rollouts(home: Path, start: datetime, end: datetime, gaps: list[str]) -> list[dict[str, Any]]:
    codex_home = home / ".codex"
    try:
        os.stat(codex_home)
    except FileNotFoundError:
        return []
    except OSError as exc:
        gaps.append(f"codex_home_unreadable:{codex_home}:{type(exc).__name__}: {exc}")
        return []
    db_path = codex_home / "state_5.sqlite"
    start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
    has_db = False
    try:
        os.stat(db_path)
        has_db = True
    except FileNotFoundError:
        has_db = False
    except OSError as exc:
        gaps.append(f"codex_sqlite_unreadable:{type(exc).__name__}: {exc}")
    if has_db:
        try:
            conn = open_ro_sqlite(db_path)
            try:
                rows = conn.execute(
                    "SELECT id, title, cwd, rollout_path, first_user_message FROM threads "
                    "WHERE thread_source='user' AND created_at_ms < ? AND updated_at_ms >= ?",
                    (end_ms, start_ms),
                ).fetchall()
            finally:
                conn.close()
            out = []
            for r in rows:
                raw_p = r["rollout_path"]
                candidate = Path(raw_p) if raw_p else None
                if candidate and not candidate.is_file():
                    archived = codex_home / "archived_sessions" / candidate.name
                    candidate = archived if archived.is_file() else None
                if candidate is None or not candidate.is_file():
                    gaps.append(f"codex_rollout_missing:{r['id']}")
                    continue
                out.append({
                    "id": r["id"],
                    "title": r["title"],
                    "cwd": r["cwd"],
                    "rollout": candidate,
                    "first_user_message": r["first_user_message"],
                })
            return out
        except (OSError, sqlite3.Error) as exc:
            gaps.append(f"codex_sqlite_degraded:{type(exc).__name__}: {exc}")

    # Fallback when state_5.sqlite is absent or unreadable: scan session JSONL files directly
    files: list[Path] = []
    for sub in ("sessions", "archived_sessions"):
        folder = codex_home / sub
        if folder.is_dir():
            files.extend(sorted(folder.rglob("*.jsonl")))
    out, seen_ids = [], set()
    for fpath in files:
        try:
            if fpath.stat().st_mtime < start.timestamp():
                continue
            with fpath.open(encoding="utf-8", errors="replace") as fh:
                first_line = fh.readline()
            meta_obj = json.loads(first_line) if first_line else {}
            if not isinstance(meta_obj, dict):
                continue
            raw_pl = meta_obj.get("payload")
            payload = raw_pl if isinstance(raw_pl, dict) else {}
            if meta_obj.get("type") == "session_meta" and payload.get("thread_source") not in (None, "user"):
                continue
            sid = payload.get("session_id") or payload.get("id") or fpath.stem
            if sid in seen_ids:
                continue
            seen_ids.add(sid)
            out.append({
                "id": sid,
                "title": None,
                "cwd": payload.get("cwd"),
                "rollout": fpath,
                "first_user_message": None,
            })
        except (OSError, ValueError):
            continue
    return out


def parse_codex_sessions(home: Path, start: datetime, end: datetime) -> tuple[list[SessionTrace], list[str]]:
    gaps: list[str] = []
    discovered = _discover_codex_rollouts(home, start, end, gaps)
    sessions: list[SessionTrace] = []
    now_ts = datetime.now(TZ).timestamp()

    for meta in discovered:
        rollout: Path = meta["rollout"]
        turns: list[TurnRecord] = []
        active_turn: TurnRecord | None = None
        seen_user_msgs: set[tuple[Any, str]] = set()
        seen_exec_ids: set[str] = set()
        cwd = meta.get("cwd")

        try:
            mtime = rollout.stat().st_mtime
            with rollout.open(encoding="utf-8", errors="replace") as handle:
                for lineno, raw_line in enumerate(handle, start=1):
                    try:
                        item = json.loads(raw_line)
                    except ValueError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    ts = parse_ts(item.get("timestamp"))
                    itype = item.get("type")
                    raw_payload = item.get("payload")
                    payload = raw_payload if isinstance(raw_payload, dict) else {}

                    if itype == "session_meta" and not cwd:
                        cwd = payload.get("cwd")
                        continue

                    if itype == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                        raw_pt = payload.get("internal_chat_message_metadata_passthrough")
                        passthrough = raw_pt if isinstance(raw_pt, dict) else {}
                        kinds = passthrough.get("content_item_kinds") or []
                        if "skills.selected_skill_instructions" in kinds:
                            continue
                        raw_text = "\n".join(
                            c.get("text", "")
                            for c in (payload.get("content") or [])
                            if isinstance(c, dict) and c.get("type") == "input_text"
                        )
                        raw_learn = bool(LEARN_ANCHOR_RE.search(raw_text))
                        text = clean_user_text(raw_text)
                        dedup_key = (item.get("timestamp"), text)
                        if dedup_key in seen_user_msgs:
                            continue
                        seen_user_msgs.add(dedup_key)
                        if not text or text.startswith(DOORBELL_PREFIX) or INJECTED_RE.match(text):
                            active_turn = None
                            continue
                        active_turn = TurnRecord(
                            turn_index=len(turns) + 1,
                            line=lineno,
                            timestamp=ts,
                            in_window=bool(ts and (start <= ts < end)),
                            user_text=text,
                            raw_has_learn=raw_learn,
                        )
                        turns.append(active_turn)
                        continue

                    if active_turn is None:
                        continue

                    ev_in_win = _event_in_window(ts, active_turn, start, end)

                    if itype == "response_item" and payload.get("type") == "message" and payload.get("role") == "assistant":
                        txt = "\n".join(
                            c.get("text", "")
                            for c in (payload.get("content") or [])
                            if isinstance(c, dict) and c.get("type") in ("output_text", "text")
                        ).strip()
                        if txt:
                            is_final = payload.get("phase") in (None, "final")
                            is_q = (DECIDE_MARKER in txt or txt.rstrip().endswith(("?", "？"))) if is_final else None
                            if ev_in_win:
                                active_turn.assistant_tail = compact_one_line(txt, 240)
                                if is_q is not None:
                                    active_turn.asked_question = is_q
                                    active_turn.asked_question_in_window = is_q
                                    if is_q:
                                        _mark_window_event(active_turn, lineno, ts)
                            elif not active_turn.in_window and not active_turn.has_window_events:
                                active_turn.assistant_tail = compact_one_line(txt, 240)
                                if is_q is not None:
                                    active_turn.asked_question = is_q

                    elif itype == "response_item" and payload.get("type") in ("custom_tool_call", "function_call"):
                        if ev_in_win:
                            _mark_window_event(active_turn, lineno, ts)
                            active_turn.tool_calls_count += 1
                            if payload.get("name") == "request_user_input_async":
                                active_turn.asked_question = True
                                active_turn.asked_question_in_window = True
                            inp = str(payload.get("input") or payload.get("arguments") or "")
                            if "require_escalated" in inp:
                                active_turn.sandbox_bypasses.append(lineno)
                            if "agent-frictions" in inp and (" add " in inp or " hit " in inp):
                                active_turn.friction_cmd = True
                            if "case note" in inp and "correction" in inp:
                                active_turn.td_correction_cmd = True

                    elif itype == "event_msg" and payload.get("type") == "item_completed":
                        raw_ev = payload.get("item")
                        ev_item = raw_ev if isinstance(raw_ev, dict) else {}
                        if ev_item.get("type") == "CommandExecution":
                            exec_id = str(ev_item.get("id") or lineno)
                            if exec_id in seen_exec_ids:
                                continue
                            seen_exec_ids.add(exec_id)
                            if ev_in_win:
                                ec = ev_item.get("exit_code")
                                if (ec is not None and int(ec) != 0) or ev_item.get("status") == "failed":
                                    _mark_window_event(active_turn, lineno, ts)
                                    out_txt = str(ev_item.get("aggregated_output") or "")
                                    cmd_list = ev_item.get("command") or []
                                    cmd_str = str(cmd_list[-1]) if cmd_list else ""
                                    detail = extract_error_headline(out_txt) or compact_one_line(cmd_str, 120)
                                    active_turn.tool_errors.append(
                                        ToolErrorEvent(lineno, classify_error_sig(out_txt or cmd_str), f"exit {ec}: {detail}")
                                    )
        except OSError as exc:
            gaps.append(f"codex_rollout_unreadable:{rollout}:{type(exc).__name__}")
            continue

        if not turns:
            continue
        first_msg = meta.get("first_user_message") or turns[0].user_text
        title = meta.get("title") or compact_one_line(first_msg, 60)
        route_match = LOAD_ROUTE_RE.search(f"{first_msg}\n{title}")
        trace = SessionTrace(
            client="codex",
            session_id=meta["id"],
            title=str(title),
            cwd=cwd,
            transcript_path=str(rollout),
            load_route=route_match.group(1) if route_match else None,
            idle_seconds=max(0, int(now_ts - mtime)),
            turns=turns,
        )
        if trace.has_window_activity:
            sessions.append(trace)
    return sessions, gaps


def _claude_content_text(message: dict[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(b.get("text") or "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def _claude_tool_result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            str(b.get("text") or "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        )
    return ""


def parse_claude_sessions(home: Path, start: datetime, end: datetime) -> tuple[list[SessionTrace], list[str]]:
    gaps: list[str] = []
    projects_dir = home / ".claude/projects"
    jsonl_files: list[Path] = []
    try:
        for sub in sorted(projects_dir.iterdir()):
            if sub.is_dir():
                jsonl_files.extend(sorted(sub.glob("*.jsonl")))
    except FileNotFoundError:
        return [], gaps
    except OSError as exc:
        gaps.append(f"claude_projects_unreadable:{type(exc).__name__}: {exc}")
        return [], gaps

    sessions: list[SessionTrace] = []
    copied_turns: set[tuple[str, str]] = set()
    now_ts = datetime.now(TZ).timestamp()

    for path in jsonl_files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < start.timestamp():
            continue

        turns: list[TurnRecord] = []
        active_turn: TurnRecord | None = None
        entrypoints: set[str] = set()
        title: str | None = None
        cwd: str | None = None
        session_id: str = path.stem

        try:
            with path.open(encoding="utf-8", errors="replace") as handle:
                for lineno, raw_line in enumerate(handle, start=1):
                    try:
                        item = json.loads(raw_line)
                    except ValueError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    if item.get("isSidechain"):
                        continue
                    if item.get("entrypoint"):
                        entrypoints.add(str(item["entrypoint"]))
                    if item.get("sessionId"):
                        session_id = str(item["sessionId"])
                    cwd = cwd or item.get("cwd")
                    if item.get("type") == "ai-title" and item.get("aiTitle"):
                        title = str(item["aiTitle"])

                    stamp_raw = str(item.get("timestamp") or "")
                    ts = parse_ts(stamp_raw)

                    kind = item.get("type")
                    if kind == "user":
                        raw_msg = item.get("message")
                        msg = raw_msg if isinstance(raw_msg, dict) else {}
                        content = msg.get("content")
                        if active_turn is not None and isinstance(content, list):
                            if _event_in_window(ts, active_turn, start, end):
                                raw_tur = item.get("toolUseResult")
                                tur = raw_tur if isinstance(raw_tur, dict) else {}
                                for block in content:
                                    if isinstance(block, dict) and block.get("type") == "tool_result":
                                        if block.get("is_error") or tur.get("interrupted"):
                                            _mark_window_event(active_turn, lineno, ts)
                                            err_txt = _claude_tool_result_text(block.get("content")) or str(tur.get("stderr") or "tool_result error")
                                            active_turn.tool_errors.append(
                                                ToolErrorEvent(lineno, classify_error_sig(err_txt), extract_error_headline(err_txt))
                                            )

                        if item.get("turnOrigin") == "human" and not item.get("isMeta"):
                            raw_text = _claude_content_text(msg)
                            raw_learn = bool(LEARN_ANCHOR_RE.search(raw_text))
                            text = clean_user_text(raw_text)
                            if not text or text.lower() == "continue" or text.startswith(DOORBELL_PREFIX) or INJECTED_RE.match(text):
                                active_turn = None
                                continue
                            copy_key = (stamp_raw, text)
                            is_dup = copy_key in copied_turns
                            copied_turns.add(copy_key)
                            in_win = bool(ts and (start <= ts < end)) and not is_dup
                            active_turn = TurnRecord(
                                turn_index=len(turns) + 1,
                                line=lineno,
                                timestamp=ts,
                                in_window=in_win,
                                user_text=text,
                                is_duplicate=is_dup,
                                raw_has_learn=raw_learn,
                            )
                            turns.append(active_turn)
                    elif kind == "assistant" and active_turn is not None:
                        ev_in_win = _event_in_window(ts, active_turn, start, end)
                        raw_msg = item.get("message")
                        msg = raw_msg if isinstance(raw_msg, dict) else {}
                        txt = _claude_content_text(msg).strip()
                        if txt:
                            is_q = DECIDE_MARKER in txt or txt.rstrip().endswith(("?", "？"))
                            if ev_in_win:
                                active_turn.assistant_tail = compact_one_line(txt, 240)
                                active_turn.asked_question = is_q
                                active_turn.asked_question_in_window = is_q
                                if is_q:
                                    _mark_window_event(active_turn, lineno, ts)
                            elif not active_turn.in_window and not active_turn.has_window_events:
                                active_turn.assistant_tail = compact_one_line(txt, 240)
                                active_turn.asked_question = is_q
                        if ev_in_win:
                            for block in msg.get("content") or []:
                                if isinstance(block, dict) and block.get("type") == "tool_use":
                                    _mark_window_event(active_turn, lineno, ts)
                                    active_turn.tool_calls_count += 1
                                    inp = block.get("input") or {}
                                    if isinstance(inp, dict):
                                        if inp.get("dangerouslyDisableSandbox") is True:
                                            active_turn.sandbox_bypasses.append(lineno)
                                        cmd_str = str(inp.get("command") or "")
                                        if "agent-frictions" in cmd_str and (" add " in cmd_str or " hit " in cmd_str):
                                            active_turn.friction_cmd = True
                                        if "case note" in cmd_str and "correction" in cmd_str:
                                            active_turn.td_correction_cmd = True
        except OSError as exc:
            gaps.append(f"claude_transcript_unreadable:{path}:{type(exc).__name__}")
            continue

        if "sdk-cli" in entrypoints or not turns:
            continue
        route_match = LOAD_ROUTE_RE.search(f"{turns[0].user_text}\n{title or ''}")
        trace = SessionTrace(
            client="claude",
            session_id=session_id,
            title=title or compact_one_line(turns[0].user_text, 60),
            cwd=cwd,
            transcript_path=str(path),
            load_route=route_match.group(1) if route_match else None,
            idle_seconds=max(0, int(now_ts - mtime)),
            turns=turns,
        )
        if trace.has_window_activity:
            sessions.append(trace)
    return sessions, gaps


# ---------------------------------------------------------------------------
# 2. Read-Only Runtime Hard Ledgers (with Graceful Missing-DB Degradation)
# ---------------------------------------------------------------------------

def _classify_rs_run(row: sqlite3.Row, mandate: dict[str, Any], origin: dict[str, Any]) -> str:
    req = row["owner_request_id"] or ""
    sk = row["series_key"] or ""
    obj = str(mandate.get("objective") or "")[:200]
    wf = str(origin.get("workflowRef") or origin.get("sourceId") or origin.get("kind") or "")
    joined = f"{req} | {sk} | {wf} | {obj}".lower()
    if "triage" in joined:
        return "td_triage"
    if "alarm" in joined or "alert" in joined:
        return "td_alarm"
    if "closeout" in joined:
        return "td_closeout"
    if "case-wake" in joined or "deep-reminder" in joined:
        return "td_wake_remind"
    if any(k in joined for k in ("mr-review", "mr_review", "gtd-mr", "merge_request", "mr review")):
        return "gtd_mr_review"
    if "repo-maintenance" in joined or "repo_maintenance" in joined:
        return "repo_maintenance"
    if "save-context" in joined or "audit" in joined:
        return "save_context_audit"
    if "collab-" in joined or "collab-weekly" in joined:
        return "collab_weekly"
    if "bench" in joined:
        return "td_bench"
    if "pipeline" in joined:
        return "pipeline_watch"
    if "顾问" in joined or "consult" in joined:
        return "consult"
    if "rule-eval" in joined:
        return "rule_eval"
    return "direct_exec_or_other"


def _classify_rs_failure(summary: str, status: str) -> str:
    low = (summary or "").lower()
    if status == "needs_human" or "must_change" in low:
        return "needs_human_or_gate"
    if "stalled without meaningful output" in low or "codex-runtime-app-server" in low:
        return "app_server_stall_or_timeout"
    if "期间电脑睡眠" in (summary or "") or "sleep" in low:
        return "deadline_during_host_sleep"
    if "deadline exhausted" in low:
        return "deadline_exhausted"
    if "provider spend could not be settled" in low:
        return "provider_spend_unsettled"
    if "workspace routing discovery failed" in low or "transport" in low:
        return "routing_or_transport_failed"
    if "enoent" in low or "spawn " in low:
        return "spawn_or_env_failed"
    return "other_failure"


def _sweep_concurrency(intervals: list[tuple[datetime, datetime]], ws: datetime, we: datetime) -> dict[str, Any]:
    points: list[tuple[datetime, int]] = []
    total_work = 0.0
    for s, e in intervals:
        total_work += (e - s).total_seconds()
        points.append((s, 1))
        points.append((e, -1))
    points.sort(key=lambda x: (x[0], x[1]))

    level_sec: dict[int, float] = defaultdict(float)
    cur = 0
    last_t = ws
    peak = 0
    peak_at: str | None = None
    for t, delta in points:
        if t > last_t:
            level_sec[cur] += (t - last_t).total_seconds()
            last_t = t
        cur += delta
        if cur > peak:
            peak = cur
            peak_at = t.strftime("%m-%d %H:%M:%S")
    if we > last_t:
        level_sec[cur] += (we - last_t).total_seconds()

    total_win = max(1.0, (we - ws).total_seconds())
    active_wall = total_win - level_sec.get(0, 0.0)
    pct_1 = round(level_sec.get(1, 0.0) / active_wall * 100, 2) if active_wall > 0 else 0.0
    pct_2 = round(level_sec.get(2, 0.0) / active_wall * 100, 2) if active_wall > 0 else 0.0
    pct_3 = round(level_sec.get(3, 0.0) / active_wall * 100, 2) if active_wall > 0 else 0.0
    pct_4p = round(sum(v for k, v in level_sec.items() if k >= 4) / active_wall * 100, 2) if active_wall > 0 else 0.0

    return {
        "executions_count": len(intervals),
        "total_compute_hours": round(total_work / 3600.0, 2),
        "active_wall_hours": round(active_wall / 3600.0, 2),
        "active_duty_pct": round(active_wall / total_win * 100, 2),
        "avg_concurrency_when_active": round(total_work / active_wall, 2) if active_wall > 0 else 0.0,
        "peak_concurrency": peak,
        "peak_at": peak_at,
        "active_level_pct": {"1": pct_1, "2": pct_2, "3": pct_3, "4+": pct_4p},
    }


def collect_rollerskate_ledger(
    db_path: Path, start: datetime, end: datetime
) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    """Return (rollerskate_ledger_json, problem_mailbox_by_session_key)."""
    problem_sessions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    try:
        conn = open_ro_sqlite(db_path)
    except (OSError, sqlite3.Error) as exc:
        return {"status": "unavailable", "path": str(db_path), "detail": f"{type(exc).__name__}: {exc}"}, problem_sessions

    try:
        agents = {
            r["principal_id"]: f"{r['handle']}({r['agent_client']})"
            for r in conn.execute("SELECT principal_id, handle, agent_client FROM agents").fetchall()
        }
        span = end - start
        prev_start = start - span
        windows = {}

        for label, ws, we in (("previous", prev_start, start), ("current", start, end)):
            ws_utc = ws.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
            we_utc = we.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

            runs = conn.execute(
                "SELECT run_id, owner_request_id, series_key, steward_agent_id, status, "
                "mandate_snapshot_json, origin_json, terminal_summary, created_at, updated_at "
                "FROM agent_runs WHERE created_at >= ? AND created_at < ?",
                (ws_utc, we_utc),
            ).fetchall()

            by_agent: Counter[str] = Counter()
            by_status: Counter[str] = Counter()
            by_cat: Counter[str] = Counter()
            cat_dur: dict[str, list[float]] = defaultdict(list)
            fail_clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)

            for r in runs:
                ca = parse_ts(r["created_at"])
                ua = parse_ts(r["updated_at"])
                if not ca or not (ws <= ca < we):
                    continue
                ag = agents.get(r["steward_agent_id"], str(r["steward_agent_id"]))
                st = str(r["status"])
                try:
                    mandate = json.loads(r["mandate_snapshot_json"] or "{}")
                except ValueError:
                    mandate = {}
                try:
                    origin = json.loads(r["origin_json"] or "{}")
                except ValueError:
                    origin = {}
                cat = _classify_rs_run(r, mandate if isinstance(mandate, dict) else {}, origin if isinstance(origin, dict) else {})
                by_agent[ag] += 1
                by_status[st] += 1
                by_cat[cat] += 1
                if ua and ua >= ca and st in ("succeeded", "failed", "needs_human", "cancelled"):
                    cat_dur[cat].append((ua - ca).total_seconds())
                if st in ("failed", "needs_human"):
                    summary = compact_one_line(str(r["terminal_summary"] or ""), 180)
                    fkind = _classify_rs_failure(summary, st)
                    fail_clusters[fkind].append({
                        "run_id": r["run_id"],
                        "req": r["owner_request_id"],
                        "agent": ag,
                        "category": cat,
                        "status": st,
                        "at": ca.strftime("%m-%d %H:%M"),
                        "summary": summary,
                    })

            exec_rows = conn.execute(
                "SELECT handler, started_at, completed_at FROM executions "
                "WHERE started_at IS NOT NULL AND completed_at IS NOT NULL AND completed_at >= ? AND started_at < ?",
                (ws_utc, we_utc),
            ).fetchall()
            agent_intervals: list[tuple[datetime, datetime]] = []
            for ex in exec_rows:
                h = str(ex["handler"] or "").lower()
                if not any(k in h for k in ("agent", "steward", "run")):
                    continue
                sa, ea = parse_ts(ex["started_at"]), parse_ts(ex["completed_at"])
                if not sa or not ea or ea < sa:
                    continue
                csa, cea = max(sa, ws), min(ea, we)
                if cea > csa:
                    agent_intervals.append((csa, cea))

            mbs = conn.execute(
                "SELECT entry_id, recipient_client, recipient_handle, recipient_session_id, "
                "sender_handle, sender_session, status, doorbell_status, doorbell_detail, "
                "owner_notified_at, owner_notify_reason, body, created_at, claimed_at "
                "FROM chat_mailbox_entries WHERE created_at >= ? AND created_at < ?",
                (ws_utc, we_utc),
            ).fetchall()

            mb_by_client: dict[str, Counter[str]] = defaultdict(Counter)
            lat_by_doorbell: dict[str, list[float]] = defaultdict(list)
            reject_reasons: Counter[str] = Counter()
            consult_msgs = 0

            for m in mbs:
                ca = parse_ts(m["created_at"])
                if not ca or not (ws <= ca < we):
                    continue
                rc = str(m["recipient_client"] or m["recipient_handle"] or "unknown")
                dbs = str(m["doorbell_status"] or "none")
                st = str(m["status"] or "unknown")
                mb_by_client[rc]["total"] += 1
                mb_by_client[rc][f"doorbell_{dbs}"] += 1
                if m["owner_notified_at"]:
                    mb_by_client[rc]["owner_notified"] += 1
                detail = str(m["doorbell_detail"] or "")
                if dbs in ("rejected", "failed"):
                    reason_head = detail.split(":", 1)[0].strip() or dbs
                    reject_reasons[f"{rc}:{reason_head}"] += 1
                cla = parse_ts(m["claimed_at"])
                lat_s = round((cla - ca).total_seconds(), 2) if (cla and cla >= ca) else None
                if lat_s is not None:
                    lat_by_doorbell[f"{rc}|doorbell={dbs}"].append(lat_s)

                body = str(m["body"] or "")
                if "顾问请求" in body or "顾问回答" in body:
                    consult_msgs += 1

                if label == "current":
                    rsid = str(m["recipient_session_id"] or "").strip()
                    is_problem = (
                        dbs in ("rejected", "failed")
                        or bool(m["owner_notified_at"])
                        or st != "claimed"
                        or (lat_s is not None and lat_s >= 300)
                    )
                    if rsid and is_problem:
                        problem_sessions[f"{rc}:{rsid}"].append({
                            "entry_id": m["entry_id"],
                            "at_iso": ca.isoformat(),
                            "at": ca.strftime("%m-%d %H:%M"),
                            "status": st,
                            "doorbell": dbs,
                            "detail": compact_one_line(_sanitize_for_jev(detail), 100) if detail else None,
                            "owner_reason": m["owner_notify_reason"],
                            "claim_latency_s": lat_s,
                        })

            total_runs = sum(by_status.values())
            succeeded = by_status.get("succeeded", 0)
            windows[label] = {
                "runs": {
                    "total": total_runs,
                    "succeeded": succeeded,
                    "failed": by_status.get("failed", 0),
                    "needs_human": by_status.get("needs_human", 0),
                    "cancelled": by_status.get("cancelled", 0),
                    "success_rate_pct": round(succeeded / total_runs * 100, 2) if total_runs else None,
                    "by_agent": dict(by_agent.most_common(20)),
                    "top_categories": [
                        {"category": cat, "count": cnt, "duration_s": stats(cat_dur[cat])}
                        for cat, cnt in by_cat.most_common(8)
                    ],
                    "failure_clusters": {
                        fk: {"count": len(items), "samples": items[:3]}
                        for fk, items in sorted(fail_clusters.items(), key=lambda kv: -len(kv[1]))
                    },
                },
                "concurrency": _sweep_concurrency(agent_intervals, ws, we),
                "mailbox": {
                    "total": sum(c["total"] for c in mb_by_client.values()),
                    "consult_messages": consult_msgs,
                    "by_client": {k: dict(v) for k, v in sorted(mb_by_client.items())[:15]},
                    "claim_latency_by_doorbell_s": {
                        k: stats(v) for k, v in sorted(lat_by_doorbell.items(), key=lambda kv: -len(kv[1]))[:20]
                    },
                    "rejected_or_failed_reasons": dict(reject_reasons.most_common(8)),
                },
            }

        return {"status": "available", "path": str(db_path), **windows}, problem_sessions
    except sqlite3.Error as exc:
        return {"status": "unavailable", "path": str(db_path), "detail": f"sqlite3.Error: {exc}"}, problem_sessions
    finally:
        conn.close()


def resolve_tandem_db_path(home: Path, explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    candidates = [home / "Documents/me/.tandem/tandem.db", home / ".tandem/tandem.db"]
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return home / ".tandem/tandem.db"


def collect_tandem_ledger(db_path: Path, start: datetime, end: datetime) -> dict[str, Any]:
    try:
        conn = open_ro_sqlite(db_path)
    except (OSError, sqlite3.Error) as exc:
        return {"status": "unavailable", "path": str(db_path), "detail": f"{type(exc).__name__}: {exc}"}

    try:
        items = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM bench_items").fetchall()}
        events = [dict(r) for r in conn.execute("SELECT * FROM bench_events ORDER BY id ASC").fetchall()]
        ev_by_item: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for ev in events:
            ev_by_item[ev["item_id"]].append(ev)

        cand_holds: Counter[str] = Counter()
        for it in items.values():
            if it.get("gone_at") is None and it.get("stage") == "candidate":
                try:
                    detail = json.loads(it.get("detail") or "{}")
                except ValueError:
                    detail = {}
                src = detail.get("source") or {}
                url = str(it.get("url") or "")
                repo = str(it.get("repo") or "").strip()
                if detail.get("blockedBy"):
                    cand_holds["blocked"] += 1
                elif "/-/merge_requests/" in url:
                    cand_holds["has_mr"] += 1
                elif not repo:
                    cand_holds["no_repo"] += 1
                elif src.get("flow") == "needs_owner_choice":
                    cand_holds["needs_owner_choice"] += 1
                elif any(lb in (src.get("labels") or []) for lb in ("release::candidate", "release::released")):
                    cand_holds["release_candidate"] += 1
                else:
                    cand_holds["ready_unpicked"] += 1

        span = end - start
        prev_start = start - span

        def _bench_flow_for_window(ws: datetime, we: datetime) -> dict[str, Any]:
            w_all_a2d, w_all_d2r, w_all_a2r, w_all_r2m = [], [], [], []
            w_auto_a2d, w_auto_d2r, w_auto_a2r = [], [], []
            w_progressed = 0
            w_regressions = 0
            for iid, it in items.items():
                evs = ev_by_item[iid]
                to_stages = [e.get("to_stage") for e in evs]
                if not any(s in ("approved", "dispatched", "in_review", "merged", "done", "dropped") for s in to_stages) and it.get("stage") == "candidate":
                    continue
                touched = any(
                    (ts := parse_ts(e.get("at"))) is not None and (ws <= ts < we)
                    for e in evs
                    if e.get("kind") != "appeared"
                )
                if not touched:
                    continue
                t_app = next((parse_ts(e["at"]) for e in evs if e["kind"] == "approved" or e["to_stage"] == "approved"), None)
                t_dis = next((parse_ts(e["at"]) for e in evs if e["to_stage"] == "dispatched"), None)
                t_rev = next((parse_ts(e["at"]) for e in evs if e["to_stage"] == "in_review"), None)
                t_mrg = next((parse_ts(e["at"]) for e in evs if e["to_stage"] == "merged"), None)
                app_ev = next((e for e in evs if e["kind"] == "approved"), None)
                try:
                    app_data = json.loads(app_ev["data"] or "{}") if app_ev and app_ev.get("data") else {}
                except ValueError:
                    app_data = {}
                is_follower = bool(app_data.get("bundleLead"))
                w_regressions += sum(
                    1
                    for e in evs
                    if e.get("from_stage") == "dispatched"
                    and e.get("to_stage") == "approved"
                    and (rts := parse_ts(e.get("at"))) is not None
                    and (ws <= rts < we)
                )
                if not is_follower:
                    w_progressed += 1
                    a2d = round((t_dis - t_app).total_seconds() / 60.0, 1) if (t_app and t_dis and t_dis >= t_app) else None
                    d2r = round((t_rev - t_dis).total_seconds() / 60.0, 1) if (t_dis and t_rev and t_rev >= t_dis) else None
                    a2r = round((t_rev - t_app).total_seconds() / 60.0, 1) if (t_app and t_rev and t_rev >= t_app) else None
                    r2m = round((t_mrg - t_rev).total_seconds() / 60.0, 1) if (t_rev and t_mrg and t_mrg >= t_rev) else None
                    if a2d is not None:
                        w_all_a2d.append(a2d)
                    if d2r is not None:
                        w_all_d2r.append(d2r)
                    if a2r is not None:
                        w_all_a2r.append(a2r)
                        if a2r >= 1.0:
                            if a2d is not None:
                                w_auto_a2d.append(a2d)
                            if d2r is not None:
                                w_auto_d2r.append(d2r)
                            w_auto_a2r.append(a2r)
                    if r2m is not None and r2m >= 1.0:
                        w_all_r2m.append(r2m)
            return {
                "standalone_progressed_in_window": w_progressed,
                "regressions_dispatched_to_approved": w_regressions,
                "stage_latency_all_min": {
                    "approve_to_dispatch": stats(w_all_a2d),
                    "dispatch_to_review": stats(w_all_d2r),
                    "approve_to_review": stats(w_all_a2r),
                    "review_to_merged": stats(w_all_r2m),
                },
                "stage_latency_auto_dispatched_min": {
                    "approve_to_dispatch": stats(w_auto_a2d),
                    "dispatch_to_review": stats(w_auto_d2r),
                    "approve_to_review": stats(w_auto_a2r),
                },
            }

        cur_flow = _bench_flow_for_window(start, end)
        prev_flow = _bench_flow_for_window(prev_start, start)

        in_review_backlog = []
        for iid, it in items.items():
            if it.get("stage") != "in_review" or it.get("gone_at") is not None:
                continue
            evs = ev_by_item[iid]
            app_ev = next((e for e in evs if e["kind"] == "approved"), None)
            try:
                app_data = json.loads(app_ev["data"] or "{}") if app_ev and app_ev.get("data") else {}
            except ValueError:
                app_data = {}
            if app_data.get("bundleLead"):
                continue
            t_rev = next((parse_ts(e["at"]) for e in evs if e["to_stage"] == "in_review"), None)
            wait_h = round((end - t_rev).total_seconds() / 3600.0, 1) if (t_rev and end >= t_rev) else None
            in_review_backlog.append({
                "id": iid,
                "repo": it.get("repo"),
                "title": compact_one_line(str(it.get("title") or ""), 80),
                "in_review_at": t_rev.strftime("%m-%d %H:%M") if t_rev else None,
                "waiting_hours_at_window_end": wait_h,
            })

        in_review_backlog.sort(
            key=lambda row: (
                row["waiting_hours_at_window_end"] is None,
                -(row["waiting_hours_at_window_end"] or 0.0),
                str(row["id"]),
            )
        )
        backlog_total = len(in_review_backlog)

        notes = conn.execute("SELECT work_id, kind, text, source, author, created_at FROM case_notes").fetchall()
        drafts = conn.execute("SELECT author, created_at FROM case_drafts").fetchall()

        case_windows = {}
        for label, ws, we in (("previous", prev_start, start), ("current", start, end)):
            auto_claims: Counter[str] = Counter()
            draft_cnt: Counter[str] = Counter()
            corrections = []
            for n in notes:
                ts = parse_ts(n["created_at"])
                if not ts or not (ws <= ts < we):
                    continue
                auth = str(n["author"] or "")
                client = auth.split(":", 1)[0] if ":" in auth else auth
                if n["source"] == "auto-claim":
                    auto_claims[client] += 1
                if n["kind"] == "correction":
                    corrections.append({
                        "at": ts.strftime("%m-%d %H:%M"),
                        "author": auth,
                        "work": n["work_id"],
                        "text": compact_one_line(str(n["text"] or ""), 150),
                    })
            for d in drafts:
                ts = parse_ts(d["created_at"])
                if not ts or not (ws <= ts < we):
                    continue
                auth = str(d["author"] or "")
                client = auth.split(":", 1)[0] if ":" in auth else auth
                draft_cnt[client] += 1
            case_windows[label] = {
                "auto_claims_total": sum(auto_claims.values()),
                "auto_claims_by_client": dict(auto_claims.most_common(15)),
                "drafts_total": sum(draft_cnt.values()),
                "drafts_by_client": dict(draft_cnt.most_common(15)),
                "correction_notes_count": len(corrections),
                "correction_notes_samples": corrections[:5] if label == "current" else [],
            }

        return {
            "status": "available",
            "path": str(db_path),
            "bench": {
                "active_candidates_total": sum(cand_holds.values()),
                "candidates_by_hold_reason": dict(cand_holds.most_common()),
                **cur_flow,
                "previous": prev_flow,
                "in_review_unmerged_backlog_total": backlog_total,
                "in_review_unmerged_backlog_truncated": backlog_total > BENCH_BACKLOG_LIMIT,
                "in_review_unmerged_backlog": in_review_backlog[:BENCH_BACKLOG_LIMIT],
            },
            "case_formation": case_windows,
        }
    except sqlite3.Error as exc:
        return {"status": "unavailable", "path": str(db_path), "detail": f"sqlite3.Error: {exc}"}
    finally:
        conn.close()


def _stat_regular_file(path: Path) -> tuple[bool, OSError | None]:
    try:
        st = os.stat(path)
        return stat.S_ISREG(st.st_mode), None
    except FileNotFoundError:
        return False, None
    except OSError as exc:
        return False, exc


def collect_frictions_and_consults(
    home: Path, start: datetime, end: datetime
) -> tuple[dict[str, Any], dict[str, Any], set[str], list[str]]:
    """Return (frictions_ledger, consult_wait_ledger, registered_session_ids, ledger_gaps)."""
    registered_sessions: set[str] = set()
    gaps: list[str] = []
    span = end - start
    prev_start = start - span

    fr_dir = home / ".ai/frictions"
    occ_file = fr_dir / "occurrences.jsonl"
    fr_file = fr_dir / "frictions.jsonl"

    occ_exists, occ_err = _stat_regular_file(occ_file)
    fr_exists, fr_err = _stat_regular_file(fr_file)
    if occ_err is not None or fr_err is not None:
        err = occ_err or fr_err
        err_path = occ_file if occ_err is not None else fr_file
        assert err is not None
        gaps.append(f"frictions_unreadable:{err_path}:{type(err).__name__}: {err}")
        frictions_ledger: dict[str, Any] = {
            "status": "unavailable",
            "path": str(fr_dir),
            "detail": f"{type(err).__name__}: {err}",
        }
    elif not occ_exists and not fr_exists:
        frictions_ledger = {"status": "unavailable", "path": str(fr_dir), "detail": "frictions jsonl missing"}
    else:
        meta_by_sig: dict[str, dict[str, Any]] = {}
        cur_cnt = 0
        prev_cnt = 0
        by_client: Counter[str] = Counter()
        by_sig: Counter[str] = Counter()
        read_error: tuple[Path, OSError] | None = None

        if fr_exists:
            try:
                for line in fr_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(obj, dict) and obj.get("signature"):
                        meta_by_sig[str(obj["signature"])] = obj
            except OSError as exc:
                read_error = (fr_file, exc)

        if read_error is None and occ_exists:
            try:
                for line in occ_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    sid = obj.get("session")
                    if sid:
                        registered_sessions.add(str(sid))
                    ts = parse_ts(obj.get("timestamp") or obj.get("at") or obj.get("created_at"))
                    if ts and (prev_start <= ts < start):
                        prev_cnt += 1
                    elif ts and (start <= ts < end):
                        cur_cnt += 1
                        by_client[str(obj.get("client") or "unknown")] += 1
                        if obj.get("signature"):
                            by_sig[str(obj["signature"])] += 1
            except OSError as exc:
                read_error = (occ_file, exc)

        if read_error is not None:
            err_path, exc = read_error
            gaps.append(f"frictions_unreadable:{err_path}:{type(exc).__name__}: {exc}")
            frictions_ledger = {
                "status": "unavailable",
                "path": str(fr_dir),
                "detail": f"{type(exc).__name__}: {exc}",
            }
        else:
            items = []
            resolved_cnt = 0
            for sig, count in by_sig.most_common(12):
                m = meta_by_sig.get(sig) or {}
                st = str(m.get("status") or "open")
                if st == "resolved":
                    resolved_cnt += 1
                items.append({
                    "signature": sig,
                    "count": count,
                    "status": st,
                    "title": compact_one_line(str(m.get("title") or sig), 120),
                })

            frictions_ledger = {
                "status": "available",
                "path": str(fr_dir),
                "current_occurrences": cur_cnt,
                "previous_occurrences": prev_cnt,
                "resolved_among_active_signatures": resolved_cnt,
                "by_client": dict(by_client.most_common(10)),
                "active_signatures": items,
            }

    cw_file = home / ".ai/usage/consult-wait.jsonl"
    cw_exists, cw_err = _stat_regular_file(cw_file)
    if cw_err is not None:
        gaps.append(f"consult_wait_unreadable:{cw_file}:{type(cw_err).__name__}: {cw_err}")
        consult_ledger: dict[str, Any] = {
            "status": "unavailable",
            "path": str(cw_file),
            "detail": f"{type(cw_err).__name__}: {cw_err}",
        }
    elif not cw_exists:
        consult_ledger = {"status": "unavailable", "path": str(cw_file), "detail": "consult-wait.jsonl missing"}
    else:
        win_buckets: dict[str, dict[str, Any]] = {
            "previous": {"calls": 0, "timeouts": 0, "errors": 0, "durations": []},
            "current": {"calls": 0, "timeouts": 0, "errors": 0, "durations": []},
        }
        try:
            for line in cw_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                ts = parse_ts(obj.get("time") or obj.get("ts") or obj.get("timestamp"))
                if not ts:
                    continue
                if prev_start <= ts < start:
                    bucket = win_buckets["previous"]
                elif start <= ts < end:
                    bucket = win_buckets["current"]
                else:
                    continue
                cmd_name = obj.get("command") or obj.get("cmd")
                if cmd_name and cmd_name != "wait":
                    continue
                bucket["calls"] += 1
                ec = int(obj.get("exit_code", 0))
                if ec == 4:
                    bucket["timeouts"] += 1
                elif ec != 0:
                    bucket["errors"] += 1
                dur_ms = obj.get("duration_ms")
                if isinstance(dur_ms, (int, float)) and not isinstance(dur_ms, bool):
                    bucket["durations"].append(round(float(dur_ms) / 1000.0, 2))

            def _fmt_cw(b: dict[str, Any]) -> dict[str, Any]:
                return {
                    "wait_calls": b["calls"],
                    "timeouts_exit4": b["timeouts"],
                    "errors": b["errors"],
                    "roundtrip_duration_s": stats(b["durations"]),
                }

            cur_cw = _fmt_cw(win_buckets["current"])
            prev_cw = _fmt_cw(win_buckets["previous"])
            consult_ledger = {
                "status": "available",
                "path": str(cw_file),
                **cur_cw,
                "current": cur_cw,
                "previous": prev_cw,
            }
        except OSError as exc:
            gaps.append(f"consult_wait_unreadable:{cw_file}:{type(exc).__name__}: {exc}")
            consult_ledger = {"status": "unavailable", "path": str(cw_file), "detail": f"{type(exc).__name__}: {exc}"}

    return frictions_ledger, consult_ledger, registered_sessions, gaps


# ---------------------------------------------------------------------------
# 3. Structured Anomaly Anchor Extraction & Top 10-15 Slice Packing
# ---------------------------------------------------------------------------

def _nearest_turn_index(turns: list[TurnRecord], target_iso: str) -> int | None:
    target = parse_ts(target_iso)
    if target is None:
        return next((i for i, t in enumerate(turns) if t.in_window or t.has_window_events), None)
    best_idx, best_diff = None, None
    for idx, t in enumerate(turns):
        if not (t.in_window or t.has_window_events):
            continue
        ref_ts = t.timestamp if t.in_window else (t.first_window_event_ts or t.timestamp)
        if ref_ts is None:
            continue
        diff = abs((ref_ts - target).total_seconds())
        if best_diff is None or diff < best_diff:
            best_idx, best_diff = idx, diff
    return best_idx


def extract_anomaly_slices(
    all_sessions: list[SessionTrace],
    mailbox_problems: dict[str, list[dict[str, Any]]],
    registered_sessions: set[str],
    max_slices: int = 12,
) -> tuple[list[dict[str, Any]], dict[str, Counter[str]]]:
    """Extract Top N high-signal anomaly slices using tool/timing anchors (0 tokens)."""
    max_slices = max(1, min(int(max_slices), MAX_ANOMALY_SLICES))
    anchor_counts_by_client: dict[str, Counter[str]] = defaultdict(Counter)
    raw_candidates: list[dict[str, Any]] = []

    for sess in all_sessions:
        turns = sess.turns
        if not turns:
            continue
        is_registered = sess.session_id in registered_sessions

        # Per-turn anchor buckets keyed by turn list index
        turn_anchors: dict[int, set[str]] = defaultdict(set)
        turn_weights: dict[int, float] = defaultdict(float)
        turn_mailboxes: dict[int, list[dict[str, Any]]] = defaultdict(list)

        # 1) Tool trajectory & `/learn` anchors per turn
        for idx, t in enumerate(turns):
            if not (t.in_window or t.has_window_events):
                continue
            if t.in_window and t.raw_has_learn:
                turn_anchors[idx].add("learn_anchor")
                turn_weights[idx] = max(turn_weights[idx], 9.5)

            if t.friction_cmd or t.td_correction_cmd:
                turn_anchors[idx].add("friction_or_correction_tool_anchor")
                turn_weights[idx] = max(turn_weights[idx], 8.0)

            err_cnt = len(t.tool_errors)
            byp_cnt = len(t.sandbox_bypasses)
            if (err_cnt >= 1 and byp_cnt >= 1) or byp_cnt >= 3:
                turn_anchors[idx].add("fail_then_sandbox_bypass")
                turn_weights[idx] = max(turn_weights[idx], 7.2 + min(2.0, 0.3 * (err_cnt + byp_cnt)))

            prev_sigs = (
                {e.signature for e in turns[idx - 1].tool_errors}
                if idx > 0 and (turns[idx - 1].in_window or turns[idx - 1].has_window_events)
                else set()
            )
            cur_sigs = [e.signature for e in t.tool_errors]
            same_sig_repeat = any(cur_sigs.count(sig) >= 2 or sig in prev_sigs for sig in set(cur_sigs))
            if err_cnt >= 2 or same_sig_repeat:
                turn_anchors[idx].add("repeated_tool_error")
                turn_weights[idx] = max(turn_weights[idx], 6.8 + min(2.5, 0.4 * err_cnt))

            if t.tool_calls_count >= 25:
                turn_anchors[idx].add("tool_step_outlier")
                turn_weights[idx] = max(turn_weights[idx], 6.2 + min(2.5, t.tool_calls_count / 25.0))

        # 2) Rapid human intervention bursts (4+ short messages in <= 10 min, or >=2 rapid stall pings in <= 5 min)
        win_indices = [i for i, t in enumerate(turns) if t.in_window and t.timestamp is not None]
        i = 0
        while i < len(win_indices):
            start_idx = win_indices[i]
            t0 = turns[start_idx].timestamp
            assert t0 is not None
            short_group = []
            stall_group = []
            j = i
            while j < len(win_indices):
                cur_idx = win_indices[j]
                tj = turns[cur_idx].timestamp
                assert tj is not None
                dt_sec = (tj - t0).total_seconds()
                if dt_sec > 600:
                    break
                utxt = turns[cur_idx].user_text
                if len(utxt) <= 60:
                    short_group.append(cur_idx)
                if dt_sec <= 300 and STALL_PING_RE.match(utxt):
                    stall_group.append(cur_idx)
                j += 1

            non_ack = [k for k in short_group if not PURE_ACK_RE.match(turns[k].user_text)]
            if len(short_group) >= 4 and len(non_ack) >= 2:
                anchor_idx = non_ack[-1]
                turn_anchors[anchor_idx].add("rapid_human_burst_10m")
                turn_weights[anchor_idx] = max(turn_weights[anchor_idx], 7.4 + min(2.0, 0.3 * len(short_group)))
                i = j
                continue
            if len(stall_group) >= 2:
                anchor_idx = stall_group[-1]
                turn_anchors[anchor_idx].add("rapid_stall_ping")
                turn_weights[anchor_idx] = max(turn_weights[anchor_idx], 8.2)
                i = j
                continue
            i += 1

        # 3) Cross-link mailbox doorbell rejection / timeout events
        mb_events = mailbox_problems.get(f"{sess.client}:{sess.session_id}") or []
        if mb_events:
            target_idx = _nearest_turn_index(turns, mb_events[0]["at_iso"])
            if target_idx is not None:
                turn_anchors[target_idx].add("mailbox_doorbell_or_timeout")
                has_reject_or_notify = any(
                    ev.get("doorbell") in ("rejected", "failed") or ev.get("owner_reason")
                    for ev in mb_events
                )
                turn_weights[target_idx] = max(turn_weights[target_idx], 8.4 if has_reject_or_notify else 7.0)
                turn_mailboxes[target_idx].extend(mb_events[:4])

        if not turn_anchors:
            continue

        # Merge adjacent flagged turns (within distance 1) in the same session into one slice
        sorted_indices = sorted(turn_anchors.keys())
        clusters: list[list[int]] = []
        for idx in sorted_indices:
            if clusters and idx - clusters[-1][-1] <= 1:
                clusters[-1].append(idx)
            else:
                clusters.append([idx])

        for cluster in clusters:
            primary_idx = max(cluster, key=lambda k: (turn_weights[k], len(turns[k].tool_errors)))
            merged_kinds = sorted(set().union(*(turn_anchors[k] for k in cluster)))
            for kind in merged_kinds:
                anchor_counts_by_client[sess.client][kind] += 1
            merged_mb = [m for k in cluster for m in turn_mailboxes.get(k, [])][:4]
            base_w = max(turn_weights[k] for k in cluster)
            score = round(base_w + 1.2 * (len(merged_kinds) - 1) + (0.0 if is_registered else 1.2), 2)

            pt = turns[primary_idx]
            ctx_turns = []
            for offset in range(-2, 3):
                cidx = primary_idx + offset
                if 0 <= cidx < len(turns):
                    ct = turns[cidx]
                    ctx_turns.append({
                        "offset": offset,
                        "turn": ct.turn_index,
                        "line": ct.line,
                        "at": ct.timestamp.strftime("%m-%d %H:%M:%S") if ct.timestamp else None,
                        "in_window": ct.in_window,
                        "user": compact_one_line(ct.user_text, 200),
                        "assistant_tail": ct.assistant_tail,
                        "tool_calls": ct.tool_calls_count,
                        "tool_errors": len(ct.tool_errors),
                        "sandbox_bypasses": len(ct.sandbox_bypasses),
                    })

            err_Window = [
                f"L{e.line} [{e.signature}] {e.summary}"
                for k in range(max(0, primary_idx - 1), min(len(turns), primary_idx + 2))
                for e in turns[k].tool_errors
            ][:6]

            anchor_line = pt.line if pt.in_window else (pt.first_window_event_line or pt.line)
            anchor_ts = pt.timestamp if pt.in_window else (pt.first_window_event_ts or pt.timestamp)

            raw_candidates.append({
                "client": sess.client,
                "session_id": sess.session_id,
                "session_short": sess.session_id[:8],
                "title": sess.title,
                "cwd": sess.cwd,
                "load_route": sess.load_route,
                "file_line": f"{sess.transcript_path}:{anchor_line}",
                "transcript_path": sess.transcript_path,
                "line": anchor_line,
                "timestamp": anchor_ts.isoformat() if anchor_ts else None,
                "anchor_kinds": merged_kinds,
                "score": score,
                "friction_registered": is_registered,
                "metrics": {
                    "turn_tool_calls": pt.tool_calls_count,
                    "turn_tool_errors": len(pt.tool_errors),
                    "turn_sandbox_bypasses": len(pt.sandbox_bypasses),
                },
                "error_summary": err_Window,
                "mailbox_anomalies": merged_mb,
                "context_turns": ctx_turns,
            })

    raw_candidates.sort(key=lambda item: (-item["score"], item["timestamp"] or ""))

    # Diversified selection: max 2 slices per session in pass 1, then fill up to max_slices
    selected: list[dict[str, Any]] = []
    per_session: Counter[str] = Counter()
    overflow: list[dict[str, Any]] = []
    for cand in raw_candidates:
        skey = f"{cand['client']}:{cand['session_id']}"
        if per_session[skey] < 2 and len(selected) < max_slices:
            selected.append(cand)
            per_session[skey] += 1
        else:
            overflow.append(cand)

    for cand in overflow:
        if len(selected) >= max_slices:
            break
        skey = f"{cand['client']}:{cand['session_id']}"
        if per_session[skey] < 3:
            selected.append(cand)
            per_session[skey] += 1

    for idx, item in enumerate(selected, start=1):
        item["slice_id"] = f"S{idx:02d}"

    return selected, anchor_counts_by_client


# ---------------------------------------------------------------------------
# 4. Optional Layer 2 Bounded Jev Denoiser (Graceful Fallback When Unconfigured)
# ---------------------------------------------------------------------------

def _sanitize_for_jev(text: str) -> str:
    out = text
    for pattern, repl in SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def sanitize_payload_for_jev(obj: Any) -> Any:
    """Recursively redact secrets and PII from every string in an arbitrary nested payload."""
    if isinstance(obj, str):
        return _sanitize_for_jev(obj)
    if isinstance(obj, list):
        return [sanitize_payload_for_jev(item) for item in obj]
    if isinstance(obj, tuple):
        return [sanitize_payload_for_jev(item) for item in obj]
    if isinstance(obj, dict):
        result: dict[str, Any] = {}
        for k, v in obj.items():
            key_str = str(k)
            clean_key = _sanitize_for_jev(key_str)
            if SENSITIVE_KEY_RE.search(key_str) and isinstance(v, (str, int, float)) and str(v):
                result[clean_key] = "[REDACTED_TOKEN]"
            else:
                result[clean_key] = sanitize_payload_for_jev(v)
        return result
    return obj


def _build_bounded_jev_request(
    sanitized_state: dict[str, Any],
    questions: dict[str, Any],
    *,
    max_state_chars: int = JEV_MAX_STATE_CHARS,
    max_request_bytes: int = JEV_MAX_REQUEST_BYTES,
) -> str:
    state_text = json.dumps(sanitized_state, ensure_ascii=False)
    trunc_marker = "...[TRUNCATED]"
    if len(state_text) > max_state_chars:
        keep_chars = max(0, max_state_chars - len(trunc_marker))
        state_text = state_text[:keep_chars] + trunc_marker

    payload = {"state": state_text, "questions": questions}
    request_json = json.dumps(payload, ensure_ascii=False)
    if len(request_json.encode("utf-8")) <= max_request_bytes:
        return request_json

    empty_overhead = len(json.dumps({"state": trunc_marker, "questions": questions}, ensure_ascii=False).encode("utf-8"))
    byte_budget = max(32, max_request_bytes - empty_overhead)
    prefix = state_text.encode("utf-8")[:byte_budget].decode("utf-8", errors="ignore")
    while True:
        payload["state"] = prefix + trunc_marker
        request_json = json.dumps(payload, ensure_ascii=False)
        if len(request_json.encode("utf-8")) <= max_request_bytes or not prefix:
            return request_json
        prefix = prefix[: max(0, int(len(prefix) * 0.85) - 1)]


def _validate_jev_category_response(raw_stdout: str) -> tuple[dict[str, Any] | None, str | None]:
    if not raw_stdout or not raw_stdout.strip():
        return None, "empty response stdout"
    try:
        resp = json.loads(raw_stdout)
    except ValueError as exc:
        return None, f"invalid JSON: {exc}"
    if not isinstance(resp, dict):
        return None, "top-level response is not an object"
    answers = resp.get("answers")
    if not isinstance(answers, dict):
        return None, "missing or non-object 'answers'"
    ans = answers.get("category")
    if not isinstance(ans, dict):
        return None, "missing or non-object 'answers.category'"
    choice = ans.get("choice")
    if not isinstance(choice, str) or choice not in JEV_VALID_CHOICES:
        return None, f"invalid choice {choice!r}"
    conf = ans.get("confidence")
    if (
        not isinstance(conf, (int, float))
        or isinstance(conf, bool)
        or not math.isfinite(float(conf))
        or not (0.0 <= float(conf) <= 1.0)
    ):
        return None, f"invalid confidence {conf!r}"
    probs = ans.get("probabilities")
    if probs is not None:
        if not isinstance(probs, dict):
            return None, "non-object 'probabilities'"
        for pk, pv in probs.items():
            if (
                not isinstance(pk, str)
                or not isinstance(pv, (int, float))
                or isinstance(pv, bool)
                or not math.isfinite(float(pv))
                or not (0.0 <= float(pv) <= 1.0)
            ):
                return None, f"invalid probability entry {pk!r}:{pv!r}"
    verdict: dict[str, Any] = {
        "choice": choice,
        "confidence": round(float(conf), 4),
    }
    if probs is not None:
        verdict["probabilities"] = {k: round(float(v), 4) for k, v in probs.items()}
    return verdict, None


def denoise_slices_with_jev(
    slices: list[dict[str, Any]],
    *,
    home: Path,
    repo_root: Path,
    mode: str = "off",
) -> dict[str, Any]:
    """Run bounded Jev semantic denoising over candidate slices if configured; fallback cleanly otherwise."""
    if mode == "off":
        return {
            "mode": "agent_first_step",
            "status": "skipped_layer1_only",
            "detail": "Layer 1 deterministic mode (--jev off); semantic denoise deferred to Layer 2.",
        }
    if not slices:
        return {"mode": "none", "status": "empty", "verdicts": {}}

    jev_bins = [
        repo_root / "skills/jev-evaluation/scripts/jev-evaluate",
        home / ".agents/skills/jev-evaluation/scripts/jev-evaluate",
    ]
    jev_bin = next((b for b in jev_bins if b.is_file() and os.access(b, os.X_OK)), None)
    env_key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    env_file = home / ".ai/jev.env"
    has_env_file, _ = _stat_regular_file(env_file)
    if jev_bin is None or not (env_key or has_env_file):
        return {
            "mode": "agent_first_step",
            "status": "fallback_unconfigured",
            "detail": "TYPESAFE_API_KEY / ~/.ai/jev.env unavailable; weekly Run must execute Step-1 bounded denoise.",
        }

    questions = {
        "category": {
            "type": "choice",
            "instructions": "Classify whether this session anomaly slice reflects real engineering/collaboration friction or benign work.",
            "criteria": {
                "tool_or_env_friction": "Sandbox block, missing binary/PATH/TMPDIR, CLI bug, doorbell rejection, or runtime failure forcing retries or user intervention.",
                "rule_or_model_friction": "Agent misunderstood action intent, violated repo/workflow convention, stalled without progress, or asked an unnecessary permission question.",
                "benign_discussion_or_typo": "Normal technical discussion, user self-corrected typo, intentional step-by-step approval loop, or routine task startup.",
            },
        }
    }
    cmd = [str(jev_bin), "--timeout", "15"]
    if not env_key and has_env_file:
        cmd.extend(["--env-file", str(env_file)])

    verdicts: dict[str, Any] = {}
    for sl in slices:
        raw_state_obj = {
            "slice_id": sl.get("slice_id"),
            "client": sl.get("client"),
            "anchor_kinds": sl.get("anchor_kinds"),
            "metrics": sl.get("metrics"),
            "error_summary": sl.get("error_summary") or [],
            "mailbox_anomalies": sl.get("mailbox_anomalies") or [],
            "context_turns": [
                {
                    "offset": ct.get("offset"),
                    "user": ct.get("user", ""),
                    "assistant_tail": ct.get("assistant_tail", ""),
                    "tool_errors": ct.get("tool_errors", 0),
                    "sandbox_bypasses": ct.get("sandbox_bypasses", 0),
                }
                for ct in (sl.get("context_turns") or [])
            ],
        }
        sanitized_state = sanitize_payload_for_jev(raw_state_obj)
        request_json = _build_bounded_jev_request(sanitized_state, questions)
        try:
            proc = subprocess.run(
                cmd,
                input=request_json,
                capture_output=True,
                text=True,
                timeout=25,
            )
            if proc.returncode != 0:
                return {
                    "mode": "agent_first_step",
                    "status": "fallback_jev_error",
                    "detail": f"jev-evaluate exited {proc.returncode}: {compact_one_line(proc.stderr or proc.stdout, 140)}",
                    "partial_verdicts": verdicts,
                }
            verdict, err_reason = _validate_jev_category_response(proc.stdout)
            if verdict is None:
                return {
                    "mode": "agent_first_step",
                    "status": "fallback_invalid_response",
                    "detail": f"slice {sl.get('slice_id')}: {err_reason}",
                    "partial_verdicts": verdicts,
                }
            verdicts[str(sl["slice_id"])] = verdict
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {
                "mode": "agent_first_step",
                "status": "fallback_jev_exception",
                "detail": f"{type(exc).__name__}: {exc}",
                "partial_verdicts": verdicts,
            }

    return {"mode": "jev", "status": "completed", "verdicts": verdicts}


# ---------------------------------------------------------------------------
# 5. Top-Level Facts Packet Builder
# ---------------------------------------------------------------------------

def collect_facts(
    home: Path,
    start: datetime,
    end: datetime,
    *,
    max_slices: int = 12,
    runtime_db: Path | None = None,
    tandem_db: Path | None = None,
    jev_mode: str = "off",
    repo_root: Path | None = None,
) -> dict[str, Any]:
    max_slices = max(1, min(int(max_slices), MAX_ANOMALY_SLICES))
    rs_path = runtime_db if runtime_db is not None else (home / ".rollerskate/runtime.db")
    td_path = resolve_tandem_db_path(home, tandem_db)

    rs_ledger, mailbox_problems = collect_rollerskate_ledger(rs_path, start, end)
    td_ledger = collect_tandem_ledger(td_path, start, end)
    frictions_ledger, consult_ledger, registered_sessions, ledger_gaps = collect_frictions_and_consults(home, start, end)

    agy_sessions, agy_gaps = parse_antigravity_sessions(home, start, end)
    codex_sessions, codex_gaps = parse_codex_sessions(home, start, end)
    claude_sessions, claude_gaps = parse_claude_sessions(home, start, end)

    by_client_map = {
        "antigravity": (agy_sessions, agy_gaps),
        "codex": (codex_sessions, codex_gaps),
        "claude": (claude_sessions, claude_gaps),
    }
    all_sessions = [*agy_sessions, *codex_sessions, *claude_sessions]
    slices, anchor_counts = extract_anomaly_slices(
        all_sessions, mailbox_problems, registered_sessions, max_slices=max_slices
    )

    clients_summary: dict[str, Any] = {}
    all_gaps: list[str] = list(ledger_gaps)
    for client in CLIENTS:
        sess_list, c_gaps = by_client_map[client]
        all_gaps.extend(c_gaps)
        win_turns = [t for s in sess_list for t in s.window_turns]
        all_turns = [t for s in sess_list for t in s.turns]
        active_cnt = sum(1 for s in sess_list if any(t.in_window or t.has_window_events for t in s.turns))
        if client == "claude" and active_cnt == 0 and not c_gaps:
            clients_summary[client] = {
                "status": "inactive_folded",
                "active_sessions": 0,
                "human_turns": 0,
                "tool_calls": 0,
                "tool_errors": 0,
                "sandbox_bypasses": 0,
                "overreach_or_decision_asks": 0,
                "anchors": {},
                "folded_note": "claude: 本窗口 0 活跃人工会话（暂停期自动折叠）",
            }
            continue

        clients_summary[client] = {
            "status": "active" if active_cnt > 0 else ("degraded" if c_gaps else "idle"),
            "active_sessions": active_cnt,
            "human_turns": len(win_turns),
            "tool_calls": sum(t.tool_calls_count for t in all_turns),
            "tool_errors": sum(len(t.tool_errors) for t in all_turns),
            "sandbox_bypasses": sum(len(t.sandbox_bypasses) for t in all_turns),
            "overreach_or_decision_asks": sum(1 for t in all_turns if t.asked_question_in_window),
            "doorbell_wakes": sum(s.doorbell_wakes for s in sess_list),
            "anchors": dict(anchor_counts.get(client, Counter()).most_common()),
        }

    denoise = denoise_slices_with_jev(
        slices,
        home=home,
        repo_root=repo_root or Path(__file__).resolve().parent.parent,
        mode=jev_mode,
    )

    span = end - start
    return {
        "schema": FACTS_SCHEMA,
        "kind": "data",
        "window": [start.isoformat(), end.isoformat()],
        "previous_window": [(start - span).isoformat(), start.isoformat()],
        "clients": clients_summary,
        "ledgers": {
            "rollerskate": rs_ledger,
            "tandem": td_ledger,
            "frictions": frictions_ledger,
            "consult_wait": consult_ledger,
        },
        "anomaly_funnel": {
            "total_active_sessions": sum(c.get("active_sessions", 0) for c in clients_summary.values()),
            "total_anchor_hits": sum(sum(c.values()) for c in anchor_counts.values()),
            "emitted_slices": len(slices),
            "max_slices": max_slices,
        },
        "denoise": denoise,
        "anomaly_slices": slices,
        "gaps": all_gaps[:MAX_GAPS],
    }
