# First Review, Rework, and Per-Round Push

## From Requirements to Counterexamples

On first review identify the entry points, triggers, expected outcomes and the component that owns each visible or saved result. Within each group Red tests counterexamples and Blue accounts for the requirements. Check the remaining executable items even after finding a blocker, then return one batch of findings and missing evidence. Follow the [formal order](formal-review.md#orca-dispatch-and-blind-review-inputs) for each new candidate.

On re-review, give each role the change since the last reviewed version, the failing inputs, their expected outcomes and current evidence. Focus on those fixes and their effects. If event order changes the result, compare the decisive orders. A missing record may need recovery while a record explicitly deleted during a request must stay deleted.

When identity or fallback lookup matters, verify the intended object and a contrasting case. For example, distinguish corruption of the selected object’s record from corruption of another record. Exercise a fallback when it participates in the affected judgment.

Reproduce through the normal entry point. For operations with multiple participants, verify what the initiator received and what was finally saved or displayed. A background update can skip an identical broadcast while an outstanding manual request still needs a valid reply.

When a test times out, confirm whether its trigger occurred. Correct a faulty harness and retry on the same build where possible, retaining both results.

Before freezing, check the real UI, reopened data or receiver-side result. For a changed or disputed criterion, keep one factual line with the candidate, environment, trigger, observation and evidence source. Distinguish initial failure, same-build retry, prior-version control and pending verification. A suite total alone cannot establish a specific case.

Use [Rework and Closure](feature-delivery.md#rework-and-closure) for each issue. Preserve its ID across retries. Compare the same input on both versions when available and retain any attribution limits when an old build is unavailable. Record reopened, newly confirmed and closed defects separately from unverified conditions and optional follow-ups.

When itemized JSON records exist, run [check_acceptance.py](../scripts/check_acceptance.py) from the skill directory against predeclared expectations. First verify which candidate and action the observation file represents, then point each case to its corresponding observation. If a record covers multiple objects, include object identifiers in expectations as well. `path` indexes keys or zero-based array positions down to the target object, and `expect` lists scalar fields that must hold simultaneously there. The example checks the original request's reply and object readback when a background push arrives first.

```json
[{"case":"push arrives first","path":["orders","pushFirst"],"expect":{"reply":"success","savedVersion":2}}]
```

Run `python3 scripts/check_acceptance.py expectations.json observed.json`. All matches return `0`; observed deviations return `MISMATCH` and missing records or fields return `UNVERIFIED` (both exit `1`); unreadable or invalid input files exit `2`. Output includes the observation file digest. Raw screenshots, hardware operations, and similar evidence are still verified via their actual entry points.

## Verifying Review Leads

Apply [Review Decisions](feature-delivery.md#review-decisions) first. For a material lead identify the candidate, entry point, condition, expected result and observation point. Check the matching records, executable path or shipped artifact. Collect missing facts in this round and send consequential disputes to [Complex Adjudication](formal-review.md#complex-adjudication). Cite the decisive command, test or artifact.

| Verification Result | How to Rule |
| --- | --- |
| Observed deviation or decisive code path | Apply the impact rules. Batch confirmed P0/P1 repairs. Archive optional P2/P3 suggestions without rework. |
| Expected result fully observed under the disputed condition | Rule out this case for this version. Recheck other paths only where behavior depends on them. |
| Required condition unobserved or evidence in conflict | Hold only the affected decision. Collect the smallest missing fact or obtain a ruling. If a prerequisite is unavailable, record what was tried and how to resume. |

Preserve raw receipts. Give blind reviewers only the same sanitized facts for their candidate. Inspect what a test asserts. A test expecting buggy behavior can pass while confirming the defect. Neither totals nor a single failed reproduction establishes that a particular path works. Record measured conclusions for each affected version and update previously reported issues without rewriting the history.

## Organizing Code Commits by Module

- When commits are authorized, the committer groups commits by the target repository's existing module boundaries and the round's behavioral changes. Tests, assets, configs, and operational docs accompanying an implementation commit with their corresponding module. When one file holds two independent changes, stage by hunk. If cross-module interfaces must change alongside callers to stay compatible, keep them in one commit and note the dependency reason in the round log.
- Stage each group's files or hunks explicitly in dependency order. Inspect scope with `git diff --cached` and write clear module-and-change commit titles. Already-pushed rounds preserve their existing commits; subsequent rework appends to a new round.
- Main lists the round's commits with `git log --reverse --oneline <prev-code-commit>..<current-code-commit>` and inspects every commit with `git show <commit>`. Record each commit with module, full commit SHA, change purpose, and verification result. Shared verification runs may cite the same result, stating any unverified scope explicitly. Reconcile the final code tree's contents, additions, and deletions item by item against the frozen candidate.

## Reviewable Iteration History

Record the baseline, delivery worktree and any authorized destinations at intake. Preserve the binding across resumptions and follow the target repository’s isolation rules. A working directory, branch name or existing remote alone grants no authority to commit, merge or push. Clarify conflicting destinations only when publication is requested. Preflight and temporary trials keep their own boundaries.

1. Assign sequential round numbers, predecessor round, baseline, candidate digest, and status for every plan or code round. Each code round starts from the previously verified source code; round 1 starts from the task baseline. Plan rounds retain a shareable version of the plan locally unless publication is authorized. In-re-review, rejected, blocked, and passed states each have independent records; pending results append when their verdicts arrive.
2. Summarize each round's changes, actual verdicts from all parties, verification scope, and next step, citing commit SHAs, candidate digests, or evidence fingerprints. Main merges Red and Blue findings across both groups by verified root cause, noting model, role, and affected entry points. Count only confirmed defects for code issues, attaching verified scope and sources separately for ruled-out and verification-blocked conditions.
   Record each distinct issue's attribution on one line: `Earliest verifiable version & source | Prior-version result on same input | Discovery stage | Rounds reworked for same root cause`. When the prior version has only suite totals or final screenshots, note in this line which prior behaviors remain unverified. Confirm a regression introduced in this round only after checking comparable inputs passed in the prior version and failed now, or providing equivalent diff evidence. Track round-1 misses, same-root rework count, and newly introduced regressions per round. The same issue may be both pre-existing from round 1 and reworked previously; count each distinct issue once. Where only partial proof exists, retain the lower bound and source.
3. Only when integration and publication are authorized, integrate each finished, module-verified iteration into its approved target and push normally, preserving the round history. When only review status changes, update results citing that round's code SHA. If the business target already contains that round's commit, reuse the actual remote tip. Missing integrations from earlier finished rounds are caught up in sequence from the last verified position; in-progress edits wait until that round finishes. Log each round's commits, business target, remote SHA before and after integration, and true review verdicts; delivery remains governed by the corresponding sign-off rules.
   Fetch the business target first. When fast-forward applies, incorporate original commits directly. When histories diverge, create a clean isolated worktree from the target's latest tip, merge the round, resolve scoped conflicts, re-test affected entry points, and preserve existing changes on the target. If the target advances during push, re-fetch and reconcile. Confirm the target contains both the previously verified target commit and the current round's module commits before recording integration success. If remote outcome is uncertain, read back first. Keep dirty working trees' index and files untouched by preparing and pushing merges from a separate worktree.
4. Push only thoroughly checked business paths and sanitized summaries. Keep raw receipts, accounts, device or installation IDs, personal data, credentials, machine paths, raw logs, build artifacts, and design source assets in approved storage. Scan every added or changed file, Git object, and commit message for sensitive information in every round. Isolate blind-review snapshots from release branches so reviewers see only their frozen inputs and cannot read remote iteration records. External completion notices follow separate authorization.

With explicit publication authority, Main may use `scripts/publish_round.py` for prepared commits. `--ref` updates matching task branches. Use `--into` only for an authorized integration into the bound business target. Both can run in one atomic push on the same repository. Use the last module commit as `integrated_commit` for linear history, or the verified merge commit when histories diverged, verifying both current source and previous target are ancestors via `git merge-base --is-ancestor`. Take the previous remote SHA from the freshly fetched target, using `absent` only for explicitly new branches. Save actual target SHAs from the receipt and re-fetch to verify inclusion of the round’s code.

```sh
python3 scripts/publish_round.py --repo "$project_worktree" --remote origin \
  --ref "$code_branch" "$last_module_commit" "$previous_code_tip" \
  --ref "$results_branch" "$result_commit" "$previous_results_tip" \
  --into "$prepared_branch" "$business_branch" "$integrated_commit" "$previous_business_tip"
```
