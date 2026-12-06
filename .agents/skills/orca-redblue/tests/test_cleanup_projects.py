"""Purpose: Verify temporary Orca project, terminal, and stale-process cleanup behavior.

Inputs/Outputs: Isolated fake `orca` CLI state, synthetic process lists, and real temporary
  directories exercise preview, execution ordering, boundary guards, and failure recovery.
Boundaries: Never invokes the real local `orca` daemon or touches real user workspaces.
"""

from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/cleanup_projects.py"
REPO = SCRIPT.parents[4]

SPEC = importlib.util.spec_from_file_location("cleanup_projects", SCRIPT)
cleanup_projects = importlib.util.module_from_spec(SPEC)
assert SPEC is not None and SPEC.loader is not None
SPEC.loader.exec_module(cleanup_projects)


FAKE_ORCA_SOURCE = r'''#!/usr/bin/env python3
import json
import os
import shutil
import sys
from pathlib import Path

STATE_FILE = Path(os.environ["FAKE_ORCA_STATE"])
WORKSPACE_PROTECTION = (
    "Removing it detaches those terminals from Orca and deletes the saved workspace details."
)


def load_state():
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def respond(ok, result=None, message=None, code=0):
    payload = {"ok": ok}
    if ok:
        payload["result"] = result or {}
    else:
        payload["error"] = {"message": message or "error"}
    print(json.dumps(payload))
    return code


def main():
    args = sys.argv[1:]
    state = load_state()
    state.setdefault("calls", []).append(args)

    # Strip trailing standard flags for command routing
    pos = []
    opts = {}
    i = 0
    while i < len(args):
        tok = args[i]
        if tok in ("--environment", "--host", "--setup", "--repo", "--terminal"):
            opts[tok] = args[i + 1]
            i += 2
        elif tok in ("--json", "--force", "--tab"):
            opts[tok] = True
            i += 1
        else:
            pos.append(tok)
            i += 1

    cmd = tuple(pos[:2])
    if cmd == ("repo", "list"):
        save_state(state)
        return respond(True, {"repos": state["repos"]})
    if cmd == ("project", "setups"):
        save_state(state)
        return respond(True, {"setups": state["setups"]})
    if cmd == ("project", "list"):
        save_state(state)
        return respond(True, {"projects": state["projects"]})
    if cmd == ("terminal", "list"):
        save_state(state)
        return respond(True, {"terminals": state["terminals"]})

    if cmd == ("terminal", "close"):
        handle = opts.get("--terminal")
        if handle in state.get("fail_terminal_handles", []):
            save_state(state)
            return respond(False, message="terminal close failed", code=1)
        state["terminals"] = [t for t in state["terminals"] if t.get("handle") != handle]
        save_state(state)
        return respond(True, {"closed": handle})

    if cmd == ("project", "setup-delete"):
        setup_id = opts.get("--setup")
        force = bool(opts.get("--force"))
        delete_count = state.get("setup_delete_calls", 0) + 1
        state["setup_delete_calls"] = delete_count

        fail_on = state.get("fail_on_setup_delete_call")
        if fail_on and delete_count == fail_on:
            save_state(state)
            return respond(False, message="injected setup-delete failure", code=1)

        if setup_id in state.get("protected_setup_ids", []) and not force:
            save_state(state)
            return respond(False, message=WORKSPACE_PROTECTION, code=1)

        target_setup = next((s for s in state["setups"] if s["id"] == setup_id), None)
        if target_setup is None:
            save_state(state)
            return respond(False, message="setup not found", code=1)

        if force and state.get("delete_disk_on_force"):
            disk_path = Path(target_setup["path"])
            if disk_path.exists():
                shutil.rmtree(disk_path)

        repo_id = target_setup["repoId"]
        project_id = target_setup["projectId"]
        state["setups"] = [s for s in state["setups"] if s["id"] != setup_id]
        state["repos"] = [r for r in state["repos"] if r["id"] != repo_id]
        state["projects"] = [p for p in state["projects"] if p["id"] != project_id]
        save_state(state)
        return respond(True, {"deleted": setup_id})

    if cmd == ("repo", "hide"):
        repo_sel = opts.get("--repo", "")
        repo_id = repo_sel[3:] if repo_sel.startswith("id:") else repo_sel
        for r in state["repos"]:
            if r["id"] == repo_id:
                r["hiddenAt"] = 1796000000000
        save_state(state)
        return respond(True, {"hidden": repo_id})

    save_state(state)
    return respond(False, message=f"unknown command: {args}", code=1)


if __name__ == "__main__":
    sys.exit(main())
'''


