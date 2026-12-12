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

Choose coordination separately from review depth. A simple change stays with one agent. A feature with dependent milestones uses **Astra 6.3 Persistent** as Main, even on the direct or local path. Only formal review creates a Run. Keep the recorded route, order and valid receipts when resuming one.

## When to finish

[Feature Delivery](.agents/skills/orca-redblue/references/feature-delivery.md) defines the stopping rule. Deliver as soon as the agreed behavior works through the actual entry points, all required checks and approvals pass, and no material blocker or evidence gap remains.

- **P0/P1** cover serious harm, broken core flows, material regressions and violations of explicit requirements. Batch confirmed blockers for repair. An explicitly requested visual detail counts.
- **P2/P3** cover optional improvements and preferences. Main can archive these directly. A review with only optional notes and complete checks returns `PASS`.
- **Missing evidence** calls for a focused check on the same candidate. If a signature is missing, obtain just that verdict. Main cannot sign on behalf of a reviewer.

For example, after manual refresh and background sync overlap, verify both the user's reply and the latest saved data. Recheck the same cause in affected callers and preserve the working order. Before a third repair of the same unresolved issue, obtain an independent ruling. Extra polish never requires another clean round.

In formal review, both Plan and Code start with **Gemini Red and Blue** in parallel, then **Astra 6.3 Red and Blue** after two matching passes and resolution of blockers. On a changed candidate, obtain fresh signatures in that order. Focus re-review on the fixes and affected behavior.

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
    Resume --> ResumeGate(["Keep recorded route and advance only incomplete gates"])

    EntryType -->|"New Development Request"| Scope["Identify user outcomes and required constraints"]
    Scope --> MainRoute{"Dependent milestones?"}
    MainRoute -->|"Yes"| FeatureMain["Main · Astra 6.3 persistent"]
    MainRoute -->|"No"| Single["Current agent · Sol medium if selectable"]
    FeatureMain --> RouteChoice{"Review required by risk or mandate?"}
    Single --> RouteChoice

    RouteChoice -->|"Direct Implementation"| DirectWork["Implement the complete change in this task"]
    DirectWork --> DirectVerify["Verify from normal entry points"]
    DirectVerify --> DirectDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Local Review"| LocalRev["Start isolated read-only session · Prefer AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main verifies material findings, repairs blockers and checks the integrated outcome"]
    MainVerifyLocal --> LocalDone(["Commit, push, and deliver per authorization"])

    RouteChoice -->|"Formal Red-Blue"| RunCreate["Main · Astra 6.3 persistent · Record routes, baseline and authorized actions"]
    RunCreate --> PlanGate

    subgraph PlanGate["Plan Stage (Plan Gate)"]
        PlanAuthor["Plan Author · Astra 6.3 max writes plan"] --> FreezePlan["Main freezes plan candidate_id & isolated read-only snapshots"]
        FreezePlan --> PlanGroup1["Group 1 Parallel Blind Review · Gemini Red & Gemini Blue (agy)"]
        PlanGroup1 --> PlanG1Check{"Both bound to same ID and PASS?"}
        PlanG1Check -->|"AGY quota"| PlanG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        PlanG1Check -->|"Missing evidence"| PlanEvidence["Dispatch targeted verification · hold this gate"]
        PlanG1Check -->|"Complex conflict"| PlanAdjudication["Dispatch a separate Astra 6.3 max adjudicator · hold this gate"]
        PlanG1Check -->|"Other blocker"| PlanG2Blocked
        PlanG1Recover --> PlanG1Wait(["Blocked Pending Recovery"])
        PlanG1Check -->|"Confirmed P0 or P1"| PlanRework["Plan Author reworks & freezes new candidate_id"]
        PlanRework --> FreezePlan
        PlanG1Check -->|"Yes · Dual PASS"| PlanGroup2["Group 2 Parallel Blind Review · Astra 6.3 Red & Blue (max)"]
        PlanGroup2 --> PlanG2Check{"Both PASS and no blockers?"}
        PlanG2Check -->|"Missing evidence"| PlanEvidence
        PlanG2Check -->|"Complex conflict"| PlanAdjudication
        PlanG2Check -->|"Other blocker"| PlanG2Blocked(["Preserve state & verified receipts · BLOCKED"])
        PlanG2Check -->|"Confirmed P0 or P1"| PlanRework
        PlanG2Check -->|"Yes · All 4 Plan PASS"| PlanApproved["Lock approved Plan ID"]
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["Code Stage (Code Gate)"]
        CodeImpl["Implementer · Sol 6.2 high or xhigh · Build and test in an isolated worktree"] --> CodeRisk["Code Patch Risk Re-check · check_review_risk.py --stage code"]
        CodeRisk --> FreezeCode["Main freezes code candidate_id, patch & sanitized test evidence"]
        FreezeCode --> CodeGroup1["Group 1 Parallel Blind Review · Gemini Red & Gemini Blue (agy)"]
        CodeGroup1 --> CodeG1Check{"Both bound to same ID and PASS?"}
        CodeG1Check -->|"AGY quota"| CodeG1Recover["Switch AGY account & retry single task, or hold BLOCKED"]
        CodeG1Check -->|"Missing evidence"| CodeEvidence["Dispatch targeted verification · hold this gate"]
        CodeG1Check -->|"Complex conflict"| CodeAdjudication["Dispatch a separate Astra 6.3 max adjudicator · hold this gate"]
        CodeG1Check -->|"Other blocker"| CodeG2Blocked
        CodeG1Recover --> CodeG1Wait(["Blocked Pending Recovery"])
        CodeG1Check -->|"Confirmed P0 or P1"| ScopeChanged1{"Plan or acceptance changed?"}
        ScopeChanged1 -->|"Yes"| PlanRework
        ScopeChanged1 -->|"No"| CodeRework["Implementer reworks & re-runs required tests"]
        CodeRework --> CodeRisk
        CodeG1Check -->|"Yes · Dual PASS"| CodeGroup2["Group 2 Parallel Blind Review · Astra 6.3 Red & Blue (max)"]
        CodeGroup2 --> CodeG2Check{"Both PASS and no blockers?"}
        CodeG2Check -->|"Missing evidence"| CodeEvidence
        CodeG2Check -->|"Complex conflict"| CodeAdjudication
        CodeG2Check -->|"Other blocker"| CodeG2Blocked(["Preserve state & verified receipts · BLOCKED"])
        CodeG2Check -->|"Confirmed P0 or P1"| ScopeChanged2{"Plan or acceptance changed?"}
        ScopeChanged2 -->|"Yes"| PlanRework
        ScopeChanged2 -->|"No"| CodeRework
        CodeG2Check -->|"Yes · All 4 Code PASS"| CodeApproved["Code Sign-off Complete"]
    end

    CodeApproved --> Delivery

    subgraph Delivery["Delivery & Closure"]
        Collect8["Verify all 8 matching Plan + Code PASS receipts & final test evidence"] --> Publish["Archive optional notes and publish only as authorized"]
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
    participant Main as Orca Main (Astra 6.3 persistent)
    participant Author as Plan Author / Implementer (Codex)
    participant GRed as Gemini Red (agy)
    participant GBlue as Gemini Blue (agy)
    participant ARed as Astra Red (Astra 6.3 max)
    participant ABlue as Astra Blue (Astra 6.3 max)
    participant Judge as Complex Adjudicator (Astra 6.3 max)
    participant Repo as Target Repo / Remote / Notifier

    User->>Main: Submit request, acceptance criteria & constraints ($orca-redblue)
    Main->>Main: Run risk check (check_review_risk.py) & orca run-create

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: Plan Stage (Plan Gate)
        Main->>Author: Dispatch Plan task (Astra 6.3 max)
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
        Main->>Author: Dispatch Implementation task (Sol 6.2 high or xhigh · child worktree)
        Author-->>Main: Return module-grouped changes & test evidence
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
            Main->>Repo: Verify module changes and publish only as authorized
            Main->>Main: Terminate stage background commands, worker-release & cleanup temp projects
            Main->>Repo: Deduplicate by run_id & send authorized completion notice (or Main preview)
            Main-->>User: Deliver final candidate, commit SHAs, test results & notice status
        end
    end
