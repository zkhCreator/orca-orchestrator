# Pre-Dispatch Risk Classification

For Direct Implementation and Local Review, assess the relevant facts from the request and affected modules without requiring a risk file or Run. For formal review, run the six-field check before plan dispatch and when freezing code. Code re-reviews carry forward confirmed risks and update records with the new candidate and current-round measurements. Existing Runs keep the models, roles, and order recorded at creation.

Risk determines what to check. A sensitive path, unknown fact or repeated attempt alone cannot establish a defect, require formal review or expand acceptance. Choose Main independently by the [scope of the work](../SKILL.md#new-requests).

## Risk Record

Record the evidence source for each risk item. Set `true` when verified involved, `false` when verified not involved, and `null` or empty when material is missing. Assess plan risk from frozen original requirements, planned changes, and file responsibilities. At the code stage, inspect the full actual patch plus its readers and writers. Unknown risk takes the elevated tier.

| Field | Facts to Verify |
| --- | --- |
| `access_or_privacy` | Whether permission/trust boundaries, identity, sensitive data flows, billing, or entitlements change. |
| `stored_data_or_compatibility` | Whether legacy data, serialization, defaults, migrations, failure retries, or cross-version reads/writes are affected. |
| `async_state_or_retry` | Whether receipt ordering, cancellation, reentrancy, async writes, transactions, duplicate execution, or revocation affects outcomes. |
| `public_contract_or_external_effect` | Whether cross-client or public contracts, release permission configs, or irreversible external side effects change. |
| `material_review_conflict` | Whether Red reported a confirmed major structural risk, or independent receipts disagree on acceptance-critical facts. |
| `confirmed_rework_rounds` | Completed repairs for the most-reworked issue in scope. Start at `0`. At `>= 2` risk is elevated. Apply [same-cause escalation](feature-delivery.md#rework-and-closure) only to the still-failing issue. |

If acceptance has outcome-affecting ambiguity, major architectural trade-offs exist, or the same path recently had a confirmed defect, mark the corresponding risk as involved or pending verification. File count and diff size may indicate checking high-fan-in interfaces and implicit dependencies. Ground risk rationale in concrete behavior, data flow, or call boundaries.

## Local Preflight Check

Run [check_review_risk.py](../scripts/check_review_risk.py) from the target repository root. `$orca_redblue` refers to this skill's directory. The metadata JSON uses the six fields in the table above. The patch passed to the script during the code stage must match the full Git patch sent to reviewers, including additions and deletions. Prefer generating `--no-renames` patches so both ends are listed explicitly.

```sh
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage plan --metadata "$risk_metadata"
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage code --metadata "$risk_metadata" --patch "$frozen_code_patch"
```

The script classifies based on metadata, high-risk source paths, and added or removed mechanisms. It outputs `risk`, triggers, metadata digest, and patch digest. Triggering any item, having unknown metadata, or reaching two confirmed rework rounds on the same issue yields `elevated`. Exit `0` means the classification output is readable. Treat exit `2` on read or parse failure as unknown. Main checks the business and caller evidence per the table above and routes consequential questions in a formal Run to [complex adjudication](formal-review.md#complex-adjudication) when needed.

Bind the classification result and fact provenance to the plan or code `candidate_id` in the local checkpoint. Newly discovered risks or counterexamples raise the level of review or verification for the affected stages. For complex implementation assigned to a Sol owner, pick `gpt-6.2-sol` at `xhigh`. Main keeps its coordination route. When a wrong critical design is hard to recover from, or the user/repository requires full sign-off, use the [Formal Flow](formal-review.md). New high-risk formal Runs use that flow's strong red-review configuration and keep Main on its recorded route. Only `standard` candidates may enter round 1 of [downgrade evaluation](route-evaluation.md), with trial results kept in separate records.
