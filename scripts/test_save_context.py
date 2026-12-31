#!/usr/bin/env python3
"""Regression tests for save_context.py."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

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

    def test_collapses_excess_blank_lines_and_keeps_fenced_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context = self.valid_context().replace(
                "---\n\n# amt Context",
                "---\n" + "\n" * 6 + "# amt Context",
            ) + ("\n\n\n\n## Mainline\n\n### Doing\n\n- item\n\n\n\n"
                 "```text\nkeep\n\n\n\nfenced\n```\n")

            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            saved = (home / ".ai" / "contexts" / "amt.md").read_text(encoding="utf-8")
            self.assertIn("---\n\n# amt Context\n\n## Mainline", saved)
            self.assertIn("- item\n\n```text\nkeep\n\n\n\nfenced\n```", saved)

    def test_rejects_illegal_states_and_nonstandard_h3_headings(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            bad_mainline = self.valid_context().replace("state: active", "state: paused")
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=bad_mainline)
            self.assertEqual(2, proc.returncode)
            self.assertIn("mainline.state", proc.stderr)

            bad_ws_state = self.valid_context().replace(
                "workstreams: {}",
                "workstreams:\n  family: {state: closed, summary: s, doing: [], blocked: [], next_step: null}",
            )
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=bad_ws_state)
            self.assertEqual(2, proc.returncode)
            self.assertIn("workstream 'family' state 'closed'", proc.stderr)

            bad_mainline_h3 = self.valid_context() + "\n## Mainline\n\n### 保留的临时证据\n\n- x\n"
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=bad_mainline_h3)
            self.assertEqual(2, proc.returncode)
            self.assertIn("non-standard H3 heading '### 保留的临时证据'", proc.stderr)

            bad_ws_inner_h3 = self.valid_context().replace(
                "workstreams: {}",
                "workstreams:\n  network: {state: active, summary: s, doing: [], blocked: [], next_step: null}",
            ) + "\n## Workstreams\n\n### network\n\n### Goal\n\n- x\n"
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=bad_ws_inner_h3)
            self.assertEqual(2, proc.returncode)
            self.assertIn("non-standard H3 heading '### Goal'", proc.stderr)

            bad_payload = """schema: context.workstream.v1
state: active
summary: s
doing: []
blocked: []
next_step: null
details: |
  ### Active Frogs（活跃大青蛙进度板）
  - x
"""
            with self.assertRaisesRegex(ValueError, "non-standard H3 heading"):
                save_context.parse_workstream_payload(bad_payload)

    def test_warns_on_workstream_alignment_and_route_hygiene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            missing_tmp = "/tmp/save-context-hygiene-missing-987654.json"
            missing_wt = "/Users/example/projects/demo-wt-gone-987654"
            oversized = "x" * (6 * 1024 + 128)
            context = self.valid_context().replace(
                "workstreams: {}",
                "workstreams:\n  audit: {state: active, summary: s, doing: [], blocked: [], next_step: null}",
            ) + (
                "\n## Mainline\n\n### Critical Context\n\n"
                f"- {oversized}\n"
                f"- missing `{missing_tmp}` and glob `/tmp/partner-*.json` and `{missing_wt}/README.md`\n"
                "\n## Workstream: audit\n\n- wrong heading level\n"
            )

            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   "--validate-only", input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn("schema warning: non-standard heading '## Workstream: audit'", proc.stdout)
            self.assertIn("schema warning: YAML workstream(s) missing from body", proc.stdout)
            self.assertIn("hygiene warning: route mainline body is", proc.stdout)
            self.assertIn(missing_tmp, proc.stdout)
            self.assertIn(missing_wt, proc.stdout)
            self.assertNotIn("partner-", proc.stdout)

    def test_workstream_save_stays_single_blank_line_and_warns_on_hygiene(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context_path = home / ".ai" / "contexts" / "amt.md"
            context_path.parent.mkdir(parents=True)
            context_path.write_text(self.valid_context(), encoding="utf-8")
            missing_tmp = "/private/tmp/save-context-ws-missing-987654.log"
            payload = f"""schema: context.workstream.v1