```

## Model Selection Priority Order

### Global Precedence (Highest to Lowest)

Keep the recorded rules for existing Runs. Explicit user and repository requirements govern new work. Check the actual provider, model and effort in the execution environment. A catalog or a requested flag alone cannot verify a running session. Hold an affected formal gate on a route mismatch. See [Roles and Routing](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing).

| Work | Default | Scope |
| --- | --- | --- |
| Simple change or bounded text task | `gpt-6.2-sol` · `medium` | One agent for a simple change. Prefer scripts for mechanical work. |
| Multi-stage Main, including formal Runs | `gpt-6.3-astra` · `persistent` | Coordinates work through acceptance. Only Main uses this effort. |
| Plan author and reworker | `gpt-6.3-astra` · `max` | Proposes the plan for independent sign-off. |
| Implementer and code reworker | `gpt-6.2-sol` · `high` or `xhigh` | Use `xhigh` for complex work. Authors cannot sign off their own changes. |
| Local reviewer | Official AGY Orchestrator | One independent question. Prefer Neon Medium, High for complex state reasoning. If unavailable, use a fresh independent session unless a specific reviewer is required. |
| Formal Group 1 | Official `agy` · available Gemini | Independent Red and Blue. Both must pass on the same candidate before Group 2. |
| Formal Group 2 | `gpt-6.3-astra` · `max` | Independent Red and Blue see only their isolated materials. |
| Adjudicator | `gpt-6.3-astra` · `max` | Separate read-only session for consequential disputes or repeated failed repairs. |

Formal review uses the six-field [risk check](.agents/skills/orca-redblue/references/risk-routing.md) before Plan dispatch and at Code freeze. Unknown facts, sensitive signals and repeated repairs raise scrutiny. Classify defects from evidence of actual impact.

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

1. Sample `risk = standard` candidates and first compare changing only Codex Blue from `Astra 6.3 max` to `Sol high`.
2. Only after `Sol high` is independently validated on standard implementations, evaluate `Sol xhigh` as the standard code Red reviewer.
3. Whenever implementation itself uses `Sol xhigh` or `max`, **retain Astra 6.3 `max` Red review**.

## Agents Overview

The repository root `agents/` symlink points to the role directory packaged inside the skill. When dispatching, Main includes the corresponding role Markdown body along with the current inputs and acceptance criteria in the Task specification. Formal reviewers each receive an independent read-only snapshot of the same frozen candidate and their own role specification.

| Role | When It Takes Over | Output Returned |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.md) | Receiving a development request or Run resume handoff | Dispatches, receipt checks, gate decisions, and delivery record. |
| [Complex Adjudicator](.agents/skills/orca-redblue/references/agents/adjudicator.md) | Resolving a consequential dispute or repeated failed repairs | A ruling bound to the question and candidate, with original evidence and unresolved conditions. |
| [Plan Author](.agents/skills/orca-redblue/references/agents/planner.md) | Plan stage and plan rework in Formal Red-Blue | Freezable, verifiable implementation plan. |
| [Implementer](.agents/skills/orca-redblue/references/agents/implementer.md) | After Plan sign-off and during code rework | Module-grouped code changes and test results. |
| [Local Reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.md) | When one specific risk needs independent judgment | Verifiable findings focused on the assigned question. |
| [Gemini Red](.agents/skills/orca-redblue/references/agents/gemini-red.md) | Plan or Code candidate enters Group 1 review | Counterexamples, failure paths, regressions, and evidence-backed verdict. |
| [Gemini Blue](.agents/skills/orca-redblue/references/agents/gemini-blue.md) | Parallel with Gemini Red | Itemized verification of acceptance criteria & evidence, plus verdict. |
| [Astra Red](.agents/skills/orca-redblue/references/agents/astra-red.md) | After both Gemini receipts pass on the same candidate | Independent review of counterexamples, failure paths, and regressions. |
| [Astra Blue](.agents/skills/orca-redblue/references/agents/astra-blue.md) | Parallel with Astra Red | Independent verification of acceptance criteria, real entry points, and evidence. |
| [Simple Execution](.agents/skills/orca-redblue/references/agents/simple-execution.md) | Deterministic scripts or well-scoped mechanical subtasks | Summaries, field checks, or counts with exact sources. |

Verify each role's provider, model, and effort tier against your deployment and Run agreement: [Formal Roles & Routing](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing).

## Benchmark and December 4 release

The [feature delivery benchmark](benchmark/README.md) compares the December 4, December 7 and December 12 skill packages. It checks two consecutive requests per project and four pairs of blind decisions. Run `python3 -B -m benchmark calibrate` from the repository root for offline controls. Only the explicit `run` command sends model prompts.

The [multi-module repair benchmark](benchmark/repair/README.md) uses the same Astra 6.3 Persistent Main across all three packages. It tests new features after defect repairs, conflicting review notes, missing evidence and recurrence after two repair attempts. Run `python3 -B -m benchmark.repair calibrate` for its offline controls.

The annotated release tag [orca-redblue-2026-12-04](https://github.com/zkhCreator/orca-orchestrator/tree/orca-redblue-2026-12-04) points to the original December 4 commit `77b7839`. Inspect that skill without switching branches with `git show orca-redblue-2026-12-04:.agents/skills/orca-redblue/SKILL.md`.

## References

- [Feature delivery replay](docs/iterations/orca-redblue/feature-review-replay.md) covers repair, evidence, sign-off and stopping decisions.
- Route selection and local risk checks: [Risk Routing](.agents/skills/orca-redblue/references/risk-routing.md)
- Quota checks and task restarts for formal Gemini review: [AGY Accounts & Task Restart](.agents/skills/orca-redblue/references/agy-accounts.md)
- Finding verification, rework dispatch, and round-by-round archival: [Iteration History](.agents/skills/orca-redblue/references/iteration-history.md)
- Same-candidate comparison of review configurations: [Route Evaluation](.agents/skills/orca-redblue/references/route-evaluation.md)
- Inventory, hiding, and deregistration of temporary Orca review projects: [Project Cleanup](.agents/skills/orca-redblue/references/project-cleanup.md)
