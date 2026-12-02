"""Read-only deterministic repository checkout snapshot for investigation provenance."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def _git(repo: Path, *args: str, strip: bool = True) -> str | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout.strip() if strip else proc.stdout.rstrip("\r\n")


def snapshot(repo: Path) -> dict:
    resolved = repo.resolve()
    top = _git(resolved, "rev-parse", "--show-toplevel")
    if not top:
        return {
            "is_git_repo": False,
            "path": str(resolved),
            "note": "Not inside a Git worktree; resolve app version from package/build manifests.",
        }

    top_path = Path(top)
    branch = _git(top_path, "rev-parse", "--abbrev-ref", "HEAD") or "DETACHED"
    commit = _git(top_path, "rev-parse", "HEAD") or ""
    short_commit = _git(top_path, "rev-parse", "--short", "HEAD") or ""
    status_raw = _git(top_path, "status", "--porcelain", strip=False)
    status_error: str | None = None
    if status_raw is None:
        dirty_paths: list[str] = []
        is_dirty: bool | None = None
        status_error = "git status --porcelain failed; working-tree cleanliness is unknown."
    else:
        dirty_paths = [line[3:] for line in status_raw.splitlines() if len(line) >= 4]
        is_dirty = bool(dirty_paths)
    recent_raw = _git(top_path, "log", "-n", "5", "--oneline") or ""
    recent_commits = [line for line in recent_raw.splitlines() if line.strip()]

    result = {
        "is_git_repo": True,
        "repo_root": str(top_path),
        "branch": branch,
        "commit": commit,
        "short_commit": short_commit,
        "is_dirty": is_dirty,
        "dirty_paths": dirty_paths,
        "recent_commits": recent_commits,
    }
    if status_error is not None:
        result["status_error"] = status_error
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", default=".", help="Repository directory to inspect.")
    args = parser.parse_args()
    print(json.dumps(snapshot(Path(args.path)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
