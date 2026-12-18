#!/usr/bin/env python3
"""Static content checks for shared ai-meta skills: relative links and client-specific primitives."""

from __future__ import annotations

import pathlib
import re
import sys

LINK_RE = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
CLIENT_PRIMITIVE_RE = re.compile(
    r"\b(AskUserQuestion|TodoWrite|MultiEdit|NotebookEdit)\b|\.cursor/rules"
)


def _strip_inline_code(line: str) -> str:
    return INLINE_CODE_RE.sub("", line)


def _is_relative_file_link(raw_target: str) -> str | None:
    target = raw_target.strip().split("#", 1)[0].split("?", 1)[0].strip()
    if not target:
        return None
    if (
        "://" in target
        or target.startswith(("~", "/", "mailto:"))
        or " " in target
        or "<" in target
        or ">" in target
    ):
        return None
    return target


def check_skills_dir(repo_root: pathlib.Path) -> list[str]:
    skills_dir = repo_root / "skills"
    if not skills_dir.is_dir():
        return [f"missing skills directory: {skills_dir}"]

    errors: list[str] = []
    files = sorted(
        list(skills_dir.glob("*/SKILL.md"))
        + list(skills_dir.glob("*/references/*.md"))
    )
    for md in files:
        rel = md.relative_to(repo_root).as_posix()
        in_fence = False
        for lineno, line in enumerate(md.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if stripped.startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            cleaned = _strip_inline_code(line)
            for match in LINK_RE.finditer(cleaned):
                target = _is_relative_file_link(match.group(1))
                if target is None:
                    continue
                resolved = (md.parent / target).resolve()
                if not resolved.exists():
                    errors.append(f"{rel}:{lineno}: broken relative link -> {target}")
            for match in CLIENT_PRIMITIVE_RE.finditer(cleaned):
                errors.append(
                    f"{rel}:{lineno}: client-specific primitive in shared skill -> {match.group(0)}"
                )
    return errors


def main(argv: list[str]) -> int:
    repo_root = (
        pathlib.Path(argv[1]).resolve()
        if len(argv) > 1
        else pathlib.Path(__file__).resolve().parent.parent
    )
    errors = check_skills_dir(repo_root)
    if errors:
        for err in errors:
            print(err, file=sys.stderr)
        return 1
    print(f"ok: shared skill content checks passed ({repo_root / 'skills'})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
