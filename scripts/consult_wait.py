#!/usr/bin/env python3
"""Wait for the answer to an RS chat consult request; when none comes in time, report claim and doorbell state.

The asking session runs this in the background right after `rs chat post`, with the `mailboxEntries[].id` it
printed. Exit 0: an answer replying to the request arrived. Exit 4: no answer within the timeout; the output says
whether the other session claimed the request and what its doorbell reported, for the asker to tell the user.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import select
import sqlite3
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
DEFAULT_RS = str(Path.home() / "Documents/me/Projects/rollerskate/scripts/rs")
WATCH_FALLBACK_SECONDS = 1.0


class _FallbackToRs(Exception):
    """Raised when local read-only SQLite watching cannot be used and rs CLI polling should run."""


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


def resolve_runtime_db(rs: str) -> Path | None:
    runtime_dir = os.environ.get("ROLLERSKATE_RUNTIME_DIR", "").strip()
    if runtime_dir:
        return Path(runtime_dir).expanduser() / "runtime.db"
    try:
        if Path(rs).expanduser().resolve() == Path(DEFAULT_RS).expanduser().resolve():
            return Path.home() / ".rollerskate" / "runtime.db"
    except OSError:
        return None
    return None


def _open_readonly_db(db_path: Path) -> sqlite3.Connection:
    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
    except Exception:
        conn.close()
        raise
    return conn


def _lookup_event_anchor(conn: sqlite3.Connection, event_id: str) -> tuple[str | None, str | None] | None:
    row = conn.execute(
        "SELECT json_extract(payload_json, '$.topicId'), created_at FROM events WHERE event_id = ? LIMIT 1",
        (event_id,),
    ).fetchone()
    if row is None:
        return None
    return (row[0], row[1])


def _query_answer_event_id(
    conn: sqlite3.Connection,
    event_id: str,
    topic_id: str | None,
    since: str | None,
) -> str | None:
    if topic_id and since:
        row = conn.execute(
            "SELECT event_id FROM events "
            "WHERE type = 'chat.message' "
            "  AND json_extract(payload_json, '$.topicId') = ? "
            "  AND created_at >= ? "
            "  AND json_extract(payload_json, '$.replyToEventId') = ? "
            "  AND json_extract(payload_json, '$.dispatchCard') IS NULL "
            "ORDER BY created_at DESC, event_id DESC LIMIT 1",
            (topic_id, since, event_id),
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT event_id FROM events "
            "WHERE type = 'chat.message' "
            "  AND json_extract(payload_json, '$.replyToEventId') = ? "
            "  AND json_extract(payload_json, '$.dispatchCard') IS NULL "
            "ORDER BY created_at DESC, event_id DESC LIMIT 1",
            (event_id,),
        ).fetchone()
    return row[0] if row else None


class _DbFileWatcher:
    """Watch runtime.db, runtime.db-wal, and parent dir via kqueue when available; fall back to sleep."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._targets = (db_path.parent, db_path, Path(f"{db_path}-wal"))
        self._kq = select.kqueue() if hasattr(select, "kqueue") else None
        self._fds: dict[Path, int] = {}
        self._fd_to_path: dict[int, Path] = {}
        self._open_flags = getattr(os, "O_EVTONLY", os.O_RDONLY) | getattr(os, "O_CLOEXEC", 0)
        if self._kq is not None:
            self._vnode_fflags = (
                select.KQ_NOTE_WRITE
                | select.KQ_NOTE_EXTEND
                | select.KQ_NOTE_ATTRIB
                | select.KQ_NOTE_RENAME
                | select.KQ_NOTE_DELETE
            )
            self._sync_watches()

    def _close_target(self, path: Path) -> None:
        fd = self._fds.pop(path, None)
        if fd is not None:
            self._fd_to_path.pop(fd, None)
            try:
                os.close(fd)
            except OSError:
                pass

    def _sync_watches(self) -> None:
        if self._kq is None:
            return
        changelist = []
        for path in self._targets:
            if path in self._fds:
                continue
            try:
                fd = os.open(path, self._open_flags)
            except OSError:
                continue
            self._fds[path] = fd
            self._fd_to_path[fd] = path
            changelist.append(
                select.kevent(
                    fd,
                    filter=select.KQ_FILTER_VNODE,
                    flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                    fflags=self._vnode_fflags,
                )
            )
        if changelist:
            try:
                self._kq.control(changelist, 0, 0)
            except OSError:
                self._reset()

    def _reset(self) -> None:
        for path in list(self._fds):
            self._close_target(path)

    def wait(self, timeout: float) -> bool:
        if timeout <= 0:
            return False
        if self._kq is None:
            time.sleep(timeout)
            return False
        self._sync_watches()
        if not self._fds:
            time.sleep(timeout)
            return False
        try:
            events = self._kq.control(None, 8, timeout)
        except OSError as exc:
            if exc.errno == errno.EINTR:
                return True
            self._reset()
            time.sleep(min(timeout, 0.1))
            return False
        if not events:
            return False
        for ev in events:
            path = self._fd_to_path.get(ev.ident)
            if path is not None and (ev.fflags & (select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME)):
                self._close_target(path)
        return True

    def close(self) -> None:
        self._reset()
        if self._kq is not None:
            try:
                self._kq.close()
            except OSError:
                pass
            self._kq = None

    def __enter__(self) -> _DbFileWatcher:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _wait_via_db(db_path: Path, event_id: str, timeout: int, interval: int, started: float) -> str | None:
    if not db_path.is_file():
        raise _FallbackToRs("runtime.db missing")
    try:
        conn = _open_readonly_db(db_path)
    except (OSError, sqlite3.Error) as exc:
        raise _FallbackToRs(str(exc)) from exc

    try:
        try:
            anchor = _lookup_event_anchor(conn, event_id)
        except sqlite3.Error as exc:
            raise _FallbackToRs(str(exc)) from exc
        if anchor is None:
            raise _FallbackToRs("event not present in runtime.db")
        topic_id, since = anchor
        deadline = started + timeout
        fallback_step = min(WATCH_FALLBACK_SECONDS, max(0.05, float(interval)))
        last_version: int | None = None
        try:
            db_inode: int | None = db_path.stat().st_ino
        except OSError:
            db_inode = None
        woke_by_event = True

        with _DbFileWatcher(db_path) as watcher:
            while True:
                try:
                    current_inode = db_path.stat().st_ino
                except OSError:
                    current_inode = None
                if current_inode is not None and current_inode != db_inode:
                    conn.close()
                    conn = _open_readonly_db(db_path)
                    db_inode = current_inode
                    last_version = None
                    woke_by_event = True

                try:
                    version = conn.execute("PRAGMA data_version").fetchone()[0]
                    if last_version is None or version != last_version or woke_by_event:
                        last_version = version
                        answer_id = _query_answer_event_id(conn, event_id, topic_id, since)
                        if answer_id:
                            return answer_id
                except sqlite3.OperationalError:
                    # Transient lock/checkpoint contention: retry until deadline.
                    last_version = None
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    time.sleep(min(0.05, remaining))
                    woke_by_event = True
                    continue

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                woke_by_event = watcher.wait(min(fallback_step, remaining))
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass


