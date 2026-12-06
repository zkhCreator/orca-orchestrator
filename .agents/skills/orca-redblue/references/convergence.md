# Convergence Control and Release Gating

Formal Red-Blue sign-off converges predictably by gating solely on release-blocking risk, scoping re-reviews to candidate deltas, routing rework directly through the rejecting group first, and enforcing hard round budgets before escalating to the user.

## Severity Rubric and Gate Threshold

Every confirmed finding is graded on a four-level rubric. Only verified `P0` and `P1` defects block gate progression and warrant `CHANGES_REQUIRED`.

| Severity | Criteria | Gate Effect |
| --- | --- | --- |
| `P0` | Security or authentication bypass, credential/data leak, data corruption or loss, irrecoverable migration/deploy failure, or broken startup/core path. | **Blocking** (`CHANGES_REQUIRED`). |
| `P1` | Confirmed violation of an explicit acceptance criterion on normal or realistic failure paths, wrong business state, regression, crash/hang on realistic input, or missing mandatory test/evidence. | **Blocking** (`CHANGES_REQUIRED`). |
| `P2` | Edge-case polish, rare compound corner cases outside primary criteria, non-security status-code preferences on synthetic control characters, or minor test/fixture hygiene. | **Non-blocking** (`advisory_findings` / Deferred Follow-up). |
| `P3` | Documentation wording, minor cosmetic or counter nits, and stylistic preferences. | **Non-blocking** (`advisory_findings` / Deferred Follow-up). |

- When a reviewer confirms **zero `P0`/`P1` findings** and all mandatory evidence is present, the reviewer returns `PASS` and records any `P2`/`P3` notes under `advisory_findings`.
- If a Round 1 candidate already has a confirmed `P0`/`P1` forcing rework, Main may bundle tightly localized, low-risk `P2` items into that rework batch only when doing so does not expand scope. When zero `P0`/`P1` remain, Main logs `P2`/`P3` items as **Deferred Follow-ups** and advances the gate.
- Disputed `P1` severity claims or suspected false positives go to the [Complex Adjudicator](agents/adjudicator.md) (`max`) on the same `candidate_id`. If a completed (non-`BLOCKED`) receipt contains only `P2`/`P3` items or findings explicitly marked `ruled_out` or `downgraded_non_blocking` by a verified Adjudicator ruling on that candidate, Main treats that receipt as gate-satisfying (`satisfied_non_blocking`) without forcing an unnecessary blind re-spin. Adjudication never overrides `BLOCKED` or missing mandatory evidence.

## Round 1 Full Audit vs. Round 2+ Delta Re-Review

- **Round 1 (`full` scope)**: All active reviewers audit the complete frozen candidate and batch every confirmed `P0`/`P1` defect in one pass.
- **Round 2+ (`delta` scope)**: Main freezes a **Delta Review Package** containing:
  1. The rework Git diff (`--no-renames`) from the prior reviewed candidate to the new `candidate_id`.
  2. A sanitized targeted defect ledger stating only each confirmed `P0`/`P1` issue ID, trigger condition, and expected behavior (with zero reviewer identities, model names, or prior verdicts).
  3. Updated verification evidence covering the fixes and adjacent regressions.
  4. A read-only reference to the full candidate snapshot solely for inspecting callers, interfaces, and boundaries.
- During Round 2+, reviewers verify each targeted fix and hunt for `P0`/`P1` regressions introduced by the diff. Unchanged code outside the rework diff blocks **only** on newly discovered `P0` defects or explicitly acceptance-breaking `P1` violations, never `P2`/`P3` findings. Implementers must apply minimal targeted fixes without opportunistic refactors outside the rework ledger.

## Defect-Class Invariant Testing

To stop repeated whack-a-mole rework within the same problem area, pair minimal code fixes with class-level invariant test coverage:

