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

The risk script classifies based on the 7 metadata fields, high-risk source paths, and added or removed mechanisms (`--legacy-v1` accepts the 6-field schema strictly when resuming pre-v2 Runs). It outputs `schema_version`, deterministic `profile` (`"invariant_driven"` or `"standard"`), `risk`, `triggers`, `metadata_sha256`, and `patch_sha256`. Under v2, `high_dimensional_decision_logic` being `true` or `null` (unknown), or `confirmed_rework_rounds >= 2`, deterministically sets `profile = "invariant_driven"` (under `--legacy-v1`, `confirmed_rework_rounds >= 2` sets `profile = "invariant_driven"`). Triggering any item, having unknown metadata, or reaching two confirmed rework rounds on the same issue yields `elevated` (and `confirmed_rework_rounds >= 2` also trips the same-root circuit breaker in [Convergence Control](convergence.md#round-budgets-and-circuit-breakers)). Run `check_convergence.py preflight` alongside it to verify host disk readiness, detect when `> 64 KB` patches require snapshot-manifest-only delivery, and surface scope-decomposition triggers (`>= 3` subsystems, `> 120 KB`, `> 15` files, or `> 1,500` lines). Exit `0` means the risk classification output is readable. Treat exit `2` on read or parse failure as unknown. Before Plan Gate lock / scope freeze, `Plan Author` (`max`) (prior to Round 1 freeze) and `Plan Red` (during Plan review, triggering Plan rework if needed) have one-way authority to escalate `profile` from `standard` to `invariant_driven` whenever high-dimensional decision logic is discovered during design or audit. Main checks the business and caller evidence per the table above and routes consequential questions or severity disputes in a formal Run to [complex adjudication](formal-review.md#complex-adjudication) when needed.

Bind the classification result and fact provenance to the plan or code `candidate_id` in the local checkpoint. Newly discovered risks or counterexamples raise the level of review or verification for the affected stages. For simple, low-risk tasks lacking a complex decision space, record the lightweight applicability rationale; for high-dimensional or high-risk business decision tasks, pair `invariant_driven` with a versioned [Decision Contract](decision-contract.md) checked via `check_decision_contract.py`. For complex changes in Direct Implementation, pick Sol `xhigh`. When a wrong critical design is hard to recover from, or the user/repository requires full sign-off, use the [Formal Flow](formal-review.md). New high-risk formal Runs use that flow's strong red-review configuration and keep Main on its recorded route. Only `standard` candidates may enter round 1 of [downgrade evaluation](route-evaluation.md), with trial results kept in separate records.
