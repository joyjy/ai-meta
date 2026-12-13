#!/usr/bin/env python3
"""Regression tests for save_context.py."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("save_context.py")
sys.path.insert(0, str(SCRIPT.parent))

import save_context  # noqa: E402


class ContextInputTest(unittest.TestCase):

    def valid_context(self, project: str = "amt") -> str:
        return f"""---
# context: project={project}; mainline=active; workstreams=0()
schema: context.v3
project: {project}
goal: Test context.
mainline:
  state: active
  summary: null
  doing: []
  blocked: []
  next_steps: []
workstreams: {{}}
updated: 2026-07-02
---

# {project} Context
"""

    def run_script(self,
                   home: Path,
                   *args: str,
                   input_text: str = "") -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["HOME"] = str(home)
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args],
            input=input_text,
            text=True,
            capture_output=True,
            check=False,
            env=env,
        )

    def test_context_stdin_writes_context_without_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context = self.valid_context()

            proc = self.run_script(home,
                                   "amt",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertEqual(context, (home / ".ai" / "contexts" /
                                       "amt.md").read_text(encoding="utf-8"))
            self.assertIn("wrote", proc.stdout)

    def test_indexed_snapshot_requires_current_revision_and_explicit_stream_changes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            registered = self.run_script(home, "amt", "--register", str(home))
            self.assertEqual(0, registered.returncode, registered.stderr)
            path = home / ".ai/contexts/amt.md"
            document = self.valid_context().replace("next_steps: []", "next_steps: [finish]")
            document += "\n## Mainline\n\n## Notes\nshared\n"

            def write(route, revision, content, *flags):
                return self.run_script(home, route, "--context-stdin", "--expected",
                                       revision, *flags, input_text=content)

            created = write("amt", "new", document)
            self.assertEqual(0, created.returncode, created.stderr)
            revision = hashlib.sha256(path.read_bytes()).hexdigest()
            payload = """schema: context.workstream.v1
state: active
summary: independent
doing: []
blocked: []
next_step: resume
details: side details
"""
            rejected = write("amt:side", revision, payload)
            self.assertIn("--open-stream", rejected.stderr)
            opened = write("amt:side", revision, payload, "--open-stream", "side")
            self.assertEqual(0, opened.returncode, opened.stderr)
            self.assertTrue(path.read_text().endswith("side details\n\n## Notes\nshared\n"))
            current = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertIn("stale", write("amt", revision, document, "--close", "side").stderr)
            self.assertIn("--close", write("amt", current, document).stderr)
            closed = write("amt", current, document, "--close", "side")
            self.assertEqual(0, closed.returncode, closed.stderr)
            self.assertEqual(document, path.read_text())

    def test_mainline_save_removes_only_confirmed_cleaned_path_from_critical_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            missing = home / "removed.py"
            present = home / "pending.py"
            present.symlink_to(missing)
            context = self.valid_context() + f"""
## Mainline
### Doing
- 仍需检查 `{missing}`。
### Critical Context
- 并发探针超时来自测试夹具。临时源码 `{missing}` 已清理。
- 临时源码 `{present}` 已清理。
~~~
临时源码 `{missing}` 已清理。
~~~
## Workstreams
### other
#### Critical Context
- 临时源码 `{missing}` 已清理。
"""
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            saved = (home / ".ai" / "contexts" / "amt.md").read_text()
            self.assertEqual(context.replace(
                f"并发探针超时来自测试夹具。临时源码 `{missing}` 已清理。",
                "并发探针超时来自测试夹具。临时源码已清理。"), saved)

    def test_malformed_context_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context_path = home / ".ai" / "contexts" / "amt.md"
            context_path.parent.mkdir(parents=True)
            context_path.write_text(self.valid_context(), encoding="utf-8")
            malformed = """---
# context: project=amt; mainline=active; workstreams=0()
schema: context.v3
project: amt
mainline:
  state: active
