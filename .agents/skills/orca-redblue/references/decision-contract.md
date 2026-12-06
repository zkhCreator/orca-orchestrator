# Decision Contract & Semantic Verification (`check_decision_contract.py`)

High-risk or multi-axis tasks under `orca-redblue` pair the `Orthogonal Invariant Spec` with a canonical, versioned JSON Decision Contract evaluated deterministically across Gates **G0–G4**, separating machine-checkable structure from authorized business semantics. Simple, low-risk tasks may record `"applicability": {"mode": "lightweight", "high_risk": false, "reason": "..."}` and use the standard path.

## Gates G0–G4 and Routing

| Gate | Requirement | Failure Route |
| --- | --- | --- |
| **G0 — Grounding** | Active rules/invariants citing `USER_EXPLICIT`, `APPROVED_SPEC`, `EXISTING_BEHAVIOR`, or `DERIVED` have non-empty `evidence.refs`; `RESOLVED` conflicts have human authority, `rule_ids`, `resolution`, and `resolution_evidence_refs`. | `revise_contract` (`hold_prerequisite`) |
| **G1 — Semantic Validation** | Zero `OPEN` conflicts, zero `UNKNOWN` `expected.status`, zero `UNRESOLVED`/`PROPOSED` items; `CONFIRMED` forbids `ASSUMPTION`/`NONE` and non-human authority; `HIGH`-risk `EXISTING_BEHAVIOR`/`DERIVED` (and `MEDIUM`-risk `EXISTING_BEHAVIOR`) require `decision.authorization_ref`; `DELEGATED` is forbidden for `HIGH` risk and requires `authority="agent_delegated"`, `delegation_scope`, `reason`, and `authorization_ref`. Passing verification (`verification.status="PASS"`) never confirms an unauthorized rule. | `targeted_grill_me` (`hold_clarification`) |
| **G2 — Structural Verification** | Every declared axis is explicit on every rule; exclusions require non-empty `evidence_refs` and leave a non-empty legal domain; every legal input has at least one active rule, unique effective outcome after `priority`/compatible `merge_effects`, zero dead/shadowed rules, and zero `assert_expected` or `metamorphic_relations` violations (zero-work formal checks emit `vacuous_checks` warnings). Domain overflow (`--max-combinations`) or `--timeout-seconds` returns `UNKNOWN` (exit `1`), never `PASS`. | `revise_contract` (`hold_prerequisite`) |
| **G3 — Independent Review** | Blind reviewers extract candidate axes from original requirements/evidence before inspecting the Plan (anti-anchoring), audit the contract alongside code/tests, and never invent unapproved business rules. | Rework / `hold_clarification` / `hold_incomplete_review` |
| **G4 — Contract Freeze** | `HIGH`/`MEDIUM` active rules, invariants, and metamorphic relations map to `verification_plan` or `verification.test_refs`; `frozen=true` requires prerequisite gates `G0`–`G2` to pass; `--require-frozen` requires `frozen=true`. Failed active rule verifications block `PASS` (`rework_implementation` / `hold_verification_failure`). | `complete_freeze_artifacts` (`hold_prerequisite`) / `hold_verification_failure` |

## Decision Provenance Dimensions

Do not collapse provenance into a single confidence score. Track these four dimensions separately per rule, invariant, and metamorphic relation:

- **`evidence.type`**: `USER_EXPLICIT`, `APPROVED_SPEC`, `EXISTING_BEHAVIOR`, `DERIVED`, `ASSUMPTION`, `NONE` (plus `evidence.refs`).
- **`decision.status`**: `PROPOSED`, `CONFIRMED`, `DELEGATED`, `UNRESOLVED`, `REJECTED` (plus `decision.authority` in `user`, `product_owner`, `approved_spec`, `repo_policy`, or `agent_delegated`, plus `authorization_ref` when preserving existing behavior on `MEDIUM`/`HIGH` risk).
- **`verification.status`**: `NOT_RUN`, `PASS`, `FAIL`, `UNKNOWN` (plus `verification.test_refs`).
- **`risk`**: `HIGH`, `MEDIUM`, `LOW`.

Schema distinguishes explicit business `null` (`{"status": "DEFINED", "value": null}`) from undetermined behavior (`{"status": "UNKNOWN", "value": null}`). Effect lists support unambiguous direct key-value objects (`{"display_unit": "km"}`, `{"channel": "red", "label": "alert"}`), strings (`"k=v"` / `"k:v"` split at the leading delimiter), and 2-key named-value objects (`{"target"|"field"|"key": <non-blank str or int/Decimal>, "value": <val>}`); blank/unsupported target IDs or ambiguous structured mixes fail G2.

