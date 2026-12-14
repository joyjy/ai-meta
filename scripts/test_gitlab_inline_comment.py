from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


SCRIPT = Path(__file__).with_name("gitlab-mr")


def load_module():
    loader = importlib.machinery.SourceFileLoader("gitlab_mr", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


class GitlabMrTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load_module()

    def test_repo_selector_carries_hostname_without_unsupported_flag(self):
        self.assertEqual(
            self.mod.repo_selector("group/project", "gitlab.example.com"),
            "https://gitlab.example.com/group/project",
        )

    def test_bare_iid_without_repo_fails_before_any_lookup(self):
        with mock.patch.object(self.mod, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "needs --repo"):
                self.mod.resolve_mr("24", "", "")
        run.assert_not_called()

    def test_create_rejects_description_bypass_flags(self):
        for flag in ["--description=raw", "--fill", "--template=bug_fix", "--web"]:
            with self.subTest(flag=flag), self.assertRaisesRegex(
                    RuntimeError, "bypass"):
                self.mod.validate_create_extra_args([flag])

    def test_update_rejects_unprotected_prefix_before_licloud_tail(self):
        current = (
            "无法判定归属的正文\n\n## PR Type\n\nTests\n\n---\n\n"
            "*此描述由 Managed PR Agent PR Agent AI 自动生成*")

        with self.assertRaisesRegex(RuntimeError, "refusing to guess"):
            self.mod.compose_updated_description(current, "新内容")

    def test_create_protects_description_and_verifies_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            description_file = Path(tmp) / "description.md"
            description_file.write_text(
                "## User Description\n\n## User Description\n\n## 变更\n\n- 内容",
                encoding="utf-8",
            )
            args = SimpleNamespace(
                repo="group/project",
                hostname="gitlab.example.com",
                title="title",
                description_file=str(description_file),
                source_branch="topic",
                target_branch="master",
                label=[],
                assignee=[],
                reviewer=[],
                draft=False,
                yes=True,
                extra_args=[],
                dry_run=False,
            )
            protected = "## User Description\n\n## 变更\n\n- 内容"
            create_output = (
                "https://gitlab.example.com/group/project/-/merge_requests/12\n")
            with (
                mock.patch.object(self.mod, "run", side_effect=[
                    json.dumps({"id": 1, "path_with_namespace": "group/project",
                                "squash_option": "default_on", "remove_source_branch_after_merge": True}),
                    create_output,
                ]) as run,
                mock.patch.object(
                    self.mod, "glab_api",
                    return_value={"description": protected, "project_id": 1,
                                  "squash": True, "force_remove_source_branch": True,
                                  "should_remove_source_branch": None}) as api,
                redirect_stdout(io.StringIO()),
            ):
                self.mod.cmd_create(args)

        self.assertIn("--description", run.call_args.args[0])
        self.assertIn(protected, run.call_args.args[0])
        self.assertIn("--squash-before-merge=true", run.call_args.args[0])
        self.assertIn("--remove-source-branch=true", run.call_args.args[0])
        api.assert_called_once_with(
            "projects/group%2Fproject/merge_requests/12",
            hostname="gitlab.example.com",
        )

    def test_create_merge_defaults_overrides_and_failed_readback(self):
        cases = [
            ("default_off", False, [], False, False, False),
            ("default_on", True, ["--squash-before-merge=false", "--remove-source-branch", "false"], False, False, False),
            ("default_on", True, [], True, True, True),
        ]
        for policy, delete_default, extra, squash, delete, mismatch in cases:
            with self.subTest(policy=policy, extra=extra, mismatch=mismatch), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "description.md"
                path.write_text("change", encoding="utf-8")
                args = SimpleNamespace(repo="group/project", hostname="gitlab.example.com",
                    title="title", description_file=str(path), source_branch="topic", target_branch="master",
                    label=[], assignee=[], reviewer=[], draft=False, yes=True, extra_args=extra, dry_run=False)
                with mock.patch.object(self.mod, "run", side_effect=[
                        json.dumps({"id": 1, "path_with_namespace": "group/project",
                                    "squash_option": policy, "remove_source_branch_after_merge": delete_default}),
                        "https://gitlab.example.com/group/project/-/merge_requests/12\n",
                    ]) as run, mock.patch.object(self.mod, "glab_api", return_value={
                        "description": "## User Description\n\nchange", "project_id": 1,
                        "squash": not squash if mismatch else squash, "force_remove_source_branch": delete,
                        "should_remove_source_branch": None,
                    }), redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                    if mismatch:
                        with self.assertRaisesRegex(RuntimeError, "was created.*do not retry"):
                            self.mod.cmd_create(args)
                    else:
                        self.mod.cmd_create(args)
                        # The !4 regression: a default_off project silently produced a non-squash MR.
                        result = json.loads(out.getvalue().splitlines()[-1])
                        self.assertEqual(not squash and not extra, bool(result["warnings"]))
                command = run.call_args.args[0]
                self.assertIn(f"--squash-before-merge={str(squash).lower()}", command)
                self.assertIn(f"--remove-source-branch={str(delete).lower()}", command)

    def test_create_rejects_unknown_defaults_before_remote_write(self):
        args = SimpleNamespace(repo="group/project", hostname="gitlab.example.com", extra_args=[])
        with mock.patch.object(self.mod, "run", return_value=json.dumps({
                "id": 1, "path_with_namespace": "group/project", "squash_option": None,
                "remove_source_branch_after_merge": True})) as run:
            with self.assertRaisesRegex(RuntimeError, "MR was not created"):
                self.mod.project_merge_options(args)
        self.assertEqual(run.call_count, 1)

    def test_update_writes_composed_description_then_reads_it_back(self):
        tail = (
            "## PR Type\n\nEnhancement\n\n## Description\n\n- 自动摘要\n\n---\n\n"
            "*此描述由 Managed PR Agent PR Agent AI 自动生成*")
        protected = "## User Description\n\n新内容"
        backlink = "## 发布候选\n\n- https://gitlab.example.com/release/track/-/issues/42"
        current = f"## User Description\n\n旧内容\n\n{backlink}\n\n{tail}"
        expected = f"{protected}\n\n{backlink}\n\n{tail}"
        with tempfile.TemporaryDirectory() as tmp:
            description_file = Path(tmp) / "description.md"
            description_file.write_text("新内容", encoding="utf-8")
            args = SimpleNamespace(
                target="12",
                repo="group/project",
                hostname="gitlab.example.com",
                description_file=str(description_file),
                title=None, replace=None,
                dry_run=False,
            )
            with (
                mock.patch.object(
                    self.mod, "glab_api",
                    side_effect=[
                        {"description": current},
                        {"description": current},
                        {"description": expected},
                    ],
                ),
                mock.patch.object(self.mod, "put_mr_json") as put,
                redirect_stdout(io.StringIO()),
            ):
                self.mod.cmd_update(args)

        put.assert_called_once_with(
            "projects/group%2Fproject", "12", {"description": expected}, "gitlab.example.com")

    def test_release_candidate_section_stops_at_the_next_peer_heading(self):
        old = "## User Description\n\n## 发布候选\n\n旧反链\n\n## 历史\n\n旧正文"
        sample = "新正文\n\n~~~markdown\n## 发布候选\n示例\n~~~"
        kept, _ = self.mod.compose_updated_description(old, sample)
        self.assertEqual(f"## User Description\n\n{sample}\n\n## 发布候选\n\n旧反链", kept)
        updated, _ = self.mod.compose_updated_description(old, "## 发布候选\n\n新反链")
        self.assertEqual("## User Description\n\n## 发布候选\n\n新反链", updated)
        with self.assertRaisesRegex(RuntimeError, "close its code block"):
            self.mod.compose_updated_description(old, "~~~markdown\n示例")

    def test_update_aborts_when_description_changes_before_write(self):
        tail = (
            "## PR Type\n\nEnhancement\n\n## Description\n\n- first\n\n---\n\n"
            "*此描述由 Managed PR Agent PR Agent AI 自动生成*")
        changed = tail.replace("- first", "- changed")
        with tempfile.TemporaryDirectory() as tmp:
            description_file = Path(tmp) / "description.md"
            description_file.write_text("新内容", encoding="utf-8")
            args = SimpleNamespace(
                target="12",
                repo="group/project",
                hostname="gitlab.example.com",
                description_file=str(description_file),
                title=None, replace=None,
                dry_run=False,
            )
            with (
                mock.patch.object(
                    self.mod, "glab_api",
                    side_effect=[
                        {"description": tail},
                        {"description": changed},
                    ],
                ),
                mock.patch.object(self.mod, "put_mr_json") as put,
            ):
                with self.assertRaisesRegex(RuntimeError, "changed while preparing"):
                    self.mod.cmd_update(args)

        put.assert_not_called()

    def test_post_discussion_uses_json_input_and_content_type(self):
        observed = {}

        def fake_run(command):
            observed["command"] = command
            payload_path = Path(command[command.index("--input") + 1])
            observed["payload"] = json.loads(payload_path.read_text(encoding="utf-8"))
            return '{"id": "discussion-1"}'

        payload = {"body": "Needs a guard", "position": {"new_line": 42}}
        with mock.patch.object(self.mod, "run", side_effect=fake_run):
            result = self.mod.post_discussion(
                "projects/group%2Fproject",
                "12",
                payload,
                "gitlab.example.com",
            )

        self.assertEqual(payload, observed["payload"])
        self.assertIn("Content-Type: application/json", observed["command"])
        self.assertEqual({"id": "discussion-1"}, result)

    def test_general_comment_posts_unpositioned_discussion_and_checks_resolvable(self):
        args = SimpleNamespace(
            target="12", repo="group/project", hostname="gitlab.example.com",
            inline=False, general=True, file=None, line=None, old_line=None,
            message="Blocking: missing guard", message_file=None, dry_run=False)
        with mock.patch.object(
                self.mod, "post_discussion",
                return_value={"id": "d1", "notes": [{"resolvable": True}]}) as post, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(0, self.mod.cmd_comments_add(args))
        self.assertEqual({"body": "Blocking: missing guard"}, post.call_args.args[2])

        with mock.patch.object(
                self.mod, "post_discussion",
                return_value={"id": "d2", "notes": [{"resolvable": False}]}):
            with self.assertRaisesRegex(RuntimeError, "not resolvable; do not retry"):
                self.mod.cmd_comments_add(args)

    def test_reviewer_add_preserves_latest_reviewers_and_verifies_readback(self):
        args = SimpleNamespace(
            target="12",
            repo="group/project",
            hostname="gitlab.example.com",
            user=["bob"],
            expected_head_sha="head-1",
            dry_run=False,
        )
        initial = {
            "sha": "head-1",
            "reviewers": [{"id": 1, "username": "alice"}],
        }
        resolved = [{"id": 2, "username": "bob", "state": "active"}]
        latest = {
            "sha": "head-1",
            "reviewers": [
                {"id": 1, "username": "alice"},
                {"id": 3, "username": "carol"},
            ],
        }
        readback = {
            "sha": "head-1",
            "reviewers": [
                {"id": 1, "username": "alice"},
                {"id": 3, "username": "carol"},
                {"id": 2, "username": "bob"},
            ],
        }
        output = io.StringIO()
        with (
            mock.patch.object(
                self.mod, "glab_api",
                side_effect=[initial, resolved, latest, readback],
            ) as api,
            mock.patch.object(self.mod, "put_mr_reviewers") as put,
            redirect_stdout(output),
        ):
            self.assertEqual(0, self.mod.cmd_reviewers_add(args))

        put.assert_called_once_with(
            "projects/group%2Fproject", "12", [1, 3, 2], "gitlab.example.com")
        self.assertEqual(
            mock.call("users?username=bob", hostname="gitlab.example.com"),
            api.call_args_list[1],
        )
        receipt = json.loads(output.getvalue())
        self.assertEqual("updated", receipt["outcome"])
        self.assertEqual(["alice", "carol"], receipt["before"])
        self.assertEqual(["bob"], receipt["added"])
        self.assertTrue(receipt["verified"])

    def test_reviewer_add_is_idempotent_without_a_second_request(self):
        args = SimpleNamespace(
            target="12",
            repo="group/project",
            hostname="gitlab.example.com",
            user=["bob", "bob"],
            expected_head_sha=None,
            dry_run=False,
        )
        current = {
            "sha": "head-1",
            "reviewers": [{"id": 2, "username": "bob"}],
        }
        output = io.StringIO()
        with (
            mock.patch.object(self.mod, "glab_api", return_value=current) as api,
            mock.patch.object(self.mod, "put_mr_reviewers") as put,
            redirect_stdout(output),
        ):
            self.assertEqual(0, self.mod.cmd_reviewers_add(args))

        api.assert_called_once()
        put.assert_not_called()
        receipt = json.loads(output.getvalue())
        self.assertEqual("already_present", receipt["outcome"])
        self.assertEqual(["bob"], receipt["requested"])
        self.assertTrue(receipt["verified"])

    def test_reviewer_add_stops_before_write_on_head_change(self):
        args = SimpleNamespace(
            target="12",
            repo="group/project",
            hostname="gitlab.example.com",
            user=["bob"],
            expected_head_sha="head-1",
            dry_run=False,
        )
        with (
            mock.patch.object(
                self.mod, "glab_api",
                side_effect=[
                    {"sha": "head-1", "reviewers": []},
                    [{"id": 2, "username": "bob", "state": "active"}],
                    {"sha": "head-2", "reviewers": []},
                ],
            ),
            mock.patch.object(self.mod, "put_mr_reviewers") as put,
        ):
            with self.assertRaises(self.mod.ReviewerOperationError) as raised:
                self.mod.cmd_reviewers_add(args)

        self.assertEqual("not_applied", raised.exception.outcome)
        put.assert_not_called()

    def test_reviewer_add_marks_unverified_readback_ambiguous(self):
        args = SimpleNamespace(
            target="12",
            repo="group/project",
            hostname="gitlab.example.com",
            user=["bob"],
            expected_head_sha=None,
            dry_run=False,
        )
        with (
            mock.patch.object(
                self.mod, "glab_api",
                side_effect=[
                    {"sha": "head-1", "reviewers": []},
                    [{"id": 2, "username": "bob", "state": "active"}],
                    {"sha": "head-1", "reviewers": []},
                    {"sha": "head-1", "reviewers": []},
                ],
            ),
            mock.patch.object(self.mod, "put_mr_reviewers"),
        ):
            with self.assertRaises(self.mod.ReviewerOperationError) as raised:
                self.mod.cmd_reviewers_add(args)

        self.assertEqual("ambiguous", raised.exception.outcome)

    def test_put_reviewers_uses_json_array_and_content_type(self):
        observed = {}

        def fake_run(command):
            observed["command"] = command
            payload_path = Path(command[command.index("--input") + 1])
            observed["payload"] = json.loads(payload_path.read_text(encoding="utf-8"))
            return "{}"

        with mock.patch.object(self.mod, "run", side_effect=fake_run):
            self.mod.put_mr_reviewers(
                "projects/group%2Fproject", "12", [1, 3, 2], "gitlab.example.com")

        self.assertEqual({"reviewer_ids": [1, 3, 2]}, observed["payload"])
        self.assertIn("Content-Type: application/json", observed["command"])


if __name__ == "__main__":
    unittest.main()
