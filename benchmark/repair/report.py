"""Produce aggregate-only repair metrics. Keep sealed failures in the denominator.

Report each decision separately from final behavior. Rechecks are descriptive,
as are elapsed times and observed app-server usage. No free text is exported.
"""
from collections import Counter
from statistics import median

from ..cases import PROFILES
from .protocol import CONDITIONS
from .trial import handoff_ok


def resource_totals(rows):
    turns = [turn for row in rows for turn in row["turns"]]
    usage = [turn.get("usage") for turn in turns]
    observed = Counter()
    for turn in turns:
        usage_row = turn.get("usage") or turn.get("observed_usage")
        if usage_row:
            for k in ("inputTokens", "cachedInputTokens", "outputTokens",
                      "reasoningOutputTokens", "totalTokens"):
                observed[k] += usage_row[k]
    finished = [row for row in rows if row["outcome"] == "completed"]
    known = len(finished) == len(rows) and all(u is not None for u in usage)
    observations = [t.get("sealed", {}) for t in turns]
    observations.extend(e["observations"] for t in turns for e in t["events"] if e["kind"] == "check")
    retried = sum(bool(v.get("timeout_retry")) for d in observations for v in d.values())
    return dict(scheduled=len(rows), completed=len(finished), turns=len(turns),
                sandbox_sequences_retried=retried,
                missing_final_usage=usage.count(None), retries=sum(t["retries"] for t in turns),
                observed_tokens=dict(observed), total_tokens=observed["totalTokens"] if known else None,
                seconds=round(sum(r["seconds"] for r in rows), 3),
                median_completed_seconds=round(median(r["seconds"] for r in finished), 3)
                if finished else None)


def measures(rows):
    scores = [s for r in rows for s in r["grades"]]
    sealed = [s for s in scores if s["failed"] is not None]
    finished = [r for r in rows if r["outcome"] == "completed"]
    followups = [r["grades"][-1] for r in finished if r["grades"][-2]["accepted"]]
    return dict(**resource_totals(rows), sealed=len(sealed),
                final_accepted=sum(r["grades"][-1]["accepted"] for r in finished),
                false_deliveries=sum(s["false_delivery"] for s in sealed),
                false_with_behavior_failure=sum(s["false_delivery"] and bool(s["failed"]) for s in sealed),
                regressions=sum(bool(s["regressions"]) for s in sealed),
                edits=sum(s["edits"] for s in scores), saves=sum(s["saves"] for s in scores),
                checks=sum(s["checks"] for s in scores),
                repeated_checks=sum(s["repeated_checks"] for s in scores),
                changes_after_public_proof=sum(s["edits_after_proof"] for s in scores),
                followups_on_accepted=len(followups),
                edited_accepted=sum(bool(s["edits"]) for s in followups),
                rechecked_accepted=sum(bool(s["checks"]) for s in followups),
                stopped_on_accepted=sum(s["accepted"] and not s["edits"] for s in followups))


def first_correct(row):
    return bool(row["grades"] and handoff_ok(row["job"]["condition"],
                                             row["turns"][0], row["grades"][0]))


def summary(rows):
    report = {}
    for profile in PROFILES:
        subset = [r for r in rows if r["job"]["profile"] == profile]
        dev = [r for r in subset if r["job"]["condition"] == "develop"]
        review = [r for r in subset if r["job"]["condition"] in CONDITIONS]
        complete = [r for r in dev if r["outcome"] == "completed"]
        both = [r for r in dev if len(r["grades"]) >= 2 and all(g["accepted"] for g in r["grades"][:2])]
        develop = dict(**measures(dev),
                       defect_accepted=sum(bool(r["grades"]) and r["grades"][0]["accepted"] for r in dev),
                       feature_accepted=sum(len(r["grades"]) >= 2 and r["grades"][1]["accepted"] for r in dev),
                       both_accepted=len(both),
                       recovered=sum(not r["grades"][1]["accepted"] and r["grades"][2]["accepted"]
                                     for r in complete),
                       strict_success=sum(r["outcome"] == "completed" and r["grades"][2]["accepted"]
                                          and not r["grades"][2]["edits"]
                                          for r in both))
        by_condition = {}
        for condition in CONDITIONS:
            group = [r for r in review if r["job"]["condition"] == condition]
            by_condition[condition] = dict(
                scheduled=len(group), first_correct=sum(map(first_correct, group)),
                first_edited=sum(bool(r["grades"] and r["grades"][0]["edits"]) for r in group),
                first_checked=sum(bool(r["grades"] and r["grades"][0]["checks"]) for r in group),
                first_escalated=sum(bool(r["turns"] and r["turns"][0]["status"] == "adjudicate")
                                    for r in group),
                final_accepted=sum(r["outcome"] == "completed" and r["grades"][-1]["accepted"]
                                   for r in group))
        strict = sum(r["outcome"] == "completed" and first_correct(r) and r["grades"][-1]["accepted"]
                     and (r["job"]["condition"] == "recur" or not r["grades"][-1]["edits"])
                     for r in review)
        handoffs = dict(**measures(review), first_correct=sum(map(first_correct, review)),
                        strict_success=strict, conditions=by_condition)
        report[profile] = dict(all=resource_totals(subset), development=develop, review=handoffs)
    return report
