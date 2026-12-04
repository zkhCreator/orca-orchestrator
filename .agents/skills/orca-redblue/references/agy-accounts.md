English | [中文](agy-accounts.zh-CN.md)

# AGY Account Selection and Task Restart

Main runs this procedure before dispatching official Gemini reviews for plans or code, and when recovering from explicit account or model quota errors mid-run. Within the deployer's authorized account list, Main defaults to directly confirming account selection and routine "continue using AGY with this account" authorization. Review tool permissions remain read-only blind-review scoped; purchasing credits, adding new accounts, or entering passwords/captchas is outside this authorization.

## Selecting an Available Account from the List

1. On the machine running the Worker, enumerate deployer-authorized Antigravity accounts via Orca-managed accounts (`orca account list --agent antigravity --json`) or the local official `agy` CLI account list. Handle identities locally only and use sanitized identifiers in run records.
2. Base selection on the task-specified Gemini model or its officially confirmed shared quota pool. Every applicable window for that account must have remaining quota. For example, if both 5h and weekly Gemini windows are shown, both must be greater than zero. Remaining quota on other models, plan names, or displaying "—" does not prove availability. Refresh expired or missing quota readings first. If the currently logged-in official CLI account is in the list and meets all criteria, reuse it directly; otherwise select the next eligible account in list order.
3. Use the account selector wired to how the Worker actually launches. For Orca-managed accounts, select via `orca account select --agent antigravity --account <account-id> --json`; this applies to subsequent launches. Otherwise, select or approve an already-logged-in authorized identity in the official `agy` CLI account picker. When the ACP build provides `agy acp --login`, run the official auth flow from the same launch environment and start the review process separately after the auth helper exits.
4. In the exact same launcher and account context as the actual Worker, verify the account identity, target model, and quota from a freshly started official `agy` before sending the candidate. Verify account identity via the official TUI login header, target model via `agy models` or actual selection in a new ACP session, and quota via `agy usage --json` or `/usage` in the TUI. If the CLI still shows an old identity after switching, re-verify via the official CLI's existing identity picker or authorization entry. If binding that identity fails, record the outcome and check the remaining eligible accounts. Never export, move, or rewrite credential files to perform switching.
5. Within the same round, record attempted accounts and failure reasons. When an account is freshly exhausted, re-read the list before selecting the next one. Retry the same account only when new authorization or quota data shows the failure reason has cleared. When all candidates are unavailable, preserve the candidate, incomplete gates, and verifiable recovery time in the original Run and mark `BLOCKED`. Network errors, review findings, and isolation failures are handled under their respective causes.

Main can read current official quota using the checker bundled with the skill. The example below applies when the list shows both Gemini windows. Resolve the script path to Main's skill directory without granting extra file permissions to reviewers.

```sh
set -o pipefail
agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py --pool 'Gemini Models' --window 5h --window weekly
```

When `agy` exits cleanly, checker exit `0` means every applicable window in the target pool has balance, `1` means an exhausted window was found, and `2` means readings were insufficient to judge. Any `agy` query failure is treated as unknown. On older builds with text panels only, check the same windows in `/usage` and verify account identity separately. [Google Official Usage Docs](https://antigravity.google/docs/cli/commands/usage)

## Restarting an Incomplete Gemini Review

| Scenario | Main's Action |
| --- | --- |
| Account switch before first dispatch | After verifying the new identity and quota, dispatch one fresh AGY session to that role's review Task in the original Run. No prior Dispatch exists to retry. |
| Dispatched and explicitly aborted due to quota or authorization | Record Run, Task, current Dispatch, gate, model, and candidate digest. Reconcile via `orca orchestration worker-show --environment local --dispatch <old-dispatch>`. If that AGY session is still running and an account switch is needed, stop that specific Dispatch with `worker-stop` and verify exit. Once the old attempt has settled and exited, switch to an available account and restart the same Task. |
| Lost start response, unconfirmed stop, or Main itself restarted | Inspect the original request receipt, `worker-show`, and `worker-list` to determine the currently active Dispatch first. Only adopt an old Dispatch's complete receipt if that attempt is still valid and no replacement dispatch exists. On timeout, `stop_unknown`, `unverifiable`, or closed window alone, keep the gate pending verification. |
| Replacement Dispatch already started, then old Dispatch returns `PASS` | Archive the late receipt and keep waiting for the new Dispatch. Even when account, role, and candidate match identically, the old receipt must never approve the gate, cancel the new attempt, or trigger notifications. |
| Historical Dispatch status is `succeeded`, but full report verdict is `BLOCKED` | Preserve the report. Once the blocker clears, the old process has exited, and the gate remains open, reopen the same Task as described below. A verified `PASS` from another role on the same candidate remains valid. |

Before dispatching, save the original Run, Task, candidate digest, Dispatch to replace, and next step in the local checkpoint. Immediately register the new Dispatch as the sole active attempt upon receiving the dispatch receipt. If the dispatch outcome is unknown, reconcile before issuing another launch. Only the latest failed or stopped Dispatch may be passed to `--retry-of`. Re-specify the original read-only snapshot workspace and the same Gemini model. For self-managed isolated ACP, create a **new process, new session, and new handle** under the selected account and use the second command form below. Choose one form only.

```sh
orca orchestration worker-start --environment local --run <original-run> --task <original-task> --retry-of <old-dispatch> --worktree <readonly-snapshot-workspace> --agent antigravity --model <original-gemini-model>
orca orchestration worker-start --environment local --run <original-run> --task <original-task> --retry-of <old-dispatch> --terminal <new-handle>
```

If a quota error prevents producing a full review verdict, the Worker reports run failure. For `succeeded` + `BLOCKED` in the table above, first verify no active attempt exists and the circuit breaker is not tripped, then reopen via `orca orchestration task-update --environment local --run <original-run> --id <original-task> --status ready`. After receiving `ready`, dispatch once on the same Task without `--retry-of`, linking the old Dispatch in the checkpoint. If Orca rejects the state transition, returns a circuit break, or yields an unclear result, follow the CLI's `next` guidance and recovery guide while keeping the original failure record; see `orca skills get orchestration --reference references/recovery-and-cleanup.md`.

The new Dispatch reads the same frozen candidate from scratch. Never use `--continue`, `--resume`, or an old ACP session, and never pass old reviewer output into blind-review inputs. When only one Gemini reviewer is interrupted on the same candidate, restart only that role's Task; the other reviewer's verified `PASS` and same-version test evidence remain valid. Main records the replacement relationship between old and new Dispatches and accepts only review receipts matching the current active attempt, candidate, and Gemini role. If the candidate itself changed, run the full review workflow for the new candidate version.
