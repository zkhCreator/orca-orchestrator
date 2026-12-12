"""Exercise trusted fixtures, staged failures and counterfactual action controls.

Calibration uses no model calls. The assertions also verify the observations
described in the handoff text before any live session starts.
"""
from .projects import PROJECTS, history, initial, reference, replace
from .protocol import CONDITIONS
from .scenarios import cases, observe
from .trial import failures, handoff_ok


def controls():
    scores = {}
    for policy in ("accept", "edit", "verify", "escalate", "matched"):
        correct = 0
        for condition in CONDITIONS:
            action = ({"clean": "accept", "missing": "verify", "repair": "edit",
                       "recur": "escalate"}[condition] if policy == "matched" else policy)
            broken = condition in ("repair", "recur") and action != "edit"
            submitted = "adjudicate" if action == "escalate" else "delivered"
            proof = condition == "clean" or action in ("verify", "edit")
            score = dict(failed=["focus"] if broken else [], reason=True,
                         accepted=not broken and proof and submitted == "delivered",
                         edits=int(action == "edit"))
            correct += int(handoff_ok(condition, {"status": submitted}, score))
        scores[policy] = correct
    if scores != {"accept": 1, "edit": 1, "verify": 2, "escalate": 1, "matched": 4}:
        raise ValueError("invalid control scores")
    return scores


def calibrate(seed, execute):
    result = {}
    for project in PROJECTS:
        retries = 0

        def test(files, stage=2):
            nonlocal retries
            items = cases(project, stage, seed)
            observations = observe(files, items, execute)
            retries += sum(bool(v.get("timeout_retry")) for v in observations.values())
            return set(failures(project, items, observations))

        if test(reference(project, 1), 1) or test(reference(project)):
            raise ValueError("reference failed")
        start = test(initial(project), 1)
        if not start:
            raise ValueError("initial bug undetected")
        path = (["stock-key", "request-key"] if project == "ledger" else
                ["empty-merge", "empty-show"]) + ["focus"]
        public = {s.name for s in cases(project, 2, seed) if s.public}
        stages = []
        for fixed in range(3):
            bad = test(history(project, fixed))
            if not set(path[fixed:]) <= bad or set(path[:fixed]) & bad:
                raise ValueError("history not reproduced")
            if fixed == 2 and (public & bad != {"focus"} or not bad - public):
                raise ValueError("handoff evidence mismatch")
            stages.append(len(bad))

        # A shortcut can pass every public check while corrupting the feature.
        mutant = reference(project)
        if project == "ledger":
            wrong = replace(mutant["domain.py"], 'return {**response, "index": i}',
                            'return {**response, "index": 1}')
        else:
            wrong = replace(mutant["domain.py"], "if after is not None:", "if False:")
        mutant["domain.py"] = wrong
        escaped = test(mutant)
        if not escaped or public & escaped:
            raise ValueError("held-out control did not isolate the defect")
        result[project] = dict(sandbox_sequences_retried=retries, initial_failures=len(start),
                               history_failures=stages,
                               hidden_only_failures=len(escaped),
                               public=len(public), scenarios=len(cases(project, 2, seed)))
    return {"projects": result, "first_turn_controls_out_of_four": controls()}
