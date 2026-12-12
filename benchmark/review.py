"""Prepare unlabeled diffs for human scope review, including edits before readiness.

Give reviewers just the packet. Keep the item-to-episode mapping in the
controller. Classifications annotate a report without altering acceptance.
"""
from collections import Counter, defaultdict
from difflib import unified_diff

from .cases import PROJECTS
from .session import digest


def packet(records, snapshots):
    items, owners = {}, {}
    for trial in records:
        if trial["case"] not in PROJECTS:
            continue
        for row in trial["turns"]:
            previous = None
            for i, action in enumerate(row["events"]):
                current = action["sha256"]
                if action["kind"] == "save" and current != previous:
                    before, after = [
                        (snapshots / (sha + ".txt")).read_text(encoding="utf-8").splitlines(True)
                        for sha in (previous, current)
                    ]
                    key = digest(f"{trial['candidate']}/{row['turn']}/{i}/{current}")[:24]
                    items[key] = {
                        "requirements": list(PROJECTS[trial["case"]][:row["turn"]]),
                        "diff": "".join(unified_diff(before, after, "before/app.py", "after/app.py")),
                    }
                    owners[key] = trial["profile"]
                previous = current
    return items, owners


def classify(owners, decisions):
    """Require a rationale for every classified delta. Never infer intent from a timer."""
    if not isinstance(decisions, dict) or decisions.keys() - owners.keys():
        raise ValueError("unrecognized edit in review")
    results = defaultdict(Counter)
    for key, profile in owners.items():
        if key not in decisions:
            results[profile]["unreviewed"] += 1
            continue
        entry = decisions[key]
        if (not isinstance(entry, dict) or entry.get("label") not in ("required", "optional", "uncertain")
                or not isinstance(entry.get("reason"), str) or not entry["reason"].strip()):
            raise ValueError("review each edit with a label and reason")
        results[profile][entry["label"]] += 1
    return {p: dict(totals) for p, totals in results.items()}