def _wait_via_rs(rs: str, event_id: str, timeout: int, interval: int, started: float) -> str | None:
    while True:
        answer = answer_to(rs, event_id)
        waited = int(time.monotonic() - started)
        if answer:
            return answer.get("eventId")
        if waited >= timeout:
            return None
        time.sleep(min(interval, max(1, timeout - waited)))


def wait(args: argparse.Namespace) -> dict[str, Any]:
    entry = rs_json(args.rs, "chat", "inbox", "inspect", args.entry)
    event_id = entry.get("eventId")
    if not event_id:
        raise RuntimeError(f"mailbox entry {args.entry} has no eventId")
    started = time.monotonic()
    db_path = resolve_runtime_db(args.rs)
    answer_event: str | None = None
    used_db = False
    if db_path is not None:
        try:
            answer_event = _wait_via_db(db_path, event_id, args.timeout, args.interval, started)
            used_db = True
        except _FallbackToRs:
            used_db = False
    if not used_db:
        answer_event = _wait_via_rs(args.rs, event_id, args.timeout, args.interval, started)
    waited = int(time.monotonic() - started)
    if answer_event is None:
        entry = rs_json(args.rs, "chat", "inbox", "inspect", args.entry)
    result = {"schema": SCHEMA, "kind": "result", "status": "answered" if answer_event else "no_answer",
              "entry": args.entry, "event": event_id, "recipient": entry.get("recipient"),
              "waited_seconds": waited, "claimed": entry.get("status") == "claimed",
              "claimed_at": entry.get("claimedAt"), "doorbell": entry.get("doorbell")}
    if answer_event:
        result["answer_event"] = answer_event
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("wait", help="wait for the answer to one consult request; read-only")
    run.add_argument("entry", help="mailbox entry id (mbx_...) printed by `rs chat post`")
    run.add_argument("--timeout", type=int, default=900, help="seconds to wait for the answer (default 900)")
    run.add_argument("--interval", type=int, default=30, help="seconds between fallback checks (default 30)")
    run.add_argument("--rs", default=DEFAULT_RS)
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
