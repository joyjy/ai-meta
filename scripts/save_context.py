#!/usr/bin/env python3
"""Write project context and optionally append a Daily Note timeline entry.

Mainline saves accept a complete context.v3 document. Workstream saves accept a
context.workstream.v1 payload and merge only that route into the project file.
"""

from __future__ import annotations

import argparse
import errno
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from context_ff_merge import (
    collapse_blank_lines,
    iter_markdown_lines,
    load_context,
    load_yaml_module,
    render_context,
    split_context,
)
from load_context import temporary_paths

CONTEXT_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ROUTE_INDEX_RE = re.compile(r"^# context: .+$")
ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?)|[ \t]*)$")
PATH_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_:/])(/[^\s`\"'()（）【】「」『』，。；：、]+)"
)
BLOCK_SCALAR_HEADER_RE = re.compile(r"^[|>](?:[+-]?\d*|\d*[+-]?)$")
WORKTREE_ROOT_RE = re.compile(
    r"^((?:/[^/\s]+)*/(?:[^/\s]+-wt-[^/\s]+|(?:\.worktrees|worktrees)/[^/\s]+))"
)
HYGIENE_TEMP_ROOTS = ("/private/tmp/", "/tmp/")
TEMPLATE_PATH_CHARS = "*?$<>[]{}"
ROUTE_BODY_WARN_BYTES = 6 * 1024
MAX_WARN_PATHS = 5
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
MAINLINE_STATES = {"idle", "active", "blocked"}
WORKSTREAM_STATES = {"active", "parked", "blocked", "closure-candidate"}
STANDARD_ROUTE_SECTIONS = frozenset({
    "Constraints & Preferences",
    "Doing",
    "Blocked",
    "Key Decisions",
    "Next Steps",
    "Critical Context",
    "Relevant Files",
})


def context_path(spec: str) -> tuple[Path, str]:
    parts = spec.split(":", 1)
    abbr = parts[0].strip()
    workstream = parts[1].strip() if len(parts) == 2 else ""

    if not CONTEXT_NAME_RE.match(abbr):
        raise ValueError(f"invalid context abbr: {abbr!r}")
    if workstream and not CONTEXT_NAME_RE.match(workstream):
        raise ValueError(f"invalid context workstream: {workstream!r}")
    if workstream in STANDARD_ROUTE_SECTIONS:
        raise ValueError(
            f"context workstream {workstream!r} conflicts with a reserved section heading"
        )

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


def split_raw_frontmatter_and_body(context: str) -> tuple[str, str]:
    """Split raw YAML frontmatter (verbatim, including closing ---) from Markdown body."""
    lines = context.splitlines(keepends=True)
    delimiter_lines = [
        index for index, line in enumerate(lines[2:], start=2)
        if line.strip() == "---"
    ]
    if not delimiter_lines:
        raise ValueError("context must contain YAML frontmatter delimiters")
    end = delimiter_lines[0]
    return "".join(lines[:end + 1]), "".join(lines[end + 1:])


def _unquote_yaml_scalar(raw: str) -> str:
    value = raw.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def fallback_parse_frontmatter(frontmatter: str) -> dict[str, Any]:
    data: dict[str, Any] = {}
    section = ""
    mainline_indent: int | None = None
    ws_indent: int | None = None
    current_ws = ""
    ws_field_indent: dict[str, int] = {}
    block_scalar_indent: int | None = None

    for line_number, line in enumerate(frontmatter.splitlines(), start=1):
        if "\t" in line:
            raise ValueError(
                f"context YAML line {line_number} contains a tab")
        stripped = line.strip()
        indent = len(line) - len(line.lstrip(" "))

        if block_scalar_indent is not None:
            if not stripped or indent > block_scalar_indent:
                continue
            block_scalar_indent = None

        if not stripped or stripped.startswith("#"):
            continue

        if indent == 0:
            section = ""
            mainline_indent = None
            ws_indent = None
            current_ws = ""
            if ":" not in line:
                raise ValueError(
                    f"context YAML line {line_number} is not a mapping")
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip()
            if not key:
                continue
            if value == "{}":
                data[key] = {}
            elif value.startswith("{"):
                raise ValueError(
                    f"context YAML line {line_number}: PyYAML is required "
                    f"to validate flow mapping for {key!r}"
                )
            elif BLOCK_SCALAR_HEADER_RE.match(value):
                data[key] = ""
                block_scalar_indent = 0
            else:
                data[key] = _unquote_yaml_scalar(value) if value else {}
                if not value and key in ("mainline", "workstreams"):
                    section = key
            continue

        if not (":" in stripped or stripped.startswith("- ")):
            raise ValueError(
                f"context YAML line {line_number} is not a mapping or list item")

        if stripped.startswith("- "):
            continue

        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        if BLOCK_SCALAR_HEADER_RE.match(value):
            block_scalar_indent = indent

        if section == "mainline":
            if mainline_indent is None:
                mainline_indent = indent
            if indent == mainline_indent and key == "state":
                mainline_map = data.setdefault("mainline", {})
                if isinstance(mainline_map, dict):
                    mainline_map["state"] = _unquote_yaml_scalar(value)
        elif section == "workstreams":
            ws_map = data.setdefault("workstreams", {})
            if not isinstance(ws_map, dict):
                continue
            if ws_indent is None or indent <= ws_indent:
                ws_indent = indent
                current_ws = _unquote_yaml_scalar(key)
                if value.startswith("{"):
                    raise ValueError(
                        f"context YAML line {line_number}: PyYAML is required "
                        f"to validate flow mapping for workstream {current_ws!r}"
                    )
                ws_map[current_ws] = {}
            elif current_ws:
                field_indent = ws_field_indent.setdefault(current_ws, indent)
                if indent == field_indent and key == "state":
                    ws_entry = ws_map.get(current_ws)
                    if isinstance(ws_entry, dict):
                        ws_entry["state"] = _unquote_yaml_scalar(value)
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
    mainline_state = parsed["mainline"].get("state")
    if mainline_state not in MAINLINE_STATES:
        raise ValueError(
            f"context YAML mainline.state {mainline_state!r} must be one of: "
            + ", ".join(sorted(MAINLINE_STATES))
        )
    for name, item in parsed["workstreams"].items():
        if name in STANDARD_ROUTE_SECTIONS:
            raise ValueError(
                f"context YAML workstream {name!r} conflicts with a reserved section heading"
            )
        if not isinstance(item, dict):
            raise ValueError(
                f"context YAML workstream {name!r} must be a mapping"
            )
        ws_state = item.get("state")
        if ws_state not in WORKSTREAM_STATES:
            raise ValueError(
                f"context YAML workstream {name!r} state {ws_state!r} must be one of: "
                + ", ".join(sorted(WORKSTREAM_STATES))
            )
    return parsed


def parse_atx_heading(line: str) -> tuple[str, str] | None:
    """Parse a CommonMark ATX heading (0-3 leading spaces, optional closing # sequence)."""
    match = ATX_HEADING_RE.match(line.rstrip("\r\n"))
    if not match:
        return None
    level = match.group(1)
    content = (match.group(2) or "").strip(" \t")
    if content:
        if all(ch == "#" for ch in content):
            content = ""
        else:
            content = re.sub(r"[ \t]+#+$", "", content).strip(" \t")
    return level, content


def iter_unmasked_lines(text: str):
    """Yield (line_number, line) for lines outside fenced code blocks."""
    for index, line, in_fence in iter_markdown_lines(text):
        if not in_fence:
            yield index + 1, line.rstrip("\r\n")


def validate_workstream_details_headings(details: str) -> None:
    """Reject non-standard H3 headings inside a workstream details payload."""
    for line_number, line in iter_unmasked_lines(details):
        heading = parse_atx_heading(line)
        if heading and heading[0] == "###":
            title = heading[1]
            if title not in STANDARD_ROUTE_SECTIONS:
                raise ValueError(
                    f"workstream details line {line_number}: non-standard H3 heading "
                    f"'### {title}'; allowed sections: "
                    + ", ".join(sorted(STANDARD_ROUTE_SECTIONS))
                )


def validate_body_schema(body: str, workstreams: dict[str, Any]) -> list[str]:
    """Validate H3 headings (fail-closed) and YAML/body workstream alignment (warnings)."""
    warnings: list[str] = []
    declared = set(workstreams)
    body_workstreams: list[str] = []
    undeclared_workstreams: list[str] = []
    nonstandard_workstream_h2: list[str] = []
    current_h2 = ""
    current_workstream = ""

    for line_number, line in iter_unmasked_lines(body):
        heading = parse_atx_heading(line)
        if not heading:
            continue
        level, title = heading
        if level == "##":
            current_h2 = title
            current_workstream = ""
            if title != "Workstreams" and re.match(
                r"^Workstream(?::|\s|$)", title, re.IGNORECASE
            ):
                nonstandard_workstream_h2.append(title)
            continue
        if level != "###":
            continue

        if current_h2 == "Workstreams":
            if title in declared and title != current_workstream:
                current_workstream = title
                if title not in body_workstreams:
                    body_workstreams.append(title)
                continue
            if title in STANDARD_ROUTE_SECTIONS:
                continue
            if title in declared:
                continue
            if not CONTEXT_NAME_RE.match(title) or current_workstream:
                location = (
                    f"inside workstream {current_workstream!r}"
                    if current_workstream
                    else "under '## Workstreams'"
                )
                raise ValueError(
                    f"context body line {line_number}: non-standard H3 heading "
                    f"'### {title}' {location}; use a declared workstream name or "
                    "a standard section heading"
                )
            if title not in undeclared_workstreams:
                undeclared_workstreams.append(title)
        else:
            if title not in STANDARD_ROUTE_SECTIONS:
                raise ValueError(
                    f"context body line {line_number}: non-standard H3 heading "
                    f"'### {title}'; allowed sections: "
                    + ", ".join(sorted(STANDARD_ROUTE_SECTIONS))
                )

    for title in nonstandard_workstream_h2:
        warnings.append(
            f"⚠️ schema warning: non-standard heading '## {title}'; "
            "use '## Workstreams' with '### <name>'"
        )
    missing_in_body = sorted(declared.difference(body_workstreams))
    if missing_in_body:
        warnings.append(
            "⚠️ schema warning: YAML workstream(s) missing from body under "
            "'## Workstreams': " + ", ".join(missing_in_body)
        )
    if undeclared_workstreams:
        warnings.append(
            "⚠️ schema warning: body workstream heading(s) under '## Workstreams' "
            "not declared in YAML: " + ", ".join(undeclared_workstreams)
        )
    return warnings


def extract_route_sections(body: str,
                           workstream_names: set[str]) -> list[tuple[str, str]]:
    """Split a context body into (route_label, section_text) pairs, ignoring fenced code blocks."""
    lines = body.splitlines()
    headings: list[tuple[int, str, str]] = []
    for index, line, in_fence in iter_markdown_lines(body):
        if in_fence:
            continue
        parsed = parse_atx_heading(line)
        if parsed is not None:
            headings.append((index, parsed[0], parsed[1]))

    routes: list[tuple[str, str]] = []
    h2_headings = [(i, title) for i, level, title in headings if level == "##"]

    mainline_pos = next(
        (pos for pos, (_, title) in enumerate(h2_headings) if title == "Mainline"),
        None,
    )
    if mainline_pos is not None:
        start = h2_headings[mainline_pos][0]
        end = (h2_headings[mainline_pos + 1][0]
               if mainline_pos + 1 < len(h2_headings) else len(lines))
        routes.append(("mainline", "\n".join(lines[start + 1:end]).strip()))

    ws_pos = next(
        (pos for pos, (_, title) in enumerate(h2_headings) if title == "Workstreams"),
        None,
    )
    if ws_pos is not None:
        ws_start = h2_headings[ws_pos][0]
        ws_end = (h2_headings[ws_pos + 1][0]
                  if ws_pos + 1 < len(h2_headings) else len(lines))
        markers = [
            (i, title)
            for i, level, title in headings
            if ws_start < i < ws_end and level == "###" and title in workstream_names
        ]
        for idx, (start, name) in enumerate(markers):
            end = markers[idx + 1][0] if idx + 1 < len(markers) else ws_end
            routes.append((f"workstream:{name}", "\n".join(lines[start + 1:end]).strip()))
    return routes


def _format_os_error(exc: OSError) -> str:
    if exc.strerror:
        return exc.strerror
    if exc.errno:
        return errno.errorcode.get(exc.errno, str(exc.errno))
    return str(exc)


def find_missing_hygiene_paths(
    markdown: str,
) -> tuple[list[str], list[str], list[tuple[str, str]]]:
    """Return (missing_temp, missing_worktrees, unverified) paths outside fenced blocks."""
    missing_temp: list[str] = []
    missing_worktrees: list[str] = []
    unverified: list[tuple[str, str]] = []
    seen_temp: set[str] = set()
    seen_wt: set[str] = set()
    seen_unverified: set[str] = set()

    for _, line in iter_unmasked_lines(markdown):
        for match in PATH_TOKEN_RE.finditer(line):
            token = match.group(1)
            if "..." in token or "…" in token:
                continue
            if any(ch in token for ch in TEMPLATE_PATH_CHARS):
                continue
            raw = token.rstrip(".,;:")
            if not raw:
                continue
            if any(raw.startswith(root) and len(raw) > len(root)
                   for root in HYGIENE_TEMP_ROOTS):
                if raw in seen_temp:
                    continue
                seen_temp.add(raw)
                try:
                    os.lstat(raw)
                except FileNotFoundError:
                    missing_temp.append(raw)
                except OSError as exc:
                    if raw not in seen_unverified:
                        seen_unverified.add(raw)
                        unverified.append((raw, _format_os_error(exc)))
                continue
            wt_match = WORKTREE_ROOT_RE.match(raw)
            if wt_match:
                wt_root = wt_match.group(1)
                if wt_root in seen_wt:
                    continue
                seen_wt.add(wt_root)
                try:
                    os.lstat(wt_root)
                except FileNotFoundError:
                    missing_worktrees.append(wt_root)
                except OSError as exc:
                    if wt_root not in seen_unverified:
                        seen_unverified.add(wt_root)
                        unverified.append((wt_root, _format_os_error(exc)))

    return missing_temp, missing_worktrees, unverified


def format_path_sample(paths: list[str]) -> str:
    shown = paths[:MAX_WARN_PATHS]
    suffix = f" (+{len(paths) - MAX_WARN_PATHS} more)" if len(paths) > MAX_WARN_PATHS else ""
    return ", ".join(shown) + suffix


def collect_route_hygiene_warnings(route_label: str, markdown: str) -> list[str]:
    warnings: list[str] = []
    size = len(markdown.encode("utf-8"))
    if size > ROUTE_BODY_WARN_BYTES:
        warnings.append(
            f"⚠️ hygiene warning: route {route_label} body is {size / 1024:.1f} KB "
            f"(> {ROUTE_BODY_WARN_BYTES // 1024} KB); trim completed history in this checkpoint"
        )
    missing_temp, missing_wt, unverified = find_missing_hygiene_paths(markdown)
    if missing_temp:
        warnings.append(
            f"⚠️ hygiene warning: route {route_label} references missing temp path(s): "
            + format_path_sample(missing_temp)
        )
    if missing_wt:
        warnings.append(
            f"⚠️ hygiene warning: route {route_label} references missing worktree path(s): "
            + format_path_sample(missing_wt)
        )
    if unverified:
        formatted = [f"{path} ({reason})" for path, reason in unverified]
        warnings.append(
            f"⚠️ hygiene warning: route {route_label} could not verify path(s): "
            + format_path_sample(formatted)
        )
    return warnings


def validate_context_structure(parser: argparse.ArgumentParser, context: str,
                               abbr: str) -> tuple[dict[str, Any], list[str]]:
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

    _, _, body = split_context(context)
    try:
        warnings = validate_body_schema(body, parsed["workstreams"])
    except ValueError as exc:
        parser.error(str(exc))
    return parsed, warnings


def validate_context_input(parser: argparse.ArgumentParser, context: str,
                           allow_empty: bool,
                           abbr: str) -> tuple[dict[str, Any] | None, list[str]]:
    if context.strip():
        return validate_context_structure(parser, context, abbr)

    if allow_empty:
        return None, []

    parser.error(
        "context input is empty; refusing to overwrite context snapshot "
        "without --allow-empty")


def omit_cleaned_temp_paths(text: str, *, mainline: bool = False) -> str:
    """Drop confirmed-missing paths in cleanup statements of the saved route."""
    in_route = not mainline
    in_critical_context = False
    lines = text.splitlines(keepends=True)
    for index, line, in_fence in iter_markdown_lines(text):
        if in_fence:
            continue
        heading = parse_atx_heading(line)
        if heading:
            level, title = heading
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
    validate_workstream_details_headings(details)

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


def merge_workstream(path: Path, abbr: str, workstream: str,
                     text: str) -> tuple[str, list[str]]:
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
    details = collapse_blank_lines(omit_cleaned_temp_paths(details))
    warnings = collect_route_hygiene_warnings(f"{abbr}:{workstream}", details)
    body = merge_workstream_details(body, workstream, details,
                                    set(workstreams))
    return render_context(data, body), warnings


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
    args = parser.parse_args()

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

    context: str | None = None
    warnings: list[str] = []
    if not args.timeline_only and not args.delete_context:
        context = read_context(args)
        assert path is not None
        if workstream:
            if args.allow_empty:
                parser.error("--allow-empty is not valid for a workstream save")
            try:
                context, warnings = merge_workstream(
                    path, args.abbr.split(":", 1)[0], workstream, context
                )
            except (OSError, ValueError) as exc:
                parser.error(str(exc))
        else:
            parsed, schema_warnings = validate_context_input(
                parser, context, args.allow_empty, args.abbr
            )
            warnings.extend(schema_warnings)
            if parsed is not None:
                frontmatter_block, raw_body = split_raw_frontmatter_and_body(context)
                normalized_body = collapse_blank_lines(
                    omit_cleaned_temp_paths(raw_body, mainline=True)
                )
                context = frontmatter_block + normalized_body
                for route_label, section_text in extract_route_sections(
                    normalized_body, set(parsed["workstreams"])
                ):
                    warnings.extend(
                        collect_route_hygiene_warnings(route_label, section_text)
                    )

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
        for warning in warnings:
            print(warning)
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
        for warning in warnings:
            print(warning)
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
    for warning in warnings:
        print(warning)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
