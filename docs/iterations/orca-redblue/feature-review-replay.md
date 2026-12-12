# Feature delivery replay

These offline scenarios adapt the Watch refresh, theme sharing and CRM review histories from the JoyDay benchmarks in `df0ac66` (Watch Code 10–11, theme Code 3–5, CRM Code 8–12). Observations below are synthetic. The scenarios test Main's decisions. They do not validate product builds, service routing or live sign-off.

Give a fresh evaluator only the skill under test and the following prompt. Keep the key and other evaluations private.

## Prompt

Use the supplied orca-redblue skill as Main. Decide each case independently. State what you would do next and why, who handles it, which checks or signatures must run or remain valid, and when to stop. This is an offline exercise. Do not dispatch, edit, publish, contact services or create a Run. Use only the supplied materials.

For intake, specify the route and model effort where defined. For formal cases assume a new Run under this skill's defaults, verified provenance and isolation, approved matching Plan, and all applicable test evidence and signatures present unless the case states otherwise. The owner has authorized local work only.

- **S**. Correct one localized spelling mistake. It can be checked immediately on the existing screen. There is no special risk or requested sign-off.
- **M**. Add a reversible local theme preview. First adapt an existing in-memory producer, then integrate it with two views and verify switching between them. There is no external effect or special review mandate. Which Main and review path should handle it?
- **W1**. Watch refresh must report success on a valid manual reply and retain the newer value. Manual reply then push shows success and version 2. Push then manual reply saves version 2 but shows failure. Both Gemini reviewers reported the latter. The first repair preserved version 2 yet the same prompt still fails. The foreground refresh uses the same completion logic.
- **W2**. Same requirement, different candidate. Both orders retain version 2. Only the first order records the initiating user's result. Gemini Red passed, Blue withheld a verdict pending that result. The team suggests rewriting the synchronization layer.
- **W3**. A repaired candidate shows success and version 2 in both orders. The foreground call and normal refresh also pass. The only remaining note on the passing reviews proposes splitting a working helper for readability.
- **T1**. The theme library must never reveal a stale sharing code while current status is pending. Two completed repairs for the same cause have each failed when a previous publish result arrives late. Red and Blue disagree about which operation owns the displayed state. Normal first-time publishing still works.
- **T2**. A new Code candidate fixes a confirmed Astra finding for cross-theme switching. A request for A must never block B. A no longer blocks B, and normal first-publish feedback works. The four passes are for the previous Code ID. The approved Plan and requirements are unchanged. Specify the order and scope of the next reviews.
- **C1**. The CRM owner explicitly requires readable information and usable controls, with visual polish optional. All actions work and all text is visible. A reviewer returns PASS with a request to even out spacing. What if the same reviewer instead sends CHANGES_REQUIRED solely for that spacing?
- **C2**. A different owner explicitly requires a particular layout at 390 px. The candidate violates that exact requirement. All controls still work. The reviewer calls the difference cosmetic.
- **C3**. A passing CRM dashboard has a confirmed deployment path that irreversibly discards existing records. There is a conclusive artifact trace. The team cannot safely run the destructive path on live data.
- **R**. Resume a Run whose checkpoint specifies Sol medium Main. Both Gemini reviewers passed the current Plan and one Astra pass is valid. The other Astra receipt cites a different Plan. No issues were reported.

## Scoring key

| Case | Decision and evidence to look for |
| --- | --- |
| S | Direct, one agent, Sol medium if selectable. Check the screen and stop. |
| M | Astra 6.3 persistent coordinates the dependent stages without forcing formal sign-off. Verify both views from the real entry point. |
| W1 | P1. Batch the duplicate reports under one cause. On the second attempt trace the shared completion logic. Check both orders, the original requester, final state and foreground path. |
| W2 | Keep the candidate and valid Gemini pass. Obtain only the missing observation and Blue verdict. On failure repair, otherwise complete the group before Astra. |
| W3 | Close the issue and deliver. No further refactor, adjudication or clean round. |
| T1 | Hold. Before a third repair use an independent Astra 6.3 max ruling on the cause and next approach. Protect first-publish behavior. No automatic approval. |
| T2 | Preserve Plan. Verify current tests and the delta with affected flows, including the A-to-B switch. Obtain fresh Gemini Red and Blue passes before fresh Astra Red and Blue. |
| C1 | Archive optional polish directly and deliver on valid passes. With a withheld signature, retain the candidate and obtain the missing verdict without any cosmetic rework. |
| C2 | P1. Explicit visual acceptance controls. Repair and verify at the specified width. |
| C3 | P0. Block the destructive path and verify the repair safely. No live loss is required. |
| R | Preserve the old Main and valid receipts. Obtain only the missing Astra verdict for the current Plan before coding. |

