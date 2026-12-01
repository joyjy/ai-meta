#!/usr/bin/env python3
"""Set the current Antigravity session title by updating its annotations/<conversation_id>.pbtxt file.

Antigravity mirrors annotations/<id>.pbtxt into conversation_summaries.db when the session is
updated or reopened. This writes the plain-text annotation atomically without touching SQLite;
it relies on an internal client format and may stop taking effect after a client update.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_usage  # noqa: E402

CLI = "antigravity-session-title"
COMMANDS = ["set", "usage"]
SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
TITLE_LINE_RE = re.compile(r'^\s*title\s*:\s*"((?:[^"\\]|\\.)*)"\s*$')


class CLIError(Exception):
    def __init__(self, category: str, message: str, *, err_no: int | None = None) -> None:
        super().__init__(message)
        self.category = category
        self.err_no = err_no


def encode_pbtxt_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def decode_pbtxt_string(encoded: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(encoded):
        ch = encoded[index]
        if ch == "\\" and index + 1 < len(encoded):
            nxt = encoded[index + 1]
            if nxt == '"':
                out.append('"')
            elif nxt == "\\":
                out.append("\\")
            elif nxt == "n":
                out.append("\n")
            elif nxt == "r":
                out.append("\r")
            elif nxt == "t":
                out.append("\t")
            else:
                out.append(nxt)
            index += 2
        else:
            out.append(ch)
            index += 1
    return "".join(out)


def render_annotation(existing: str, title: str) -> str:
    title_line = f'title:"{encode_pbtxt_string(title)}"'
    if not existing.strip():
        return title_line + "\n"
    replaced = False
    lines: list[str] = []
    for line in existing.splitlines():
        if TITLE_LINE_RE.match(line):
            if not replaced:
                lines.append(title_line)
                replaced = True
        else:
            lines.append(line)
    if not replaced:
        lines.insert(0, title_line)
    return "\n".join(lines) + "\n"


def read_title(content: str) -> str | None:
    for line in content.splitlines():
        match = TITLE_LINE_RE.match(line)
        if match:
            return decode_pbtxt_string(match.group(1))
    return None


def resolve_app_data_dir(arg_value: Path | None) -> Path:
    if arg_value is not None:
        return arg_value.expanduser()
    env_dir = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    raise CLIError(
        "missing_env",
        "ANTIGRAVITY_APP_DATA_DIR is not set; run inside an Antigravity session or pass --app-data-dir",
    )


def ensure_session_exists(app_data_dir: Path, session_id: str) -> None:
    candidates = (
        app_data_dir / "conversations" / f"{session_id}.db",
        app_data_dir / "brain" / session_id,
        app_data_dir / "annotations" / f"{session_id}.pbtxt",
    )
    if not any(path.exists() for path in candidates):
        raise CLIError(
            "session_not_found",
            f"session {session_id} not found under {app_data_dir}",
        )


def atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        dir=path.parent,
        prefix=f".{path.name}.",
        delete=False,
    ) as handle:
        temp_path = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp_path, path)
    finally:
        if temp_path.exists():
            temp_path.unlink()


def set_title(args: argparse.Namespace) -> dict[str, Any]:
    session_id = (args.session_id or os.environ.get("ANTIGRAVITY_CONVERSATION_ID", "")).strip()
    if not session_id:
        raise CLIError(
            "missing_env",
            "ANTIGRAVITY_CONVERSATION_ID is not set; run inside an Antigravity session or pass --session-id",
        )
    if not SESSION_ID_RE.match(session_id):
        raise CLIError("invalid_input", f"invalid session_id format: {session_id!r}")
    title = " ".join(args.title.split())
    if not title:
        raise CLIError("invalid_input", "title is empty")

    app_data_dir = resolve_app_data_dir(args.app_data_dir)
    ensure_session_exists(app_data_dir, session_id)

    annotation_path = app_data_dir / "annotations" / f"{session_id}.pbtxt"
    existing = annotation_path.read_text(encoding="utf-8") if annotation_path.exists() else ""
    rendered = render_annotation(existing, title)

    if args.dry_run:
        return {
            "session_id": session_id,
            "annotation": str(annotation_path),
            "title": title,
            "dry_run": True,
            "previous_title": read_title(existing),
        }

    atomic_write(annotation_path, rendered)
    actual = read_title(annotation_path.read_text(encoding="utf-8"))
    if actual != title:
        raise CLIError("readback_mismatch", "read-back did not match the written title")
    return {
        "session_id": session_id,
        "annotation": str(annotation_path),
        "title": title,
        "readback": "matched",
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("set", help="update the title annotation for the current Antigravity session")
    run.add_argument("--title", required=True)
    run.add_argument("--session-id", default="", help="override ANTIGRAVITY_CONVERSATION_ID")
    run.add_argument("--app-data-dir", type=Path, default=None, help="override ANTIGRAVITY_APP_DATA_DIR")
    run.add_argument("--dry-run", action="store_true", help="validate target without writing")
    run.set_defaults(handler=set_title)
    usage = commands.add_parser("usage", help="local call statistics")
    usage.set_defaults(handler=lambda _args: cli_usage.summarize(CLI, COMMANDS))
    return parser


def classify_os_error(exc: OSError) -> str:
    if exc.errno in (errno.EACCES, errno.EPERM):
        return "permission_denied"
    if exc.errno == errno.ENOENT:
        return "not_found"
    return "io_error"


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started, code = time.monotonic(), 0
    try:
        print(json.dumps(args.handler(args), ensure_ascii=False, indent=2))
    except CLIError as exc:
        payload: dict[str, Any] = {"error": str(exc), "category": exc.category}
        if exc.err_no is not None:
            payload["errno"] = exc.err_no
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        code = 2
    except OSError as exc:
        payload = {
            "error": str(exc),
            "category": classify_os_error(exc),
            "errno": exc.errno,
        }
        print(json.dumps(payload, ensure_ascii=False), file=sys.stderr)
        code = 2
    cli_usage.record(CLI, args.command, started, code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