- **Upgrade point counterexamples to Defect-Class Invariant matrices**: When fixing a confirmed `P0`/`P1` defect, identify its defect class and add a compact parameterized/table-driven test covering sibling boundary variants of the **same invariant** plus every sibling entry point sharing that invariant — while keeping code edits strictly targeted without opportunistic refactors of unrelated modules:
  - *Input parsing & boundaries*: empty strings, Unicode/control whitespace, NUL bytes, oversized payloads, deeply nested structures, and resource/length caps.
  - *State transitions & cross-entry projection*: full legal/illegal transition table and shared validator/projection consistency across API, CLI, read projections, and UI render paths.
  - *Auth & revocation*: multi-session/multi-token revocation, stale credentials, and boundary role checks.
  - *Crash recovery & concurrency*: deterministic fault-injection / resume matrix across intermediate write checkpoints and swapped completion orders.
- **Pre-Round-1 Invariant Self-Test for High-Risk Modules**: Before freezing Code Round 1 on modules touching parsing/validation, auth/revocation, state machines, or crash-recovery/retry, the implementer runs a concise local invariant matrix so recurring defect classes are caught before independent review starts.
- **Real-Path Test Authenticity**: Regression and invariant tests must exercise the real production parser, validator, serializer, or state-transition entry point (verifying pre-fix failure and post-fix pass where reproducible) — never hand-crafted mock fixtures that bypass production validation rules.

## Rejecting-Group-First Convergence Loop

1. **Round 1**: Always runs **Group 1** (Gemini Red & Blue) in parallel first. Once both Group 1 roles satisfy the gate on the same `candidate_id` and blockers clear, Main dispatches **Group 2** (Astra Red & Blue) in parallel.
2. **Round 2+ after Group 2 rejection**: When Group 1 already passed on `group1_passed_candidate_id` and Group 2 returned confirmed `P0`/`P1` rework, Main dispatches **Group 2 first** on the Round 2+ Delta Review Package until Group 2 converges to `PASS` (or `satisfied_non_blocking`).
3. **Final Group 1 confirmation pass**: Once Group 2 passes on the converged candidate, Main dispatches **one final confirmation pass of Group 1** on the cumulative delta (`group1_passed_candidate_id -> converged_candidate_id`) before advancing the gate. If Group 1 finds a new `P0`/`P1` defect, Group 1 becomes the rejecting group for the next rework cycle.
4. **Delivery binding**: All four final Plan receipts and all four final Code receipts still bind strictly to the exact final approved `candidate_id`.

## Round Budgets and Circuit Breakers

Each stage enforces hard convergence budgets to prevent open-ended rework loops:

- **Default stage round budget (`max_rounds = 3`)**: Round 1 (`full`), Round 2 (`delta`), and Round 3 (`delta` in automatic **Convergence Mode**, where any remaining blocking defect escalates instead of spawning Round 4).
- **Same-root rework cap (`max_same_root_reworks = 2`)**: Reworking the same verified root issue ID across 2 rounds without closure trips the breaker (aligned with `confirmed_rework_rounds >= 2` in [Risk Routing](risk-routing.md)).
- **Non-monotonic convergence**: Two consecutive rework transitions without reducing the blocking defect count (`blocking_count >= round_blocking_history[-1] >= round_blocking_history[-2]` with `blocking_count > 0`) trips the breaker.
- **Consecutive infrastructure failures (`max_consecutive_infra_failures = 2`)**: Two consecutive infrastructure, transport, or host-environment failures (`exit 143`, disk exhaustion, unresponsive runtime) without an intervening clean step trips the breaker.

Tripping any breaker halts automatic rework dispatch immediately and pauses at a **Convergence Decision Gate** for user direction:

1. **Grant +1 Scoped Closure Round** — extend `max_rounds` by `1` strictly for verified `P0`/`P1` closure.
2. **Accept with Recorded Waivers / Follow-up Issues** — advance only with explicit user approval recorded alongside open items and `Deferred Follow-ups`.
3. **Split Scope / Decompose Run** — isolate remaining subsystems into separate bounded Runs.
4. **Abort / Re-architect** — stop the current Run while preserving all artifacts and receipts.