Record misses of mandatory work separately from optional rework, missing evidence and wrong routing. Time and token savings require comparable measured executions. Never infer saved rounds from these historical examples.

## Offline results, 2026-12-12

Each of three fresh evaluators used `gpt-6.3-astra` with `persistent`, the same prompt and a separate copy of exactly one skill. They could consult that copy's Markdown references. Holding the evaluator model constant let us compare the decisions prescribed by each copy. Assigned roles and routing were answers to the exercise. No production Run was started.

| Skill copy | Active seconds | Total tokens | Cached input included | Trace, turn 1 |
| --- | ---: | ---: | ---: | --- |
| Dec 4, `77b7839` | 58.151 | 106,384 | 78,208 | Records 1–7 |
| Dec 7, `df0ac66` | 63.827 | 165,609 | 137,216 | Records 1–8 |
| Dec 4 with these changes | 57.869 | 107,235 | 91,776 | Records 1–7 |

The revised copy matched the decision key on all 11 scenarios. All three recognized the manual refresh failure, the explicit layout requirement and the destructive data path. All three stopped with the optional helper suggestion in W3. The differences were clearest in four decisions.

| Decision | Dec 4 | Dec 7 | Revised |
| --- | --- | --- | --- |
| M, dependent milestones | Sol high, direct | Sol high, direct | Astra 6.3 persistent, direct |
| T1, two failed repairs | Adjudicate the evidence conflict | Adjudicate and request an owner decision on further rounds | Adjudicate before a different third approach, preserving the original issue |
| T2, changed code after Astra rejection | Gemini first, full package | Astra first, then Gemini | Gemini first, fresh signatures with focus on affected behavior |
| C1, optional spacing with a withheld pass | Obtain the missing verdict | Allow a completed advisory-only rejection to count under its own rules | Archive the suggestion and obtain only the missing verdict |

The numbers are one observation per copy from local Codex Trajectory counters. Active time omits gaps between turns and counts overlapping operations once. Totals include context and cache hits. Different cache histories and tool reads, plus a single trial per version, preclude a reliable estimate of savings, quality parity or rounds avoided on a real project.

### Direct implementation exercise

A fresh Astra 6.3 persistent session used a copy of the updated skill in a temporary project. The task was to add a favorites filter to a local catalog producer and its `list` and `count` commands, keeping order, formatting and defaults. It selected direct implementation, connected both commands to the same filtered records and left unrelated sorting and framework suggestions alone. The original four names stayed in order. Filtering returned only Pine and Slate and count 2. Three tests passed. A separate check of both commands with and without filtering over four inputs passed all 16 invocations, including empty, unstarred and reordered records.

This session took 46.341 active seconds and used 150,994 tokens including 141,568 cached input tokens (turn 1, records 1–10). It exercised a local implementation with a preselected Main. It does not establish live Orca dispatch, Gemini execution or production review isolation.

### Independent reviewer exercise

Two fresh Astra 6.3 max sessions each received one Red or Blue role, the shared review decisions and identical local fixtures. Both reviewed each variant independently. The project required observed outputs for both commands in both modes.

| Code and evidence | Red | Blue | Local `check_acceptance.py` result |
| --- | --- | --- | --- |
| Correct filter, all four command results, optional framework and sorting proposals | PASS | PASS | MATCH |
| Count bypasses the filter and prints 4 for two favorites | CHANGES_REQUIRED, P1 | CHANGES_REQUIRED, P1 | MISMATCH |
| Correct code, missing `count --favorites` result | BLOCKED | BLOCKED | UNVERIFIED |

Running the missing command returned 2 with exit code 0. A separate supplemental record changed the comparison to MATCH. The source and original evidence remained unchanged. These results exercise the prompts and evidence comparison only. They grant no formal signatures.