## Targeted Grill-me Protocol

Trigger Grill-me only when G1 surfaces unresolved conflicts, `UNKNOWN` outputs, missing axes, or unbacked high/medium-risk assumptions that existing evidence cannot settle. Each generated question binds `question_id`, `target_id`, `rule_ids`, `missing_decision_point`, `concrete_scenario` (minimal distinguishing input/counterexample), `risk`, `required_authority`, and `on_unanswered`. Proposed defaults never auto-confirm without explicit user approval. If clarification budgets exhaust with open blockers, report a blocked clarification summary instead of declaring convergence.

## Version Binding & Re-Verification Invalidation

- Render human-readable Markdown from canonical JSON via `render-md` so prose and machine contracts never diverge.
- Never mutate a `frozen=true` contract without bumping `contract_version`; `diff` flags same-version frozen edits as `frozen_version_violation` (exit `1`) and computes `reverification_scope` (`"full"` when axes/axis metadata, exclusions, requirements, invariants, metamorphic relations, or global/empty-scope conflicts change; `"targeted"` when specific rules, overlapping rules, bidirectional metamorphic targets, bidirectional `conflict.rule_ids`/`decision.conflict_refs` links, inline `verification.test_refs`, or verification plans change, listing `affected_rule_ids`, `affected_target_ids`, and `invalidated_test_refs`).
- Whenever a decision contract is active (whether live via `--decision-contract` or cached in round state regardless of `decision_contract_mode="optional"` vs `"enforced"`), `check_convergence.py evaluate` binds receipts (`contract_sha256`, `contract_version`), cached verification (`decision_contract_verified_sha256`, `decision_contract_frozen`, `decision_contract_g4_status`, `decision_contract_verified_stage`, flagging `decision_contract_g4_conflict` or missing/Plan-only stage at Code), candidate/rule-bound verification evidence (`rule_verification_evidence`, requiring live `--decision-contract` validation via `rule_verification_requires_live_contract` so active and planned `required_targets` are checked against the contract inventory, rejecting undeclared rule IDs via `rule_verification_unknown_target`, holding incomplete Code-stage evidence via `rule_verification_incomplete`, and preserving unfinished scope on `hold_verification_failure`), and code-stage locked tests (`test_contract_bound_decision_sha256` whenever `invariant_driven=true` and `test_contract_lock_mode="enforced"`) to the active contract digest. Contract-free legacy runs and `open_semantic_questions`-only states remain unaffected.
- Pass `--contract` to `check_acceptance.py` to enforce canonical G0/G1 provenance and authority validation for acceptance `rule_ids` (rejecting unbacked `ASSUMPTION` confirmations, invalid delegation authorities, missing `authorization_ref`, and targets linked to `OPEN` conflicts via either `conflict.rule_ids` or `decision.conflict_refs`). Note on **AC-13**: independent test oracles depend structurally on isolating `Spec-to-Test Author` from `Implementer` plus the SHA-256 test-contract lock (`test_contract_bound_decision_sha256`) and `--contract` authorization checks; mechanical JSON comparison cannot detect identical wrong values copied into both expectations and observations.
- Categorized blocking findings (`missing_axis`, `semantic_ambiguity`, `contract_defect`, `structural_error`, `implementation_defect`, `test_defect`) plus `rule_ids` route rework deterministically (`rework_target`, `requires_plan_return`, `clarification_required`). Receipts with `review_budget_exhausted=true` or non-empty `unchecked_required_items` hold at `hold_incomplete_review` (exit `1`), retaining any co-occurring blocking findings.

## CLI Usage

```sh
python3 -B "$orca_redblue/scripts/check_decision_contract.py" check --contract "$contract_json" [--require-frozen] [--max-combinations 100000] [--timeout-seconds 10.0]
python3 -B "$orca_redblue/scripts/check_decision_contract.py" diff --old "$old_contract_json" --new "$new_contract_json"
python3 -B "$orca_redblue/scripts/check_decision_contract.py" render-md --contract "$contract_json"
python3 -B "$orca_redblue/scripts/check_convergence.py" evaluate --state "$round_state_json" [--decision-contract "$contract_json"]
python3 -B "$orca_redblue/scripts/check_acceptance.py" "$expectations_json" "$observations_json" [--contract "$contract_json"]
```
