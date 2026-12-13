#!/usr/bin/env python3
"""Write project context and optionally append a Daily Note timeline entry.

Mainline saves accept a complete context.v3 document. Workstream saves accept a
context.workstream.v1 payload and merge only that route into the project file.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from context_ff_merge import (
    load_context,
    load_yaml_module,
    parse_context,
    project_index,
    registered_projects,
    render_context,
    route_index,
    split_context,
)
from load_context import temporary_paths

CONTEXT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ROUTE_INDEX_RE = re.compile(r"^# context: .+$")
CLEANED_TEMP_PATH = re.compile(
    r"(临时(?:源码|文件|产物|输出|探针))[ \t]*(`/[^\s`]+`)[ \t]*(已(?:清理|删除))"
    r"(?=[。.!！；;，,]|$)"
)
REQUIRED_FRONTMATTER_KEYS = {
    "schema",
    "project",
    "mainline",
    "workstreams",
    "updated",
}
ALLOWED_FRONTMATTER_KEYS = REQUIRED_FRONTMATTER_KEYS | {"goal"}
REQUIRED_WORKSTREAM_KEYS = {
    "schema",
    "state",
    "summary",
    "doing",
    "blocked",
    "next_step",
    "details",
}
# GTD matches source_refs by exact sourceRef equality to assign task ownership.
OPTIONAL_WORKSTREAM_KEYS = {"source_refs"}
WORKSTREAM_STATES = {"active", "parked", "blocked", "closure-candidate"}


def context_path(spec: str) -> tuple[Path, str]:
    parts = spec.split(":", 1)
    abbr = parts[0].strip()
    workstream = parts[1].strip() if len(parts) == 2 else ""

    if not CONTEXT_NAME_RE.match(abbr):
        raise ValueError(f"invalid context abbr: {abbr!r}")
    if workstream and not CONTEXT_NAME_RE.match(workstream):
        raise ValueError(f"invalid context workstream: {workstream!r}")

    context_dir = Path.home() / ".ai" / "contexts"
    return context_dir / f"{abbr}.md", workstream


def daily_note_path(now: datetime) -> Path:
    return (Path.home() / "Documents" / "me" / "Daily Notes" /
            f"{now.year:04d}" / f"{now.year:04d}-{now.month:02d}-{now.day:02d}.md")


def chinese_weekday(now: datetime) -> str:
    names = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    return names[now.weekday()]


def ensure_daily_note(path: Path, now: datetime) -> str:
    if path.exists():
        return path.read_text(encoding="utf-8")

    return f"# {now.year:04d}-{now.month:02d}-{now.day:02d} {chinese_weekday(now)}\n\n### Timeline\n\n"


def session_marker(session_id: str) -> str:
    # Indented under its entry so Obsidian hides it and gtd's `- ` line parsers skip it.
    return f"  <!-- session:{session_id} -->"


def append_timeline(daily: str, entry: str,
                    session_id: str = "") -> tuple[str, str]:
    """Return the note and appended / replaced / unchanged; a session keeps one entry per note."""
    if "### Timeline" not in daily:
        daily = daily.rstrip() + "\n\n### Timeline\n\n"

    line = f"- {entry}"
    lines = daily.rstrip("\n").split("\n")
    start = next(i for i, text in enumerate(lines) if text.strip() == "### Timeline")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("#")), len(lines))
    if session_id:
        marker = session_marker(session_id)
        for index in range(start + 2, end):
            if lines[index].strip() == marker.strip() and lines[index - 1].startswith("- "):
                if lines[index - 1] == line:
                    return daily, "unchanged"
                lines[index - 1] = line
                return "\n".join(lines) + "\n", "replaced"

    def normalized_timeline_text(value: str) -> str:
        value = value.strip()
        value = re.sub(r"^- ", "", value)
        value = re.sub(r"^\[\d{2}:\d{2}-\d{2}:\d{2}\]\s+", "", value)
        value = re.sub(r"^\d{2}:\d{2}\s+", "", value)
        return value

    existing = {
        normalized_timeline_text(existing_line)
        for existing_line in daily.splitlines()
    }
    if normalized_timeline_text(line) in existing:
        return daily, "unchanged"

    # A full daily report adds sections after Timeline; insert before the next heading, not at file end.
    while end > start + 1 and not lines[end - 1].strip():
        end -= 1
    lines[end:end] = [line, session_marker(session_id)] if session_id else [line]
    return "\n".join(lines) + "\n", "appended"


def read_context(args: argparse.Namespace) -> str:
    if args.context_stdin or args.context_file == "-":
        return sys.stdin.read()

    context_source = Path(args.context_file)
    return context_source.read_text(encoding="utf-8")


def split_context_frontmatter(context: str) -> tuple[str, str]:
    lines = context.splitlines()
    if not lines:
        raise ValueError("context input is empty")
    if lines[0].strip() != "---":
        raise ValueError(
            "context first line must open YAML frontmatter with ---")
    if len(lines) < 2:
        raise ValueError("context second line must be a route index comment")
    route_index = lines[1].strip()
    if not ROUTE_INDEX_RE.match(route_index):
        raise ValueError("context second line must be a route index comment")
    route_fields = route_index.removeprefix("# context: ").split("; ")
    expected_prefixes = ("project=", "mainline=", "workstreams=")
    if (len(route_fields) != len(expected_prefixes)
            or any(not field.startswith(prefix)
                   for field, prefix in zip(route_fields, expected_prefixes))):
        raise ValueError(
            "context route index must contain exactly project, mainline, workstreams"
        )

    delimiter_lines = [
        index for index, line in enumerate(lines[2:], start=2)
        if line.strip() == "---"
    ]
    if not delimiter_lines:
        raise ValueError("context must contain YAML frontmatter delimiters")

    end = delimiter_lines[0]
    frontmatter = "\n".join(lines[1:end])
    if not frontmatter.strip():
        raise ValueError("context YAML frontmatter is empty")
    return route_index, frontmatter


def fallback_parse_frontmatter(frontmatter: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    for line_number, line in enumerate(frontmatter.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "\t" in line:
            raise ValueError(
                f"context YAML line {line_number} contains a tab")
        if len(line) - len(line.lstrip(" ")) == 0:
            if ":" not in line:
                raise ValueError(
                    f"context YAML line {line_number} is not a mapping")
            key, value = line.split(":", 1)
            key = key.strip()
            if key:
                value = value.strip()
                if value == "{}":
                    data[key] = {}
                else:
                    data[key] = value or {}
        stripped = line.strip()
        if not (":" in stripped or stripped.startswith("- ")):
            raise ValueError(
                f"context YAML line {line_number} is not a mapping or list item")
    return data


def reject_trailing_comments(yaml: Any, text: str, label: str) -> None:
    """Fail on `value #...`: YAML reads ` #` after a plain scalar as a comment and silently truncates it."""
    lines = text.splitlines()
    pending = [yaml.compose(text)]
    while pending:
        node = pending.pop()
        if isinstance(node, yaml.ScalarNode):
            if node.style is None and node.end_mark.line < len(lines):
                rest = lines[node.end_mark.line][node.end_mark.column:]
                if re.match(r"\s+#", rest):
                    raise ValueError(
                        f"{label} line {node.end_mark.line + 1}: quote the value; "
                        "' #' starts a YAML comment and would truncate it")
        elif isinstance(node, yaml.SequenceNode):
            pending.extend(node.value)
        elif isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                pending.extend((key, value))


def parse_frontmatter(frontmatter: str) -> dict[str, Any]:
    try:
        import yaml  # type: ignore[import-not-found]
    except ImportError:
        parsed = fallback_parse_frontmatter(frontmatter)
    else:
        try:
            loaded = yaml.safe_load(frontmatter)
        except yaml.YAMLError as exc:
            raise ValueError(f"context YAML is invalid: {exc}") from exc
        reject_trailing_comments(yaml, frontmatter, "context YAML")
        if not isinstance(loaded, dict):
            raise ValueError("context YAML frontmatter must be a mapping")
        parsed = loaded

    unknown = sorted(set(parsed).difference(ALLOWED_FRONTMATTER_KEYS))
    if unknown:
        raise ValueError("context YAML contains unknown key(s): " +
                         ", ".join(unknown))
    missing = sorted(REQUIRED_FRONTMATTER_KEYS.difference(parsed))
    if missing:
        raise ValueError(
            "context YAML missing required key(s): " + ", ".join(missing))
    if parsed.get("schema") != "context.v3":
        raise ValueError("context YAML schema must be context.v3")
    if not isinstance(parsed.get("mainline"), dict):
        raise ValueError("context YAML mainline must be a mapping")
    if not isinstance(parsed.get("workstreams"), dict):
        raise ValueError("context YAML workstreams must be a mapping")
    return parsed


def validate_context_structure(parser: argparse.ArgumentParser, context: str,
                               abbr: str) -> None:
    try:
        route_index, frontmatter = split_context_frontmatter(context)
        parsed = parse_frontmatter(frontmatter)
    except ValueError as exc:
        parser.error(str(exc))

    project = str(parsed.get("project", ""))
    expected_project = abbr.split(":", 1)[0]
    if project != expected_project:
        parser.error(
            f"context YAML project {project!r} does not match abbr {expected_project!r}"
        )
    if f"project={project}" not in route_index:
        parser.error("context route index project does not match YAML project")


def validate_context_input(parser: argparse.ArgumentParser, context: str,
                           allow_empty: bool, abbr: str) -> None:
    if context.strip():
        validate_context_structure(parser, context, abbr)
        return

    if allow_empty:
        return

    parser.error(
        "context input is empty; refusing to overwrite context snapshot "
        "without --allow-empty")


def omit_cleaned_temp_paths(text: str, *, mainline: bool = False) -> str:
    """Drop confirmed-missing paths in cleanup statements of the saved route."""
    in_route = not mainline
    in_critical_context = False
    fence = ""
    lines = text.splitlines(keepends=True)
    for index, line in enumerate(lines):
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})([^\r\n]*)", line)
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip():
                fence = ""
            continue
        if marker:
            fence = marker[1]
            continue
        heading = re.match(r"^(#{1,6})[ \t]+(.+?)\s*$", line)
        if heading:
            level, title = heading.groups()
            if mainline and len(level) <= 2:
                in_route = level == "##" and title == "Mainline"
            in_critical_context = in_route and title == "Critical Context"
        if in_critical_context:
            lines[index] = CLEANED_TEMP_PATH.sub(omit_confirmed_missing_path, line)
    return "".join(lines)


def omit_confirmed_missing_path(match: re.Match[str]) -> str:
    paths = temporary_paths(match[2])
    if paths and paths[0]["status"] == "missing":
        return match[1] + match[3]
    return match[0]


def parse_workstream_payload(text: str) -> tuple[dict[str, Any], str]:
    if not text.strip():
        raise ValueError("workstream input is empty")
    yaml = load_yaml_module()
    try:
        loaded = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"workstream YAML is invalid: {exc}") from exc
    reject_trailing_comments(yaml, text, "workstream YAML")
    if not isinstance(loaded, dict):
        raise ValueError("workstream payload must be a mapping")

    missing = sorted(REQUIRED_WORKSTREAM_KEYS.difference(loaded))
    if missing:
        raise ValueError("workstream payload missing required key(s): " +
                         ", ".join(missing))
    unknown = sorted(
        set(loaded).difference(REQUIRED_WORKSTREAM_KEYS |
                               OPTIONAL_WORKSTREAM_KEYS))
    if unknown:
        raise ValueError("workstream payload has unknown key(s): " +
                         ", ".join(unknown))
    if loaded.get("schema") != "context.workstream.v1":
        raise ValueError("workstream schema must be context.workstream.v1")
    if loaded.get("state") not in WORKSTREAM_STATES:
        raise ValueError("workstream state must be active, parked, blocked, or "
                         "closure-candidate")
    if loaded.get("summary") is not None and not isinstance(
            loaded.get("summary"), str):
        raise ValueError("workstream summary must be a string or null")
    if not isinstance(loaded.get("doing"), list):
        raise ValueError("workstream doing must be a list")
    if not isinstance(loaded.get("blocked"), list):
        raise ValueError("workstream blocked must be a list")
    details = loaded.get("details")
    if not isinstance(details, str) or not details.strip():
        raise ValueError("workstream details must be non-empty Markdown")

    route_data = {
        key: loaded[key]
        for key in ("state", "summary", "doing", "blocked", "next_step")
    }
    if "source_refs" in loaded:
        refs = loaded["source_refs"]
        if not isinstance(refs, list) or not all(
                isinstance(ref, str) and ref.strip() for ref in refs):
            raise ValueError(
                "workstream source_refs must be a list of non-empty strings")
        route_data["source_refs"] = refs
    return route_data, details.strip()


def merge_workstream_details(body: str, workstream: str, details: str,
                             workstream_names: set[str]) -> str:
    lines = body.splitlines()
    heading = f"### {workstream}"
    section = [heading, "", *details.splitlines()]
    try:
        start = next(index for index, line in enumerate(lines)
                     if line.strip() == heading)
    except StopIteration:
        if "## Notes" in lines:
            notes = lines.index("## Notes")
            if "## Workstreams" not in lines[:notes]:
                section = ["## Workstreams", "", *section]
            return "\n".join(lines[:notes] + section + [""] + lines[notes:]) + "\n"
        if not any(line.strip() == "## Workstreams" for line in lines):
            if lines and lines[-1].strip():
                lines.append("")
            lines.extend(["## Workstreams", ""])
        if lines and lines[-1].strip():
            lines.append("")
        lines.extend(section)
        return "\n".join(lines).rstrip() + "\n"

    other_headings = {
        f"### {name}" for name in workstream_names if name != workstream
    }
    end = len(lines)
    for index in range(start + 1, len(lines)):
        stripped = lines[index].strip()
        if stripped in other_headings or stripped.startswith("## "):
            end = index
            break
    replacement = section + ([""] if end < len(lines) else [])
    return "\n".join(lines[:start] + replacement + lines[end:]).rstrip() + "\n"


def merge_workstream(path: Path, abbr: str, workstream: str, text: str) -> str:
    route_data, details = parse_workstream_payload(text)
    data, body = load_context(path, abbr)
    workstreams = data["workstreams"]
    previous = workstreams.get(workstream)
    # Omitted source_refs keep the declared ownership; an explicit [] clears it.
    if ("source_refs" not in route_data and isinstance(previous, dict)
            and "source_refs" in previous):
        route_data["source_refs"] = previous["source_refs"]
    workstreams[workstream] = route_data
    data["updated"] = datetime.now().date().isoformat()
    details = omit_cleaned_temp_paths(details)
    body = merge_workstream_details(body, workstream, details,
                                    set(workstreams))
    return render_context(data, body)


def atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w",
                           encoding="utf-8",
                           dir=path.parent,
                           delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp_path = Path(tmp.name)
    os.replace(tmp_path, path)


def register_project(name: str, roots: list[Path]) -> None:
    if not CONTEXT_NAME_RE.fullmatch(name):
        raise ValueError("Invalid project ID")
    index = project_index()
    index.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with index.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        projects = registered_projects() if index.exists() else {}
        if any(key != name and key.casefold() == name.casefold() for key in projects):
            raise ValueError("Project ID differs only in case")
        entries = projects.setdefault(name, [])
        for root in roots:
            if not root.is_absolute() or not root.is_dir():
                raise ValueError("Expected an existing absolute directory")
            if str(root.resolve()) not in entries:
                entries.append(str(root.resolve()))
        atomic_write_text(index, load_yaml_module().safe_dump(projects, allow_unicode=True))


def check_routes(original: str | None, text: str, project: str, args: argparse.Namespace) -> None:
    previous = parse_context(original, project)[0] if original is not None else None
    data, _ = parse_context(text, project)
    if split_context(text)[0] != route_index(data):
        raise ValueError("Route index must match the snapshot")
    mainline = data["mainline"]
    streams = data["workstreams"]
    if mainline.get("state") not in ("active", "blocked", "idle"):
        raise ValueError("Invalid mainline state")
    if mainline["state"] == "idle":
        if streams or mainline.get("doing") or mainline.get("blocked") or mainline.get("next_steps"):
            raise ValueError("An idle project must have no unfinished work")
    elif not mainline.get("blocked" if mainline["state"] == "blocked" else "next_steps"):
        raise ValueError("Mainline needs blockers or a next step")
    for name, record in streams.items():
        if not isinstance(name, str) or not CONTEXT_NAME_RE.fullmatch(name) or name == "mainline":
            raise ValueError("Invalid workstream ID")
        state = record.get("state") if isinstance(record, dict) else None
        if not isinstance(state, str) or state not in WORKSTREAM_STATES:
            raise ValueError(f"Invalid workstream: {name}")
        if not record.get("blocked" if record["state"] == "blocked" else "next_step"):
            raise ValueError(f"Missing blockers or next step for {name}")
    before = set(previous["workstreams"]) if previous else set()
    removed = before - set(streams)
    if previous and previous["mainline"].get("state") != "idle" and mainline["state"] == "idle":
        removed.add("mainline")
    if removed != set(args.close):
        raise ValueError("Specify exactly the removed routes with --close")
    if set(streams) - before != set(args.open_stream):
        raise ValueError("Independent workstreams require --open-stream ID")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "abbr",
        help=
        "Project abbreviation, optionally with workstream route, e.g. sma or amt:agent-doc-hygiene",
    )
    parser.add_argument(
        "--context-file",
        required=False,
        help=
        ("File containing full context markdown for mainline or a "
         "context.workstream.v1 payload for abbr:workstream; '-' reads stdin"),
    )
    parser.add_argument(
        "--context-stdin",
        action="store_true",
        help=("Read full context markdown for mainline or a "
              "context.workstream.v1 payload for abbr:workstream from stdin"),
    )
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help="Allow writing an empty context snapshot",
    )
    parser.add_argument(
        "--timeline",
        default="",
        help="One-line Daily Note timeline text without leading '- '",
    )
    parser.add_argument(
        "--session-id",
        default="",
        help=("Client session or thread id; a later save from the same session "
              "replaces its timeline entry for that date instead of appending"),
    )
    parser.add_argument(
        "--date",
        default="",
        help="Daily Note date in YYYY-MM-DD. Defaults to today.",
    )
    parser.add_argument(
        "--skip-timeline",
        action="store_true",
        help="Only update context; do not append Daily Note timeline",
    )
    parser.add_argument(
        "--timeline-only",
        action="store_true",
        help="Only append Daily Note timeline; do not write context",
    )
    parser.add_argument(
        "--delete-context",
        action="store_true",
        help="Delete the target context snapshot instead of writing it",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate and compile inputs without writing context or timeline files",
    )
    parser.add_argument("--expected", help="Revision from load-context select, or new")
    parser.add_argument("--open-stream", action="append", default=[], metavar="ID")
    parser.add_argument("--close", action="append", default=[], metavar="ROUTE")
    parser.add_argument("--register", nargs="*", type=Path, metavar="ROOT")
    args = parser.parse_args()
    if args.register is not None:
        if sys.argv[1:3] != [args.abbr, "--register"]:
            parser.error("Use save-context PROJECT --register [ROOT ...] alone")
        if len(sys.argv) != 3 + len(args.register):
            parser.error("Registration cannot be combined with other options")
        try:
            register_project(args.abbr, args.register)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        return 0

    if args.timeline_only and args.skip_timeline:
        parser.error("--timeline-only cannot be used with --skip-timeline")

    context_input_count = int(bool(args.context_file)) + int(args.context_stdin)

    if args.delete_context and context_input_count:
        parser.error("--delete-context cannot be used with context input")

    if args.timeline_only and args.delete_context:
        parser.error("--timeline-only cannot be used with --delete-context")

    if context_input_count > 1:
        parser.error(
            "use only one context input: --context-file or --context-stdin")

    if not args.timeline_only and not args.delete_context and not context_input_count:
        parser.error("context input is required unless --timeline-only is set")

    path = None
    workstream = ""
    if not args.timeline_only:
        try:
            path, workstream = context_path(args.abbr)
        except ValueError as exc:
            parser.error(str(exc))

    guarded = project_index().exists() or args.expected is not None or args.open_stream or args.close
    if path is None or not guarded:
        return execute(parser, args, path, workstream)
    try:
        if path.is_symlink() or args.delete_context or args.allow_empty:
            raise ValueError("Indexed snapshots require a regular context.v3 document")
        if project_index().exists() and path.stem not in registered_projects():
            raise ValueError("Unregistered project")
        if args.validate_only:
            return checked_save(parser, args, path, workstream)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return checked_save(parser, args, path, workstream)
    except (OSError, ValueError, load_yaml_module().YAMLError) as exc:
        parser.error(str(exc))


def checked_save(parser: argparse.ArgumentParser, args: argparse.Namespace,
                 path: Path, workstream: str) -> int:
    raw = path.read_bytes() if path.exists() else None
    revision = hashlib.sha256(raw).hexdigest() if raw is not None else "new"
    if revision != args.expected and not (args.validate_only and args.expected is None):
        raise ValueError("Missing or stale --expected revision; read and merge again")
    return execute(parser, args, path, workstream, guarded=True,
                   original=raw.decode() if raw is not None else None)


def execute(parser: argparse.ArgumentParser, args: argparse.Namespace,
            path: Path | None, workstream: str, *, guarded: bool = False,
            original: str | None = None) -> int:
    context: str | None = None
    if not args.timeline_only and not args.delete_context:
        context = read_context(args)
        assert path is not None
        if workstream:
            if args.allow_empty:
                parser.error("--allow-empty is not valid for a workstream save")
            try:
                context = merge_workstream(path, args.abbr.split(":", 1)[0],
                                           workstream, context)
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
        else:
            validate_context_input(parser, context, args.allow_empty, args.abbr)
            context = omit_cleaned_temp_paths(context, mainline=True)
        if guarded:
            check_routes(original, context, path.stem, args)

    timeline_now: datetime | None = None
    if not args.skip_timeline and args.timeline.strip():
        if args.date:
            try:
                timeline_now = datetime.strptime(args.date, "%Y-%m-%d")
            except ValueError:
                parser.error("--date must be in YYYY-MM-DD format")
        else:
            timeline_now = datetime.now()
    if args.session_id and not CONTEXT_NAME_RE.fullmatch(args.session_id):
        parser.error("--session-id must be letters, digits, '.', '_' or '-'")

    if timeline_now is not None:
        note_path = daily_note_path(timeline_now)
        try:
            ensure_daily_note(note_path, timeline_now)
        except OSError as exc:
            parser.error(f"{note_path}: {exc}")

    if args.validate_only:
        print("validation succeeded")
        return 0

    if args.timeline_only:
        print("context skipped")
    elif args.delete_context:
        if workstream:
            parser.error(
                "--delete-context cannot delete a single workstream in context.v3; "
                "rewrite the project context without that workstream")
        assert path is not None
        if path.exists():
            path.unlink()
            print(f"deleted {path}")
        else:
            print(f"context already missing {path}")
    else:
        assert context is not None
        assert path is not None
        if workstream:
            atomic_write_text(path, context)
            print(f"merged workstream {workstream} into {path}")
        else:
            atomic_write_text(path, context)
            print(f"wrote {path}")

    if args.skip_timeline or not args.timeline.strip():
        print("timeline skipped")
        return 0

    assert timeline_now is not None
    try:
        daily = ensure_daily_note(note_path, timeline_now)
        updated, status = append_timeline(daily, args.timeline.strip(), args.session_id)
        if status != "unchanged":
            note_path.parent.mkdir(parents=True, exist_ok=True)
            note_path.write_text(updated, encoding="utf-8")
            print(f"{status} {note_path}: - {args.timeline.strip()}")
        else:
            print(f"timeline already exists {note_path}: - {args.timeline.strip()}")
    except (OSError, ValueError) as exc:
        parser.error(f"{note_path}: {exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
