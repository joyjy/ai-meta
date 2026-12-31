import importlib.machinery
import importlib.util
import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/amt-git-refresh"


def load_module():
    loader = importlib.machinery.SourceFileLoader("amt_git_refresh", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {result.stderr or result.stdout}")
    return result.stdout.strip()


class AmtGitRefreshTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.mod = load_module()

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name).resolve()
        self.remote = self.root / "remote.git"
        self.writer = self.root / "writer"
        self.clean = self.root / "clean"
        self.dirty = self.root / "dirty"
        self.parent = self.root / "parent"
        self.output = self.root / "report.json"

        subprocess.run(["git", "init", "--bare", str(self.remote)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(self.remote), str(self.writer)], check=True, capture_output=True)
        git(self.writer, "config", "user.name", "Test")
        git(self.writer, "config", "user.email", "test@example.com")
        (self.writer / "README.md").write_text("one\n")
        git(self.writer, "add", "README.md")
        git(self.writer, "commit", "-m", "initial")
        git(self.writer, "branch", "-M", "main")
        git(self.writer, "push", "-u", "origin", "main")
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")

        subprocess.run(["git", "init", str(self.parent)], check=True, capture_output=True)
        git(self.parent, "config", "user.name", "Test")
        git(self.parent, "config", "user.email", "test@example.com")
        git(
            self.parent,
            "-c",
            "protocol.file.allow=always",
            "submodule",
            "add",
            str(self.remote),
            "external/sdk",
        )
        git(self.parent, "commit", "-m", "add submodule")

        subprocess.run(["git", "clone", str(self.remote), str(self.clean)], check=True, capture_output=True)
        subprocess.run(["git", "clone", str(self.remote), str(self.dirty)], check=True, capture_output=True)
        git(self.clean, "config", "user.name", "Test")
        git(self.clean, "config", "user.email", "test@example.com")
        git(self.clean, "switch", "-c", "work")
        git(self.clean, "branch", "--set-upstream-to", "origin/main", "work")
        self.before = git(self.clean, "rev-parse", "HEAD")

        (self.writer / "README.md").write_text("two\n")
        git(self.writer, "add", "README.md")
        git(self.writer, "commit", "-m", "remote update")
        git(self.writer, "push")
        self.remote_head = git(self.writer, "rev-parse", "HEAD")
        (self.dirty / "local.txt").write_text("keep me\n")

    def create_feature_branch(self, branch: str = "feat-clean") -> str:
        git(self.writer, "switch", "-c", branch)
        (self.writer / "feature.txt").write_text(f"{branch}\n")
        git(self.writer, "add", "feature.txt")
        git(self.writer, "commit", "-m", branch)
        git(self.writer, "push", "-u", "origin", branch)
        feature_sha = git(self.writer, "rev-parse", "HEAD")
        git(self.clean, "fetch", "origin")
        git(self.clean, "branch", branch, f"origin/{branch}")
        return feature_sha

    def merged_mr(self, branch: str, sha: str, *, iid: int = 12) -> dict:
        return {
            "iid": iid,
            "state": "merged",
            "source_branch": branch,
            "target_branch": "main",
            "source_project_id": 7,
            "target_project_id": 7,
            "sha": sha,
            "squash": True,
            "squash_commit_sha": "f" * 40,
            "merged_at": "2026-07-24T01:00:00Z",
            "web_url": f"https://gitlab.example.com/group/demo/-/merge_requests/{iid}",
            "references": {"full": f"group/demo!{iid}"},
        }

    def cleanup_feature(
        self,
        merge_requests: list[dict],
        *,
        dry_run: bool = True,
        remote_dry_run: bool = True,
    ) -> tuple[dict, list[list[str]], list[dict]]:
        original_broker_json = self.mod.broker_json
        original_run_glab = self.mod.run_glab
        delete_calls: list[list[str]] = []
        broker_requests: list[dict] = []

        def fake_broker_json(resource, _hostname, _timeout_seconds, **kwargs):
            broker_requests.append({"resource": resource, **kwargs})
            if resource == "mr-list":
                return merge_requests
            return {"default": False, "protected": False}

        def fake_run_glab(args, _timeout_seconds):
            delete_calls.append(args)
            return subprocess.CompletedProcess(args, 0, "", "")

        self.mod.broker_json = fake_broker_json
        self.mod.run_glab = fake_run_glab
        try:
            report = self.mod.cleanup_repository_branches(
                self.clean,
                self.mod.GitLabRemote("gitlab.example.com", "group/demo"),
                30,
                dry_run=dry_run,
                remote_dry_run=remote_dry_run,
            )
        finally:
            self.mod.broker_json = original_broker_json
            self.mod.run_glab = original_run_glab
        return report, delete_calls, broker_requests

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def run_refresh(
        self,
        *,
        force: bool = True,
        once_per_day: bool = False,
        excludes: tuple[Path, ...] = (),
    ) -> dict:
        args = [
            str(SCRIPT),
            "--root",
            str(self.root),
            "--output",
            str(self.output),
        ]
        if force:
            args.append("--force")
        if once_per_day:
            args.append("--once-per-day")
        for excluded in excludes:
            args.extend(["--exclude", str(excluded)])
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return json.loads(self.output.read_text())

    def test_fetches_all_and_only_fast_forwards_clean_tracked_branch(self) -> None:
        report = self.run_refresh()

        self.assertEqual(git(self.clean, "rev-parse", "HEAD"), self.remote_head)
        self.assertEqual(git(self.clean, "branch", "--show-current"), "work")
        self.assertEqual(git(self.dirty, "rev-parse", "HEAD"), self.before)
        self.assertEqual(git(self.dirty, "rev-parse", "origin/main"), self.remote_head)
        self.assertTrue((self.dirty / "local.txt").exists())

        by_path = {item["path"]: item for item in report["repositories"]}
        self.assertEqual(by_path[str(self.clean)]["status"], "fast_forwarded")
        self.assertEqual(by_path[str(self.dirty)]["status"], "skipped_dirty")
        self.assertNotIn(str(self.parent / "external/sdk"), by_path)
        self.assertEqual(
            report["ignored_submodules"],
            [{"path": str(self.parent / "external/sdk"), "superproject": str(self.parent)}],
        )
        self.assertEqual(report["state"], "healthy")

    def test_linked_worktree_is_reported_without_fast_forward(self) -> None:
        worktree = self.root / "clean-wt"
        git(self.clean, "worktree", "add", "-b", "wt-branch", str(worktree), self.before)
        git(worktree, "branch", "--set-upstream-to", "origin/main", "wt-branch")
        nested = worktree / "build/nested"
        subprocess.run(["git", "init", str(nested)], check=True, capture_output=True)

        report = self.run_refresh()

        self.assertEqual(git(worktree, "rev-parse", "HEAD"), self.before)
        self.assertEqual(git(self.clean, "rev-parse", "HEAD"), self.remote_head)
        refreshed = {item["path"] for item in report["repositories"]}
        self.assertNotIn(str(worktree), refreshed)
        self.assertNotIn(str(nested), refreshed)
        self.assertEqual([item["path"] for item in report["ignored_worktrees"]], [str(worktree)])

    def test_one_repository_failure_does_not_stop_later_repositories(self) -> None:
        git(self.clean, "remote", "set-url", "origin", str(self.root / "missing.git"))
        report = self.run_refresh()

        by_path = {item["path"]: item for item in report["repositories"]}
        self.assertEqual(by_path[str(self.clean)]["status"], "fetch_failed")
        self.assertEqual(by_path[str(self.dirty)]["status"], "skipped_dirty")
        self.assertEqual(git(self.dirty, "rev-parse", "origin/main"), self.remote_head)
        self.assertEqual(report["state"], "degraded")

    def test_excluded_repository_is_reported_without_fetching(self) -> None:
        git(self.clean, "remote", "set-url", "origin", str(self.root / "missing.git"))

        report = self.run_refresh(excludes=(self.clean,))

        by_path = {item["path"]: item for item in report["repositories"]}
        self.assertNotIn(str(self.clean), by_path)
        self.assertEqual(report["excluded_paths"], [str(self.clean)])
        self.assertEqual(report["excluded_repositories"], [{"path": str(self.clean)}])
        self.assertEqual(git(self.clean, "rev-parse", "HEAD"), self.before)
        self.assertEqual(report["state"], "healthy")

    def test_shallow_branch_review_uses_history_from_same_remote(self) -> None:
        branch = "feat-shallow-history"
        tip = self.create_feature_branch(branch)
        shallow = self.root / "shallow"
        git(self.root, "clone", "--depth=1", "--no-single-branch", self.remote.as_uri(), str(shallow))
        self.assertEqual(git(shallow, "rev-parse", "--is-shallow-repository"), "true")
        remote = self.mod.GitLabRemote("gitlab.example.com", "group/demo")
        with patch.object(self.mod, "gitlab_remote", return_value=remote), patch.object(
            self.mod, "merge_requests_for_branch", return_value=[]
        ):
            without_history = self.mod.cleanup_merged_branches([shallow], [], 30, dry_run=True)
            with_history = self.mod.cleanup_merged_branches([shallow, self.clean], [], 30, dry_run=True)

        def branch_report(report):
            repo = next(r for r in report["repositories"] if r["path"] == str(shallow))
            return next(b for b in repo["branches"] if b["branch"] == branch)

        self.assertEqual(branch_report(without_history)["classification"], "insufficient_evidence")
        self.assertIn("git merge-base exited", branch_report(without_history)["evidence_error"])
        row = branch_report(with_history)
        self.assertEqual(row["classification"], "unique_content")
        self.assertEqual(row["remote_sha"], tip)
        self.assertEqual(row["evidence"][0]["history_source"], str(self.clean))
        self.assertEqual(git(shallow, "rev-parse", "--is-shallow-repository"), "true")

    def test_cleanup_excludes_configured_project_prefix(self) -> None:
        original_gitlab_remote = self.mod.gitlab_remote
        original_cleanup_repository_branches = self.mod.cleanup_repository_branches

        def fail_cleanup(*_args, **_kwargs):
            raise AssertionError("excluded project must not enter branch cleanup")

        self.mod.gitlab_remote = lambda _repo, _timeout: self.mod.GitLabRemote(
            "gitlab.example.com",
            "example-org/3rd/growthbook",
        )
        self.mod.cleanup_repository_branches = fail_cleanup
        try:
            report = self.mod.cleanup_merged_branches(
                [self.clean],
                [],
                30,
                dry_run=True,
                excluded_project_prefixes=("example-org/3rd/",),
            )
        finally:
            self.mod.gitlab_remote = original_gitlab_remote
            self.mod.cleanup_repository_branches = original_cleanup_repository_branches

        self.assertEqual(report["counts"]["repositories"], 0)
        self.assertEqual(report["counts"]["excluded_repositories"], 1)
        self.assertEqual(
            report["excluded_repositories"],
            [
                {
                    "path": str(self.clean),
                    "project": "example-org/3rd/growthbook",
                    "reason": "project_prefix",
                    "prefix": "example-org/3rd/",
                }
            ],
        )

    def test_cleanup_verifies_squash_mr_without_deleting_refs(self) -> None:
        branch = "feat-clean"
        feature_sha = self.create_feature_branch(branch)
        report, delete_calls, broker_requests = self.cleanup_feature([self.merged_mr(branch, feature_sha)])
        self.assertEqual(report["deleted_local_branches"], [])
        self.assertEqual(report["deleted_remote_branches"], [])
        self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
        self.assertEqual(delete_calls, [])
        mr_requests = [request for request in broker_requests if request["resource"] == "mr-list"]
        self.assertEqual(len(mr_requests), 1)
        self.assertEqual(mr_requests[0]["query"]["source_branch"], branch)
        self.assertEqual(next(x for x in report["branches"] if x["branch"] == branch)["mr_iid"], 12)

    def test_cleanup_skips_branch_with_open_mr(self) -> None:
        branch = "feat-open"
        feature_sha = self.create_feature_branch(branch)
        merged = self.merged_mr(branch, feature_sha)
        opened = merged | {"iid": 13, "state": "opened"}

        report, delete_calls, _broker_requests = self.cleanup_feature(
            [merged, opened]
        )

        self.assertEqual(report["deleted_local_branches"], [])
        self.assertEqual(report["deleted_remote_branches"], [])
        branch_report = next(
            item for item in report["branches"] if item["branch"] == branch
        )
        self.assertEqual(branch_report["reason"], "open_mr_exists")
        self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
        self.assertEqual(delete_calls, [])

    def test_cleanup_ignores_non_squash_merge(self) -> None:
        branch = "feat-merge-commit"
        feature_sha = self.create_feature_branch(branch)
        merged = self.merged_mr(branch, feature_sha) | {
            "squash": False,
            "squash_commit_sha": None,
        }

        report, delete_calls, _broker_requests = self.cleanup_feature([merged])

        self.assertEqual(report["candidates"], [])
        branch_report = next(
            item for item in report["branches"] if item["branch"] == branch
        )
        self.assertEqual(branch_report["reason"], "no_squash_merged_mr")
        self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
        self.assertEqual(delete_calls, [])

    def test_cleanup_skips_branch_with_post_merge_remote_commit(self) -> None:
        branch = "feat-advanced"
        merged_source_sha = self.create_feature_branch(branch)
        (self.writer / "feature.txt").write_text("advanced\n")
        git(self.writer, "add", "feature.txt")
        git(self.writer, "commit", "-m", "post merge work")
        git(self.writer, "push")
        git(self.clean, "fetch", "origin")

        report, delete_calls, _broker_requests = self.cleanup_feature(
            [self.merged_mr(branch, merged_source_sha)]
        )

        branch_report = next(
            item for item in report["branches"] if item["branch"] == branch
        )
        self.assertEqual(
            branch_report["reason"], "remote_branch_has_post_merge_commits"
        )
        self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
        self.assertEqual(delete_calls, [])

    def test_cleanup_dry_run_reports_without_deleting(self) -> None:
        branch = "feat-dry-run"
        feature_sha = self.create_feature_branch(branch)

        report, delete_calls, _broker_requests = self.cleanup_feature(
            [self.merged_mr(branch, feature_sha)],
            dry_run=True,
        )

        branch_report = next(
            item for item in report["branches"] if item["branch"] == branch
        )
        self.assertFalse(branch_report["eligible"])
        self.assertEqual(branch_report["classification"], "unique_content")
        self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
        self.assertEqual(
            git(self.clean, "rev-parse", f"origin/{branch}"),
            feature_sha,
        )
        self.assertEqual(delete_calls, [])

    def review_args(self, report, *, confirm=False):
        review = self.mod.review_docs.build_review({"repositories": [report]}, {"items": []}, None)
        plan = self.root / "review.json"
        plan.write_text(json.dumps({"review": review}))
        entry = next(e for e in review["entries"] if e["branch"].startswith("feat-"))
        return argparse.Namespace(apply_review=plan, select=[entry["entry_id"]], scope="both",
                                  confirm=confirm, discard_unmerged=False,
                                  timeout_seconds=30, output=self.root / "apply.json")

    def fresh_api(self, _remote, endpoint, _timeout):
        if "merge_requests?" in endpoint:
            return []
        if "/repository/branches/" in endpoint:
            branch = endpoint.rsplit("/", 1)[1]
            return {"protected": False, "default": False,
                    "commit": {"id": git(self.remote, "rev-parse", f"refs/heads/{branch}")}}
        return {"default_branch": "main"}

    def test_review_preview_and_selected_deletion_use_real_git_refs(self) -> None:
        branch = "feat-reviewed"
        self.create_feature_branch(branch)
        git(self.writer, "switch", "main")
        git(self.writer, "merge", "--ff-only", branch)
        git(self.writer, "push", "origin", "main")
        git(self.clean, "fetch", "origin")
        report, _, _ = self.cleanup_feature([], dry_run=True)
        entry = next(e for e in report["branches"] if e["branch"] == branch)
        self.assertEqual(entry["classification"], "redundant")
        args = self.review_args(report)
        remote = self.mod.GitLabRemote("gitlab.example.com", "group/demo")
        with patch.object(self.mod, "gitlab_remote", return_value=remote), \
             patch.object(self.mod, "parse_gitlab_remote", return_value=remote), \
             patch.object(self.mod, "fresh_gitlab_json", side_effect=self.fresh_api), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.mod.apply_review(args), 0)
            self.assertEqual(git(self.clean, "branch", "--list", branch), branch)
            self.assertTrue(git(self.remote, "branch", "--list", branch))
            args.confirm = True
            self.assertEqual(self.mod.apply_review(args), 0)
        self.assertEqual(git(self.clean, "branch", "--list", branch), "")
        self.assertEqual(git(self.remote, "branch", "--list", branch), "")
        self.assertTrue(git(self.remote, "branch", "--list", "main"))
        self.assertEqual(git(self.clean, "branch", "--show-current"), "work")

    def test_unique_content_requires_approval_and_stale_snapshot_is_refused(self) -> None:
        branch = "feat-unique"
        self.create_feature_branch(branch)
        report, _, _ = self.cleanup_feature([], dry_run=True)
        item = next(e for e in report["branches"] if e["branch"] == branch)
        self.assertEqual(item["classification"], "unique_content")
        self.assertEqual(item["evidence"][0]["changed_files"], ["feature.txt"])
        args = self.review_args(report, confirm=True)
        with self.assertRaisesRegex(ValueError, "discard-unmerged"):
            self.mod.apply_review(args)
        args.discard_unmerged = True
        git(self.clean, "update-ref", f"refs/heads/{branch}", self.remote_head)
        remote = self.mod.GitLabRemote("gitlab.example.com", "group/demo")
        with patch.object(self.mod, "gitlab_remote", return_value=remote), \
             patch.object(self.mod, "parse_gitlab_remote", return_value=remote):
            with self.assertRaisesRegex(ValueError, "local_sha changed"):
                self.mod.apply_review(args)
        self.assertTrue(git(self.remote, "branch", "--list", branch))

    def test_remote_delete_lease_rejects_tip_changed_after_preflight(self) -> None:
        branch = "feat-race"
        old = self.create_feature_branch(branch)
        report, _, _ = self.cleanup_feature([], dry_run=True)
        args = self.review_args(report, confirm=True)
        args.scope, args.discard_unmerged = "remote", True
        (self.writer / "feature.txt").write_text("new work\n")
        git(self.writer, "add", "feature.txt")
        git(self.writer, "commit", "-m", "new work after scan")
        new = git(self.writer, "rev-parse", "HEAD")
        original = self.mod.run_git
        def raced(repo, command, timeout):
            if command[0] == "push":
                git(self.writer, "push", "origin", branch)
            return original(repo, command, timeout)
        remote = self.mod.GitLabRemote("gitlab.example.com", "group/demo")
        with patch.object(self.mod, "gitlab_remote", return_value=remote), \
             patch.object(self.mod, "parse_gitlab_remote", return_value=remote), \
             patch.object(self.mod, "fresh_gitlab_json", side_effect=self.fresh_api), \
             patch.object(self.mod, "run_git", side_effect=raced), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.mod.apply_review(args), 1)
        self.assertNotEqual(old, new)
        self.assertEqual(git(self.remote, "rev-parse", f"refs/heads/{branch}"), new)

    def write_sma_index(self, sma_root: Path, *, repo: Path, commit: str, arch_commit: str = "") -> Path:
        sma_root.mkdir(parents=True, exist_ok=True)
        index_path = sma_root / "identifier-index.json"
        payload = {
            "schema": "sma.identifier-index.v1",
            "routes_source": {"repo": "example-org/arch-hub", "commit": arch_commit} if arch_commit else None,
            "sources": [
                {
                    "service": "demo-service",
                    "repo": "example-org/demo/demo-service",
                    "checkout": str(repo),
                    "ref": "origin/HEAD",
                    "commit": commit,
                }
            ],
            "coverage": {"scope": ["demo-service"], "scanned": ["demo-service"], "not_scanned": []},
            "occurrences": [],
        }
        index_path.write_text(json.dumps(payload))
        return index_path

    def test_sma_index_refresh_disabled_by_default(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["state"], "healthy")
        self.assertEqual(report["sma_index_refresh"], {"enabled": False})

    def test_sma_index_refresh_skips_when_indexed_refs_unchanged(self) -> None:
        sma_root = self.root / "sma"
        self.write_sma_index(sma_root, repo=self.clean, commit=self.remote_head)
        marker = self.root / "ran.txt"
        script = self.root / "fake-sma-refresh.mjs"
        script.write_text(f"import fs from 'node:fs'; fs.writeFileSync({str(marker)!r}, 'ran');\n")

        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
            "GTD_SMA_SOURCE_REPO": str(self.root / "missing-sma-source"),
        }
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(marker.exists())
        report = json.loads(self.output.read_text())
        self.assertEqual(report["state"], "healthy")
        self.assertEqual(report["sma_index_refresh"]["status"], "up_to_date")
        self.assertEqual(report["sma_index_refresh"]["changed_repos"], [])

    def test_sma_index_refresh_runs_on_origin_head_change(self) -> None:
        sma_root = self.root / "sma"
        self.write_sma_index(sma_root, repo=self.clean, commit=self.before)
        args_file = self.root / "args.json"
        script = self.root / "fake-sma-refresh.mjs"
        script.write_text(
            "import fs from 'node:fs';\n"
            f"fs.writeFileSync({str(args_file)!r}, JSON.stringify(process.argv.slice(2)));\n"
            "console.log(JSON.stringify({sma_commit: 'abc1234', manifest_services: 1, out: '/tmp/idx.json'}));\n"
        )

        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
            "GTD_SMA_SOURCE_REPO": str(self.root / "missing-sma-source"),
        }
        result = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(args_file.read_text()), ["--no-fetch"])
        report = json.loads(self.output.read_text())
        self.assertEqual(report["state"], "healthy")
        sma = report["sma_index_refresh"]
        self.assertEqual(sma["status"], "refreshed")
        self.assertEqual(sma["changed_repos"], ["demo-service"])
        self.assertEqual(sma["exit_code"], 0)
        self.assertEqual(sma["result"]["sma_commit"], "abc1234")

    def test_sma_index_refresh_failures_are_isolated(self) -> None:
        sma_root = self.root / "sma"
        self.write_sma_index(sma_root, repo=self.clean, commit=self.before)
        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
            "GTD_SMA_SOURCE_REPO": str(self.root / "missing-sma-source"),
        }

        failing_script = self.root / "failing-sma-refresh.mjs"
        failing_script.write_text("console.error('boom'); process.exit(2);\n")
        res_fail = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(failing_script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_fail.returncode, 0)
        report_fail = json.loads(self.output.read_text())
        self.assertEqual(report_fail["state"], "healthy")
        self.assertEqual(report_fail["sma_index_refresh"]["status"], "failed")
        self.assertEqual(report_fail["sma_index_refresh"]["exit_code"], 2)
        self.assertIn("boom", report_fail["sma_index_refresh"]["error"])

        slow_script = self.root / "slow-sma-refresh.mjs"
        slow_script.write_text("setTimeout(() => {}, 10000);\n")
        res_timeout = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(slow_script),
                "--sma-refresh-timeout-seconds",
                "1",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_timeout.returncode, 0)
        report_timeout = json.loads(self.output.read_text())
        self.assertEqual(report_timeout["state"], "healthy")
        self.assertEqual(report_timeout["sma_index_refresh"]["status"], "timeout")

        res_missing = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(self.root / "does-not-exist.mjs"),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_missing.returncode, 0)
        report_missing = json.loads(self.output.read_text())
        self.assertEqual(report_missing["state"], "healthy")
        self.assertEqual(report_missing["sma_index_refresh"]["status"], "skipped_missing_script")

    def test_sma_tool_upgrade_failed_build_remains_stale_until_success(self) -> None:
        sma_root = self.root / "sma"
        self.write_sma_index(sma_root, repo=self.clean, commit=self.remote_head)
        # Create a fake service-meta-agent repo with origin/master at self.remote_head
        sma_source = self.root / "service-meta-agent"
        subprocess.run(["git", "clone", str(self.remote), str(sma_source)], check=True, capture_output=True)
        git(sma_source, "update-ref", "refs/remotes/origin/master", self.remote_head)
        # Advance tool/HEAD to the same SHA, simulating sma-index-refresh updating tool before failing
        tool_dir = sma_root / "tool"
        subprocess.run(["git", "clone", str(self.remote), str(tool_dir)], check=True, capture_output=True)
        git(tool_dir, "checkout", "--detach", self.remote_head)

        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_SMA_SOURCE_REPO": str(sma_source),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
        }
        failing_script = self.root / "fail-after-tool-update.mjs"
        failing_script.write_text("console.error('index build failed'); process.exit(1);\n")

        res_fail = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(failing_script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_fail.returncode, 0)
        report_fail = json.loads(self.output.read_text())
        self.assertEqual(report_fail["sma_index_refresh"]["status"], "failed")
        self.assertEqual(report_fail["sma_index_refresh"]["changed_repos"], ["service-meta-agent"])
        self.assertFalse((sma_root / ".last-refresh-meta.json").exists())

        # Subsequent run must still treat service-meta-agent as stale until a build succeeds
        ok_script = self.root / "ok-sma-refresh.mjs"
        ok_script.write_text(
            f"console.log(JSON.stringify({{sma_commit: {self.remote_head!r}, out: '/tmp/idx.json'}}));\n"
        )
        res_ok = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(ok_script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_ok.returncode, 0)
        report_ok = json.loads(self.output.read_text())
        self.assertEqual(report_ok["sma_index_refresh"]["status"], "refreshed")
        meta = json.loads((sma_root / ".last-refresh-meta.json").read_text())
        self.assertEqual(meta["sma_tool_sha"], self.remote_head)

        # Next run after successful build is now up_to_date
        res_skip = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(ok_script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res_skip.returncode, 0)
        report_skip = json.loads(self.output.read_text())
        self.assertEqual(report_skip["sma_index_refresh"]["status"], "up_to_date")

    def test_sma_timeout_kills_descendant_process_group_without_hanging_pipes(self) -> None:
        sma_root = self.root / "sma"
        self.write_sma_index(sma_root, repo=self.clean, commit=self.before)
        child_pid_file = self.root / "child.pid"
        script = self.root / "spawn-child-sleep.mjs"
        script.write_text(
            "import fs from 'node:fs';\n"
            "import { spawn } from 'node:child_process';\n"
            "const child = spawn(process.execPath, ['-e', \"process.on('SIGTERM', () => {}); setTimeout(() => {}, 30000);\"], { stdio: 'inherit' });\n"
            f"fs.writeFileSync({str(child_pid_file)!r}, String(child.pid));\n"
            "process.on('SIGTERM', () => process.exit(0));\n"
            "setTimeout(() => {}, 30000);\n"
        )
        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
            "GTD_SMA_SOURCE_REPO": str(self.root / "missing-sma-source"),
        }
        started = time.monotonic()
        res = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(script),
                "--sma-refresh-timeout-seconds",
                "1",
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        elapsed = time.monotonic() - started
        self.assertEqual(res.returncode, 0)
        self.assertLess(elapsed, 10.0)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["state"], "healthy")
        self.assertEqual(report["sma_index_refresh"]["status"], "timeout")
        child_pid = int(child_pid_file.read_text().strip())
        with self.assertRaises(ProcessLookupError):
            os.kill(child_pid, 0)

    def test_sma_unresolved_ref_reports_check_incomplete(self) -> None:
        sma_root = self.root / "sma"
        sma_root.mkdir(parents=True, exist_ok=True)
        (sma_root / "identifier-index.json").write_text(
            json.dumps(
                {
                    "schema": "sma.identifier-index.v1",
                    "routes_source": None,
                    "sources": [
                        {
                            "service": "demo-service",
                            "repo": "example-org/demo/demo-service",
                            "checkout": str(self.clean),
                            "ref": "origin/does-not-exist",
                            "commit": self.remote_head,
                        }
                    ],
                    "coverage": {"scope": ["demo-service"], "scanned": ["demo-service"], "not_scanned": []},
                    "occurrences": [],
                }
            )
        )
        script = self.root / "noop.mjs"
        script.write_text("console.log('{}');\n")
        env = {
            **os.environ,
            "GTD_SMA_ROOT": str(sma_root),
            "GTD_ARCH_HUB_ROOT": str(self.root / "missing-arch-hub"),
            "GTD_SMA_SOURCE_REPO": str(self.root / "missing-sma-source"),
        }
        res = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--root",
                str(self.clean),
                "--output",
                str(self.output),
                "--force",
                "--refresh-sma-index",
                "--sma-refresh-script",
                str(script),
            ],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )
        self.assertEqual(res.returncode, 0)
        report = json.loads(self.output.read_text())
        self.assertEqual(report["state"], "healthy")
        sma = report["sma_index_refresh"]
        self.assertEqual(sma["status"], "check_incomplete")
        self.assertEqual(sma["unresolved_refs"], ["demo-service:origin/does-not-exist"])


if __name__ == "__main__":
    unittest.main()
