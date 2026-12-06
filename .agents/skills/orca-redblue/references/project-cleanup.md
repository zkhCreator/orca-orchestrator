# Orca Temporary Project Cleanup

Clean up local Orca project registrations created by probes, trial runs, or review Runs. Existing user projects, working directories, and Git data are protected, and standard cleanup preserves workspace sessions. Use preview mode for inventory only, and execute `--apply` within the verified scope when the user explicitly requests cleanup.

## Verifying Ownership

- When creating a project, record the temporary root directory, Orca repo ID, and stage in the Run's local log. Compare the project list before and after creation to distinguish newly created registrations from reused ones. Defer cleanup if a subsequent stage still reuses that project.
- When cleaning up historical entries, confirm the exact temporary root path using Run logs or equivalent creation evidence. Cross-check paths and IDs from `orca repo list --environment local --json` against host, setup, and source in `orca project setups --environment local --json`. Display names, directory existence, or `legacy-repo` alone cannot prove ownership.
- The script processes only locally registered standalone projects under confirmed temporary roots. When filtering by root alone, only `legacy-repo` plain folders are included. If the Run recorded the exact repo IDs it created, pass repeated `--created-repo-id` flags for exact matching, covering temporary projects registered by other methods. Durable projects shared across multiple repos or hosts are preserved, as are user-imported or unclear-ownership entries.

## Execution and Verification

Run from the skill directory. Pass `--run-root` once per verified temporary root (the directory may already be deleted). Inspect project IDs, paths, and hidden states in the preview output before adding `--apply` to the same scope.

```sh
python3 scripts/cleanup_projects.py --run-root /absolute/path/to/recorded-run-root
python3 scripts/cleanup_projects.py --run-root /absolute/path/to/recorded-run-root --apply
```

The script removes plain-folder projects via `orca project setup-delete`, honoring Orca's checks for open terminals and saved workspaces. Protected folders and confirmed round-created Git projects are hidden with `orca repo hide`, preserving existing sessions and worktrees. To unhide, run `orca repo unhide --environment local --host local --repo id:<repo-id>`.

The script re-reads repos and setups from Orca to verify actual removals or hides. When verifying sidebar visibility, check repos with an empty `hiddenAt`, as `orca project list` still lists hidden durable projects. Report actual removed, hidden, and pending counts, plus whether manually imported projects remain visible. On unexpected errors, read back current state before deciding whether to retry.

## Permanent Deregistration & Per-Round Purge

Orca's forced removal deletes saved workspace details and detaches associated open terminals from Orca without deleting files on disk. When cleaning up leftover per-round folders, review/probe terminals, and stale probe processes after explicit user confirmation, prefer the scripted round-purge workflow rather than manual one-off loops:

```sh
# Preview discovered temporary round/probe roots, folder setups, orphaned terminals, and matching processes
python3 scripts/cleanup_projects.py --purge-rounds

# Execute: closes matched terminals (--tab), stops surviving matched probe processes (SIGTERM),
# and force-deregisters matched local plain-folder setups after verifying disk preservation
python3 scripts/cleanup_projects.py --purge-rounds --apply
```

`--purge-rounds` is a read-only preview until `--apply` is added, and enables `--discover-temp-rounds`, `--rounds-only`, `--close-terminals`, `--check-processes`, `--stop-stale-processes`, and `--force`. You can also compose those flags explicitly with `--run-root /absolute/path/to/recorded-run-root` (for example, adding `--rounds-only --close-terminals --stop-stale-processes --force --apply` to scope cleanup to recognized round/probe subdirectories such as `plan-r*`, `code-r*`, `native-test*`, `official-canary`, `scoped-exec`, and `*probe*` under a shared run root).

Safety guarantees enforced by the script:
- Disk files and directories are never deleted (the first forced `setup-delete` verifies that an existing directory remains on disk, aborting immediately if it disappears).
- Durable Git repositories, paths inside `$HOME`, non-round worktrees under a shared run root, and terminals bound to protected Git repositories are always excluded.
- Matched Orca terminals are closed (`--tab`) before checking/terminating stale processes and before running `setup-delete --force`, and the script re-reads `orca repo list`, `orca project setups`, and `orca terminal list` to verify the final state (also confirm with `orca project list --environment local --json`).
