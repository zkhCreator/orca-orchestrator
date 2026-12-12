---
name: orca-redblue
description: Develop and verify features in Orca. Use for direct changes, multi-stage feature delivery, targeted AGY review, formal Gemini and Astra sign-off, route evaluation, deployment preflight, Run recovery and temporary project cleanup.
---

# Orca Main Intake and Review

## New Requests

Start from the user's requested result, the normal entry point and the repository's mandatory constraints. Ask only when unresolved ambiguity changes the deliverable. Respect the requested stopping point, including plan-only work and owner approvals.

**Choose Main by the work involved.** For a simple, reversible change, one agent implements and checks it directly (Sol `medium` where selectable). Use Native Codex `gpt-6.3-astra` at `persistent` for [Main](references/agents/main.md) on every new multi-stage feature and new formal Run. A feature has multiple stages when delivery depends on coordinated milestones, such as a producer change followed by client integration and end-to-end verification. Editing and testing one localized change alone stays simple. Only Main uses `persistent`.

**Choose review by risk.** Apply [Risk Routing](references/risk-routing.md) independently of Main's effort. A multi-stage feature can use any of these paths.

- **Direct Implementation** is the default for clear, reversible work verifiable from normal entry points. Work in the current task. When implementation has a separate owner, use `gpt-6.2-sol` at `high`, or `xhigh` for complex changes.
- **Local Review** sends [one concrete risk question](#local-review) to an independent reviewer. Continue unrelated work in the same task.
- **Formal Red-Blue** applies when explicitly requested, required by repository rules, or a hard-to-reverse critical design needs independent plan review. Only this path creates a Run. Follow the [Formal Review](references/formal-review.md) sequence for Plan and Code.

**Finish the feature.** Implement the requested behavior through its real entry points. A proposal, review report or passing helper test alone cannot deliver a requested implementation. Apply [Feature Delivery](references/feature-delivery.md) to findings and rework. Fix confirmed P0/P1 issues, obtain missing required evidence and let Main archive optional suggestions. Once the agreed outcomes, required checks and applicable sign-offs pass, deliver and stop. No extra clean round is needed.

Follow the target repository's Git isolation and credential rules. Commit, integrate, push or send notifications only within current authorization.

## Local Review

Prefer **Orchestrator** in Google's official Antigravity CLI `agy`. Start a fresh read-only session and verify the actual route. Where selectable, start with Neon `Medium` and use `High` for complex states. Verify available names or identifiers with `agy models`. [Google Official Documentation](https://antigravity.google/docs/models#orchestrator)

Provide the [Local Reviewer Spec](references/agents/local-reviewer.md), requirements, one decidable question, relevant changes and existing evidence. Main verifies findings against actual entry points or candidate artifacts and owns fixes and validation.

If AGY Orchestrator is unavailable, use a new independent read-only session unless a reviewer was mandated. The implementer's model is permitted in this separate session. Report the actual reviewer and verification results. Formal Gemini reviews follow their own recovery rules.

## Preflight, Trial Run, and Resume

For deployment preflight, temporary repository trials or resuming a formal Run, use [Intake and Preflight](references/formal-review.md#intake-and-preflight). Resume with the original Run ID, recorded routing, gate rules and valid receipts. New defaults apply to new work only.

Read [Same-Candidate Route Blind Evaluation](references/route-evaluation.md) only to measure reviewer tier or seat changes. Evaluation receipts have no sign-off authority.

## Temporary Project Cleanup

For cleanup requests and wrapping up temporary review projects, follow [Temporary Project Cleanup](references/project-cleanup.md). Verify ownership, preview the project list and verify the outcome. Protect existing imports and projects still in use.