"""

            proc = self.run_script(home,
                                   "amt",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text=malformed)

            self.assertEqual(2, proc.returncode)
            self.assertIn("frontmatter delimiters", proc.stderr)
            self.assertEqual(self.valid_context(),
                             context_path.read_text(encoding="utf-8"))

    def test_context_project_must_match_abbr(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)

            proc = self.run_script(home,
                                   "gtd",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text=self.valid_context("amt"))

            self.assertEqual(2, proc.returncode)
            self.assertIn("does not match abbr", proc.stderr)
            self.assertFalse((home / ".ai" / "contexts" /
                              "gtd.md").exists())

    def test_timeline_appends_inside_timeline_after_full_report(self) -> None:
        daily = ("# 10月26日\n\n## 2026 周一\n\n### Timeline\n- [09:00-10:00] first\n\n"
                 "### 主要工作\n- 09:00 [amt] first\n\n### 备注\n")

        updated, status = save_context.append_timeline(daily, "[15:22-17:16] late")

        self.assertEqual("appended", status)
        self.assertIn("- [09:00-10:00] first\n- [15:22-17:16] late\n\n### 主要工作", updated)
        self.assertTrue(updated.endswith("### 备注\n"))

    def test_timeline_keeps_one_entry_per_session(self) -> None:
        daily = "# 11月9日\n\n### Timeline\n- [09:00-10:00] legacy\n\n### 主要工作\n- x\n"

        first, s1 = save_context.append_timeline(daily, "[11:00-11:30] fix rs", "s-1")
        second, s2 = save_context.append_timeline(first, "[11:00-12:10] fix rs; widen tests", "s-1")
        third, s3 = save_context.append_timeline(second, "[11:05-11:20] other", "s-2")

        self.assertEqual(["appended", "replaced", "appended"], [s1, s2, s3])
        self.assertIn("- [09:00-10:00] legacy\n- [11:00-12:10] fix rs; widen tests\n"
                      "  <!-- session:s-1 -->\n- [11:05-11:20] other\n"
                      "  <!-- session:s-2 -->\n\n### 主要工作", third)
        self.assertNotIn("[11:00-11:30]", third)

    def test_timeline_writes_per_year_daily_note_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            note_2026 = home / "Documents" / "me" / "Daily Notes" / "2026" / "2026-11-25.md"
            note_2026.parent.mkdir(parents=True)
            existing = "# 2026-11-25 周三\n\n### Timeline\n- 当前年份\n"
            note_2026.write_text(existing, encoding="utf-8")
            result = self.run_script(
                home, "amt", "--timeline-only", "--date", "2026-11-25",
                "--timeline", "[09:00-09:10] 新记录",
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(existing + "- [09:00-09:10] 新记录\n", note_2026.read_text(encoding="utf-8"))
            next_year = self.run_script(
                home, "amt", "--timeline-only", "--date", "2027-11-25",
                "--timeline", "[09:00-09:10] 跨年新文件",
            )
            self.assertEqual(0, next_year.returncode, next_year.stderr)
            note_2027 = home / "Documents" / "me" / "Daily Notes" / "2027" / "2027-11-25.md"
            self.assertTrue(note_2027.exists())
            self.assertIn("# 2027-11-25 周四", note_2027.read_text(encoding="utf-8"))
            self.assertIn("- [09:00-09:10] 跨年新文件", note_2027.read_text(encoding="utf-8"))

    def test_validate_only_checks_context_and_timeline_without_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)

            proc = self.run_script(
                home,
                "amt",
                "--context-stdin",
                "--timeline", "[09:00-09:10] validate only",
                "--validate-only",
                input_text=self.valid_context(),
            )

            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn("validation succeeded", proc.stdout)
            self.assertFalse((home / ".ai" / "contexts" / "amt.md").exists())
            self.assertFalse((home / "Documents" / "me" / "Daily Notes").exists())

    def test_empty_context_stdin_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context_path = home / ".ai" / "contexts" / "amt.md"
            context_path.parent.mkdir(parents=True)
            context_path.write_text("# existing\n", encoding="utf-8")

            proc = self.run_script(home,
                                   "amt",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text="")

            self.assertEqual(2, proc.returncode)
            self.assertIn("context input is empty", proc.stderr)
            self.assertEqual("# existing\n",
                             context_path.read_text(encoding="utf-8"))

    def test_workstream_save_merges_only_explicit_route(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context_path = home / ".ai" / "contexts" / "amt.md"
            context_path.parent.mkdir(parents=True)
            context_path.write_text(self.valid_context().replace(
                "workstreams: {}", """workstreams:
  forum: {state: active, summary: Old forum, doing: [old], blocked: [], next_step: old, source_refs: ['mr:g/r!1']}
  other: {state: parked, summary: Preserve other, doing: [], blocked: [], next_step: keep}""").replace(
                "workstreams=0()", "workstreams=2(active:forum, parked:other)"
            ).replace("# amt Context", """# amt Context
