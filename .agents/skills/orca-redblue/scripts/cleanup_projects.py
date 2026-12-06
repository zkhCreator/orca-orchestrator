#!/usr/bin/env python3
"""Preview and clean run-owned Orca registrations, terminals, and stale probe processes.

Purpose: Safely inspect, close, hide, or force-deregister temporary per-round Orca
  projects, leftover review/probe terminals, and orphaned probe processes.
Responsibilities:
  - Auto-discover temporary round/probe roots from local Orca folder setups and terminals,
    or operate on explicit `--run-root` / `--created-repo-id` scopes.
  - Close matched Orca terminals (`--close-terminals`) before deregistering setups.
  - Detect and optionally terminate (`SIGTERM`) stale processes still referencing specific
    matched round/probe paths (`--check-processes` / `--stop-stale-processes`).
  - Remove temporary plain-folder setups (`orca project setup-delete`, optionally `--force`
    with a disk-preservation canary check) and hide protected/Git round entries.
Inputs/Outputs: CLI options (`--run-root`, `--discover-temp-rounds`, `--rounds-only`,
  `--close-terminals`, `--check-processes`, `--stop-stale-processes`, `--force`,
  `--purge-rounds`, `--apply`) outputting structured JSON summary counts and records.
Boundaries: Never deletes files or directories on disk, never force-deletes Git repos,
  and excludes `$HOME` paths, durable Git repos, and non-round worktrees under shared roots.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from tempfile import gettempdir
import time
from typing import Optional


WORKSPACE_PROTECTION = (
    "Removing it detaches those terminals from Orca and deletes the saved workspace details."
)

ROUND_SEGMENT_RE = re.compile(
    r"^(?:"
    r"(?:plan|code)-r\d+(?:-[a-z0-9-]+)?"
    r"|native-test\d*(?:-[a-z0-9-]+)?"
    r"|native-sol-preflight(?:-[a-z0-9-]+)?"
    r"|(?:official-)?canary(?:-[a-z0-9-]+)?"
    r"|scoped-exec(?:-[a-z0-9-]+)?"
    r"|(?:agy-)?probe\d*(?:-[a-z0-9-]+)?"
    r"|terminal-only(?:-[a-z0-9-]+)?"
    r")$"
)


def orca(*args: str, allow_workspace_protection: bool = False):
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


def temp_base_roots() -> set[Path]:
    return {Path("/tmp").resolve(), Path(gettempdir()).resolve()}


def is_under_home(resolved_path: Path) -> bool:
    home = Path.home().resolve()
    return resolved_path == home or home in resolved_path.parents


def extract_terminal_path(terminal: dict) -> Optional[str]:
    worktree_path = terminal.get("worktreePath")
    if isinstance(worktree_path, str) and worktree_path.startswith("/"):
        return worktree_path
    worktree_id = terminal.get("worktreeId")
    if isinstance(worktree_id, str) and "::" in worktree_id:
        candidate = worktree_id.split("::", 1)[1]
        if candidate.startswith("/"):
            return candidate
    return None


def is_round_subdir(resolved_path: Path, root: Path) -> bool:
    if root not in resolved_path.parents:
        return False
    rel = resolved_path.relative_to(root)
    return len(rel.parts) >= 1 and bool(ROUND_SEGMENT_RE.match(rel.parts[0]))


def matches_root_scope(
    resolved_path: Path,
    roots: list[Path],
    discovered_roots: set[Path],
    rounds_only: bool,
) -> bool:
    for root in roots:
        if rounds_only or root in discovered_roots:
            if resolved_path != root and is_round_subdir(resolved_path, root):
                return True
        elif resolved_path == root or root in resolved_path.parents:
            return True
    return False


def run_root(value: str) -> Path:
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


def discover_temp_roots(
    repos: list[dict],
    setups: list[dict],
    terminals: list[dict],
    temp_bases: Optional[set[Path]] = None,
) -> list[Path]:
    bases = temp_bases if temp_bases is not None else temp_base_roots()
    raw_paths: list[str] = []
    for repo in repos:
        if repo.get("kind") == "folder" and repo.get("executionHostId", "local") == "local":
            path_val = repo.get("path")
            if isinstance(path_val, str) and path_val.startswith("/"):
                raw_paths.append(path_val)
    for setup in setups:
        if setup.get("kind") == "folder" and setup.get("hostId") == "local":
            path_val = setup.get("path")
            if isinstance(path_val, str) and path_val.startswith("/"):
                raw_paths.append(path_val)
    for terminal in terminals:
        if terminal.get("executionHostId", "local") == "local":
            path_val = extract_terminal_path(terminal)
            if path_val:
                raw_paths.append(path_val)

    discovered: set[Path] = set()
    for raw in raw_paths:
        path_obj = Path(raw)
        if not path_obj.is_absolute():
            continue
        resolved = path_obj.resolve()
        if is_under_home(resolved):
            continue
        for base in bases:
            if base in resolved.parents:
                rel = resolved.relative_to(base)
                if len(rel.parts) >= 2 and ROUND_SEGMENT_RE.match(rel.parts[1]):
                    discovered.add(base / rel.parts[0])
    return sorted(discovered)


def find_candidates(
    repos: list[dict],
    setups: list[dict],
    projects: list[dict],
    roots: list[Path],
    created_repo_ids: set[str],
    *,
    discovered_roots: frozenset[Path] | set[Path] = frozenset(),
    rounds_only: bool = False,
) -> list[dict]:
    discovered_set = set(discovered_roots)
    explicit_roots = [root for root in roots if root not in discovered_set]
    discovered_only_roots = [root for root in roots if root in discovered_set]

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
        raw_path = Path(repo["path"])
        if not raw_path.is_absolute() or setup["path"] != repo["path"]:
            continue
        path = raw_path.resolve()

        matched_explicit = matches_root_scope(path, explicit_roots, set(), rounds_only)
        matched_discovered = matches_root_scope(path, discovered_only_roots, discovered_set, rounds_only)
        if not (matched_explicit or matched_discovered):
            continue
        if not matched_explicit and (kind != "folder" or is_under_home(path)):
            continue

        candidates.append({
            "repo_id": repo_id,
            "setup_id": setup["id"],
            "path": repo["path"],
            "kind": kind,
            "status": "already_hidden" if repo.get("hiddenAt") else "eligible",
        })
    return sorted(candidates, key=lambda candidate: candidate["path"])


def find_terminal_candidates(
    terminals: list[dict],
    repos: list[dict],
    roots: list[Path],
    created_repo_ids: set[str],
    *,
    discovered_roots: frozenset[Path] | set[Path] = frozenset(),
    rounds_only: bool = False,
) -> list[dict]:
    discovered_set = set(discovered_roots)
    protected_git_ids = {
        repo["id"]
        for repo in repos
        if repo.get("kind") == "git" and repo["id"] not in created_repo_ids
    }
    protected_git_paths = [
        Path(repo["path"]).resolve()
        for repo in repos
        if repo.get("kind") == "git"
        and repo["id"] not in created_repo_ids
        and isinstance(repo.get("path"), str)
        and Path(repo["path"]).is_absolute()
    ]

    matched = []
    for terminal in terminals:
        if terminal.get("executionHostId", "local") != "local":
            continue
        handle = terminal.get("handle")
        raw_path = extract_terminal_path(terminal)
        if not handle or not raw_path:
            continue
        resolved = Path(raw_path).resolve()
        if is_under_home(resolved):
            continue
        worktree_id = terminal.get("worktreeId") or ""
        wt_repo_id = worktree_id.split("::", 1)[0] if "::" in worktree_id else ""
        if wt_repo_id and wt_repo_id in protected_git_ids:
            continue
        if any(resolved == gp or gp in resolved.parents for gp in protected_git_paths):
            continue
        if not matches_root_scope(resolved, roots, discovered_set, rounds_only):
            continue
        matched.append({
            "handle": handle,
            "title": terminal.get("title") or "",
            "worktree_id": worktree_id,
            "path": raw_path,
            "status": "eligible",
        })
    return sorted(matched, key=lambda item: (item["path"], item["handle"]))


def _path_variants(target_path: str) -> list[str]:
    stripped = target_path.rstrip("/") or "/"
    resolved = str(Path(stripped).resolve())
    variants = [stripped]
    if resolved not in variants:
        variants.append(resolved)
    if resolved.startswith("/private/tmp/"):
        alias = "/tmp/" + resolved[len("/private/tmp/"):]
        if alias not in variants:
            variants.append(alias)
    elif resolved.startswith("/private/var/"):
        alias = "/var/" + resolved[len("/private/var/"):]
        if alias not in variants:
            variants.append(alias)
    return variants


def _compile_target_patterns(target_paths: list[str]) -> list[tuple[str, list[re.Pattern[str]]]]:
    compiled: list[tuple[str, list[re.Pattern[str]]]] = []
    for target in target_paths:
        if not target or target == "/":
            continue
        patterns = [
            re.compile(re.escape(variant) + r"(?=$|[\s/\"'=,:})])")
            for variant in _path_variants(target)
        ]
        compiled.append((target, patterns))
    return compiled


def list_processes() -> list[tuple[int, str]]:
    proc = subprocess.run(
        ["ps", "-eo", "pid=,command="],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    entries: list[tuple[int, str]] = []
    for line in proc.stdout.splitlines():
        text = line.strip()
        if not text:
            continue
        parts = text.split(None, 1)
        if len(parts) != 2:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        entries.append((pid, parts[1]))
    return entries


def find_process_candidates(
    processes: list[tuple[int, str]],
    target_paths: list[str],
    *,
    own_pids: Optional[set[int]] = None,
) -> list[dict]:
    excluded = {os.getpid(), os.getppid()} if own_pids is None else set(own_pids)
    compiled = _compile_target_patterns(target_paths)
    if not compiled:
        return []

    found: list[dict] = []
    seen_pids: set[int] = set()
    for pid, command in processes:
        if pid in excluded or pid in seen_pids:
            continue
        matched_target = None
        for target, patterns in compiled:
            if any(pat.search(command) for pat in patterns):
                matched_target = target
                break
        if matched_target is not None:
            seen_pids.add(pid)
            found.append({
                "pid": pid,
                "matched_path": matched_target,
                "command": command,
                "status": "running",
            })
    return sorted(found, key=lambda item: item["pid"])


def apply_terminal_cleanup(terminal_candidates: list[dict]) -> Optional[str]:
    error = None
    for item in terminal_candidates:
        try:
            orca("terminal", "close", "--terminal", item["handle"], "--tab")
        except RuntimeError as failure:
            error = str(failure)
            break

    terminals = orca("terminal", "list")["terminals"]
    remaining_handles = {
        t.get("handle") for t in terminals if t.get("executionHostId", "local") == "local"
    }
    for item in terminal_candidates:
        item["status"] = "pending" if item["handle"] in remaining_handles else "closed"
    return error


def apply_process_cleanup(target_paths: list[str], *, stop: bool) -> list[dict]:
    processes = list_processes()
    matched = find_process_candidates(processes, target_paths)
    if not stop or not matched:
        return matched

    compiled = dict(_compile_target_patterns(target_paths))
    latest = dict(list_processes())
    signaled: dict[int, dict] = {}
    for item in matched:
        pid = item["pid"]
        patterns = compiled.get(item["matched_path"], [])
        cmd = latest.get(pid)
        if cmd is None:
            item["status"] = "terminated"
            continue
        if not any(pat.search(cmd) for pat in patterns):
            item["status"] = "terminated"
            continue
        try:
            os.kill(pid, signal.SIGTERM)
            signaled[pid] = item
        except ProcessLookupError:
            item["status"] = "terminated"
        except PermissionError:
            item["status"] = "still_running"

    if signaled:
        deadline = time.monotonic() + 2.0
        pending_pids = set(signaled.keys())
        while pending_pids and time.monotonic() < deadline:
            time.sleep(0.2)
            current = dict(list_processes())
            for pid in list(pending_pids):
                cmd = current.get(pid)
                patterns = compiled.get(signaled[pid]["matched_path"], [])
                if cmd is None or not any(pat.search(cmd) for pat in patterns):
                    signaled[pid]["status"] = "terminated"
                    pending_pids.remove(pid)
        if pending_pids:
            current = dict(list_processes())
            for pid in pending_pids:
                cmd = current.get(pid)
                patterns = compiled.get(signaled[pid]["matched_path"], [])
                if cmd is None or not any(pat.search(cmd) for pat in patterns):
                    signaled[pid]["status"] = "terminated"
                else:
                    signaled[pid]["status"] = "still_running"
    return matched


def apply_cleanup(candidates: list[dict], *, force: bool = False) -> Optional[str]:
    error = None
    canary_checked = False
    for candidate in candidates:
        try:
            hide = candidate["kind"] == "git"
            if not hide:
                if force:
                    path = Path(candidate["path"])
                    existed_before = not canary_checked and path.exists()
                    orca(
                        "project",
                        "setup-delete",
                        "--host",
                        "local",
                        "--setup",
                        candidate["setup_id"],
                        "--force",
                    )
                    if existed_before:
                        canary_checked = True
                        if not path.exists():
                            error = "safety_abort: setup-delete unexpectedly removed disk directory"
                            break
                else:
                    hide = (
                        orca(
                            "project",
                            "setup-delete",
                            "--host",
                            "local",
                            "--setup",
                            candidate["setup_id"],
                            allow_workspace_protection=True,
                        )
                        is None
                    )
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


def collect_target_paths(candidates: list[dict], terminal_candidates: list[dict]) -> list[str]:
    paths: set[str] = set()
    for candidate in candidates:
        if candidate["kind"] == "folder":
            paths.add(candidate["path"])
    for item in terminal_candidates:
        paths.add(item["path"])
    return sorted(paths)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", type=run_root, action="append", default=[])
    parser.add_argument("--created-repo-id", action="append", default=[])
    parser.add_argument(
        "--discover-temp-rounds",
        action="store_true",
        help="auto-discover temporary round/probe roots from Orca folder setups and terminals",
    )
    parser.add_argument(
        "--rounds-only",
        action="store_true",
        help="restrict root matching to recognized per-round or probe subdirectories",
    )
    parser.add_argument(
        "--close-terminals",
        action="store_true",
        help="include and close matched Orca terminals (--tab) when --apply is set",
    )
    parser.add_argument(
        "--check-processes",
        action="store_true",
        help="inspect running processes matching targeted round/probe paths",
    )
    parser.add_argument(
        "--stop-stale-processes",
        action="store_true",
        help="send SIGTERM to surviving matched round/probe processes when --apply is set",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="pass --force to setup-delete for plain-folder projects (never for Git repos)",
    )
    parser.add_argument(
        "--purge-rounds",
        action="store_true",
        help="preset enabling --discover-temp-rounds, --rounds-only, --close-terminals, --check-processes, --stop-stale-processes, and --force",
    )
    parser.add_argument("--apply", action="store_true", help="clean up the selected registrations")
    args = parser.parse_args()

    if args.purge_rounds:
        args.discover_temp_rounds = True
        args.rounds_only = True
        args.close_terminals = True
        args.check_processes = True
        args.stop_stale_processes = True
        args.force = True

    if not args.run_root and not args.discover_temp_rounds:
        parser.error("supply at least one --run-root or pass --discover-temp-rounds / --purge-rounds")

    check_procs = args.check_processes or args.stop_stale_processes
    created_ids = set(args.created_repo_id)

    try:
        repos = orca("repo", "list")["repos"]
        setups = orca("project", "setups")["setups"]
        projects = orca("project", "list")["projects"]
        terminals = orca("terminal", "list")["terminals"] if (args.discover_temp_rounds or args.close_terminals) else []

        discovered_roots: list[Path] = []
        if args.discover_temp_rounds:
            discovered_roots = discover_temp_roots(repos, setups, terminals)

        explicit_roots = list(dict.fromkeys(args.run_root))
        explicit_set = set(explicit_roots)
        discovered_only = frozenset(r for r in discovered_roots if r not in explicit_set)
        all_roots = list(dict.fromkeys([*explicit_roots, *discovered_roots]))

        candidates = find_candidates(
            repos,
            setups,
            projects,
            all_roots,
            created_ids,
            discovered_roots=discovered_only,
            rounds_only=args.rounds_only,
        )
        terminal_candidates = (
            find_terminal_candidates(
                terminals,
                repos,
                all_roots,
                created_ids,
                discovered_roots=discovered_only,
                rounds_only=args.rounds_only,
            )
            if args.close_terminals
            else []
        )
        target_paths = collect_target_paths(candidates, terminal_candidates)

        error: Optional[str] = None
        process_candidates: list[dict] = []

        if args.apply:
            if args.close_terminals and terminal_candidates:
                error = apply_terminal_cleanup(terminal_candidates)
            if check_procs:
                process_candidates = apply_process_cleanup(
                    target_paths,
                    stop=(args.stop_stale_processes and error is None),
                )
            if error is None and candidates:
                error = apply_cleanup(candidates, force=args.force)
        else:
            if check_procs:
                process_candidates = find_process_candidates(list_processes(), target_paths)
    except (RuntimeError, KeyError, OSError, subprocess.SubprocessError) as failure:
        print(f"Could not verify the Orca catalog ({type(failure).__name__})", file=sys.stderr)
        return 1

    counts = Counter(candidate["status"] for candidate in candidates)
    output: dict = {"counts": counts, "projects": candidates, "error": error}
    if args.discover_temp_rounds:
        output["discovered_roots"] = [str(p) for p in discovered_roots]
    if args.close_terminals:
        terminal_counts = Counter(item["status"] for item in terminal_candidates)
        output["terminal_counts"] = terminal_counts
        output["terminals"] = terminal_candidates
    if check_procs:
        process_counts = Counter(item["status"] for item in process_candidates)
        output["process_counts"] = process_counts
        output["processes"] = process_candidates

    print(json.dumps(output, indent=2))

    has_pending_terminals = args.apply and args.close_terminals and output["terminal_counts"].get("pending", 0) > 0
    has_running_procs = (
        args.apply and args.stop_stale_processes and output["process_counts"].get("still_running", 0) > 0
    )
    return 1 if error or counts["pending"] or has_pending_terminals or has_running_procs else 0


if __name__ == "__main__":
    sys.exit(main())