state: active
summary: ws
doing: []
blocked: []
next_step: next
details: |
  ### Critical Context

  - `{missing_tmp}`
"""
            for _ in range(3):
                proc = self.run_script(home, "amt:collab", "--context-stdin",
                                       "--skip-timeline", input_text=payload)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn("hygiene warning: route amt:collab references missing temp path(s)",
                              proc.stdout)

            saved = context_path.read_text(encoding="utf-8")
            self.assertIn("---\n\n# amt Context", saved)
            self.assertNotIn("---\n\n\n", saved)

    def test_preserves_yaml_block_scalar_and_indented_or_nested_code_blanks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            context = """---
# context: project=amt; mainline=active; workstreams=0()
schema: context.v3
project: amt
goal: Test context.
mainline:
  state: active
  summary: |
    alpha



    beta
  doing: []
  blocked: []
  next_steps: []
workstreams: {}
updated: 2026-07-02
---





# amt Context

## Mainline

### Critical Context

- indented fence in list:

    ```python
    a = 1



    b = 2
    ```

- nested fence:

````markdown
```python
x = 1



y = 2
```



tail
````

- indented code block:

    indented_a



    indented_b




- prose after excess blanks
"""
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            saved = (home / ".ai" / "contexts" / "amt.md").read_text(encoding="utf-8")
            _, frontmatter = save_context.split_context_frontmatter(saved)
            parsed = save_context.parse_frontmatter(frontmatter)
            self.assertEqual("alpha\n\n\n\nbeta\n", parsed["mainline"]["summary"])
            self.assertIn("---\n\n# amt Context", saved)
            self.assertIn("    a = 1\n\n\n\n    b = 2\n    ```", saved)
            self.assertIn("x = 1\n\n\n\ny = 2\n```\n\n\n\ntail\n````", saved)
            self.assertIn("    indented_a\n\n\n\n    indented_b", saved)
            self.assertIn("    indented_b\n\n- prose after excess blanks", saved)

    def test_atx_heading_normalization_and_indent_handling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            valid_closing = self.valid_context() + "\n## Mainline ##\n\n  ### Doing ###  \n\n- ok\n"
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   "--validate-only", input_text=valid_closing)
            self.assertEqual(0, proc.returncode, proc.stderr)

            indented_illegal = self.valid_context() + "\n## Mainline\n\n   ### Illegal\n\n- bad\n"
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=indented_illegal)
            self.assertEqual(2, proc.returncode)
            self.assertIn("non-standard H3 heading '### Illegal'", proc.stderr)

            bad_payload = """schema: context.workstream.v1
state: active
summary: s
doing: []
blocked: []
next_step: null
details: |2
     ### Illegal ###
  - x
