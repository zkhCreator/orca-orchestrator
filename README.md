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

New formal Runs use **Sol `medium`** for Main. Main handles dispatches, receipts, and gate progression. An unresolved, complex evidence question goes to a [separate `max` session](.agents/skills/orca-redblue/references/formal-review.md#complex-adjudication) in the same Run. Each Plan and Code stage starts with **Gemini Red & Blue** in parallel. Once both return a matching `PASS` and blocking questions are resolved, Main dispatches **Astra Red & Blue** in parallel. Rework produces a new candidate ID and restarts sign-off from Gemini Red & Blue.

## End-to-End UML

### Activity Flow (UML Activity Diagram)

```mermaid
flowchart TD
    Start(["Request Received · $orca-redblue"]) --> EntryType{"Entry Mode"}

    EntryType -->|"First-Time Setup / Preflight"| Preflight["Check repo rules, orca/codex/agy status, model catalogs, and isolation"]
    Preflight --> PreflightReport(["Read-Only Preflight Report · No Run or Task Created"])

    EntryType -->|"Temporary Project Cleanup"| CleanupOnly["Run cleanup_projects.py to preview and verify ownership"]
    CleanupOnly --> CleanupEnd(["Delete or hide temporary projects and re-verify state"])

    EntryType -->|"Resume Existing Run"| Resume["Reconcile Tasks, Workers, and receipts via run_id"]
    Resume --> ResumeGate{"Incomplete Gate"}
    ResumeGate -->|"Plan Gate Open"| PlanGroup1
    ResumeGate -->|"Code Gate Open"| CodeGroup1
    ResumeGate -->|"Delivery Only"| Collect8

    EntryType -->|"New Development Request"| RiskAssess["Risk Classification · check_review_risk.py & 6 business risk facts"]
    RiskAssess --> RouteChoice{"Select Execution Path"}

    RouteChoice -->|"Direct Implementation"| DirectWork["Current agent picks Sol medium / high / xhigh by complexity & edits/tests"]
    DirectWork --> DirectVerify["Verify from normal entry points"]
    DirectVerify --> DirectDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Local Review"| LocalRev["Start isolated read-only session · Prefer AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main verifies findings, fixes issues, and validates from entry points"]
    MainVerifyLocal --> LocalDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Formal Red-Blue"| RunCreate["Main · Sol medium · Create Run and record routes, baseline, and notification authorization"]
    RunCreate --> PlanGate

    subgraph PlanGate["Plan Stage (Plan Gate)"]
        PlanAuthor["Plan Author · Codex review model max writes plan"] --> FreezePlan["Main freezes plan candidate_id & isolated read-only snapshots"]
        FreezePlan --> PlanGroup1["Group 1 Parallel Blind Review · Gemini Red & Gemini Blue (agy)"]
        PlanGroup1 --> PlanG1Check{"Both bound to same ID and PASS?"}
        PlanG1Check -->|"AGY quota"| PlanG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        PlanG1Check -->|"Missing evidence"| PlanEvidence["Dispatch targeted verification · hold this gate"]
        PlanG1Check -->|"Complex conflict"| PlanAdjudication["Dispatch a separate max adjudicator · hold this gate"]
        PlanG1Check -->|"Other blocker"| PlanG2Blocked
        PlanG1Recover --> PlanG1Wait(["Blocked Pending Recovery"])
        PlanG1Check -->|"Verified CHANGES_REQUIRED"| PlanRework["Plan Author reworks & freezes new candidate_id"]
        PlanRework --> FreezePlan
        PlanG1Check -->|"Yes · Dual PASS"| PlanGroup2["Group 2 Parallel Blind Review · Astra Red & Astra Blue (Codex max)"]
        PlanGroup2 --> PlanG2Check{"Both PASS with no open findings?"}
        PlanG2Check -->|"Missing evidence"| PlanEvidence
        PlanG2Check -->|"Complex conflict"| PlanAdjudication
        PlanG2Check -->|"Other blocker"| PlanG2Blocked(["Preserve state & verified receipts · BLOCKED"])
        PlanG2Check -->|"Verified CHANGES_REQUIRED"| PlanRework
        PlanG2Check -->|"Yes · All 4 Plan PASS"| PlanApproved["Lock approved Plan ID"]
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["Code Stage (Code Gate)"]
        CodeImpl["Implementer · Codex impl model max builds, tests & groups module commits in child worktree"] --> CodeRisk["Code Patch Risk Re-check · check_review_risk.py --stage code"]
        CodeRisk --> FreezeCode["Main freezes code candidate_id, patch & sanitized test evidence"]
        FreezeCode --> CodeGroup1["Group 1 Parallel Blind Review · Gemini Red & Gemini Blue (agy)"]
        CodeGroup1 --> CodeG1Check{"Both bound to same ID and PASS?"}
        CodeG1Check -->|"AGY quota"| CodeG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        CodeG1Check -->|"Missing evidence"| CodeEvidence["Dispatch targeted verification · hold this gate"]
        CodeG1Check -->|"Complex conflict"| CodeAdjudication["Dispatch a separate max adjudicator · hold this gate"]
        CodeG1Check -->|"Other blocker"| CodeG2Blocked
        CodeG1Recover --> CodeG1Wait(["Blocked Pending Recovery"])
        CodeG1Check -->|"Verified CHANGES_REQUIRED"| ScopeChanged1{"Plan or acceptance changed?"}
        ScopeChanged1 -->|"Yes"| PlanRework
        ScopeChanged1 -->|"No"| CodeRework["Implementer reworks & re-runs required tests"]
        CodeRework --> CodeRisk
        CodeG1Check -->|"Yes · Dual PASS"| CodeGroup2["Group 2 Parallel Blind Review · Astra Red & Astra Blue (Codex max)"]
        CodeGroup2 --> CodeG2Check{"Both PASS with no open findings?"}
        CodeG2Check -->|"Missing evidence"| CodeEvidence
        CodeG2Check -->|"Complex conflict"| CodeAdjudication
        CodeG2Check -->|"Other blocker"| CodeG2Blocked(["Preserve state & verified receipts · BLOCKED"])
        CodeG2Check -->|"Verified CHANGES_REQUIRED"| ScopeChanged2{"Plan or acceptance changed?"}
        ScopeChanged2 -->|"Yes"| PlanRework
        ScopeChanged2 -->|"No"| CodeRework
        CodeG2Check -->|"Yes · All 4 Code PASS"| CodeApproved["Code Sign-off Complete"]
    end

    CodeApproved --> Delivery

    subgraph Delivery["Delivery & Closure"]
        Collect8["Verify all 8 matching Plan + Code PASS receipts & final test evidence"] --> Publish["Inspect per-module commits & integrate/push to business branch via publish_round.py"]
        Publish --> StopCmds["Stop stage background commands & worker-release"]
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
    participant Author as Plan Author / Implementer (Codex)
    participant GRed as Gemini Red (agy)
    participant GBlue as Gemini Blue (agy)
    participant ARed as Astra Red (Codex max)
    participant ABlue as Astra Blue (Codex max)
    participant Judge as Complex Adjudicator (Codex max)
    participant Repo as Target Repo / Remote / Notifier

    User->>Main: Submit request, acceptance criteria & constraints ($orca-redblue)
    Main->>Main: Run risk check (check_review_risk.py) & orca run-create

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: Plan Stage (Plan Gate)
        Main->>Author: Dispatch Plan task (review model max)
        Author-->>Main: Return complete plan draft
        Main->>Main: Freeze plan candidate_id & isolated read-only snapshots

        par Group 1 Parallel Blind Review (Plan)
            Main->>GRed: Read-only snapshot + Gemini Red instructions
            Main->>GBlue: Read-only snapshot + Gemini Blue instructions
        end
        GRed-->>Main: Plan receipt (counterexamples / failure paths / verdict)
        GBlue-->>Main: Plan receipt (itemized acceptance check / verdict)

        alt AGY quota exhausted
            Main->>Main: Apply AGY recovery to the affected task
        else Confirmed acceptance failure
            Main->>Author: Rework plan and restart review on a new candidate_id
        else Missing evidence or another blocker
            Main->>Main: Hold gate and dispatch targeted verification if needed
        else Unresolved complex evidence conflict
            Main->>Judge: Dispatch a separate read-only task for the current Plan ID
            Judge-->>Main: Return a scoped ruling with original evidence
        else Both Gemini receipts PASS on same ID and blockers resolved
            par Group 2 Parallel Blind Review (Plan)
                Main->>ARed: Same read-only snapshot + Astra Red instructions
                Main->>ABlue: Same read-only snapshot + Astra Blue instructions
            end
            ARed-->>Main: Independent Plan review receipt
            ABlue-->>Main: Independent Plan review receipt
            Note over Main: Apply the same evidence and rework paths to Astra findings. Lock Plan ID after four matching PASS receipts and resolution of blockers.
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: Code Stage & Delivery (Code Gate & Closure)
        Main->>Author: Dispatch Implementation task (impl model max · child worktree)
        Author-->>Main: Return module-grouped commits & test evidence
        Main->>Main: Re-check code risk (--stage code), verify entry points & freeze code candidate_id

        par Group 1 Parallel Blind Review (Code)
            Main->>GRed: Frozen patch + sanitized tests + Gemini Red instructions
            Main->>GBlue: Frozen patch + sanitized tests + Gemini Blue instructions
        end
        GRed-->>Main: Code receipt (counterexamples / regressions / verdict)
        GBlue-->>Main: Code receipt (entry points / evidence check / verdict)

        alt AGY quota exhausted
            Main->>Main: Apply AGY recovery to the affected task
        else Confirmed acceptance failure
            Main->>Author: Rework code, or return to Plan Gate if scope changed
        else Missing evidence or another blocker
            Main->>Main: Hold gate and dispatch targeted verification if needed
        else Unresolved complex evidence conflict
            Main->>Judge: Dispatch a separate read-only task for the current Code ID
            Judge-->>Main: Return a scoped ruling with original evidence
        else Both Gemini receipts PASS on same ID and blockers resolved
            par Group 2 Parallel Blind Review (Code)
                Main->>ARed: Same frozen code package + Astra Red instructions
                Main->>ABlue: Same frozen code package + Astra Blue instructions
            end
            ARed-->>Main: Independent Code review receipt
            ABlue-->>Main: Independent Code review receipt
            Note over Main: Apply the same evidence and rework paths to Astra findings.
        end

        opt Both stages passed and required tests match the final candidate
            Main->>Main: Reconcile all 8 matching Plan + Code PASS receipts & final test runs
            Main->>Repo: Verify module commits & integrate/push via publish_round.py
            Main->>Main: Terminate stage background commands, worker-release & cleanup temp projects
            Main->>Repo: Deduplicate by run_id & send authorized completion notice (or Main preview)
            Main-->>User: Deliver final candidate, commit SHAs, test results & notice status
        end
    end
```

## Model Selection Priority Order

### Global Precedence (Highest to Lowest)

1. **P1 · Existing Run Contracts & Explicit Overrides**: When resuming an existing Run, strictly preserve the roles, order, providers, models, and reasoning effort recorded when that Run was created. For new requests, explicit workflow, reviewer, or model requirements from the user or target repository take precedence.
2. **P2 · Risk Classification & Fail-Safe Escalation**: Both before Plan dispatch (`plan`) and when freezing Code (`code`), verify the 6 business risk facts and run `check_review_risk.py`. Any triggered risk signal, 2+ confirmed rework rounds on the same issue, missing/unknown risk facts, or script exit code `2` classifies the candidate as `elevated` (escalate only, never downgrade).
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
| Formal Red-Blue · Implementer & Code Rework | Native Codex · `<implementation model>` · `max` | Consumes only an approved Plan ID; the implementer must never sign off its own code. |
| Simple Execution (Mechanical Subtasks) | 1. **Deterministic local scripts first** (`check_review_risk.py`, `check_acceptance.py`, `agy_quota.py`, `publish_round.py`, `cleanup_projects.py`)<br>2. **Scoped text understanding** → deployment-available `Sol low` (`Sol medium` for routine summaries only when tool triage already exists)<br>3. **Authorized API calls** → deployment-chosen OpenAI API provider & actual model selector | Prefer zero-LLM scripts whenever possible; on OpenAI API failure, fall back to Native Codex per the failover order below. |

### AGY Account Selection & OpenAI API Failover Priority

- **AGY Account Selection Order** (see [AGY Accounts & Task Restart](.agents/skills/orca-redblue/references/agy-accounts.md)):
  1. If the currently logged-in official `agy` account is in the deployer's authorized list and **every applicable window** (e.g., `5h` and `weekly`) for the target Gemini pool has remaining quota `> 0` → **reuse it first**.
  2. Otherwise, pick the next authorized account in list order whose applicable windows are all `> 0`, and re-verify identity and quota in the worker's actual launcher context (`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py ...`).
  3. If no authorized account has available quota → preserve the candidate and open gate, and mark `BLOCKED`.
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
- Quota checks and task restarts for formal Gemini review: [AGY Accounts & Task Restart](.agents/skills/orca-redblue/references/agy-accounts.md)
- Finding verification, rework dispatch, and round-by-round archival: [Iteration History](.agents/skills/orca-redblue/references/iteration-history.md)
- Same-candidate comparison of review configurations: [Route Evaluation](.agents/skills/orca-redblue/references/route-evaluation.md)
- Inventory, hiding, and deregistration of temporary Orca review projects: [Project Cleanup](.agents/skills/orca-redblue/references/project-cleanup.md)
- Optional local extension (not included in the default skill): [Cockpit Tools AGY Account Helper](extensions/agy-cockpit-accounts/SKILL.md)
