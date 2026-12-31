#!/usr/bin/env python3
"""Smoke tests for the load-context projection CLI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("load_context.py")

CONTEXT = """---
# context: project=demo; mainline=active; workstreams=1(active:side)
schema: context.v3
project: demo
goal: Demo goal
mainline:
  state: active
  summary: main summary
  doing:
    - main doing
  blocked: []
  next_steps: []
workstreams:
  side:
    state: active
    summary: side summary
    doing: []
    blocked: []
    next_step: side next
updated: '2026-10-27'
---

# demo context

## Mainline

### Doing

- main doing

### Critical Context

- kept `{kept}` and gone `{gone}` and durable `/Users/example/file.md`

## Workstreams

### side

### Doing

- side doing
"""


class LoadContextTest(unittest.TestCase):

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.kept = self.home / "kept.json"
        self.kept.write_text("{}", encoding="utf-8")
        contexts = self.home / ".ai" / "contexts"
        contexts.mkdir(parents=True)
        # TemporaryDirectory lives under a temp root, so both paths count as temporary outputs.
        (contexts / "demo.md").write_text(
            CONTEXT.format(kept=self.kept, gone=self.home / "gone.json"), encoding="utf-8")

    def run_cli(self, *args: str, session: str | None = None) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in os.environ.items()
               if key not in ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID")}
        env.update(HOME=str(self.home), AI_META_USAGE_DIR=str(self.home / "usage"))
        if session is not None:
            env["CLAUDE_CODE_SESSION_ID"] = session
        return subprocess.run([sys.executable, str(SCRIPT), *args], text=True,
                              capture_output=True, check=False, env=env)

    def test_mainline_projection_omits_workstream_details(self) -> None:
        proc = self.run_cli("select", "demo")

        self.assertEqual(0, proc.returncode, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual("load-context.projection.v1", data["schema"])
        self.assertEqual({"by": "explicit"}, data["resolution"])
        self.assertEqual(["main doing"], data["selected"]["doing"])
        self.assertEqual([{"name": "side", "state": "active", "summary": "side summary"}],
                         data["workstreams"])
        self.assertIn("main doing", data["markdown"])
        self.assertNotIn("side doing", data["markdown"])
        self.assertEqual([{"path": str(self.kept), "status": "exists"},
                          {"path": str(self.home / "gone.json"), "status": "missing"}],
                         data["temporary_paths"])

    def test_cwd_resolution_selects_workstream_and_reports_missing_route(self) -> None:
        gtd = self.home / ".ai" / "scripts" / "gtd"
        gtd.parent.mkdir(parents=True)
        gtd.write_text("#!/bin/sh\necho '{\"status\": \"OK\", \"projects\": "
                       "[{\"abbr\": \"demo\", \"entry\": \"/p/index.md\"}]}'\n", encoding="utf-8")
        gtd.chmod(0o755)

        resolved = self.run_cli("select", "--cwd", str(self.home))
        side = self.run_cli("select", "demo:side")
        missing = self.run_cli("select", "demo:other")

        self.assertEqual(0, resolved.returncode, resolved.stderr)
        self.assertEqual({"by": "gtd project resolve", "entry": "/p/index.md"},
                         json.loads(resolved.stdout)["resolution"])
        self.assertEqual(0, side.returncode, side.stderr)
        side_data = json.loads(side.stdout)
        self.assertEqual("side next", side_data["selected"]["next_step"])
        self.assertIn("side doing", side_data["markdown"])
        self.assertNotIn("workstreams", side_data)
        self.assertEqual(2, missing.returncode)
        self.assertEqual("workstream_missing", json.loads(missing.stderr)["error"])

    def test_select_registers_route_on_calling_session_without_failing_load(self) -> None:
        rs = self.home / "Documents" / "me" / "Projects" / "rollerskate" / "scripts" / "rs"
        rs.parent.mkdir(parents=True)
        calls = self.home / "rs-calls.txt"
        rs.write_text(f"#!/bin/sh\necho \"$*\" >> {calls}\n"
                      "echo '{\"record\": {\"client\": \"claude\", \"sessionId\": \"s-1\"}}'\n",
                      encoding="utf-8")
        rs.chmod(0o755)

        registered = self.run_cli("select", "demo:side", session="s-1")
        no_session = self.run_cli("select", "demo", session=None)
        conflict = {"message": "同路由已有活跃会话", "addresses": ["claude:s-2"]}
        receipt = {"record": {"client": "claude", "sessionId": "s-1"}, "contextConflict": conflict}
        rs.write_text(f"#!/bin/sh\necho '{json.dumps(receipt, ensure_ascii=False)}'\n", encoding="utf-8")
        duplicate = self.run_cli("select", "demo:side", session="s-1")
        self.assertEqual({"status": "registered", "address": "claude:s-1", "context_conflict": conflict},
                         json.loads(duplicate.stdout)["session_registration"])
        rs.write_text("#!/bin/sh\necho 'Multiple client session env vars detected' >&2\nexit 1\n",
                      encoding="utf-8")
        failed = self.run_cli("select", "demo", session="s-1")
        rs.write_text(
            "#!/bin/sh\n"
            "printf 'No version is set for command node\\nConsider adding .tool-versions\\nnodejs 18.12.1\\n' >&2\n"
            "exit 126\n",
            encoding="utf-8")
        multiline_failed = self.run_cli("select", "demo", session="s-1")

        self.assertEqual({"status": "registered", "address": "claude:s-1"},
                         json.loads(registered.stdout)["session_registration"])
        self.assertEqual("session note --context demo:side\n", calls.read_text(encoding="utf-8"))
        self.assertEqual({"status": "skipped", "reason": "no_agent_session"},
                         json.loads(no_session.stdout)["session_registration"])
        self.assertEqual(0, failed.returncode, failed.stderr)
        self.assertEqual({"status": "failed", "reason": "Multiple client session env vars detected"},
                         json.loads(failed.stdout)["session_registration"])
        self.assertEqual(0, multiline_failed.returncode, multiline_failed.stderr)
        self.assertEqual(
            {"status": "failed",
             "reason": "No version is set for command node; Consider adding .tool-versions; nodejs 18.12.1"},
            json.loads(multiline_failed.stdout)["session_registration"])

    def test_wrapper_falls_back_when_path_python3_lacks_yaml(self) -> None:
        wrapper = Path(__file__).with_name("load-context")
        fake_bin = self.home / "fake-bin"
        fake_bin.mkdir()
        fake_py = fake_bin / "python3"
        fake_py.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        fake_py.chmod(0o755)
        env = {k: v for k, v in os.environ.items()
               if k not in {"CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID"}}
        env["HOME"] = str(self.home)
        env["TMPDIR"] = str(self.home)
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        result = subprocess.run([str(wrapper), "select", "demo"],
                                capture_output=True, text=True, check=False, env=env)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual("demo", json.loads(result.stdout)["route"])

    def test_missing_yaml_reports_clean_load_error(self) -> None:
        env = {k: v for k, v in os.environ.items()
               if k not in {"CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID"}}
        env["HOME"] = str(self.home)
        env["TMPDIR"] = str(self.home)
        code = (
            "import sys; sys.modules['yaml'] = None; "
            f"sys.path.insert(0, {str(SCRIPT.parent)!r}); "
            "import load_context; raise SystemExit(load_context.main(['select', 'demo']))"
        )
        result = subprocess.run([sys.executable, "-c", code],
                                capture_output=True, text=True, check=False, env=env)
        self.assertEqual(2, result.returncode, result.stderr)
        payload = json.loads(result.stderr)
        self.assertEqual("context_invalid", payload["error"])
        self.assertIn("YAML support is required", payload["message"])


if __name__ == "__main__":
    unittest.main()
