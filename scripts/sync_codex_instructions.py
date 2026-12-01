#!/usr/bin/env python3
"""Publish instructions.codex.md as Codex's `developer_instructions` in a managed block of config.toml.

The shared rules stay a symlink (`~/.codex/AGENTS.md` -> `~/.ai/instructions.md`) and take effect at once;
this Codex-only layer is read when a Codex thread starts, so rerun `sync` after editing the source.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cli_usage  # noqa: E402

CLI = "sync-codex-instructions"
COMMANDS = ["sync", "usage"]
SCHEMA = "sync-codex-instructions.v1"
BEGIN_MARKER = "# ai-meta:developer-instructions:begin"
END_MARKER = "# ai-meta:developer-instructions:end"
DEFAULT_SOURCE = Path(__file__).resolve().parent.parent / "instructions.codex.md"


class SyncError(ValueError):
    pass


def parse_toml(text: str, label: str) -> dict[str, Any]:
    try:
        import tomllib
    except ImportError as error:  # Python < 3.11; validation is required, not optional
        raise SyncError("needs Python 3.11+ (tomllib) to validate the Codex config") from error
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise SyncError(f"{label} is not valid TOML: {error}") from error


def remove_managed_block(config: str) -> str:
    begins, ends = config.count(BEGIN_MARKER), config.count(END_MARKER)
    if begins != ends or begins > 1:
        raise SyncError("Codex config contains malformed ai-meta developer-instructions markers")
    if not begins:
        return config
    before, remainder = config.split(BEGIN_MARKER, 1)
    _, after = remainder.split(END_MARKER, 1)
    return before + after.lstrip("\n")


def render(config: str, instructions: str) -> str:
    if not instructions:
        raise SyncError("source is empty")
    if "'''" in instructions:
        raise SyncError("source contains ''' and cannot be written as a TOML literal string")
    unmanaged = remove_managed_block(config)
    if "developer_instructions" in parse_toml(unmanaged, "Codex config"):
        raise SyncError("Codex config already sets developer_instructions outside the ai-meta block")
    # A top-level key must precede every table, so the block opens the file.
    block = (f"{BEGIN_MARKER}\n# Generated from ai-meta instructions.codex.md by sync-codex-instructions; "
             f"edit the source, not this block.\ndeveloper_instructions = '''\n{instructions}\n'''\n{END_MARKER}\n")
    rendered = block + ("\n" + unmanaged.lstrip("\n") if unmanaged.strip() else "")
    if parse_toml(rendered, "rendered Codex config").get("developer_instructions") != instructions + "\n":
        raise SyncError("rendered developer_instructions does not read back as the source text")
    return rendered


def write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
                                     delete=False) as handle:
        temporary = Path(handle.name)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def sync(args: argparse.Namespace) -> dict[str, Any]:
    instructions = args.source.read_text(encoding="utf-8").strip()
    config = args.config.read_text(encoding="utf-8") if args.config.exists() else ""
    rendered = render(config, instructions)
    changed = rendered != config
    if changed and not args.dry_run:
        write_atomic(args.config, rendered)
    return {"schema": SCHEMA, "kind": "result", "config": str(args.config), "source": str(args.source),
            "bytes": len(instructions.encode("utf-8")), "changed": changed, "dry_run": args.dry_run,
            "takes_effect": "new Codex threads"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("sync", help="write the managed developer_instructions block")
    run.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    run.add_argument("--config", type=Path, default=Path.home() / ".codex/config.toml")
    run.add_argument("--dry-run", action="store_true", help="report whether the block would change; write nothing")
    run.set_defaults(handler=sync)
    usage = commands.add_parser("usage", help="local call statistics")
    usage.set_defaults(handler=lambda _args: cli_usage.summarize(CLI, COMMANDS))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    started, code = time.monotonic(), 0
    try:
        print(json.dumps(args.handler(args), ensure_ascii=False, indent=1))
    except (OSError, SyncError) as error:
        print(json.dumps({"error": f"{type(error).__name__}: {error}"}, ensure_ascii=False), file=sys.stderr)
        code = 2
    cli_usage.record(CLI, args.command, started, code)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
