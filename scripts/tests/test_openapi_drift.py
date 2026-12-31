#!/usr/bin/env python3
"""Tests for scripts/openapi_drift.py (bundle staging/validation and branch state)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts import openapi_drift as drift
from scripts.openapi_drift import BOT_EMAIL, BundleError, Commit

SPEC = "specs/trading/openapi.yaml"
JAVA = "src/main/java/markets/alpaca/client/openapi/trading/Foo.java"
HUMAN = "maintainer@example.com"


def _git(repo: Path, *args: str, email: str = BOT_EMAIL) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": email,
    }
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=repo,
        env=env,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write(repo: Path, path: str, text: str) -> None:
    target = repo / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def _repo(tmp: str) -> Path:
    repo = Path(tmp) / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo, SPEC, "old\n")
    _write(repo, JAVA, "class Foo {}\n")
    _write(repo, "README.md", "readme\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    return repo


FLAGS = {
    "changed": "true",
    "adopt_failed": "false",
    "openapi_breaking": "false",
    "sdk_breaking": "false",
    "sdk_build_failed": "false",
}


class ValidatePathTests(unittest.TestCase):
    def test_accepts_allowlisted_paths(self):
        self.assertEqual(drift.validate_path(SPEC), SPEC)
        self.assertEqual(drift.validate_path(JAVA), JAVA)

    def test_rejects_unsafe_or_foreign_paths(self):
        for path in [
            "",
            "/specs/trading/openapi.yaml",
            "specs/../build.gradle",
            "specs/./a.yaml",
            "specs//a.yaml",
            "specs\\a.yaml",
            "specs/.git/config",
            "src/main/java/markets/alpaca/client/Other.java",
            ".github/workflows/build.yml",
            "specsX/a.yaml",
            None,
        ]:
            with self.subTest(path=path), self.assertRaises(BundleError):
                drift.validate_path(path)


class DigestTests(unittest.TestCase):
    def test_digest_ignores_order_and_tracks_content_and_deletions(self):
        base = drift.tree_digest({SPEC: "a" * 64, JAVA: "b" * 64}, [])
        self.assertEqual(base, drift.tree_digest({JAVA: "b" * 64, SPEC: "a" * 64}, []))
        self.assertNotEqual(base, drift.tree_digest({SPEC: "c" * 64, JAVA: "b" * 64}, []))
        self.assertNotEqual(base, drift.tree_digest({SPEC: "a" * 64}, [JAVA]))

    def test_last_closed_digest_uses_latest_unmerged_pr(self):
        marker = "<!-- openapi-adopt-tree:{} -->"
        prs = [
            {"state": "CLOSED", "closedAt": "2026-01-05T00:00:00Z", "body": marker.format("1" * 64)},
            {"state": "CLOSED", "closedAt": "2026-02-05T00:00:00Z", "body": marker.format("2" * 64)},
            {"state": "MERGED", "closedAt": "2026-03-05T00:00:00Z", "body": marker.format("3" * 64)},
            {"state": "OPEN", "closedAt": None, "body": marker.format("4" * 64)},
        ]
        self.assertEqual(drift.last_closed_digest(prs), "2" * 64)
        self.assertIsNone(drift.last_closed_digest([{"state": "MERGED", "closedAt": "x"}]))

    def test_last_closed_digest_ignores_markers_from_embedded_reports(self):
        body = f"report <!-- openapi-adopt-tree:{'9' * 64} -->\n\n<!-- openapi-adopt-tree:{'1' * 64} -->"
        prs = [{"state": "CLOSED", "closedAt": "2026", "body": body}]
        self.assertEqual(drift.last_closed_digest(prs), "1" * 64)

    def test_auto_closed_marker_never_matches(self):
        prs = [{"state": "CLOSED", "closedAt": "2026", "body": "<!-- openapi-adopt-tree:auto-closed -->"}]
        self.assertIsNone(drift.last_closed_digest(prs))


class BundleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = _repo(self._tmp.name)
        self.bundle = Path(self._tmp.name) / "bundle"
        self.base = _git(self.repo, "rev-parse", "HEAD")

    def _stage(self) -> dict:
        _write(self.repo, SPEC, "new\n")
        _write(self.repo, "specs/data/openapi.yaml", "added\n")
        (self.repo / JAVA).unlink()
        _write(self.repo, "README.md", "outside the allowlist\n")
        report = Path(self._tmp.name) / "sdk-build-report.md"
        report.write_text("ok\n", encoding="utf-8")
        return drift.stage(self.repo, self.bundle, FLAGS, [report])

    def test_stage_captures_only_allowlisted_changes(self):
        manifest = self._stage()
        self.assertEqual(manifest["base_sha"], self.base)
        self.assertEqual(
            [entry["path"] for entry in manifest["files"]],
            ["specs/data/openapi.yaml", SPEC],
        )
        self.assertEqual(manifest["deletions"], [JAVA])
        self.assertTrue((self.bundle / "reports" / "sdk-build-report.md").is_file())

    def test_stage_ignores_rewritten_but_unchanged_files(self):
        _write(self.repo, SPEC, "old\n")
        manifest = drift.stage(self.repo, self.bundle, FLAGS, [])
        self.assertEqual(manifest["files"], [])

    def test_verify_and_apply_round_trip(self):
        manifest = self._stage()
        _git(self.repo, "checkout", "-q", "--", ".")
        _git(self.repo, "clean", "-qfd")
        verified = drift.verify_bundle(self.bundle, self.base)
        drift.apply_bundle(self.bundle, self.repo, verified)
        self.assertEqual((self.repo / SPEC).read_text(encoding="utf-8"), "new\n")
        self.assertFalse((self.repo / JAVA).exists())
        self.assertEqual((self.repo / "README.md").read_text(encoding="utf-8"), "readme\n")
        self.assertEqual(verified["digest"], manifest["digest"])

    def _rewrite_manifest(self, **changes) -> None:
        path = self.bundle / "manifest.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest.update(changes)
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def assertRejected(self, message: str) -> None:
        with self.assertRaisesRegex(BundleError, message):
            drift.verify_bundle(self.bundle, self.base)

    def test_rejects_moved_main(self):
        self._stage()
        with self.assertRaisesRegex(BundleError, "main moved"):
            drift.verify_bundle(self.bundle, "f" * 40)

    def test_rejects_tampered_content(self):
        self._stage()
        (self.bundle / "files" / SPEC).write_text("tampered\n", encoding="utf-8")
        self.assertRejected("sha256 mismatch")

    def test_rejects_dropped_file(self):
        self._stage()
        (self.bundle / "files" / SPEC).unlink()
        self.assertRejected("missing staged files")

    def test_rejects_unlisted_file(self):
        self._stage()
        _write(self.bundle, "files/build.gradle", "evil\n")
        self.assertRejected("unexpected bundle entry")

    def test_rejects_unknown_report(self):
        self._stage()
        _write(self.bundle, "reports/run.sh", "evil\n")
        self.assertRejected("unexpected report")

    def test_rejects_symlink(self):
        self._stage()
        target = self.bundle / "files" / SPEC
        target.unlink()
        target.symlink_to("/etc/passwd")
        self.assertRejected("not a regular file")

    def test_rejects_traversal_in_manifest(self):
        self._stage()
        self._rewrite_manifest(deletions=["specs/../build.gradle"])
        self.assertRejected("invalid path")

    def test_rejects_digest_mismatch(self):
        self._stage()
        self._rewrite_manifest(digest="0" * 64)
        self.assertRejected("digest mismatch")

    def test_rejects_flag_injection(self):
        self._stage()
        self._rewrite_manifest(flags={**FLAGS, "changed": "true\nbreaking=false"})
        self.assertRejected("invalid flag value")

    def test_rejects_oversized_file(self):
        self._stage()
        original = drift.MAX_FILE_BYTES
        drift.MAX_FILE_BYTES = 2
        self.addCleanup(setattr, drift, "MAX_FILE_BYTES", original)
        self.assertRejected("file too large")


class HumanCommitTests(unittest.TestCase):
    def test_classification(self):
        bot = Commit("a", ("p",), BOT_EMAIL, BOT_EMAIL)
        rebased = Commit("b", ("p",), BOT_EMAIL, drift.GITHUB_COMMITTER_EMAIL)
        web_edit = Commit("c", ("p",), HUMAN, drift.GITHUB_COMMITTER_EMAIL)
        update_branch = Commit("d", ("p", "m"), HUMAN, drift.GITHUB_COMMITTER_EMAIL, True)
        resolved_merge = Commit("e", ("p", "m"), HUMAN, drift.GITHUB_COMMITTER_EMAIL, False)
        self.assertEqual(
            drift.human_commits([bot, rebased, web_edit, update_branch, resolved_merge]),
            [web_edit, resolved_merge],
        )

    def test_closed_pr_head_is_reusable(self):
        prs = [{"state": "CLOSED", "headRefOid": "abc"}, {"state": "OPEN", "headRefOid": "def"}]
        self.assertTrue(drift.is_closed_pr_head("abc", prs))
        self.assertFalse(drift.is_closed_pr_head("def", prs))

    def test_closed_pr_head_is_not_reusable_while_an_open_pr_uses_it(self):
        # A maintainer closed #1 and reopened the work as #2 from the same head.
        prs = [{"state": "CLOSED", "headRefOid": "abc"}, {"state": "OPEN", "headRefOid": "abc"}]
        self.assertFalse(drift.is_closed_pr_head("abc", prs))

    def test_branch_commits_against_real_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _repo(tmp)
            _git(repo, "checkout", "-q", "-b", "bot")
            _write(repo, SPEC, "adopted\n")
            _git(repo, "commit", "-qam", "adopt")
            _git(repo, "checkout", "-q", "main")
            _write(repo, "README.md", "main moved\n")
            _git(repo, "commit", "-qam", "main", email=HUMAN)
            _git(repo, "checkout", "-q", "bot")
            # "Update branch": a clean merge of main into the bot branch.
            _git(repo, "merge", "-q", "--no-edit", "main", email=HUMAN)
            commits = drift.branch_commits("main", "bot", repo)
            self.assertEqual(len(commits), 2)
            self.assertEqual(drift.human_commits(commits), [])

            _write(repo, SPEC, "maintainer fix\n")
            _git(repo, "commit", "-qam", "fix", email=HUMAN)
            humans = drift.human_commits(drift.branch_commits("main", "bot", repo))
            self.assertEqual([commit.author_email for commit in humans], [HUMAN])


class CliTests(unittest.TestCase):
    def test_closed_digest_writes_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            prs = Path(tmp) / "prs.json"
            prs.write_text(
                json.dumps(
                    [{"state": "CLOSED", "closedAt": "2026", "body": f"<!-- openapi-adopt-tree:{'a' * 64} -->"}]
                ),
                encoding="utf-8",
            )
            output = Path(tmp) / "out"
            self.assertEqual(
                drift.main(["closed-digest", "--prs", str(prs), "--github-output", str(output)]), 0
            )
            self.assertEqual(output.read_text(encoding="utf-8"), f"previous_digest={'a' * 64}\n")

    def test_write_outputs_rejects_newlines(self):
        with self.assertRaises(ValueError):
            drift.write_outputs(None, {"digest": "a\nb=c"})


if __name__ == "__main__":
    unittest.main()
