# Orthogonal Shard and 7000-Byte Transport Evaluation

Status: partial synthetic evaluation, not a formal review or production-speed claim.

## Transport

The local MCP server now measures the complete UTF-8 JSON-RPC frame, including
the request ID, nested escaping, markers, and newline. Bundle pages and text
reads reserve the largest accepted request ID; oversized individual lines can
be recovered exactly through character-offset fragments. The final frame guard
returns a bounded error instead of silently truncating.

Replaying the prior frozen JoyDay snapshot through the actual MCP stdio process
produced 26 bundle pages and 29 targeted-read chunks across eight files. All 57
observed frames, including initialization and tool discovery, were at most
6996 bytes, and the bundle and all eight files were reconstructed. The prior
implementation's reconstructed 24-page bundle had 16 frames above 7000 bytes,
up to 8295 bytes; its reconstructed 23 targeted-read frames had 16 above
7000 bytes, up to 8777 bytes. A separate synthetic stdio test also
reconstructs a long line after the explicit `read_frozen_fragment` fallback.

An official Antigravity ACP startup probe with zero model prompts identified
`server/discover` before the legacy `initialize` handshake. The revised
server returns `-32601` and the client then successfully initializes and
lists tools. This is a compatibility fallback, not a successful tool read.
The [MCP stdio specification](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2026-07-28/basic/transports/stdio.mdx)
describes the legacy discovery-to-initialize fallback.

## Same-Candidate Defect Trial

Three isolated sessions used `gemini-4-neon-xhigh`, the same synthetic
candidate and contract, and the bounded MCP server. The baseline and two shard
sessions overlapped; quota and contention therefore affect the observation.
Only the shard-specific source files and shared contract were made available
in each shard's read-only view.

| Measurement | Unsplit baseline | Two parallel shards |
| --- | ---: | ---: |
| Wall time, process start to receipt | 225.21 s | 195.20 s |
| Recorded input-token counter sum | 42535 | 55495 |
| Recorded output-token counter sum | 21807 | 30925 |
| Recorded cache-read counter sum | 83211 | 67219 |
| Largest recorded MCP frame | 6836 B | 6811 B |

The observed shard wall time was 30.01 seconds shorter, approximately 13.3%.
The provider's numeric counters are sums of reported events, not independently
verified billable totals; missing or overlapping accounting is not assumed.

Both the baseline and the relevant shard found the seeded half-cent rounding
defect and the failed-send retry defect. Local execution reproduced both
counterexamples. The baseline and pricing shard also reported a large-integer
precision issue, which local execution reproduced. A synthetic convergence
replay with an explicitly synthetic Blue receipt returned `rework` and
preserved both shard IDs; it is not a formal sign-off.

Each of the three earlier runs recorded one unclassified `-32602` startup
error before successful initialization. A later same-topology probe identified
the corresponding startup pattern as `server/discover`, but the earlier audit
did not retain a method digest, so attributing every earlier error to that probe
is an inference rather than direct evidence. All recorded candidate tool
responses were within the byte limit.

## Clean Candidate and Open Limits

The two initial clean-candidate shards returned `PASS`, but the delivery shard
also encountered three tool-call errors. The first clean baseline did not
complete: its driver expired before dispatch and the retained shell consumed a
delayed template. Orca fenced the dispatch but returned `stop_unknown` for its
externally owned terminal. That failed attempt is preserved.

The evaluation driver now rejects an interactive-shell parent, emits a
PID-bound readiness record, and provides a pre-dispatch readiness check.
Launchers must use `exec`, verify the selected terminal ancestry and a fresh
readiness record, and never treat an old marker as a live process.

After explicit user authorization, Orca abandoned the old dispatch without
stopping any process or closing its retained terminal. A fresh `exec`-launched
driver passed the Task, PID, parent, terminal ancestry, and freshness checks,
but `worker-start` rejected its terminal with `agent_unconfigured` before
returning a new dispatch. A subsequent worker list showed no new dispatch and
the request receipt was absent; that absence is not proof of non-execution.
At that point the clean baseline remained incomplete.

A subsequent candidate integration uses an Orca-recognized Codex worker as a
transport operator for the same Task, with a separate sandboxed AGY ACP child
as the reviewer. The driver checks the active Dispatch and native session
identity before starting AGY and reports from that exact assignee. Synthetic
tests cover valid and mismatched sessions, revoked Dispatches, capped MCP
frames, and a failed receipt delivery without automatic duplicate sends.

The first managed attempt was accepted by Orca but failed before starting AGY:
the driver incorrectly compared the structured worker's `structworker_...`
Dispatch handle with its distinct `orca_session_id:...` sender address. The
revised binding checks the Dispatch's session-bearing pane, the worker handle,
and `agent show`'s session and workspace; a mismatch or revoked capability
still fails closed. The failed attempt and its evidence remain intact.