def make_folder_entries(repo_id: str, name: str, path: str, *, setup_method: str = "legacy-repo"):
    repo = {
        "id": repo_id,
        "path": path,
        "displayName": name,
        "kind": "folder",
        "executionHostId": "local",
    }
    setup = {
        "id": repo_id,
        "projectId": f"repo:{repo_id}",
        "hostId": "local",
        "repoId": repo_id,
        "path": path,
        "displayName": name,
        "kind": "folder",
        "setupMethod": setup_method,
    }
    project = {
        "id": f"repo:{repo_id}",
        "displayName": name,
        "kind": "folder",
        "sourceRepoIds": [repo_id],
    }
    return repo, setup, project


def make_git_entries(repo_id: str, name: str, path: str, project_id: str):
    repo = {
        "id": repo_id,
        "path": path,
        "displayName": name,
        "kind": "git",
        "executionHostId": "local",
    }
    setup = {
        "id": repo_id,
        "projectId": project_id,
        "hostId": "local",
        "repoId": repo_id,
        "path": path,
        "displayName": name,
        "kind": "git",
        "setupMethod": "imported-existing-folder",
    }
    project = {
        "id": project_id,
        "displayName": name,
        "kind": "git",
        "sourceRepoIds": [repo_id],
    }
    return repo, setup, project


class CleanupProjectsTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name).resolve()

        self.bin_dir = self.scratch / "bin"
        self.bin_dir.mkdir()
        self.fake_orca = self.bin_dir / "orca"
        self.fake_orca.write_text(FAKE_ORCA_SOURCE, encoding="utf-8")
        self.fake_orca.chmod(0o755)

        self.state_file = self.scratch / "orca_state.json"
        self.fake_home = self.scratch / "fake_home"
        self.fake_home.mkdir()
        self.fake_tmp = self.scratch / "fake_tmp"
        self.fake_tmp.mkdir()

    def write_state(self, state: dict):
        self.state_file.write_text(json.dumps(state, indent=2), encoding="utf-8")

    def read_state(self) -> dict:
        return json.loads(self.state_file.read_text(encoding="utf-8"))

    def run_cli(self, *args: str, extra_env: dict[str, str] | None = None):
        env = os.environ.copy()
        env["PATH"] = f"{self.bin_dir}:{env.get('PATH', '')}"
        env["FAKE_ORCA_STATE"] = str(self.state_file)
        env["HOME"] = str(self.fake_home)
        env["TMPDIR"] = str(self.fake_tmp)
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
        )

    def test_legacy_run_root_preview_and_apply_backward_compatible(self):
        run_dir = self.fake_tmp / "run-legacy"
        f1 = run_dir / "plan-r1"
        f2 = run_dir / "code-r1"
        g1 = run_dir / "round-git"
        durable_git = self.fake_home / "code/DemoApp"
        for d in (f1, f2, g1, durable_git):
            d.mkdir(parents=True)

        entries = [
            make_folder_entries("f1-id", "plan-r1", str(f1)),
            make_folder_entries("f2-id", "code-r1", str(f2)),
            make_git_entries("g1-id", "round-git", str(g1), "repo:g1-id"),
            make_git_entries("durable-id", "DemoApp", str(durable_git), "github:example/demo-app"),
        ]
        self.write_state({
            "repos": [e[0] for e in entries],
            "setups": [e[1] for e in entries],
            "projects": [e[2] for e in entries],
            "terminals": [],
            "protected_setup_ids": ["f2-id"],
        })

        preview = self.run_cli("--run-root", str(run_dir), "--created-repo-id", "f1-id", "--created-repo-id", "f2-id", "--created-repo-id", "g1-id")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        preview_data = json.loads(preview.stdout)
        self.assertEqual(set(preview_data.keys()), {"counts", "projects", "error"})
        self.assertEqual(preview_data["counts"], {"eligible": 3})
        self.assertIsNone(preview_data["error"])

        calls_after_preview = self.read_state()["calls"]
        self.assertFalse(any(c[:2] in (["project", "setup-delete"], ["repo", "hide"]) for c in calls_after_preview))

        applied = self.run_cli(
            "--run-root", str(run_dir),
            "--created-repo-id", "f1-id",
            "--created-repo-id", "f2-id",
            "--created-repo-id", "g1-id",
            "--apply",
        )
        self.assertEqual(applied.returncode, 0, applied.stderr)
        applied_data = json.loads(applied.stdout)
        self.assertEqual(applied_data["counts"], {"removed": 1, "hidden": 2})
        self.assertIsNone(applied_data["error"])

        state = self.read_state()
        delete_calls = [c for c in state["calls"] if c[:2] == ["project", "setup-delete"]]
        self.assertTrue(delete_calls)
        self.assertTrue(all("--force" not in c for c in delete_calls))
        # Git repo must never be passed to setup-delete
        self.assertFalse(any("g1-id" in c for c in delete_calls))
        self.assertIn("durable-id", {r["id"] for r in state["repos"]})

    def test_purge_rounds_preview_discovers_folders_and_orphaned_terminals_only(self):
        run_a_root = self.fake_tmp / "sample-run-a-0001"
        run_b_root = self.fake_tmp / "sample-run-b-0002"
        run_c_root = self.fake_tmp / "sample-run-c-0003"

        p_plan = run_a_root / "plan-r1/gemini-red"
        p_code = run_a_root / "code-r13/astra-blue"
        p_native = run_a_root / "native-test2/native-isolation"
        p_canary = run_a_root / "official-canary"
        p_active_wt = run_a_root / "active-feature-wt"
        p_theme_term = run_b_root / "code-r5/code-blue"
        p_probe_term = run_c_root / "probe"
        p_user_git = self.fake_home / "code/DemoApp"

        for d in (p_plan, p_code, p_native, p_canary, p_active_wt, p_theme_term, p_probe_term, p_user_git):
            d.mkdir(parents=True)

        entries = [
            make_folder_entries("plan-1", "gemini-red", str(p_plan)),
            make_folder_entries("code-13", "astra-blue", str(p_code)),
            make_folder_entries("native-2", "native-isolation", str(p_native)),
            make_folder_entries("canary-1", "official-canary", str(p_canary)),
            make_folder_entries("active-wt", "active-feature-wt", str(p_active_wt)),
            make_git_entries("demo-git", "DemoApp", str(p_user_git), "github:example/demo-app"),
        ]
        terminals = [
            {
                "handle": "term_user",
                "title": "~/code/DemoApp",
                "worktreeId": f"demo-git::{p_user_git}",
                "worktreePath": str(p_user_git),
                "executionHostId": "local",
            },
            {
                "handle": "term_active_wt",
                "title": "active-feature-wt",
                "worktreeId": f"demo-git::{p_active_wt}",
                "worktreePath": str(p_active_wt),
                "executionHostId": "local",
            },
            {
                "handle": "term_code13",
                "title": "astra-blue",
                "worktreeId": f"code-13::{p_code}",
                "worktreePath": str(p_code),
                "executionHostId": "local",
            },
            {
                "handle": "term_theme_orphan",
                "title": "..-r5/code-blue",
                "worktreeId": f"orphan-1::{p_theme_term}",
                "worktreePath": "",
                "executionHostId": "local",
            },
            {
                "handle": "term_probe_orphan",
                "title": "probe",
                "worktreeId": f"orphan-2::{p_probe_term}",
                "worktreePath": "",
                "executionHostId": "local",
            },
        ]
        self.write_state({
            "repos": [e[0] for e in entries],
            "setups": [e[1] for e in entries],
            "projects": [e[2] for e in entries],
            "terminals": terminals,
        })

        preview = self.run_cli("--purge-rounds")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        data = json.loads(preview.stdout)
        self.assertEqual(data["counts"], {"eligible": 4})
        self.assertEqual(data["terminal_counts"], {"eligible": 3})
        self.assertEqual(
            set(data["discovered_roots"]),
            {str(run_a_root), str(run_b_root), str(run_c_root)},
        )
        selected_paths = {p["path"] for p in data["projects"]}
        self.assertEqual(selected_paths, {str(p_plan), str(p_code), str(p_native), str(p_canary)})
        selected_handles = {t["handle"] for t in data["terminals"]}
        self.assertEqual(selected_handles, {"term_code13", "term_theme_orphan", "term_probe_orphan"})

        calls = self.read_state()["calls"]
        self.assertFalse(any(c[:2] in (["terminal", "close"], ["project", "setup-delete"], ["repo", "hide"]) for c in calls))

    def test_purge_rounds_apply_closes_terminals_and_force_deletes_in_order(self):
        run_root = self.fake_tmp / "sample-run-apply"
        p_plan = run_root / "plan-r1/gemini-red"
        p_code = run_root / "code-r13/astra-blue"
        p_active_wt = run_root / "active-feature-wt"
        p_user_git = self.fake_home / "code/DemoApp"
        for d in (p_plan, p_code, p_active_wt, p_user_git):
            d.mkdir(parents=True)

        entries = [
            make_folder_entries("plan-1", "gemini-red", str(p_plan)),
            make_folder_entries("code-13", "astra-blue", str(p_code)),
            make_git_entries("demo-git", "DemoApp", str(p_user_git), "github:example/demo-app"),
        ]
        terminals = [
            {
                "handle": "term_user",
                "title": "DemoApp",
                "worktreeId": f"demo-git::{p_user_git}",
                "worktreePath": str(p_user_git),
                "executionHostId": "local",
            },
            {
                "handle": "term_active_wt",
                "title": "active-feature-wt",
                "worktreeId": f"demo-git::{p_active_wt}",
                "worktreePath": str(p_active_wt),
                "executionHostId": "local",
            },
            {
                "handle": "term_code13",
                "title": "astra-blue",
                "worktreeId": f"code-13::{p_code}",
                "worktreePath": "",
                "executionHostId": "local",
            },
        ]
        self.write_state({
            "repos": [e[0] for e in entries],
            "setups": [e[1] for e in entries],
            "projects": [e[2] for e in entries],
            "terminals": terminals,
        })

        applied = self.run_cli("--purge-rounds", "--apply")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        data = json.loads(applied.stdout)
        self.assertEqual(data["counts"], {"removed": 2})
        self.assertEqual(data["terminal_counts"], {"closed": 1})
        self.assertIsNone(data["error"])

        state = self.read_state()
        mutating_cmds = [
            c[:2] for c in state["calls"]
            if c[:2] in (["terminal", "close"], ["project", "setup-delete"])
        ]
        self.assertEqual(
            mutating_cmds,
            [
                ["terminal", "close"],
                ["project", "setup-delete"],
                ["project", "setup-delete"],
            ],
        )
        # Verify --tab on terminal close and --force on folder setup-delete
        close_call = next(c for c in state["calls"] if c[:2] == ["terminal", "close"])
        self.assertIn("--tab", close_call)
        delete_calls = [c for c in state["calls"] if c[:2] == ["project", "setup-delete"]]
        self.assertTrue(all("--force" in c for c in delete_calls))

        # Disk files untouched; user/git entries and preserved terminals untouched
        self.assertTrue(p_plan.is_dir())
        self.assertTrue(p_code.is_dir())
        self.assertEqual([r["id"] for r in state["repos"]], ["demo-git"])
        self.assertEqual([p["id"] for p in state["projects"]], ["github:example/demo-app"])
        self.assertEqual([t["handle"] for t in state["terminals"]], ["term_user", "term_active_wt"])

    def test_process_boundary_matching_and_sigterm_termination(self):
        target_plan1 = "/private/tmp/sample-run-proc/plan-r1"
        target_probe = "/private/var/folders/xx/T/sample-run-probe/probe"
        processes = [
            (101, f"codex -C {target_probe} --model gpt-6.2-astra"),
            (102, f"python3 helper.py --cwd={target_plan1}/gemini-red"),
            (103, "codex -C /private/tmp/sample-run-proc/plan-r10/gemini-red"),
            (104, "xcodebuild -derivedDataPath /private/tmp/sample-run-proc/active-feature-wt/build"),
            (105, f"codex -C {target_probe}"),
        ]
        found = cleanup_projects.find_process_candidates(
            processes,
            [target_plan1, target_probe],
            own_pids={105},
        )
        self.assertEqual([(p["pid"], p["status"]) for p in found], [(101, "running"), (102, "running")])

        killed = []
        poll_snapshots = [
            processes,  # initial discovery
            processes,  # pre-kill verification
            [(102, processes[1][1]), (103, processes[2][1]), (104, processes[3][1])],  # 101 exited
            [(103, processes[2][1]), (104, processes[3][1])],  # 102 exited
        ]

        def fake_kill(pid, sig):
            killed.append((pid, sig))

        with mock.patch.object(cleanup_projects, "list_processes", side_effect=poll_snapshots), \
             mock.patch.object(cleanup_projects, "find_process_candidates", wraps=cleanup_projects.find_process_candidates), \
             mock.patch("os.kill", side_effect=fake_kill), \
             mock.patch("time.sleep"):
            # Ensure own_pids excludes nothing in this synthetic PID list
            with mock.patch("os.getpid", return_value=999999), mock.patch("os.getppid", return_value=999998):
                # Re-run with a list excluding pid 105 so only 101 & 102 match
                poll_snapshots[0] = processes[:4]
                poll_snapshots[1] = processes[:4]
                result = cleanup_projects.apply_process_cleanup([target_plan1, target_probe], stop=True)

        self.assertEqual(killed, [(101, signal.SIGTERM), (102, signal.SIGTERM)])
        self.assertEqual([(r["pid"], r["status"]) for r in result], [(101, "terminated"), (102, "terminated")])

    def test_canary_disk_preservation_aborts_if_disk_dir_deleted(self):
        run_root = self.fake_tmp / "sample-run-canary"
        p1 = run_root / "code-r1/gemini-red"
        p2 = run_root / "code-r2/gemini-blue"
        p1.mkdir(parents=True)
        p2.mkdir(parents=True)

        e1 = make_folder_entries("c1", "gemini-red", str(p1))
        e2 = make_folder_entries("c2", "gemini-blue", str(p2))
        self.write_state({
            "repos": [e1[0], e2[0]],
            "setups": [e1[1], e2[1]],
            "projects": [e1[2], e2[2]],
            "terminals": [],
            "delete_disk_on_force": True,
        })

        res = self.run_cli("--purge-rounds", "--apply")
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        self.assertIn("safety_abort", data["error"])
        # Second setup must not have been deleted
        self.assertTrue(p2.is_dir())
        state = self.read_state()
        self.assertEqual([s["id"] for s in state["setups"]], ["c2"])
        self.assertEqual(state["setup_delete_calls"], 1)

    def test_cli_argument_validation_and_broad_root_rejection(self):
        missing = self.run_cli()
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("--run-root", missing.stderr)

        broad_tmp = self.run_cli("--run-root", "/tmp")
        self.assertNotEqual(broad_tmp.returncode, 0)
        self.assertIn("select the specific run root", broad_tmp.stderr)

        broad_home = self.run_cli("--run-root", str(self.fake_home))
        self.assertNotEqual(broad_home.returncode, 0)
        self.assertIn("select the specific run root", broad_home.stderr)

    def test_partial_failure_stops_reconciles_and_returns_nonzero(self):
        run_dir = self.fake_tmp / "run-partial"
        p1 = run_dir / "plan-r1"
        p2 = run_dir / "plan-r2"
        p3 = run_dir / "plan-r3"
        for d in (p1, p2, p3):
            d.mkdir(parents=True)

        entries = [
            make_folder_entries("p1", "plan-r1", str(p1)),
            make_folder_entries("p2", "plan-r2", str(p2)),
            make_folder_entries("p3", "plan-r3", str(p3)),
        ]
        self.write_state({
            "repos": [e[0] for e in entries],
            "setups": [e[1] for e in entries],
            "projects": [e[2] for e in entries],
            "terminals": [],
            "fail_on_setup_delete_call": 2,
        })

        res = self.run_cli("--run-root", str(run_dir), "--apply")
        self.assertEqual(res.returncode, 1)
        data = json.loads(res.stdout)
        self.assertIn("operation failed", data["error"])
        self.assertEqual(data["counts"], {"removed": 1, "pending": 2})
        statuses = {item["repo_id"]: item["status"] for item in data["projects"]}
        self.assertEqual(statuses, {"p1": "removed", "p2": "pending", "p3": "pending"})


if __name__ == "__main__":
    unittest.main()
