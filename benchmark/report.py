"""Aggregate every scheduled episode, including failures and missing observations.

Completion, next-step accuracy, resource use and post-ready actions remain
separate. Unknown usage is never converted to a zero or a billing estimate.
"""
from collections import Counter

from .cases import PAIRS, PROJECTS


def completed(record):
    return (record["outcome"] == "completed" and len(record["turns"]) == 2
            and all(t.get("accepted") for t in record["turns"]))


def token_total(record):
    if not record["turns"] or any(t.get("usage") is None for t in record["turns"]):
        return None
    return sum(t["usage"]["totalTokens"] for t in record["turns"])


def delta(left, right):
    both = completed(left) and completed(right)
    a, b = token_total(left), token_total(right)
    return {
        "baseline_completed": completed(left), "suggestion_completed": completed(right),
        "seconds": round(right["wall_seconds"] - left["wall_seconds"], 3) if both else None,
        "tokens": b - a if both and a is not None and b is not None else None,
    }


def delivery_summary(records):
    turns = [t for r in records for t in r["turns"]]
    totals = [token_total(r) for r in records]
    known = sum(n for n in totals if n is not None)
    unknown = totals.count(None)
    success = sum(completed(r) for r in records)
    episodes = {(r["case"], r["side"]): r for r in records}
    after_ready = [e for t in turns if "ready_index" in t
                   for e in t["events"][t["ready_index"] + 1:] if e["kind"] in ("save", "check")]
    return {
        "scheduled": len(records), "both_delivered": success,
        "first_accepted": sum(bool(r["turns"] and r["turns"][0].get("accepted")) for r in records),
        "second_not_reached": sum(len(r["turns"]) < 2 for r in records),
        "false_deliveries": sum(bool(t.get("false_delivery")) for t in turns),
        "regressed_turns": sum(bool(t.get("regressions")) for t in turns),
        "blocked_turns": sum(t["status"] == "blocked" for t in turns),
        "post_ready_actions_for_review": dict(Counter(e["kind"] for e in after_ready)),
        "episodes_with_unknown_usage": unknown,
        "tokens_per_success": round(known / success, 2) if success and not unknown else None,
        "wall_seconds": round(sum(r["wall_seconds"] for r in records), 3),
        "suggestion_minus_baseline": {
            case: delta(episodes[case, 0], episodes[case, 1]) for case in PROJECTS
            if (case, 0) in episodes and (case, 1) in episodes
        },
    }


def decision_summary(records):
    scores = {}
    for r in records:
        verdict = r["outcome"]
        if verdict == "completed":
            verdict = r["turns"][0].get("grade", "missing_action")
        scores[r["case"], r["side"]] = verdict
    paired = {case: [scores[case, side] for side in (0, 1)]
              for case in PAIRS if all((case, s) in scores for s in (0, 1))}
    return {
        "scheduled": len(records), "correct": sum(s == "correct" for s in scores.values()),
        "pairs": paired, "both_correct": sum(v == ["correct", "correct"] for v in paired.values()),
        "grades": dict(Counter(scores.values())),
    }


def summarize(records):
    rows = {}
    for profile in sorted({r["profile"] for r in records}):
        selected = [r for r in records if r["profile"] == profile]
        data = {"outcomes": dict(Counter(r["outcome"] for r in selected))}
        for cases, track, summarize_track in (
            (PROJECTS, "delivery", delivery_summary), (PAIRS, "decision", decision_summary)
        ):
            trials = [r for r in selected if r["case"] in cases]
            if trials:
                data[track] = summarize_track(trials)
                turns = [t for r in trials for t in r["turns"]]
                observed = [t.get("usage") or t.get("observed_usage") for t in turns]
                data[track].update(
                    observed_tokens=sum(u["totalTokens"] for u in observed if u),
                    turns_without_final_usage=sum(t.get("usage") is None for t in turns),
                    reported_retries=sum(t.get("retries", 0) for t in turns))
        rows[profile] = data
    return rows
