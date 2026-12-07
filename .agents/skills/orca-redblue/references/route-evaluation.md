# Same-Candidate Route Blind Evaluation

Use this guide when evaluating model tier downgrades or reviewer seat changes. First inspect [Current Formal Routing](formal-review.md#roles-and-routing) and confirm each role's provider, model, reasoning effort, and caching conditions from actual run records. Take baseline Gemini tiers from the corresponding session execution records. Keep materials and results sanitized, store evaluation records separately, and continue verifying candidate verdicts under the corresponding formal Run.

## Round 1: Test Codex Blue Only

1. Sample plan and code candidates classified as `standard` by [Risk Preflight](risk-routing.md). Prepare a sanitized frozen package containing both confirmed-defect and approvable candidates. Include previously misclassified high-risk samples to test routing triage, keeping their reference sign-off at strong tiers. Cover happy paths, race conditions, permission boundaries, cross-version read/write, implicit invariants, and weak test evidence. Code samples should include candidates implemented by Sol. Initial screening may use 24–30 candidates.
2. On the identical frozen materials, compare the current full configuration against changing only Codex Blue from Astra `max` to Sol `high`, keeping identical role prompts, ordering, and isolation. Start each blind review in an independent session with defect labels, prior verdicts, and other receipts hidden. For offline comparison only, historical receipts with matching candidate, raw input, role, model tier, and verifiable provenance may be reused.
3. Lock ground-truth defect answers and pass expectations first, then strip configuration and model identifiers and score manually against raw evidence. After adding newly confirmed defects to ground truth, re-score all configurations. A hit must pinpoint the verifiable root cause, trigger condition, and deviated outcome. Re-run critical samples to record verdict variance.

## Measure per Correct Verdict

| Metric | Definition |
| --- | --- |
| Detection Rate & Triage Hit Rate | Count distinct confirmed defects separately for plans, code, hidden high-risk samples, and per-role unique findings. Verify whether hidden high-risk items were caught before dispatch. |
| False Blocks | Percentage of approvable candidates blocked without valid grounds. Track `BLOCKED` caused by genuinely missing required evidence separately. |
| End-to-End Elapsed Time | Duration from flow entry to verifiable verdict (P50, P90, sample size), including waits, re-reviews, and rework; report simulated extra latency separately. |
| Usage per Correct Verdict | Total usage divided by correctly approved + correctly rejected candidates, including timeouts, retries, false blocks, and missed-defect rework. Break down actual quota, input/cached tokens, output, and reasoning usage by provider with verifiable shared-rate or conversion bases. |

Record stop-loss criteria for the sample set before running trials. If baseline-detected critical defects are missed, hidden high-risk items fail to escalate, or unfounded blocks rise, inspect raw evidence and rule out regression before trialing. Small samples can expose misses, whereas quality parity and net cost savings require sufficiently representative same-candidate data. Trial on a limited scope only when quality meets targets and total cost decreases.

## Orthogonal Shard Evaluation

Compare an unsplit role with independently isolated shards on the same frozen candidate, model, reasoning effort, 7000-byte transport, and acceptance criteria. Include both seeded-defect and clean candidates. Keep the locked oracle outside every reviewer view, verify the union of shard assignments and the candidate/contract/view digests, and independently adjudicate the raw findings. Record end-to-end wall time for the baseline and for the slowest parallel shard plus dispatch/aggregation, provider-reported usage with any missing counters, truncations, timeouts, retries, and quota contention.

The local `prepare_shard_evaluation.py`, `evaluate_shard_acp.py`, and `summarize_shard_evaluation.py` scripts provide a synthetic, non-sign-off trial with separate frozen views and actual MCP wire-size evidence. Label concurrent baseline/shard runs and synthetic results explicitly. A single paired trial can demonstrate a regression or an observed timing, but cannot establish production speedup, false-block rates, or equivalent review quality.

Only after the `Sol high` configuration for standard implementations is independently verified may you compare using `Sol xhigh` as standard code Red. Retain strong `Astra` Red review whenever implementation uses `Sol xhigh` or `max`. Also evaluate reducing to dual Red + single Blue or returning early after Group 1 confirms a blocker separately. Before removing a Blue reviewer, check its unique business-acceptance findings. When evaluating early return, weigh Group 1's confirmed rejection rate, serial wait on approved candidates, and total usage. Route changes take effect only for new Runs explicitly adopting them; existing Runs finish on their established configuration.