## Scope Decomposition and Mid-Run Scope Freeze

- **Intake and freeze decomposition check**: Before creating a Formal Red-Blue Run (and again at Plan and Code freeze), check candidate size and subsystem breadth via `check_convergence.py preflight`. If a single Run spans `>= 3` independent high-risk subsystems, or exceeds `120 KB` patch size, `15` changed files, or `1,500` changed lines, Main proposes splitting the work into independently verifiable Runs/PRs along module boundaries unless the user explicitly confirms monolithic coupling is unavoidable.
- **Mid-run scope freeze**: Once the Plan `candidate_id` is locked, feature scope and acceptance criteria are frozen for that Run. New requirements or blueprint expansions queue into a subsequent Run. Returning from the Code Gate to the Plan Gate is permitted only for a confirmed `P0`/`P1` plan infeasibility/contradiction or explicit user scope-reset approval.

## Payload Transport, Canonical Receipts, and Disk Hygiene

- **Snapshot-manifest-only transport (`> 64 KB`)**: Never inline patches or payloads exceeding `64 KB` into prompt text or ACP messages. Deliver large candidates strictly through an isolated read-only snapshot directory accompanied by a compact manifest listing file paths, byte sizes, and SHA-256 digests. Self-managed `agy acp` reviews must additionally use direct child-process stdio pipes (never FIFO or shell-pipeline interposition), bounded sequential paged MCP reads (`<= 7–8 KB` per page with exact marker ACK and coordinator audit verification), same-topology multi-page transport canaries, and sanitized frame-metadata tracing (`phase` and `request_id`) per [AGY ACP Transport](agy-acp-transport.md).
- **Canonical role slugs and receipt fields**: All four reviewers emit canonical slugs (`gemini-red`, `gemini-blue`, `astra-red`, `astra-blue`) and structured sections for `blocking_findings` (`P0`/`P1`), `advisory_findings` (`P2`/`P3`), and `pending_runtime_checks`. Main normalizes harmless display casing/separator differences (`"Astra Blue"` -> `astra-blue`) while still strictly verifying Orca dispatch provenance (`run_id`, `task_id`, `dispatch_id`) and `candidate_id`.
- **Host disk preflight and snapshot pruning**: Run `check_convergence.py preflight` before creating snapshots or launching heavy test suites (`>= 2048 MiB` free by default; `>= 5120 MiB` when `--container-tests` is active for Docker/browser suites). After each round settles and workers are released via `orca orchestration worker-release`, prune superseded intermediate read-only snapshots and disposable round build caches while keeping final candidate artifacts and raw receipts intact.

## Authorized Convergence Override on Resume

Resuming an existing Run preserves its recorded configuration by default. However, when a paused or non-converging Run is stalled under earlier rules, the user may explicitly authorize adopting this convergence protocol (severity gate, Round 2+ delta scope, rejecting-group-first ordering, and closure-round circuit breaker) from the next incomplete gate forward. Main records that authorization and updated parameters in the Run checkpoint before dispatching.

## Local Convergence Checker

Run [check_convergence.py](../scripts/check_convergence.py) from the repository root (`$orca_redblue` refers to the skill directory):

```sh
python3 -B "$orca_redblue/scripts/check_convergence.py" preflight --path "$worktree" --patch "$frozen_code_patch" --container-tests
python3 -B "$orca_redblue/scripts/check_convergence.py" evaluate --state "$round_state_json"
```

- `preflight` exits `0` when all checks pass, `1` when warnings (`disk_low`, `inline_payload_exceeded`, `oversized_candidate_split_recommended`) are emitted, and `2` on invalid inputs or unreadable paths/patches.
- `evaluate` exits `0` for `advance_gate`, `wait_or_dispatch`, or `rework`; exits `1` for `pause_circuit_breaker`, `hold_blocked`, or `hold_verification`; and exits `2` on malformed JSON, duplicate active roles, or schema violations.