## Mainline
keep mainline details
## Workstreams
### forum
old forum details
### other
preserve other details"""),
                                    encoding="utf-8")
            missing = home / "removed.py"
            payload = f"""schema: context.workstream.v1
state: blocked
summary: Updated forum
doing: [finish writer]
blocked: [missing trigger]
next_step: validate writer
details: |
  finish writer
  ### Critical Context
  - 并发探针超时来自测试夹具。临时源码 `{missing}` 已清理。
"""

            proc = self.run_script(home,
                                   "amt:forum",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text=payload)

            self.assertEqual(0, proc.returncode, proc.stderr)
            context = context_path.read_text(encoding="utf-8")
            _, frontmatter = save_context.split_context_frontmatter(context)
            parsed = save_context.parse_frontmatter(frontmatter)
            self.assertEqual("Updated forum",
                             parsed["workstreams"]["forum"]["summary"])
            self.assertEqual("Preserve other",
                             parsed["workstreams"]["other"]["summary"])
            self.assertEqual(["mr:g/r!1"],
                             parsed["workstreams"]["forum"]["source_refs"])
            self.assertEqual("active", parsed["mainline"]["state"])
            self.assertIn("keep mainline details", context)
            self.assertIn("preserve other details", context)
            self.assertIn("finish writer", context)
            self.assertNotIn("old forum details", context)
            self.assertIn("并发探针超时来自测试夹具。临时源码已清理。", context)
            self.assertNotIn(str(missing), context)

    def test_unquoted_hash_fails_instead_of_truncating(self) -> None:
        payload = """schema: context.workstream.v1
state: active
summary: fixed #102
doing: []
blocked: []
next_step: null
details: |
  ## Heading #kept in block scalars
"""
        with self.assertRaisesRegex(ValueError, "line 3: quote the value"):
            save_context.parse_workstream_payload(payload)
        route, details = save_context.parse_workstream_payload(
            payload.replace("fixed #102", "'fixed #102'"))
        self.assertEqual("fixed #102", route["summary"])
        self.assertIn("#kept", details)

    def test_workstream_source_refs_are_explicit_strings(self) -> None:
        payload = """schema: context.workstream.v1
state: active
summary: s
doing: []
blocked: []
next_step: null
details: d
source_refs: []
"""
        route, _ = save_context.parse_workstream_payload(payload)
        self.assertEqual([], route["source_refs"])
        with self.assertRaisesRegex(ValueError, "source_refs must be a list"):
            save_context.parse_workstream_payload(
                payload.replace("source_refs: []", "source_refs: mr:g/r!1"))

    def test_invalid_workstream_payload_does_not_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context_path = home / ".ai" / "contexts" / "amt.md"
            context_path.parent.mkdir(parents=True)
            original = self.valid_context()
            context_path.write_text(original, encoding="utf-8")

            proc = self.run_script(home,
                                   "amt:forum",
                                   "--context-stdin",
                                   "--skip-timeline",
                                   input_text="state: active\n")

            self.assertEqual(2, proc.returncode)
            self.assertIn("missing required key", proc.stderr)
            self.assertEqual(original,
                             context_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
