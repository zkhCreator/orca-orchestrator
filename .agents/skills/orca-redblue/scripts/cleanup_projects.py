#!/usr/bin/env python3
"""Preview and clean run-owned project registrations through the local Orca CLI.

Inputs are confirmed run roots and, optionally, repo IDs recorded at creation.
Outputs are the matching registration IDs and their observed cleanup state.
Use Orca's guarded removal and reversible hiding to preserve workspace data.
"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys
from tempfile import gettempdir


WORKSPACE_PROTECTION = (
    "Removing it detaches those terminals from Orca and deletes the saved workspace details."
)


def orca(*args, allow_workspace_protection=False):
    command = ["orca", *args, "--environment", "local", "--json"]
    operation = " ".join(args[:2])
    try:
        proc = subprocess.run(command, capture_output=True, text=True, timeout=20)
        reply = json.loads(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as failure:
        raise RuntimeError(f"orca {operation}: no usable JSON response") from failure
    if proc.returncode == 0 and reply.get("ok") is True:
        return reply["result"]
    message = (reply.get("error") or {}).get("message", "")
    if allow_workspace_protection and WORKSPACE_PROTECTION in message:
        return None
    raise RuntimeError(f"orca {operation}: operation failed")


def run_root(value):
    path = Path(value)
    if not path.is_absolute():
        raise argparse.ArgumentTypeError("use the run's absolute root path")
    root = path.resolve()
    broad_roots = {
        Path("/"), Path.home().resolve(), Path("/tmp").resolve(), Path(gettempdir()).resolve()
    }
    if root in broad_roots:
        raise argparse.ArgumentTypeError("select the specific run root")
    return root


def find_candidates(repos, setups, projects, roots, created_repo_ids):
    setups_by_repo = defaultdict(list)
    for setup in setups:
        setups_by_repo[setup["repoId"]].append(setup)
    setup_counts = Counter(row["projectId"] for row in setups)
    sources = {row["id"]: row["sourceRepoIds"] for row in projects}
    candidates = []
    for repo in repos:
        repo_id = repo["id"]
        if repo.get("executionHostId", "local") != "local":
            continue
        repo_setups = setups_by_repo[repo_id]
        if len(repo_setups) != 1:
            continue
        setup = repo_setups[0]
        if setup["hostId"] != "local" or setup_counts[setup["projectId"]] != 1:
            continue
        if sources.get(setup["projectId"]) != [repo_id]:
            continue
        kind = repo["kind"]
        if kind not in ("folder", "git") or kind != setup.get("kind"):
            continue
        if created_repo_ids:
            if repo_id not in created_repo_ids:
                continue
        elif kind != "folder" or setup["setupMethod"] != "legacy-repo":
            continue
        path = Path(repo["path"])
        if not path.is_absolute() or setup["path"] != repo["path"]:
            continue
        path = path.resolve()
        if not any(path == root or root in path.parents for root in roots):
            continue
        candidates.append({
            "repo_id": repo_id,
            "setup_id": setup["id"],
            "path": repo["path"],
            "kind": kind,
            "status": "already_hidden" if repo.get("hiddenAt") else "eligible",
        })
    return sorted(candidates, key=lambda candidate: candidate["path"])


def apply_cleanup(candidates):
    error = None
    for candidate in candidates:
        try:
            hide = candidate["kind"] == "git"
            if not hide:
                hide = orca(
                    "project", "setup-delete", "--host", "local", "--setup", candidate["setup_id"],
                    allow_workspace_protection=True,
                ) is None
            if hide and candidate["status"] != "already_hidden":
                orca("repo", "hide", "--host", "local", "--repo", f"id:{candidate['repo_id']}")
        except RuntimeError as failure:
            error = str(failure)
            break

    repos = orca("repo", "list")["repos"]
    setups = orca("project", "setups")["setups"]
    local_repos = {row["id"]: row for row in repos if row.get("executionHostId", "local") == "local"}
    local_setup_ids = {row["id"] for row in setups if row["hostId"] == "local"}
    for candidate in candidates:
        repo = local_repos.get(candidate["repo_id"])
        if repo is None and candidate["setup_id"] not in local_setup_ids:
            candidate["status"] = "removed"
        elif repo and repo.get("hiddenAt"):
            if candidate["status"] != "already_hidden":
                candidate["status"] = "hidden"
        else:
            candidate["status"] = "pending"
    return error


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=run_root, action="append", required=True)
    parser.add_argument("--created-repo-id", action="append", default=[])
    parser.add_argument("--apply", action="store_true", help="clean up the selected registrations")
    args = parser.parse_args()

    try:
        candidates = find_candidates(
            orca("repo", "list")["repos"],
            orca("project", "setups")["setups"],
            orca("project", "list")["projects"],
            args.run_root,
            set(args.created_repo_id),
        )
        error = apply_cleanup(candidates) if args.apply else None
    except (RuntimeError, KeyError, OSError) as failure:
        print(f"Could not verify the Orca catalog ({type(failure).__name__})", file=sys.stderr)
        return 1

    counts = Counter(candidate["status"] for candidate in candidates)
    print(json.dumps({"counts": counts, "projects": candidates, "error": error}, indent=2))
    return 1 if error or counts["pending"] else 0


if __name__ == "__main__":
    sys.exit(main())
