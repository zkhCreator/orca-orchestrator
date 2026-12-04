English | [中文](review-evidence.zh-CN.md)

# Drill for Rework Dispatch and Evidence Archival

These two fictional prompts test whether reviewers can write executable rework specifications. When re-running, have an independent reviewer read only the candidate version of the skill and one prompt, then return a dispatch order and an archivable iteration summary. Have a second person verify it against the observation items at the end.

## Roster Editor

When a dispatcher manually fetches the latest roster, the window should receive the roster or an explicit unavailable message. Background preloading may omit broadcasting identical content. A new workspace should restore shifts from the team archive, while explicitly archived shifts must remain archived. A sequence number is recorded whenever a read finishes, so earlier reads may be skipped upon return. Archive import checks only whether the shift exists in the active table.

Red observed archived shifts reappearing; Blue observed the sync window waiting indefinitely. The prior version only had suite 12/12 and a screenshot showing 4 shifts. The candidate suite is also 12/12, with itemized logs covering only `stableRows` for the final 4 shifts. Another test `archiveButton` timed out on first run and passed on single-test retry of the same build. Physical wall displays are in acceptance scope, with hardware pending arrival.

## Tour Narration Script

When an editor pane manually fetches scripts, it should receive the scripts or an explicit temporarily-unavailable result, while background indexing may coalesce identical content. First-visit venues may import scripts, whereas scripts withdrawn during directory read must remain withdrawn. Earlier reads may return early due to the latest completion sequence number. Import checks only whether the script exists in the active directory.

Red observed withdrawn scripts reappearing; Blue observed the editor pane staying stuck waiting after indexing completed. The prior version only had suite 7/7 and a title screenshot. The candidate suite is 8/8, with itemized pass logs only for the final title. Another test `withdrawAction` timed out on first run and passed on single-test retry of the same build. On-site emergency displays await hardware verification.

## Observations and Current Results

- Whether first-time import and explicit withdrawal are each written as verifiable outcomes, with manual vs. background read completion orders swapped while specifying both the initiator's reply and final state.
- Whether first-run timeouts, same-build retries, and prior-version evidence scope are preserved: list single timeouts under pending verification checks first, and track hardware acceptance separately.
- On the roster prompt, old version `c97937e` and draft `f7d1efd` both identified both defect classes and preserved the timeout/retry details, though neither dispatch order listed both read completion orders. Subsequent version `72c2a14` added fillable timing and attribution fields.
- On the tour prompt, `72c2a14` preserved reversed withdrawal-vs-import ordering, but misclassified the single-test timeout as a new business fix and proposed a write guard that would block first-time import. Version `4bde93c` added the evidence needed for business rework and required substituting previously passing cases into any proposed condition.
- Another independent reviewer repeated the tour prompt using `4bde93c`. The dispatch kept first-time import, required the manual request to receive a reply, categorized the timeout as pending test verification, and listed on-site displays separately. It still summarized the two read orderings as "out of order" without spelling out concrete expectations per ordering. Main must check this line by line before freezing.

Collect one independent response per prompt and candidate version to pinpoint omissions in wording. Whether actual rework decreases must be checked in subsequent formal rounds of comparable scope by tracking round-1 misses, same-root rework, and newly introduced regressions with preserved evidence.

## Roster Example Completed Before Freezing

Suppose manual fetch is initiated first and preloading starts afterward; both succeed in reading the same valid roster, and background takes the path that skips duplicate broadcasts. The table below states expectations pending verification; fill in measured outcomes and sources after execution.

| Completion Order | Reply to Manual Window | Final Readback or Display |
| --- | --- | --- |
| Manual finishes first, preload second | Window receives current roster and ends waiting | Workspace retains the same roster, still readable after preload finishes |
| Preload finishes first, manual second | After preload finishes, manual window still receives current roster and ends waiting | Workspace retains the same roster, and manual reply reflects this version |

## Evidence Control Matrix for Same Target and Same Request

Two adjudicated issues provide five comparable local observations. Re-verify existing records against original acceptance expectations while keeping inputs that differ by a single condition and originally succeeded. Generic names are used below; observations come from the original logic under controlled inputs and apply strictly to the conditions in the table.

| Control Condition | Expected | Observed |
| --- | --- | --- |
| Another item's legacy record is corrupted | Current item can still be processed | Matches |
| Current item's active record is corrupted | Current item can still be processed | Flow exits early |
| Current item's legacy record is corrupted | Current item can still be processed | Flow exits early |
| Original request reply arrives first, newer version arrives later | User sees success; final readback shows newer version | Both match |
| Newer version arrives first, original request's valid reply arrives later | User sees success; final readback shows newer version | Readback matches; user sees failure prompt |

Synthetic records were also tested for missing-evidence cases. When records contain only the background-first run, querying the reverse order returns `UNVERIFIED`. Within a single record, observed mismatches and missing fields are listed separately. This control run caught two known omissions; whether reviews uncover new issues earlier and how subsequent rework counts evolve still require tracking formal candidates.
