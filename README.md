English | [中文](README.zh-CN.md)

# Orca Orchestrator

`orca-redblue` is a development and review skill for **Orca Main**. Main receives a request and routes it by risk into direct implementation, local review, or a full dual-model-family red-blue formal review.

[Installation](INSTALL.md) · [Skill Entry](.agents/skills/orca-redblue/SKILL.md) · [Formal Red-Blue Flow](.agents/skills/orca-redblue/references/formal-review.md)

## Usage

Invoke `$orca-redblue` in an Orca Codex session inside the target repository, attaching the original requirements, acceptance criteria, and constraints.

| Path | When to Use | How It Proceeds |
| --- | --- | --- |
| Direct Implementation | Goal is clear, reversible, and verifiable from normal entry points | The current agent implements, verifies, and delivers. |
| Local Review | A specific risk warrants independent judgment | Main delegates read-only review to AGY Orchestrator first, verifies findings, and delivers. |
| Formal Red-Blue | Requested by user/repo, or critical design needs independent sign-off | Plan must pass all 4 reviewers before coding; code must pass required tests and all 4 reviewers before delivery. |

New formal Runs use **Sol `medium`** for Main. Main handles dispatches, receipts, and gate progression, guided by [Convergence Control](.agents/skills/orca-redblue/references/convergence.md). Before creating monolithic Runs, Main runs the 7-field risk check (`check_review_risk.py`, outputting `"profile": "invariant_driven" | "standard"` and `"governance_tier": "L1_standard" | "L2_scoped_invariant" | "L3_full_contract"`, with `--legacy-v1` strictly for resumed pre-v2 Runs) and intake decomposition bounds (`>= 3` high-risk subsystems, `> 120 KB`, `> 15` files, or `> 1,500` lines). `L2_scoped_invariant` (`scoped_lite`) handles reversible/local high-dimensional logic or state machines with a single-source compact spec or thin factored `tables[]` Delta Contract plus Implementer-authored executable Oracle/PBT/MBT verification (`matrix_evidence_sha256`, `matrix_case_count >= 1`) without requiring a separate `Spec-to-Test Author` lock. `L3_full_contract` (`enforced`, for irreversible access/data/public-contract risk or `confirmed_rework_rounds >= 2`) pairs a factored `tables[]` [Decision Contract](.agents/skills/orca-redblue/references/decision-contract.md) (`check_decision_contract.py` enforcing `G0`–`G4`, single-source `render-md`, complexity smell warnings/`--strict-complexity`, and `hold_clarification` targeted Grill-me) with contract-slice alignment (`slice_id` + Cross-Slice Integration Gate), Contract Skeleton (as needed), and an isolated [Spec-to-Test Author](.agents/skills/orca-redblue/references/agents/test-author.md) whose Oracle/PBT/MBT or acceptance suite is hash-locked via `check_convergence.py test-contract-hash` (`locked_test_contract_sha256` == `observed_test_contract_sha256`; silent edits block with `test_contract_sha256_mismatch`, while genuine test conflicts route through `spec_test_dispute` → `hold_dispute` / `max_test_contract_disputes = 1`). Both `invariant_driven` tiers verify evidence on every Code round and enforce Round 2+ sibling-branch invariant consolidation and audit (`sibling_audit_sha256`, `audited_sibling_branches`) via `check_convergence.py` (`hold_prerequisite`, `hold_clarification`, `hold_incomplete_review`, plus `preflight` `--snapshot-budget-kb` / `--decision-contract` duplication and complexity guards). When reviewed scope has zero `P0`/`P1` defects and only specific acceptance cases remain unexecuted, `CONDITIONAL_PASS_PENDING_EVIDENCE` holds at `hold_evidence_gap` and closes deterministically via `check_acceptance.py` + `supplemental_evidence_closures` (`satisfied_evidence_closed` or `MISMATCH -> rework`) without re-spinning passing reviewers. Unresolved evidence conflicts, `P1` severity disputes, or `spec_test_dispute` escalations go to a [separate `max` session](.agents/skills/orca-redblue/references/formal-review.md#complex-adjudication) in the same Run. Round 1 runs **Gemini Red & Blue** in parallel, then **Astra Red & Blue** in parallel on full frozen inputs (`> 64 KB` via read-only snapshot manifest only). Only confirmed `P0`/`P1` defects block and force rework (`P2`/`P3` items become Deferred Follow-ups). Round 2+ uses minimal **Delta Re-Review**, routes directly through the rejecting group first followed by one final Group 1 cumulative-delta confirmation pass, and pauses at a **Convergence Decision Gate** if any circuit breaker trips (`max_rounds = 3`, `max_same_root_reworks = 2`, non-monotonic convergence, `2` consecutive infra failures, or `max_test_contract_disputes = 1`).

## End-to-End UML

### Activity Flow (UML Activity Diagram)

```mermaid
flowchart TD
    Start(["Request Received · $orca-redblue"]) --> EntryType{"Entry Mode"}

    EntryType -->|"First-Time Setup / Preflight"| Preflight["Check repo rules, orca/codex/agy status, model catalogs, and isolation"]
    Preflight --> PreflightReport(["Read-Only Preflight Report · No Run or Task Created"])

    EntryType -->|"Temporary Project Cleanup"| CleanupOnly["Run cleanup_projects.py to preview and verify ownership"]
    CleanupOnly --> CleanupEnd(["Delete or hide temporary projects and re-verify state"])

    EntryType -->|"Resume Existing Run"| Resume["Reconcile Tasks, Workers, receipts, and optional convergence override via run_id"]
    Resume --> ResumeGate{"Incomplete Gate"}
    ResumeGate -->|"Plan Gate Open"| PlanPrereq
    ResumeGate -->|"Code Gate Open"| CodePrereq
    ResumeGate -->|"Delivery Only"| CrossSlice

    EntryType -->|"New Development Request"| RiskAssess["Risk Classification · check_review_risk.py & 7 business risk facts"]
    RiskAssess --> RouteChoice{"Select Execution Path"}

    RouteChoice -->|"Direct Implementation"| DirectWork["Current agent picks Sol medium / high / xhigh by complexity & edits/tests"]
    DirectWork --> DirectVerify["Verify from normal entry points"]
    DirectVerify --> DirectDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Local Review"| LocalRev["Start isolated read-only session · Prefer AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main verifies findings, fixes issues, and validates from entry points"]
    MainVerifyLocal --> LocalDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Formal Red-Blue"| ScopeSplit{"Oversized or 3+ Subsystems?"}
    ScopeSplit -->|"Split Proposed & Accepted"| SplitRuns["Decompose into bounded independent Runs/PRs"]
    SplitRuns --> RunCreate
    ScopeSplit -->|"Bounded or Monolithic Confirmed"| RunCreate["Main · Sol medium · Create Run and record routes, baseline, and notification authorization"]
    RunCreate --> PlanGate

    subgraph PlanGate["Plan Stage (Plan Gate)"]
        PlanAuthor["Plan Author · Codex review model max writes plan (Orthogonal Invariant Spec if invariant_driven)"] --> FreezePlan["Main freezes plan candidate_id, invariant_spec_sha256 & isolated snapshots"]
        FreezePlan --> PlanPrereq{"Prerequisites Met? · check_convergence.py"}
        PlanPrereq -->|"Missing invariant_spec_sha256"| PlanHoldPrereq["Hold · hold_prerequisite -> Author supplies spec"]
        PlanHoldPrereq --> FreezePlan
        PlanPrereq -->|"Ready"| PlanReviewEntry{"Round 1 Full or Rejecting-Group-First Delta?"}
        PlanReviewEntry -->|"Round 1 or Group 1 Rejected"| PlanGroup1["Group 1 Parallel Blind Review · Gemini Red & Blue (agy)"]
        PlanReviewEntry -->|"Round 2+ Group 2 Rejected"| PlanGroup2["Group 2 Parallel Blind Review · Astra Red & Blue (Codex max)"]
        PlanGroup1 --> PlanG1Check{"Group 1 P0/P1 Gate · check_convergence.py"}
        PlanG1Check -->|"AGY quota"| PlanG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        PlanG1Check -->|"Missing evidence"| PlanEvidence["Dispatch targeted verification · hold gate"]
        PlanG1Check -->|"Conflict or P1 dispute"| PlanAdjudication["Dispatch max adjudicator · hold gate"]
        PlanG1Check -->|"Other blocker"| PlanBlocked(["Preserve state & verified receipts · BLOCKED"])
        PlanG1Recover --> PlanG1Wait(["Blocked Pending Recovery"])
        PlanG1Check -->|"Confirmed P0/P1 or escalate invariant_driven"| PlanBreaker{"Circuit Breaker Tripped?"}
        PlanG1Check -->|"0 P0/P1 · Log P2/P3"| PlanG1Done{"Group 2 Also Satisfied?"}
        PlanG1Done -->|"No · Proceed to Group 2"| PlanGroup2
        PlanG1Done -->|"Yes · Confirmation Complete"| PlanApproved["Lock approved Plan ID & freeze scope"]
        PlanGroup2 --> PlanG2Check{"Group 2 P0/P1 Gate · check_convergence.py"}
        PlanG2Check -->|"Missing evidence"| PlanEvidence
        PlanG2Check -->|"Conflict or P1 dispute"| PlanAdjudication
        PlanG2Check -->|"Other blocker"| PlanBlocked
        PlanG2Check -->|"Confirmed P0/P1 or escalate invariant_driven"| PlanBreaker
        PlanBreaker -->|"Tripped (3 rounds / same-root 2 / non-mono / 2 infra)"| PlanDecision(["Pause at Convergence Decision Gate · 4 User Options"])
        PlanBreaker -->|"Within Budget"| PlanRework["Plan Author applies minimal scoped fix & freezes Delta Package"]
        PlanRework --> FreezePlan
        PlanG2Check -->|"0 P0/P1 · Log P2/P3"| PlanG2Done{"Group 1 Bound to Final ID?"}
        PlanG2Done -->|"Yes · Round 1 Complete"| PlanApproved
        PlanG2Done -->|"No · Round 2+ Final Confirm"| PlanGroup1
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["Code Stage (Code Gate · Per Plan slice_id)"]
        CodeBridge["Spec-to-Test Author · Codex max writes locked matrix tests (+ Contract Skeleton if needed)"] --> CodeLock["Main locks locked_test_contract_sha256 via check_convergence.py test-contract-hash"]
        CodeLock --> CodeImpl["Implementer · Codex impl model max implements per slice_id & runs locked matrix tests"]
        CodeImpl --> CodePreflight["Risk Re-check & Host/Payload Preflight · check_convergence.py preflight"]
        CodePreflight --> FreezeCode["Main freezes Code ID, digests (observed_test_contract / matrix_evidence / sibling_audit) & snapshot"]
        FreezeCode --> CodeDispute{"Open spec_test_dispute? · check_convergence.py"}
        CodeDispute -->|"Dispute cap exceeded"| CodeDecision
        CodeDispute -->|"Open dispute · hold_dispute"| CodeAdjudicateTest["Complex Adjudicator max rules resolved_update_test / resolved_fix_code"]
        CodeAdjudicateTest -->|"resolved_update_test"| CodeAuthorUpdate["Spec-to-Test Author updates disputed assertion & Main re-locks SHA-256"]
        CodeAuthorUpdate --> CodeImpl
        CodeAdjudicateTest -->|"resolved_fix_code"| CodeImpl
        CodeDispute -->|"No open dispute"| CodePrereq{"Prerequisites Met? · check_convergence.py"}
        CodePrereq -->|"Missing or mismatch · hold_prerequisite"| CodeHoldPrereq["Hold · hold_prerequisite -> Implementer / Test Author supplies evidence"]
        CodeHoldPrereq --> CodePreflight
        CodePrereq -->|"Ready"| CodeReviewEntry{"Round 1 Full or Rejecting-Group-First Delta?"}
        CodeReviewEntry -->|"Round 1 or Group 1 Rejected"| CodeGroup1["Group 1 Parallel Blind Review · Gemini Red & Blue (agy)"]
        CodeReviewEntry -->|"Round 2+ Group 2 Rejected"| CodeGroup2["Group 2 Parallel Blind Review · Astra Red & Blue (Codex max)"]
        CodeGroup1 --> CodeG1Check{"Group 1 P0/P1 Gate · check_convergence.py"}
        CodeG1Check -->|"AGY quota"| CodeG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        CodeG1Check -->|"Missing evidence"| CodeEvidence["Dispatch targeted verification · hold gate"]
        CodeG1Check -->|"Conflict or P1 dispute"| CodeAdjudication["Dispatch max adjudicator · hold gate"]
        CodeG1Check -->|"Other blocker"| CodeBlocked(["Preserve state & verified receipts · BLOCKED"])
        CodeG1Recover --> CodeG1Wait(["Blocked Pending Recovery"])
        CodeG1Check -->|"Confirmed P0/P1"| CodeBreaker{"Circuit Breaker Tripped?"}
        CodeG1Check -->|"0 P0/P1 · Log P2/P3"| CodeG1Done{"Group 2 Also Satisfied?"}
        CodeG1Done -->|"No · Proceed to Group 2"| CodeGroup2
        CodeG1Done -->|"Yes · Confirmation Complete"| CodeApproved["Code Sign-off Complete"]
        CodeGroup2 --> CodeG2Check{"Group 2 P0/P1 Gate · check_convergence.py"}
        CodeG2Check -->|"Missing evidence"| CodeEvidence
        CodeG2Check -->|"Conflict or P1 dispute"| CodeAdjudication
        CodeG2Check -->|"Other blocker"| CodeBlocked
        CodeG2Check -->|"Confirmed P0/P1"| CodeBreaker
        CodeBreaker -->|"Tripped (3 rounds / same-root 2 / non-mono / 2 infra)"| CodeDecision(["Pause at Convergence Decision Gate · 4 User Options"])
        CodeBreaker -->|"Within Budget"| ScopeFrozen{"P0/P1 Plan Infeasible or User Reset?"}
        ScopeFrozen -->|"Yes"| PlanRework
        ScopeFrozen -->|"No · Scope Frozen"| CodeRework["Implementer consolidates sibling branches, audits & re-runs combinatorial matrix"]
        CodeRework --> CodePreflight
        CodeG2Check -->|"0 P0/P1 · Log P2/P3"| CodeG2Done{"Group 1 Bound to Final ID?"}
        CodeG2Done -->|"Yes · Round 1 Complete"| CodeApproved
        CodeG2Done -->|"No · Round 2+ Final Confirm"| CodeGroup1
    end

    CodeApproved --> Delivery

    subgraph Delivery["Delivery & Closure"]
        CrossSlice["Run Cross-Slice Integration Verification Gate (when Run is sliced)"] --> Collect8["Verify 4 Plan + 4 Code matching sign-offs, final tests & Deferred Follow-ups"]
        Collect8 --> Publish["Inspect per-module commits & integrate/push via publish_round.py"]
        Publish --> StopCmds["Stop background commands, worker-release & prune intermediate snapshots"]
        StopCmds --> Notify["Deduplicate by run_id & send authorized notification (or Main preview only)"]
        Notify --> CleanTemp["Clean up unused temporary Orca projects"]
    end

    CleanTemp --> Delivered(["Delivered & Closed"])
```

### Formal Red-Blue Multi-Agent Sequence (UML Sequence Diagram)

```mermaid
sequenceDiagram
    autonumber
    actor User as User
    participant Main as Orca Main (Sol medium)
    participant Author as Plan Author / Implementer (Codex max)
    participant TestAuthor as Spec-to-Test Author (Codex max)
    participant GRed as Gemini Red (agy)
    participant GBlue as Gemini Blue (agy)
    participant ARed as Astra Red (Codex max)
    participant ABlue as Astra Blue (Codex max)
    participant Judge as Complex Adjudicator (Codex max)
    participant Repo as Target Repo / Remote / Notifier

    User->>Main: Submit request, acceptance criteria & constraints ($orca-redblue)
    Main->>Main: Risk check, scope split check & host preflight (check_review_risk.py & check_convergence.py)
    Main->>Main: Create bounded Run(s) via orca orchestration run-create

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: Plan Stage (Round 1 Full · Round 2+ Delta & Rejecting-Group-First · Orthogonal Spec if invariant_driven)
        Main->>Author: Dispatch Plan task (review model max · escalate invariant_driven if needed)
        Author-->>Main: Return plan draft (+ Orthogonal Invariant Spec & slice_id DAG)
        Main->>Main: Freeze Plan ID, verify invariant_spec_sha256 (hold_prerequisite if missing) & snapshots

        par Group 1 Parallel Blind Review (Plan)
            Main->>GRed: Snapshot + Gemini Red spec (P0-P3 + axis/invariant audit)
            Main->>GBlue: Snapshot + Gemini Blue spec (P0-P3 + 1:1 matrix trace)
        end
        GRed-->>Main: Plan receipt (gemini-red · blocking vs advisory)
        GBlue-->>Main: Plan receipt (gemini-blue · blocking vs advisory)

        alt AGY quota exhausted
            Main->>Main: Apply AGY recovery to affected task
        else Unresolved conflict or P1 severity dispute
            Main->>Judge: Dispatch read-only adjudication on current Plan ID
            Judge-->>Main: Ruling (confirmed_blocking / downgraded_non_blocking / ruled_out / pending)
        else Confirmed P0/P1 or Plan Red escalates invariant_driven
            Main->>Author: Minimal scoped rework (+ Invariant Spec sync) & freeze Delta Package
        else Circuit breaker tripped
            Main-->>User: Pause at Convergence Decision Gate (4 options)
        else Group 1 satisfies P0/P1 gate
            par Group 2 Parallel Blind Review (Plan)
                Main->>ARed: Same snapshot + Astra Red spec
                Main->>ABlue: Same snapshot + Astra Blue spec
            end
            ARed-->>Main: Plan receipt (astra-red)
            ABlue-->>Main: Plan receipt (astra-blue)
            Note over Main: If Group 2 rejects on P0/P1 or Plan Red escalates invariant_driven, Round 2+ re-verifies Group 2 first on delta, then runs 1 final Group 1 cumulative-delta confirm pass. Lock Plan ID & freeze scope.
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: Code Stage & Delivery (Per slice_id · Locked Spec-to-Test R1+ · Sibling Audit R2+ · Cross-Slice Gate)
        Main->>Author: Freeze minimal Contract Skeleton when new boundary signatures are needed
        Main->>TestAuthor: Dispatch isolated Spec-to-Test Author (review model max · per slice_id)
        TestAuthor-->>Main: Return real-path matrix test files & red-baseline evidence
        Main->>Main: Lock locked_test_contract_sha256 via check_convergence.py test-contract-hash
        Main->>Author: Dispatch slice implementation task (impl model max · child worktree per slice_id)
        Author-->>Main: Return slice commits, matrix_evidence_sha256 & observed_test_contract_sha256 (or spec_test_dispute)
        opt Open spec_test_dispute (hold_dispute · max_test_contract_disputes = 1)
            Main->>Judge: Dispatch read-only adjudication on locked test vs frozen Plan
            Judge-->>Main: Ruling (resolved_update_test -> TestAuthor re-locks | resolved_fix_code -> Implementer fixes)
        end
        Main->>Main: Code risk re-check, preflight & check_convergence.py gate (hold_prerequisite if mismatch/missing)

        alt Round 1 or Group 1 Rejected
            par Group 1 Parallel Blind Review (Code)
                Main->>GRed: Frozen package / manifest + Gemini Red spec
                Main->>GBlue: Frozen package / manifest + Gemini Blue spec
            end
            GRed-->>Main: Code receipt (gemini-red)
            GBlue-->>Main: Code receipt (gemini-blue)
            Note over Main: Once Group 1 passes P0/P1 gate, dispatch Group 2.
        else Round 2+ after Group 2 Rejection
            par Rejecting-Group-First Delta Review (Group 2)
                Main->>ARed: Delta Package + Astra Red spec
                Main->>ABlue: Delta Package + Astra Blue spec
            end
            ARed-->>Main: Delta Code receipt (astra-red)
            ABlue-->>Main: Delta Code receipt (astra-blue)
            opt Group 2 satisfies P0/P1 gate
                par Final Group 1 Cumulative-Delta Confirmation
                    Main->>GRed: Cumulative delta + Gemini Red spec
                    Main->>GBlue: Cumulative delta + Gemini Blue spec
                end
                GRed-->>Main: Final confirmation receipt (gemini-red)
                GBlue-->>Main: Final confirmation receipt (gemini-blue)
            end
        end

        alt Confirmed P0/P1 and within round budget (scope frozen)
            Main->>Author: Rework citing Invariant ID & Axis Inventory -> consolidate sibling arms, return Sibling Audit & re-run matrix
        else Circuit breaker tripped (3 rounds / same-root 2 / non-monotonic / 2 infra)
            Main-->>User: Pause at Convergence Decision Gate (closure / waiver / split / abort)
        else All 4 roles satisfy P0/P1 gate on final Code ID(s)
            Main->>Main: Run Cross-Slice Integration Gate (when sliced) & reconcile 4 Plan + 4 Code sign-offs
            Main->>Repo: Inspect module commits & integrate/push via publish_round.py
            Main->>Main: Stop background commands, worker-release & prune superseded snapshots
            Main->>Repo: Deduplicate by run_id & send authorized completion notice (or preview)
            Main-->>User: Deliver final candidate, commit SHAs, test results & Deferred Follow-ups
        end
    end
```

## Model Selection Priority Order

### Global Precedence (Highest to Lowest)

1. **P1 · Existing Run Contracts & Explicit Overrides**: When resuming an existing Run, strictly preserve the roles, order, providers, models, and reasoning effort recorded when that Run was created. For new requests, explicit workflow, reviewer, or model requirements from the user or target repository take precedence.
2. **P2 · Risk Classification & Fail-Safe Escalation**: Both before Plan dispatch (`plan`) and when freezing Code (`code`), verify the 7 business risk facts (`high_dimensional_decision_logic` included; `--legacy-v1` only for resumed pre-v2 Runs) and run `check_review_risk.py`. Any triggered risk signal, 2+ confirmed rework rounds on the same issue, missing/unknown risk facts, or script exit code `2` classifies the candidate as `elevated` (escalate only, never downgrade — and under v2, missing/unknown `high_dimensional_decision_logic`, `confirmed_rework_rounds >= 2`, or script exit code `2` also defaults `profile` to `invariant_driven`); `Plan Author` (before Round 1 freeze) or `Plan Red` (before Plan Gate lock / scope freeze) may also escalate `profile` from `standard` to `invariant_driven`.
3. **P3 · Path- and Role-Based Baseline Priority**: Apply the ordered model, effort tier, and fallback rules in the matrix below.
4. **P4 · Hard Route Verification & No Silent Substitution**: Before dispatching, statically verify catalogs/config (`codex debug models --bundled`, `agy models`, API model catalogs, non-sensitive config) and match actual request receipts to the expected provider, model, and effort tier (session titles, model self-reports, and `--model` flags alone are insufficient proof). Mismatches or unverifiable routes mark the affected gate `BLOCKED`; **silent cross-model or cross-family substitution is forbidden**.
5. **P5 · Review Changes Require Offline Blind Evaluation**. Lower reviewer tiers or fewer seats require same-candidate evidence from [Route Evaluation](.agents/skills/orca-redblue/references/route-evaluation.md) before adoption in new Runs.

### Priority Matrix by Execution Path & Role

| Path / Role | Priority Order & Model Tiers | Conditions & Fallback Boundaries |
| --- | --- | --- |
| Direct Implementation (Codex / Sol) | 1. Localized styling, copy, or single-point fix → `Sol medium`<br>2. Standard planning & implementation → `Sol high`<br>3. Identified complex or high-risk implementation → `Sol xhigh` | Choose effort by task complexity and risk; escalate to `xhigh`, Local Review, or Formal Red-Blue if complexity exceeds expectations. |
| Local Review (Local Reviewer) | 1. **Primary**: Google official `agy` **Orchestrator** (new read-only session; when planner model is selectable, start at `Neon Medium` and escalate to `Neon High` for complex state reasoning; verify via `agy models`)<br>2. **Secondary Fallback**: A new independent read-only session (may use the same model as the implementer) | Secondary fallback applies **only** when AGY Orchestrator is unavailable and no specific reviewer was mandated; state actual reviewer and verification in delivery. **Never** use this fallback to replace Gemini in Formal Red-Blue. |
| Formal Red-Blue · Main | Native Codex · Sol · `medium` | Coordinates the new Run and owns gate decisions. |
| Formal Red-Blue · Plan Author / Rework | Native Codex · `<review model>` · `max` | Writes and revises the plan in a separate session. |
| Formal Red-Blue · Complex Adjudicator | Native Codex · `<review model>` · `max` | On-demand, read-only session for a specific unresolved evidence question. |
| Formal Red-Blue · Group 1 (Gemini Red / Blue) | Google official `agy` → actual available **Gemini** under an authorized account (two parallel blind reviewers) | Both must return `PASS` bound to the same `candidate_id` before Group 2 starts. On quota exhaustion, switch AGY accounts per policy; never silently swap to a non-Gemini family. |
| Formal Red-Blue · Group 2 (Astra Red / Blue) | Native Codex · deployment-specified **Astra** model · `max` | Starts only after Group 1 dual `PASS`; reads only the frozen original package, never Group 1 reports. |
| Formal Red-Blue · Spec-to-Test Author | Native Codex · `<review model>` · `max` | Required under `L3_full_contract` (optional under `L2_scoped_invariant` `scoped_lite`); isolated from Implementer, turns frozen factored Decision Contract / spec & Contract Skeleton into hash-locked real-path Oracle/PBT/MBT or acceptance tests (`locked_test_contract_sha256`). |
| Formal Red-Blue · Implementer & Code Rework | Native Codex · `<implementation model>` · `max` | Consumes only an approved Plan ID (and locked Spec-to-Test suite when `invariant_driven`); the implementer must never sign off its own code. |
| Simple Execution (Mechanical Subtasks) | 1. **Deterministic local scripts first** (`check_review_risk.py`, `check_decision_contract.py`, `check_convergence.py`, `check_acceptance.py`, `agy_quota.py`, `publish_round.py`, `cleanup_projects.py`)<br>2. **Scoped text understanding** → deployment-available `Sol low` (`Sol medium` for routine summaries only when tool triage already exists)<br>3. **Authorized API calls** → deployment-chosen OpenAI API provider & actual model selector | Prefer zero-LLM scripts whenever possible; on OpenAI API failure, fall back to Native Codex per the failover order below. |

### AGY Account Selection & OpenAI API Failover Priority

- **AGY Account Selection Order** (see [AGY Accounts & Task Restart](.agents/skills/orca-redblue/references/agy-accounts.md)):
  1. If the currently logged-in official `agy` account is in the deployer's authorized list and **every applicable window** (e.g., `5h` and `weekly`) for the target Gemini pool meets remaining-quota headroom (`> 0`, or `--min-remaining-fraction` such as `0.20` for long/sharded sessions) → **reuse it first**.
  2. Otherwise, enumerate and switch to the next authorized account in list order via Orca (`orca account list --agent antigravity --json` / `orca account select --agent antigravity --account <account-id> --json`, or the official `agy` CLI account picker) whose applicable windows meet the headroom threshold, and re-verify identity and quota in a freshly started official `agy` in the worker's actual launcher context (`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py --pool 'Gemini Models' --window 5h --window weekly --min-remaining-fraction 0.20`).
  3. If no authorized account has available quota → preserve the candidate and open gate, and mark `BLOCKED`.
- **AGY ACP Transport & Snapshot Rules** (see [AGY ACP Transport & Snapshot Delivery](.agents/skills/orca-redblue/references/agy-acp-transport.md)): Self-managed `agy acp` reviews must spawn `agy acp` directly over child-process stdio pipes (`>= 16 MiB` reader limit; never FIFO or shell-pipeline interposition), cap **both** sequential MCP bundle pages and targeted line-range reads at **`<= 7 KB` (`7000` serialized JSON UTF-8 bytes)** with exact marker/preload ACKs and coordinator read-audit logs, inline the shard-safe manifest summary (`<= 4 KB`) to prevent redundant mid-verdict `manifest.json` lookups, keep `1500s` default verdict deadlines (`>= 1200s` enforced floor on `> 8` bundled pages, or staged `audit_steps`), verify transport via same-topology multi-page zero-truncation canaries, and log sanitized frame metadata (`effective_config`, `phase`, `request_id`, `elapsed_s`, `timeout_kind`). When `check_convergence.py preflight --snapshot-dir` flags `orthogonal_sharding_recommended` or `oversized_single_session_bundle` (`> 120 KB`, `> 8` bundled pages, or `> snapshot_budget_kb`), `review_shards` lets Main parallelize `2–3` (max `4`) orthogonal audit perspectives with deterministic gate synthesis (or use staged `audit_steps` on legacy single-Task resumes).
- **OpenAI API Failover Order** (see [OpenAI API Exception Recovery](.agents/skills/orca-redblue/references/formal-review.md#openai-api-exception-recovery)):
  1. When an OpenAI API task hits quota exhaustion, rate limits, connection drops, or server errors, first reconcile existing receipts and remote state to confirm the previous attempt ended or is isolated.
  2. Default to switching back to **Native Codex** via a new Dispatch under the **same Run and Task**, keeping the exact required model and effort tier.
  3. If Native Codex cannot run the required model/effort or remains unavailable → preserve completed work and mark the task `BLOCKED`.

### Offline Route Evaluation Downgrade Order

Only when explicitly running [Same-Candidate Route Evaluation](.agents/skills/orca-redblue/references/route-evaluation.md) may alternatives be compared in this strict sequence (never adopted without verified parity):

1. Sample `risk = standard` candidates and first compare changing only Codex Blue from `Astra max` to `Sol high`.
2. Only after `Sol high` is independently validated on standard implementations, evaluate `Sol xhigh` as the standard code Red reviewer.
3. Whenever implementation itself uses `Sol xhigh` or `max`, **retain strong `Astra` Red review**.

## Agents Overview

The repository root `agents/` symlink points to the role directory packaged inside the skill. When dispatching, Main includes the corresponding role Markdown body along with the current inputs and acceptance criteria in the Task specification. Formal reviewers each receive an independent read-only snapshot of the same frozen candidate and their own role specification.

| Role | When It Takes Over | Output Returned |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.md) | Receiving a development request or Run resume handoff | Dispatches, receipt checks, gate decisions, and delivery record. |
| [Complex Adjudicator](.agents/skills/orca-redblue/references/agents/adjudicator.md) | Resolving a consequential evidence question in a formal Run | A ruling bound to the question and candidate, with original evidence and unresolved conditions. |
| [Plan Author](.agents/skills/orca-redblue/references/agents/planner.md) | Plan stage and plan rework in Formal Red-Blue | Freezable, verifiable implementation plan. |
| [Spec-to-Test Author](.agents/skills/orca-redblue/references/agents/test-author.md) | After Plan Gate lock under `L3_full_contract` (optional under `L2_scoped_invariant`) | Isolated real-path Oracle/PBT/MBT or combinatorial acceptance tests locked via `locked_test_contract_sha256` and red-baseline evidence. |
| [Implementer](.agents/skills/orca-redblue/references/agents/implementer.md) | After Plan sign-off and during code rework | Code changes, module-grouped commits, and test results. |
| [Local Reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.md) | When one specific risk needs independent judgment | Verifiable findings focused on the assigned question. |
| [Gemini Red](.agents/skills/orca-redblue/references/agents/gemini-red.md) | Plan or Code candidate enters Group 1 review | Counterexamples, failure paths, regressions, and evidence-backed verdict. |
| [Gemini Blue](.agents/skills/orca-redblue/references/agents/gemini-blue.md) | Parallel with Gemini Red | Itemized verification of acceptance criteria & evidence, plus verdict. |
| [Astra Red](.agents/skills/orca-redblue/references/agents/astra-red.md) | After both Gemini receipts pass on the same candidate | Independent review of counterexamples, failure paths, and regressions. |
| [Astra Blue](.agents/skills/orca-redblue/references/agents/astra-blue.md) | Parallel with Astra Red | Independent verification of acceptance criteria, real entry points, and evidence. |
| [Simple Execution](.agents/skills/orca-redblue/references/agents/simple-execution.md) | Deterministic scripts or well-scoped mechanical subtasks | Summaries, field checks, or counts with exact sources. |

Verify each role's provider, model, and effort tier against your deployment and Run agreement: [Formal Roles & Routing](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing).

## References

- Route selection and local risk checks: [Risk Routing](.agents/skills/orca-redblue/references/risk-routing.md)
- Decision Contract G0–G4 verification, provenance/authority rules, and targeted Grill-me: [Decision Contract](.agents/skills/orca-redblue/references/decision-contract.md)
- Severity gating, orthogonal invariant-driven convergence, contract-slice alignment, delta re-review, rejecting-group-first loop, and `hold_prerequisite` / circuit breakers: [Convergence Control](.agents/skills/orca-redblue/references/convergence.md) (design & worked case study: [v2 Orthogonal Invariant Convergence](docs/iterations/orca-redblue/v2-orthogonal-invariant-convergence.md))
- Quota checks and task restarts for formal Gemini review: [AGY Accounts & Task Restart](.agents/skills/orca-redblue/references/agy-accounts.md)
- Direct stdio transport, bounded paged snapshot reads, and frame tracing for `agy acp`: [AGY ACP Transport & Snapshot Delivery](.agents/skills/orca-redblue/references/agy-acp-transport.md)
- Finding verification, rework dispatch, and round-by-round archival: [Iteration History](.agents/skills/orca-redblue/references/iteration-history.md)
- Same-candidate comparison of review configurations: [Route Evaluation](.agents/skills/orca-redblue/references/route-evaluation.md)
- Inventory, terminal/stale-process cleanup, hiding, and deregistration of temporary Orca review projects: [Project Cleanup](.agents/skills/orca-redblue/references/project-cleanup.md)
