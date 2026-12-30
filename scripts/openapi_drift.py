#!/usr/bin/env python3
"""Helpers for .github/workflows/openapi-drift.yml.

The workflow runs in two jobs. The ``adopt`` job runs upstream-derived code without a
write token and calls ``stage`` to bundle only the allowlisted output. The ``publish``
job holds the write token and runs no generated code. It calls ``apply`` to validate the
bundle and copy it onto a clean ``main``, and ``branch-state`` / ``closed-digest`` to
decide what it may do to ``bot/openapi-adopt`` and its PR.

Stdlib only, so the publish job needs no ``pip install``.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]

ALLOWED_ROOTS = ("specs/", "src/main/java/markets/alpaca/client/openapi/")
REPORT_NAMES = frozenset(
    {
        "openapi-adopt-report.md",
        "openapi-adopt-status.json",
        "sdk-api-compatibility-report.md",
        "sdk-build-report.md",
    }
)
FLAG_NAMES = ("changed", "adopt_failed", "openapi_breaking", "sdk_breaking", "sdk_build_failed")
FLAG_VALUE = re.compile(r"^[A-Za-z0-9_-]{0,32}$")
SHA = re.compile(r"^[0-9a-f]{40}$")

MAX_FILES = 5000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_REPORT_BYTES = 4 * 1024 * 1024

BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"
# GitHub commits web edits, rebases and "Update branch" merges as this committer.
GITHUB_COMMITTER_EMAIL = "noreply@github.com"
DIGEST_MARKER = re.compile(r"<!-- openapi-adopt-tree:([0-9a-f]{64}) -->")


class BundleError(ValueError):
    """The bundle is not safe to apply."""


# --- paths and digest -------------------------------------------------------------


def validate_path(path: object) -> str:
    """Return ``path`` if it is a normalized, relative, allowlisted POSIX path."""
    if not isinstance(path, str) or not path:
        raise BundleError(f"invalid path: {path!r}")
    if "\\" in path or "\0" in path or path.startswith("/"):
        raise BundleError(f"invalid path: {path!r}")
    parts = PurePosixPath(path).parts
    if any(part in ("", ".", "..") or part.lower() == ".git" for part in parts):
        raise BundleError(f"invalid path: {path!r}")
    if str(PurePosixPath(*parts)) != path:
        raise BundleError(f"path is not normalized: {path!r}")
    if not path.startswith(ALLOWED_ROOTS):
        raise BundleError(f"path outside the allowlist: {path!r}")
    return path


def tree_digest(files: dict[str, str], deletions: list[str]) -> str:
    """Digest of the staged change: file paths + content hashes, and deletions.

    The base commit is deliberately excluded, so the same upstream change still matches
    after unrelated commits land on main.
    """
    lines = [f"F {path} {files[path]}" for path in sorted(files)]
    lines += [f"D {path}" for path in sorted(deletions)]
    return hashlib.sha256(("\n".join(lines) + "\n").encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# --- stage (adopt job) ------------------------------------------------------------


def _git(*args: str, cwd: Path = ROOT) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


def working_tree_changes(repo: Path) -> tuple[list[str], list[str]]:
    """Changed/added and deleted allowlisted paths relative to HEAD (content, not stat)."""
    roots = [root.rstrip("/") for root in ALLOWED_ROOTS]
    fields = _git("diff", "--no-renames", "--name-status", "-z", "HEAD", "--", *roots, cwd=repo)
    tokens = [token for token in fields.split("\0") if token]
    changed: set[str] = set()
    deleted: set[str] = set()
    for status, path in zip(tokens[::2], tokens[1::2]):
        (deleted if status == "D" else changed).add(path)
    untracked = _git("ls-files", "-z", "--others", "--exclude-standard", "--", *roots, cwd=repo)
    changed.update(token for token in untracked.split("\0") if token)
    return sorted(changed), sorted(deleted)


def stage(repo: Path, out: Path, flags: dict[str, str], reports: list[Path]) -> dict:
    if out.exists():
        shutil.rmtree(out)
    (out / "files").mkdir(parents=True)
    changed, deleted = working_tree_changes(repo)
    files: dict[str, str] = {}
    for path in changed:
        validate_path(path)
        source = repo / path
        if source.is_symlink() or not source.is_file():
            raise BundleError(f"not a regular file: {path}")
        destination = out / "files" / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        files[path] = _sha256_file(destination)
    for path in deleted:
        validate_path(path)
    report_dir = out / "reports"
    report_dir.mkdir()
    for report in reports:
        if report.name not in REPORT_NAMES:
            raise BundleError(f"unexpected report name: {report.name}")
        if report.is_file():
            shutil.copyfile(report, report_dir / report.name)
    manifest = {
        "version": 1,
        "base_sha": _git("rev-parse", "HEAD", cwd=repo).strip(),
        "flags": {name: flags.get(name, "") for name in FLAG_NAMES},
        "files": [{"path": path, "sha256": files[path]} for path in sorted(files)],
        "deletions": deleted,
        "digest": tree_digest(files, deleted),
    }
    _check_flags(manifest["flags"])
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


# --- verify + apply (publish job) -------------------------------------------------


def _check_flags(flags: object) -> dict[str, str]:
    if not isinstance(flags, dict) or set(flags) != set(FLAG_NAMES):
        raise BundleError("manifest flags do not match the expected names")
    for name, value in flags.items():
        if not isinstance(value, str) or not FLAG_VALUE.match(value):
            raise BundleError(f"invalid flag value for {name}: {value!r}")
    return flags


def verify_bundle(bundle: Path, expected_base: str) -> dict:
    """Validate a downloaded bundle; return its manifest. Raises BundleError."""
    manifest_path = bundle / "manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise BundleError("manifest.json is missing")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"manifest.json is not valid JSON: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise BundleError("unsupported manifest version")
    base = manifest.get("base_sha")
    if not isinstance(base, str) or not SHA.match(base):
        raise BundleError(f"invalid base_sha: {base!r}")
    if base != expected_base:
        raise BundleError(
            f"main moved since adopt ran (bundle base {base}, main {expected_base}); "
            "the next run will adopt against the new main"
        )
    _check_flags(manifest.get("flags"))

    entries = manifest.get("files")
    deletions = manifest.get("deletions")
    if not isinstance(entries, list) or not isinstance(deletions, list):
        raise BundleError("manifest files/deletions must be lists")
    if len(entries) + len(deletions) > MAX_FILES:
        raise BundleError(f"bundle lists more than {MAX_FILES} paths")
    files: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"path", "sha256"}:
            raise BundleError(f"invalid file entry: {entry!r}")
        path = validate_path(entry["path"])
        if path in files or not re.fullmatch(r"[0-9a-f]{64}", str(entry["sha256"])):
            raise BundleError(f"duplicate path or invalid sha256: {path}")
        files[path] = entry["sha256"]
    for path in deletions:
        validate_path(path)
    if len(set(deletions)) != len(deletions) or set(deletions) & set(files):
        raise BundleError("deletions are duplicated or overlap staged files")

    # Every entry on disk must be expected; this also catches files the upload dropped.
    seen: set[str] = set()
    total = 0
    for directory, dirnames, filenames in os.walk(bundle):
        for name in dirnames + filenames:
            full = Path(directory) / name
            mode = full.lstat().st_mode
            relative = full.relative_to(bundle).as_posix()
            if stat.S_ISDIR(mode):
                continue
            if not stat.S_ISREG(mode):
                raise BundleError(f"not a regular file: {relative}")
            size = full.stat().st_size
            if relative == "manifest.json":
                continue
            if relative.startswith("reports/"):
                if relative.removeprefix("reports/") not in REPORT_NAMES:
                    raise BundleError(f"unexpected report: {relative}")
                if size > MAX_REPORT_BYTES:
                    raise BundleError(f"report too large: {relative}")
                continue
            path = relative.removeprefix("files/")
            if not relative.startswith("files/") or path not in files:
                raise BundleError(f"unexpected bundle entry: {relative}")
            if size > MAX_FILE_BYTES:
                raise BundleError(f"file too large: {path}")
            total += size
            if total > MAX_TOTAL_BYTES:
                raise BundleError("bundle exceeds the total size cap")
            if _sha256_file(full) != files[path]:
                raise BundleError(f"sha256 mismatch: {path}")
            seen.add(path)
    missing = sorted(set(files) - seen)
    if missing:
        raise BundleError(f"bundle is missing staged files: {missing[:5]}")
    if tree_digest(files, deletions) != manifest.get("digest"):
        raise BundleError("tree digest mismatch")
    return manifest


def apply_bundle(bundle: Path, repo: Path, manifest: dict) -> None:
    """Copy a verified bundle onto ``repo`` (a clean checkout of the base commit)."""
    repo_root = repo.resolve()

    def target(path: str) -> Path:
        destination = repo / path
        parent = destination.parent.resolve()
        if parent != repo_root and repo_root not in parent.parents:
            raise BundleError(f"path escapes the repository: {path}")
        if destination.is_symlink():
            raise BundleError(f"refusing to write through a symlink: {path}")
        return destination

    for path in manifest["deletions"]:
        destination = target(path)
        if not destination.is_file():
            raise BundleError(f"deletion target does not exist on main: {path}")
        destination.unlink()
    for entry in manifest["files"]:
        destination = repo / entry["path"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bundle / "files" / entry["path"], target(entry["path"]))


# --- branch and PR state (publish job) --------------------------------------------


@dataclass(frozen=True)
class Commit:
    sha: str
    parents: tuple[str, ...]
    author_email: str
    committer_email: str
    # Merge whose extra parents are already on main and which resolves nothing itself.
    clean_merge_from_main: bool = False


def human_commits(commits: list[Commit]) -> list[Commit]:
    """Commits on the bot branch that a maintainer made and a reset would destroy."""
    humans = []
    for commit in commits:
        if len(commit.parents) > 1 and commit.clean_merge_from_main:
            continue  # GitHub "Update branch": only brings in main.
        if commit.author_email == BOT_EMAIL and commit.committer_email in (
            BOT_EMAIL,
            GITHUB_COMMITTER_EMAIL,
        ):
            continue
        humans.append(commit)
    return humans


def branch_commits(main_ref: str, branch_sha: str, repo: Path = ROOT) -> list[Commit]:
    """Commits reachable from ``branch_sha`` but not ``main_ref``; needs full history."""
    log = _git("log", "--format=%H%x1f%P%x1f%ae%x1f%ce", f"{main_ref}..{branch_sha}", cwd=repo)
    commits = []
    for line in log.splitlines():
        sha, parents, author, committer = line.split("\x1f")
        parent_list = tuple(parents.split())
        clean = False
        if len(parent_list) > 1:
            on_main = all(
                subprocess.run(
                    ["git", "merge-base", "--is-ancestor", parent, main_ref], cwd=repo
                ).returncode
                == 0
                for parent in parent_list[1:]
            )
            resolved = _git("diff-tree", "--cc", "--no-commit-id", "--name-only", "-r", sha, cwd=repo)
            clean = on_main and not resolved.strip()
        commits.append(Commit(sha, parent_list, author.lower(), committer.lower(), clean))
    return commits


def is_closed_pr_head(sha: str, prs: list[dict]) -> bool:
    """True when ``sha`` is the head of a closed or merged bot PR (safe to reuse).

    Not when an open PR also points at ``sha``: a maintainer may have closed a PR and
    reopened the work as a new one, so its commits still need protecting.
    """
    if any(pr.get("state") == "OPEN" and pr.get("headRefOid") == sha for pr in prs):
        return False
    return any(pr.get("state") != "OPEN" and pr.get("headRefOid") == sha for pr in prs)


def last_closed_digest(prs: list[dict]) -> str | None:
    """Digest marker of the most recently closed, unmerged bot PR."""
    closed = [pr for pr in prs if pr.get("state") == "CLOSED" and pr.get("closedAt")]
    if not closed:
        return None
    latest = max(closed, key=lambda pr: pr["closedAt"])
    # The workflow writes its marker last; earlier ones may come from embedded reports.
    markers = DIGEST_MARKER.findall(latest.get("body") or "")
    return markers[-1] if markers else None


# --- CLI --------------------------------------------------------------------------


def write_outputs(path: Path | None, values: dict[str, str]) -> None:
    for name, value in values.items():
        if "\n" in value or "\r" in value:
            raise ValueError(f"output {name} contains a newline")
        print(f"{name}={value}")
    if path:
        with path.open("a", encoding="utf-8") as handle:
            handle.writelines(f"{name}={value}\n" for name, value in values.items())


def _load_prs(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit(f"{path} must hold a JSON list of PRs")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)

    stage_cmd = commands.add_parser("stage", help="bundle allowlisted adopt output")
    stage_cmd.add_argument("--out", type=Path, required=True)
    stage_cmd.add_argument("--flag", action="append", default=[], metavar="NAME=VALUE")
    stage_cmd.add_argument("--report", action="append", type=Path, default=[])
    stage_cmd.add_argument("--github-output", type=Path)

    apply_cmd = commands.add_parser("apply", help="verify a bundle and apply it to this checkout")
    apply_cmd.add_argument("--bundle", type=Path, required=True)
    apply_cmd.add_argument("--github-output", type=Path)

    branch_cmd = commands.add_parser("branch-state", help="find maintainer commits on the bot branch")
    branch_cmd.add_argument("--main-ref", required=True)
    branch_cmd.add_argument("--branch-sha", default="")
    branch_cmd.add_argument("--prs", type=Path, required=True)
    branch_cmd.add_argument("--github-output", type=Path)

    digest_cmd = commands.add_parser("closed-digest", help="digest of the last closed bot PR")
    digest_cmd.add_argument("--prs", type=Path, required=True)
    digest_cmd.add_argument("--github-output", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "stage":
            flags = dict(item.split("=", 1) for item in args.flag)
            manifest = stage(ROOT, args.out, flags, args.report)
            print(
                f"Staged {len(manifest['files'])} files and {len(manifest['deletions'])} deletions"
            )
            write_outputs(args.github_output, {"staged": "true", "digest": manifest["digest"]})
        elif args.command == "apply":
            head = _git("rev-parse", "HEAD").strip()
            manifest = verify_bundle(args.bundle, head)
            apply_bundle(args.bundle, ROOT, manifest)
            write_outputs(args.github_output, {"digest": manifest["digest"], **manifest["flags"]})
        elif args.command == "branch-state":
            humans: list[Commit] = []
            reusable = False
            if args.branch_sha:
                reusable = is_closed_pr_head(args.branch_sha, _load_prs(args.prs))
                if not reusable:
                    humans = human_commits(branch_commits(args.main_ref, args.branch_sha))
            for commit in humans:
                print(f"maintainer commit {commit.sha} by {commit.author_email}")
            write_outputs(
                args.github_output,
                {
                    "reusable": str(reusable).lower(),
                    "human_commits": str(bool(humans)).lower(),
                },
            )
        else:
            write_outputs(
                args.github_output, {"previous_digest": last_closed_digest(_load_prs(args.prs)) or ""}
            )
    except BundleError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
