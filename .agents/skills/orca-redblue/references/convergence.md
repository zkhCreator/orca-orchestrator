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
- During Round 2+, reviewers verify each targeted fix and hunt for `P0`/`P1` regressions introduced by the diff. Unchanged code outside the rework diff blocks **only** on newly discovered `P0` defects or explicitly acceptance-breaking `P1` violations, never `P2`/`P3` findings. Implementers must apply minimal targeted fixes without opportunistic refactors of unrelated modules; consolidating a violated invariant across sibling branches of the affected `enum`/`switch` into a single shared helper is **mandatory root-cause remediation**, not scope expansion.

## Orthogonal Invariant-Driven Convergence (`invariant_driven` Profile)

When `check_review_risk.py` outputs `"profile": "invariant_driven"` (or `Plan Author`/`Plan Red` upgrades `standard -> invariant_driven` before Plan Gate lock / scope freeze), combine compact formal specification with real-path combinatorial verification to eliminate multi-round rework:

- **Plan Stage `Orthogonal Invariant Spec` (`invariant_spec_sha256`)**: Keep the spec concise and tabular to respect AGY ACP pagination and verdict budgets. Before writing axes, audit the target repository's `AGENTS.md` and existing persistence/protocol contracts (for example, confirmed-absence or disconnected-state rules). Every frozen `invariant_driven` Plan must include:
  1. **Input Axes Inventory**: Mutually exclusive, collectively exhaustive partitions for each orthogonal input dimension (including empty, invalid, boundary, dormant, and failure values).
  2. **Single-Point-of-Enforcement Orthogonal Factoring**: Domain-agnostic three-stage separation — `Input Normalization -> Orthogonal Invariant Predicates (single source of truth; duplicating an invariant across switch/enum arms is forbidden) -> Surface/Side-Effect Projection`.
  3. **Global Invariants, Symmetry & Numeric/Tie Laws**: Stable IDs (`I1`, `I2`, ...) specifying `forall x: P(x) => Q(x)` laws, cross-axis symmetry, exact zero vs. positive vs. nil admissibility, and tie-breaking / rounding order.
  4. **Executable Combinatorial Matrix Contract**: Target axis cross-product, minimum matrix case count, and real production entry points (including downstream callers/projections, never validation-bypassing mocks).
- **Independent `Spec-to-Test Author` & Cryptographic Test-Contract Lock (`round >= 1`, default for `invariant_driven`)**: After Plan Gate lock (and after freezing a minimal Contract Skeleton when new public or slice-boundary signatures are required), Main dispatches an isolated [Spec-to-Test Author](agents/test-author.md) (`<review model>`, `max`) — strictly isolated from the Implementer — to translate the frozen `Combinatorial Matrix Contract` into real-path acceptance tests scoped acyclically to each `slice_id` (plus Cross-Slice Integration tests run at the Delivery integration gate). Main hashes and locks those test files via `check_convergence.py test-contract-hash` (`locked_test_contract_sha256`). On **every** Code round (`round >= 1`), the Implementer must satisfy the locked test contract without altering or weakening locked files (`observed_test_contract_sha256 == locked_test_contract_sha256`) and supply `matrix_evidence_sha256` and `matrix_case_count` (`>= 1`); tampering or missing digests returns `test_contract_sha256_mismatch` / `hold_prerequisite`. Resumed pre-`v2-full` Runs may set `"test_contract_lock_mode": "legacy_v2_lite"` to waive lock fields while keeping all other gates active. Blind Code reviewers also audit the locked Spec-to-Test assertions alongside production code rather than treating them as infallible.
- **`spec_test_dispute` Escape Hatch & Cap (`max_test_contract_disputes = 1`)**: If the Implementer determines a locked Spec-to-Test assertion contradicts frozen requirements or the approved Plan, it must NOT silently edit the test file; it files a `spec_test_dispute` to Main (`test_contract_dispute_status = "open"` → `hold_dispute`). Main routes the dispute to the [Complex Adjudicator](agents/adjudicator.md) (`max`): `resolved_update_test` instructs `Spec-to-Test Author` to revise only the disputed assertion and re-lock `locked_test_contract_sha256`, while `resolved_fix_code` keeps the lock unchanged and returns the failure to the Implementer. Exceeding `max_test_contract_disputes = 1` trips `test_contract_dispute_cap_reached` at the Convergence Decision Gate.
- **Rework Sibling-Branch Audit (`round >= 2`)**: When dispatching rework, Sol `medium` Main cites the frozen Spec's broken **Invariant ID** and **Axis Inventory** (not just a single counterexample). The `max` implementer must unify any duplicated branch invariant, add any extra confirmed `P0`/`P1` regressions in separate non-locked test files covering sibling boundary variants and entry points, and return a mandatory **Sibling-Branch & Downstream-Caller Audit Table** (`sibling_audit_sha256` and non-empty `audited_sibling_branches`) proving every sibling `enum`/`switch` case and downstream projection was checked before/after fix.
- **Defect-Class Testing on Standard High-Risk Modules**: Even outside `invariant_driven`, modules touching parsing/validation, auth/revocation, state machines, or crash-recovery/retry run a concise local invariant matrix before Code Round 1 and upgrade confirmed `P0`/`P1` defects to parameterized real-path regression tables.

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
- **Test-contract dispute cap (`max_test_contract_disputes = 1`)**: Filing more than 1 `spec_test_dispute` against locked Spec-to-Test assertions (`test_contract_dispute_count > max_test_contract_disputes`) trips `test_contract_dispute_cap_reached`.