"""
            with self.assertRaisesRegex(ValueError, "non-standard H3 heading '### Illegal'"):
                save_context.parse_workstream_payload(bad_payload)

    def test_missing_pyyaml_fallback_still_rejects_illegal_states(self) -> None:
        env = os.environ.copy()
        with tempfile.TemporaryDirectory() as tmp:
            env["HOME"] = tmp
            for label, bad_context, expected in (
                (
                    "mainline",
                    self.valid_context().replace("state: active", "state: paused"),
                    "mainline.state 'paused'",
                ),
                (
                    "workstream",
                    self.valid_context().replace(
                        "workstreams: {}",
                        "workstreams:\n  family:\n    state: closed\n    summary: s",
                    ),
                    "workstream 'family' state 'closed'",
                ),
                (
                    "mainline_flow_spoof",
                    self.valid_context().replace(
                        "mainline:\n  state: active\n  summary: null\n  doing: []\n  blocked: []\n  next_steps: []",
                        'mainline: {summary: "x, state: active, y", state: bogus}',
                    ),
                    "PyYAML is required to validate flow mapping",
                ),
                (
                    "workstream_flow_spoof",
                    self.valid_context().replace(
                        "workstreams: {}",
                        'workstreams:\n  family: {summary: "x, state: active, y", state: bogus}',
                    ),
                    "PyYAML is required to validate flow mapping",
                ),
            ):
                with self.subTest(label=label):
                    code = (
                        "import sys; sys.modules['yaml'] = None; "
                        f"sys.path.insert(0, {str(SCRIPT.parent)!r}); "
                        "import save_context; "
                        "sys.argv = ['save_context.py', 'amt', '--context-stdin', '--skip-timeline', '--validate-only']; "
                        "raise SystemExit(save_context.main())"
                    )
                    proc = subprocess.run(
                        [sys.executable, "-c", code],
                        input=bad_context,
                        text=True,
                        capture_output=True,
                        check=False,
                        env=env,
                    )
                    self.assertEqual(2, proc.returncode)
                    self.assertIn(expected, proc.stderr)

            valid_block = self.valid_context().replace(
                "summary: null",
                "summary: |\n    line1\n\n\n\n    line2",
            )
            ok_code = (
                "import sys; sys.modules['yaml'] = None; "
                f"sys.path.insert(0, {str(SCRIPT.parent)!r}); "
                "import save_context; "
                "sys.argv = ['save_context.py', 'amt', '--context-stdin', '--skip-timeline', '--validate-only']; "
                "raise SystemExit(save_context.main())"
            )
            ok_proc = subprocess.run(
                [sys.executable, "-c", ok_code],
                input=valid_block,
                text=True,
                capture_output=True,
                check=False,
                env=env,
            )
            self.assertEqual(0, ok_proc.returncode, ok_proc.stderr)

    def test_fenced_h2_does_not_truncate_hygiene_scan_and_templates_do_not_false_alarm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            missing_after_fence = "/tmp/save-context-after-fence-987654.log"
            oversized = "y" * (6 * 1024 + 128)
            context = self.valid_context() + (
                "\n## Mainline\n\n### Critical Context\n\n"
                "```markdown\n## sample heading inside fence\n```\n\n"
                f"- {oversized}\n"
                f"- real missing `{missing_after_fence}`\n"
                "- templates `/tmp/rs-review-...`, `/tmp/rs-review-…`, "
                "`/tmp/rs-review-$RUN.json`, `/tmp/rs-review-${RUN}.json`, "
                "`/tmp/rs-review-[0-9].json`, `/tmp/partner-*.json`\n"
            )

            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   "--validate-only", input_text=context)

            self.assertEqual(0, proc.returncode, proc.stderr)
            self.assertIn("hygiene warning: route mainline body is", proc.stdout)
            self.assertIn(missing_after_fence, proc.stdout)
            self.assertNotIn("rs-review", proc.stdout)
            self.assertNotIn("partner-", proc.stdout)

    def test_hygiene_warns_when_path_lstat_raises_permission_error(self) -> None:
        blocked_path = "/tmp/save-context-unreadable-987654.json"
        with mock.patch("os.lstat", side_effect=PermissionError(13, "Permission denied", blocked_path)):
            warnings = save_context.collect_route_hygiene_warnings(
                "mainline", f"- inspect `{blocked_path}`\n"
            )
        self.assertEqual(1, len(warnings))
        self.assertIn("could not verify path(s)", warnings[0])
        self.assertIn(blocked_path, warnings[0])
        self.assertIn("Permission denied", warnings[0])

    def test_reserved_section_workstream_name_rejected_and_prioritized_in_body_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            colliding = self.valid_context().replace(
                "workstreams: {}",
                "workstreams:\n  Doing: {state: active, summary: s, doing: [], blocked: [], next_step: null}",
            ) + "\n## Workstreams\n\n### Doing\n\n- item\n"
            proc = self.run_script(home, "amt", "--context-stdin", "--skip-timeline",
                                   input_text=colliding)
            self.assertEqual(2, proc.returncode)
            self.assertIn("reserved section heading", proc.stderr)

            ws_proc = self.run_script(home, "amt:Doing", "--context-stdin", "--skip-timeline",
                                      input_text="schema: context.workstream.v1\n")
            self.assertEqual(2, ws_proc.returncode)
            self.assertIn("reserved section heading", ws_proc.stderr)

        body_warnings = save_context.validate_body_schema(
            "## Workstreams\n\n### Doing\n\n#### Doing\n\n- item\n",
            {"Doing": {"state": "active"}},
        )
        self.assertEqual([], body_warnings)


if __name__ == "__main__":
    unittest.main()