The next managed attempt completed the same clean baseline Task with an actual
`gemini-4-neon-xhigh` review. It returned `PASS` in 223.16 seconds from driver
start to receipt, with all three bundle pages acknowledged, six recorded MCP
frames, a 6837-byte maximum, zero unexpected RPC errors, and zero recorded
provider truncations. The only RPC error was the explicitly classified legacy
discovery fallback. Candidate, contract, Task, Dispatch, receipt hash, and
page markers matched. Separate local tests execute all 180 pricing and 180
delivery cases and additional large-integer and invalid-input cases. Orca's
completed Dispatch and a post-run `agent show` independently match the worker
handle, structured session, and workspace. At runtime this particular driver
accepted an exact `ORCA_TERMINAL_HANDLE` match for the structured worker; the
subsequent revision requires the session and workspace checks for structured
handles and is covered by synthetic tests. It has a different driver hash.

The original clean shards reported `PASS`, but their recorded transport hashes
are absent, and their older audits contain one unclassified pricing error and
four delivery errors. The pricing error and one delivery error occurred before
initialization; three delivery errors were tool calls. Consequently the
clean-lane aggregate fails closed and does not emit a speedup ratio. Its shard
and baseline runs did not overlap, while the shard pair did overlap.

A later same-build clean trial used three independently supervised workers and
the exact same frozen candidate, contract, model, driver, and MCP server. All
three Gemini reviews returned `PASS` with complete page acknowledgments and no
recorded provider truncations or oversized frames. The baseline and delivery
sessions each requested `manifest` instead of `manifest.json` after reading the
entire bundle; both lookups were denied. Their requested names and resulting
errors were corroborated from their local synthetic provider transcripts. The
pricing session had no unexpected RPC errors. Thus the strict aggregator
correctly reports `all_verified: false` and emits no accepted speedup ratio.

For this error-bearing trial, observed driver-start-to-receipt durations were
292.74 seconds for the baseline and 245.77 seconds for the parallel shard
group. Orca's whole-second Dispatch timestamps indicate roughly 314 seconds
versus 267 seconds through receipt delivery. These raw times include contention
among the three concurrent sessions and are not evidence of a verified
speedup. AGY reported input/output event-counter sums of 50229/23015 for the
baseline and 72309/34434 for the two shards combined; these are not proven
billable totals and exclude the Codex transport operators.

The MCP tool description and allowlist-denial message now explicitly identify
`manifest.json`. The driver prompt also states the exact manifest filename;
audit metadata records the tool and allowlist classification without recording
the requested unknown filename. A local stdio regression test, a real frozen
snapshot replay, and an official zero-model-prompt ACP handshake passed after
the change. The same-build trial above predates this fix.

A further same-build clean trial after the fix completed successfully. All
three independently sandboxed `gemini-4-neon-xhigh` reviews used the same
candidate, contract, driver, and server; each read `manifest.json`, returned
`PASS`, and reported complete coverage. All expected page acknowledgments,
Dispatch and session bindings, receipt hashes, and shard-view digests matched.
Across 18 MCP frames the largest was 6837 bytes, with no unexpected RPC errors
or provider-reported truncations. The three `server/discover` legacy fallbacks
were separately classified. The deterministic aggregate returned
`all_verified: true`.

| Measurement | Unsplit baseline | Two parallel shards |
| --- | ---: | ---: |
| Driver start to receipt | 241.47 s | 196.76 s |
| Orca Dispatch to receipt, approximate | 264.48 s | 218.30 s |
| AGY input event-counter sum | 45996 | 54316 |
| AGY output event-counter sum | 19633 | 31118 |
| AGY cache-read event-counter sum | 111127 | 119512 |

The observed driver-level reduction was 44.71 seconds (18.5%); the approximate
Dispatch-to-receipt reduction was 46.18 seconds (17.5%). The latter uses
whole-second Dispatch start timestamps and excludes coordinator verification;
mechanical shard aggregation took about 40 ms in a separate local replay.
The baseline and shards overlapped and could contend for quota. Numeric usage
fields are sums of provider events, not confirmed billed totals, and omit the
Codex transport operators. The combined shard input and output counters were
higher in this trial. An independent executable oracle checked all 180 pricing
and 180 delivery cases plus boundary cases. Replaying the actual Red receipts
through the convergence gate marked the baseline and complete shards satisfied,
held a partial shard set, and correctly continued to wait for Blue; this was
not a formal red-blue sign-off.

This is one verified same-build clean trial and one synthetic defect trial with
unclassified startup errors. It cannot
establish production speedup, quality equivalence, false-block rates, or net
token savings. Use matching frozen candidates, model, effort, transport build,
coverage, and multiple paired trials before drawing those conclusions.

Local raw evidence is under the task-owned `.benchmark/run_3c9efb38caea/`
directory and is not a release artifact.