Tripping any breaker halts automatic rework dispatch immediately and pauses at a **Convergence Decision Gate** for user direction:

1. **Grant +1 Scoped Closure Round** — extend `max_rounds` by `1` strictly for verified `P0`/`P1` closure.
2. **Accept with Recorded Waivers / Follow-up Issues** — advance only with explicit user approval recorded alongside open items and `Deferred Follow-ups`.
3. **Split Scope / Decompose Run** — isolate remaining subsystems into separate bounded Runs.
4. **Abort / Re-architect** — stop the current Run while preserving all artifacts and receipts.

## Scope Decomposition, Contract-Slice Alignment, and Mid-Run Scope Freeze

- **Intake and freeze decomposition check**: Before creating a Formal Red-Blue Run (and again at Plan and Code freeze), check candidate size and subsystem breadth via `check_convergence.py preflight`. If a single Run spans `>= 3` independent high-risk subsystems, or exceeds `120 KB` patch size, `15` changed files, or `1,500` changed lines, Main proposes splitting the work into independently verifiable Runs/PRs along module boundaries unless the user explicitly confirms monolithic coupling is unavoidable.
- **Contract-slice implementation alignment & Cross-Slice Integration Gate**: When coupled subdomains remain in one Run and the approved Plan partitions them into explicit `slice_id` deliverables, **implementation must use the exact same `slice_id` boundaries as code review** (never monolithic implementation followed by post-hoc review slicing). The Plan must declare shared contract types, an acyclic slice dependency DAG (preventing circular cross-slice test dependencies), per-slice round tracking (`slice_id`), and a mandatory **Cross-Slice Integration Verification Gate** covering cross-slice assembly/projections before Delivery.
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
python3 -B "$orca_redblue/scripts/check_convergence.py" test-contract-hash --root "$worktree" --files Tests/MatrixTests.swift [--expected "$locked_test_contract_sha256"]
python3 -B "$orca_redblue/scripts/check_convergence.py" evaluate --state "$round_state_json"
```

- `preflight` exits `0` when all checks pass, `1` when warnings (`disk_low`, `inline_payload_exceeded`, `oversized_candidate_split_recommended`) are emitted, and `2` on invalid inputs or unreadable paths/patches.
- `test-contract-hash` sorts relative file paths inside `--root` deterministically, hashes raw bytes into a canonical aggregate `test_contract_sha256`, exits `0` on match (`--expected` optional), `1` on `--expected` mismatch, and `2` on traversal, symlinks escaping `--root`, duplicates, or invalid arguments.
- `evaluate` exits `0` for `advance_gate`, `wait_or_dispatch`, or `rework`; exits `1` for `pause_circuit_breaker`, `hold_blocked`, `hold_dispute`, `hold_prerequisite`, or `hold_verification`; and exits `2` on malformed JSON, duplicate active roles, contradictory dispute fields, invalid/whitespace-padded digest/slice fields, or schema violations.
- When `invariant_driven: true` is set in `$round_state_json`, `evaluate` enforces `consecutive_infra_failures > test_contract_dispute_cap_reached > hold_blocked (across active groups) > hold_dispute > hold_prerequisite > per-group gating`. Prerequisites checked before `wait_or_dispatch` or `advance_gate` are: `invariant_spec_sha256` (unpadded 64-hex) for both `plan` and `code` stages; when `stage == "code"` and `test_contract_lock_mode == "enforced"` (the default; `"legacy_v2_lite"` is strictly for resumed pre-`v2-full` Runs), `locked_test_contract_sha256` == `observed_test_contract_sha256` (mismatch emits `test_contract_sha256_mismatch`); `matrix_evidence_sha256` plus `matrix_case_count >= 1` for **all** `code` rounds (`round >= 1`); and `sibling_audit_sha256` plus non-empty `audited_sibling_branches` for `code` `round >= 2`. Passing evaluations echo the verified lock mode, digests, counts, and branches under `verified_prerequisites`. Optional `slice_id` tags per-slice evaluations in multi-slice Runs.
