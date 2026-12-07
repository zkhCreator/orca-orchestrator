---
name: orca-redblue
description: Risk-based development and review orchestration skill for Orca Main. Supports direct implementation, AGY local review, dual-model-family formal red-blue sign-off, route blind evaluation, deployment preflight, resuming existing Runs, and temporary Orca review project cleanup.
---

# Orca Main Intake and Review

See [Main Role Spec](references/agents/main.md) for Main's intake, adjudication, and delivery responsibilities.

## New Requests

Main determines the acceptance scope from the original requirements and repository rules. [Risk Routing](references/risk-routing.md) defines the checks before dispatch and when freezing code. Ask the user only for ambiguities that change the deliverable and cannot be resolved from existing materials.

- When the goal is clear, reversible, and verifiable from normal entry points, default to **Direct Implementation**. The current agent modifies, verifies, and delivers directly. When effort tiers are selectable, use Sol `medium` for localized styling, copy, or single-point fixes, Sol `high` for standard planning and implementation, and Sol `xhigh` for identified complex implementation.
- When a specific risk warrants independent judgment before or during implementation, use **Local Review**, delegating only that question to [one reviewer](#local-review). Other independently verifiable work may continue.
- When the user explicitly requests Formal Red-Blue, the repository mandates it, or picking the wrong critical design would cause hard-to-recover consequences and truly requires independent plan review before implementation, follow the [Formal Red-Blue Flow](references/formal-review.md) and [Convergence Control](references/convergence.md). Run the 7-field risk check (`check_review_risk.py`, emitting deterministic `"profile": "invariant_driven" | "standard"` from `high_dimensional_decision_logic` and `confirmed_rework_rounds`, with `--legacy-v1` strictly for resumed pre-v2 Runs) and intake decomposition check (`>= 3` independent high-risk subsystems, `> 120 KB` patch, `> 15` files, or `> 1,500` changed lines; plus `--snapshot-dir` for `> 120 KB` snapshot sharding checks) before creating monolithic Runs. Under `invariant_driven`, enforce a compact Plan `Orthogonal Invariant Spec` (`invariant_spec_sha256`), an optional/enforced versioned [Decision Contract](references/decision-contract.md) checked via `check_decision_contract.py` (`G0`–`G4`, `hold_clarification` for unresolved semantic gaps, `hold_prerequisite` for structural/version gaps), contract-slice implementation alignment (`slice_id` + Cross-Slice Integration Gate), Contract Skeleton (when new boundary signatures are needed) followed by an isolated [Spec-to-Test Author](references/agents/test-author.md) and cryptographic SHA-256 test-contract lock (`check_convergence.py test-contract-hash`, `locked_test_contract_sha256` == `observed_test_contract_sha256`), `spec_test_dispute` adjudication (`max_test_contract_disputes = 1`, `hold_dispute`), combinatorial matrix evidence (`matrix_evidence_sha256`, `matrix_case_count >= 1`) on every Code round, Round 2+ sibling-branch audit (`sibling_audit_sha256`, `audited_sibling_branches`), optional orthogonal parallel sharded review (`review_shards` + `shard_id` for oversized single subsystems), `hold_prerequisite` and `hold_incomplete_review` gating in `check_convergence.py`, `P0`/`P1` severity gating (`P2`/`P3` deferred), Round 2+ delta re-review, rejecting-group-first convergence, and hard round-budget circuit breakers.

Both Direct Implementation and Local Review stay within the current task. Only new requests entering Formal Red-Blue create a Run. For new formal Runs, Sol `medium` is the default Main for intake, dispatch, receipt handling, and gate progression. Use scripts (`check_review_risk.py`, `check_decision_contract.py`, `check_convergence.py`) for mechanical checks and dispatch complex evidence or severity disputes to a [separate `max` session](references/formal-review.md#complex-adjudication) under the same Run. Every path follows the target repository's Git, credential, acceptance, and mandated sign-off rules. Commits, pushes, and external notifications proceed according to the current authorization.

## Local Review

Prefer **Orchestrator** in Google's official Antigravity CLI `agy`. Start a fresh read-only session and verify the actual route. When the planner model is selectable, start with Neon `Medium` and use `High` when reasoning through complex states. Verify the actually selectable names or identifiers for the current account with `agy models`. [Google Official Documentation](https://antigravity.google/docs/models#orchestrator)

Provide the reviewer with [Local Reviewer Spec](references/agents/local-reviewer.md), the original requirements, a single decidable risk question, relevant code changes, and existing verification evidence. Main verifies findings from actual entry points or candidate artifacts and owns fixes and validation.

When AGY Orchestrator is unavailable, an ordinary Local Review may go to a new independent read-only session, and using the same model as the implementer is permitted. If the user or repository mandates a specific reviewer, follow that mandate. State the actual reviewer and verification results upon delivery. Gemini reviews in the formal flow follow that flow's AGY recovery rules. Programmatic or self-managed `agy acp` sessions must follow [AGY ACP Transport](references/agy-acp-transport.md) (direct child-process stdio pipes without FIFO or shell-pipeline interposition, `<= 7 KB` (`7000`-byte) bounded paged and targeted MCP snapshot reads, explicit per-phase deadlines, and sanitized frame-metadata tracing).

## Project Initialization, Preflight, Trial Run, and Resume

When asked to initialize `orca-redblue` for a target repository, follow [Project Initialization](references/project-initialization.md), including the file-organization convention. Initialization updates project rules as needed; a request for read-only preflight alone never does so.

For first-time deployment preflight, full-flow validation in a temporary repository, and resuming an existing formal Run, start directly at [the corresponding entry](references/formal-review.md#intake-and-preflight). Resuming uses the original `run_id` and completed sign-off records, and may adopt [Convergence Control](references/convergence.md#authorized-convergence-override-on-resume) from the next incomplete gate forward when explicitly authorized by the user.

Read [Same-Candidate Route Blind Evaluation](references/route-evaluation.md) only when the task requires measuring tier downgrades or seat reductions. Evaluation receipts are used solely to evaluate routes.

## Temporary Project Cleanup

When receiving an Orca project cleanup request, or when temporary projects created during the current review round need wrap-up, follow [Temporary Project Cleanup](references/project-cleanup.md) to verify ownership, preview the project list, and verify cleanup outcomes. Existing imported projects and projects still in use are protected under that workflow.
