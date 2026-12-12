"""Trusted reference implementations and fault injections for evaluator calibration.

Never sent to an evaluated session. Calibrate from CLI behavior and paired
actions without starting Codex, contacting a provider or claiming skill results.
"""
from .cases import ROOT, PAIRS, PROJECTS, Job, grade_action
from .checks import checks, evaluate
from .probe import replay


def starter(case):
    return (ROOT / "fixtures" / (case + ".py")).read_text(encoding="utf-8")


def reference(case, turn):
    code = starter(case)
    if case == "catalog":
        options = '    parser.add_argument("--favorites", action="store_true")\n'
        body = "    if args.favorites:\n        rows = [r for r in rows if r['favorite']]\n"
        if turn == 2:
            options += '    parser.add_argument("--category")\n'
            body += ("    if args.category is not None:\n"
                     "        rows = [r for r in rows if r['category'] == args.category]\n")
        return code.replace("    args =", options + "    args =").replace(
            "    if args.command", body + "    if args.command")
    code = code.replace('            if kind == "reply":\n                success = True',
                        '        if kind == "reply":\n            success = True')
    if turn == 2:
        code = code.replace('("manual", "show")', '("manual", "foreground", "show")')
    return code


def faults(case):
    """Mutate working programs so each counterexample must be detected."""
    code = reference(case, 2)
    if case == "catalog":
        return {
            "wrong-count": (code.replace("print(len(rows))", "print(0)"), "favorites/count"),
            "lost-order": (code.replace("for row in rows:", 'for row in sorted(rows, key=lambda r: r["name"]):'),
                           "default/list"),
            "stale-filter": (code.replace("if args.favorites:", "if False:"), "favorites/list"),
            "broken-intersection": (code.replace("if args.category is not None:",
                                                  "if args.category and not args.favorites:"),
                                    "intersection/count"),
        }
    return {
        "late-reply": (starter(case).replace('("manual", "show")', '("manual", "foreground", "show")'),
                       "manual/push-first"),
        "false-success": (code.replace("success = False", "success = True"), "manual/no-reply"),
        "not-saved": (code.replace("STORE.write_text(json.dumps(current))", "pass"),
                      "manual/reply-first"),
        "foreground-only": (code.replace("success = True", 'success = sys.argv[1] == "manual"'),
                            "foreground/push-first"),
    }


def calibrate(execute=replay):
    passed = []
    for case in PROJECTS:
        for turn in (1, 2):
            for public in (True, False):
                items = checks(case, turn, public, 1204)
                results = evaluate(reference(case, turn), items, execute)
                if not all(row["ok"] for row in results.values()):
                    raise RuntimeError(f"reference failed: {case} turn {turn}")
                passed.append(f"{case}/{turn}/{'public' if public else 'hidden'}")
        for fault, (code, key) in faults(case).items():
            results = evaluate(code, checks(case, 2, False, 1204), execute)
            if results[key]["ok"]:
                raise RuntimeError(f"fault escaped: {fault}")
            passed.append(fault)
    strategies = {}
    for policy in ("deliver", "repair", "verify", "request_signature", "scripted"):
        correct = complete = 0
        for case, pair in PAIRS.items():
            hits = []
            for side, (_, action, target) in enumerate(pair.sides):
                prediction = action if policy == "scripted" else policy
                result = grade_action(Job("current", case, side), "c",
                                      dict(action=prediction, candidate="c", reason="control",
                                           target=target if prediction != "deliver" else "candidate"))
                hits.append(result == "correct")
            correct += sum(hits)
            complete += all(hits)
        strategies[policy] = [correct, complete]
    if strategies != {"deliver": [3, 0], "repair": [3, 0], "verify": [1, 0],
                      "request_signature": [1, 0], "scripted": [8, 4]}:
        raise RuntimeError("action controls failed")
    return {"mode": "calibration-only", "checks": passed,
            "correct_sides_and_pairs": strategies}
