# Feature Delivery

Use these decisions in the existing task or Run. Keep the acceptance criteria and evidence with the work. No separate contract or extra review stage is required.

## Scope and Progress

Agree on what the user can do, what they should observe or read back, and which constraints must hold. Preserve explicit design details, compatibility, security, data integrity and required approvals. Draw acceptance from the request and applicable rules. Keep optional improvements outside that scope.

Main advances the next unfinished outcome. For a multi-stage feature, connect the pieces and check the result from the user's entry point. If a prerequisite is missing, finish independent work, preserve the current state and explain exactly what remains. Resume from that gap. Never report a partial feature as complete.

## Review Decisions

For a proposed blocker, identify who or what is affected, a reachable trigger, the violated requirement or necessary constraint, and the observable difference on this candidate. Cite the decisive evidence. A conclusive code or artifact path can establish serious harm without triggering it. Judge a plan by whether its proposed behavior can meet the requirements.

| Finding | Response |
| --- | --- |
| P0 — data loss or corruption, security exposure, or an unusable core path | Stop the affected path and repair the confirmed defect. |
| P1 — an unmet explicit requirement, broken mandatory constraint, incorrect business result or material regression | Repair the confirmed defect, including a required detail even when it looks cosmetic. |
| P2 — optional edge-case polish or maintainability improvement with no required outcome at risk | Main records a follow-up when useful and proceeds. |
| P3 — preference about style, naming or wording outside acceptance | Omit or archive it. |

A missing required observation or a credible unresolved risk of material harm needs the smallest decisive check on this candidate. Hold the affected decision. A failed harness, unknown outcome or speculative alternative alone does not establish a defect. Send consequential conflicts to an independent adjudicator. Main can archive clear P2/P3 suggestions directly with the reason, without asking the reporter to agree, changing the candidate or starting another round. No severity label overrides the actual impact.

For formal review, return `CHANGES_REQUIRED` for confirmed P0/P1, `BLOCKED` for a missing prerequisite or unresolved required check, and `PASS` when the assigned checks are complete with only optional notes or none. Report any gaps alongside confirmed failures. Main preserves original verdicts and all required independent signatures.

## Rework and Closure

- Inspect the whole agreed scope on first review. Batch confirmed blockers by root cause. On later reviews focus on the changes, previously failing cases, directly affected callers and regressions. Reopen settled scope only for changed dependencies, changed requirements or new credible evidence of a material failure. Each reviewer still checks the applicable requirements on the current candidate.
- Close a defect when the original trigger now gives the required result, other directly affected paths sharing its cause are covered, and related working behavior still passes. Check the actual target and final state. For an asynchronous action, verify the initiating user's reply as well as saved state when both matter. Preserve a minimal regression test where practical.
- Count completed repairs of the same root cause under one issue ID. First repair the observed failure. On a second attempt trace the shared cause and check its affected paths together. If two attempts have failed, obtain independent adjudication of the cause, scope and next approach before a third attempt. Further work needs a changed approach or new evidence. Evidence collection, optional notes and duplicate reports never add repair rounds. No attempt count grants acceptance.
- Deliver once all agreed outcomes work, required checks and approvals pass on the delivery version, and no P0/P1 or material evidence gap remains. Report results and any useful follow-ups, then stop. Skip speculative searches and additional rounds for polish.
