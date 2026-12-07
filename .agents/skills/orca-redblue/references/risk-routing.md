# Pre-Dispatch Risk Classification

Main checks risk from the requirements, acceptance criteria, and affected modules before selecting Direct Implementation, Local Review, or Formal Red-Blue. In the full formal flow, run this check once before plan dispatch and once when freezing code. Code re-reviews carry forward confirmed risks and update records with the new candidate and current-round measurements. Existing Runs keep the models, roles, and order recorded at creation.

## Risk Record

Record the evidence source for each risk item. Set `true` when verified involved, `false` when verified not involved, and `null` or empty when material is missing. Assess plan risk from frozen original requirements, planned changes, and file responsibilities. At the code stage, inspect the full actual patch plus its readers and writers. Unknown risk takes the elevated tier.

| Field | Facts to Verify |
| --- | --- |
| `access_or_privacy` | Whether permission/trust boundaries, identity, sensitive data flows, billing, or entitlements change. |
| `stored_data_or_compatibility` | Whether legacy data, serialization, defaults, migrations, failure retries, or cross-version reads/writes are affected. |
| `async_state_or_retry` | Whether receipt ordering, cancellation, reentrancy, async writes, transactions, duplicate execution, or revocation affects outcomes. |
| `public_contract_or_external_effect` | Whether cross-client or public contracts, release permission configs, or irreversible external side effects change. |
| `material_review_conflict` | Whether Red reported a confirmed major structural risk, or independent receipts disagree on acceptance-critical facts. |
| `high_dimensional_decision_logic` | Whether the work involves explicit rule truth tables or multi-source coverage/eligibility rules, a `>= 4`-state machine or concurrency race, cross-entry shared invariants, or multi-axis numeric/tie/rounding rules. |
| `confirmed_rework_rounds` | Number of rework rounds confirmed by test for the same issue. Set `0` on round 1; `>= 2` triggers elevated and `invariant_driven`. |

If acceptance has outcome-affecting ambiguity, major architectural trade-offs exist, or the same path recently had a confirmed defect, mark the corresponding risk as involved or pending verification. File count and diff size may indicate checking high-fan-in interfaces and implicit dependencies. Ground risk rationale in concrete behavior, data flow, or call boundaries.

## Local Preflight Check

Run [check_review_risk.py](../scripts/check_review_risk.py) from the target repository root. `$orca_redblue` refers to this skill's directory. The metadata JSON uses the seven fields in the table above (pass `--legacy-v1` only for the legacy six-field schema when resuming pre-v2 Runs). The patch passed to the script during the code stage must match the full Git patch sent to reviewers, including additions and deletions. Prefer generating `--no-renames` patches so both ends are listed explicitly.

```sh
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage plan --metadata "$risk_metadata"
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage code --metadata "$risk_metadata" --patch "$frozen_code_patch"
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage plan --metadata "$legacy_metadata" --legacy-v1
python3 -B "$orca_redblue/scripts/check_convergence.py" preflight --path "$worktree" --patch "$frozen_code_patch"
```

The risk script classifies based on the 7 metadata fields, high-risk source paths, and added or removed mechanisms (`--legacy-v1` accepts the 6-field schema strictly when resuming pre-v2 Runs). It outputs `schema_version`, deterministic `profile` (`"invariant_driven"` or `"standard"`), `governance_tier` (`"L1_standard"`, `"L2_scoped_invariant"`, or `"L3_full_contract"`), `recommended_test_contract_lock_mode` (`"none"`, `"scoped_lite"`, or `"enforced"`), `recommended_decision_contract_mode` (`"none"`, `"optional"`, or `"enforced"`), `risk`, `triggers`, `metadata_sha256`, and `patch_sha256`:

- **`L1_standard` (`profile = "standard"`, lock `none`)**: Standard Formal Red-Blue flow with compact Plan, targeted runtime/UI tests, and zero formal Decision Contract or test-lock overhead (used even when `risk = "elevated"` if `high_dimensional_decision_logic` is `false` and `confirmed_rework_rounds < 2`).
- **`L2_scoped_invariant` (`profile = "invariant_driven"`, lock `scoped_lite`, contract `optional`)**: Triggered when `high_dimensional_decision_logic` is `true` or `null` (unknown), **all** irreversible boundary risk fields (`access_or_privacy`, `stored_data_or_compatibility`, `public_contract_or_external_effect`) are `false`, `confirmed_rework_rounds < 2` (and known), and no code-stage irreversible patch trigger (`sensitive_path`, `permission`, `data_format`, `public_contract`, `rename_or_copy`) fired. Uses a compact single-source spec (or factored `tables[]` Delta Contract scoped to changed/disputed decisions) plus Implementer-authored executable Reference Oracle / PBT / MBT verification (`matrix_evidence_sha256`, `matrix_case_count >= 1`, R2+ sibling-branch audit) without forcing an isolated `Spec-to-Test Author` worktree lock unless explicitly opted in.
- **`L3_full_contract` (`profile = "invariant_driven"`, lock `enforced`, contract `enforced`)**: Triggered when `profile = "invariant_driven"` and **any** irreversible risk field is `true` or `null`, `confirmed_rework_rounds >= 2` (or `null`), or a code-stage irreversible patch trigger fires (`--legacy-v1` with `confirmed_rework_rounds >= 2` also maps to `L3_full_contract`). Enforces a factored `tables[]` [Decision Contract](decision-contract.md) (G0–G4), isolated `Spec-to-Test Author`, and SHA-256 test-contract lock.
- **Per-slice tiering**: Multi-slice Runs may assign `L1_standard`, `L2_scoped_invariant`, or `L3_full_contract` per `slice_id` (verified per slice) instead of forcing `L3_full_contract` across low-risk slices.

Run `check_convergence.py preflight` alongside it to verify host disk readiness, detect when `> 64 KB` patches require snapshot-manifest-only delivery, and surface scope-decomposition triggers (`>= 3` subsystems, `> 120 KB`, `> 15` files, or `> 1,500` lines). Exit `0` means the risk classification output is readable. Treat exit `2` on read or parse failure as unknown. Before Plan Gate lock / scope freeze, `Plan Author` (`max`) (prior to Round 1 freeze) and `Plan Red` (during Plan review, triggering Plan rework if needed) have one-way authority to escalate `profile` from `standard` (`L1_standard`) to `invariant_driven` (`L2_scoped_invariant` or `L3_full_contract` per the rules above) whenever high-dimensional decision logic is discovered during design or audit. Main checks the business and caller evidence per the table above and routes consequential questions or severity disputes in a formal Run to [complex adjudication](formal-review.md#complex-adjudication) when needed.

Bind the classification result and fact provenance to the plan or code `candidate_id` in the local checkpoint. Newly discovered risks or counterexamples raise the level of review or verification for the affected stages. For simple, low-risk tasks lacking a complex decision space, record the lightweight applicability rationale; for high-dimensional or high-risk business decision tasks, pair `L2_scoped_invariant` / `L3_full_contract` with a compact single-source spec or factored `tables[]` [Decision Contract](decision-contract.md) checked via `check_decision_contract.py`. For complex changes in Direct Implementation, pick Sol `xhigh`. When a wrong critical design is hard to recover from, or the user/repository requires full sign-off, use the [Formal Flow](formal-review.md). New high-risk formal Runs use that flow's strong red-review configuration and keep Main on its recorded route. Only `standard` candidates may enter round 1 of [downgrade evaluation](route-evaluation.md), with trial results kept in separate records.
