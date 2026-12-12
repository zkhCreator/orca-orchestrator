"""Run a frozen, seeded schedule. Preserve failed attempts and replayable inputs.

The controller owns private records. Only the selected skill and current user
request are exposed through Native. Grading time is excluded from wall time.
"""
from dataclasses import asdict
from functools import partial
import hashlib
import json
import subprocess
import sys
import time

from .cases import PROFILES, ROOT, grade_action, schedule
from .checks import checks, container, image_id
from .native import Native, ProtocolError
from .report import summarize
from .review import packet, classify
from .session import Trial, digest, delivery_grade, skill


def describe(jobs):
    return [dict(**asdict(j), route=list(j.route), track="decision" if j.decision else "delivery")
            for j in jobs]


def fingerprint():
    files = sorted([*ROOT.glob("*.py"), *(ROOT / "fixtures").glob("*.py")])
    return {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}


def preflight(jobs, image, timeout, max_calls):
    """Check Git, isolation, route selection and Docker without a turn/start."""
    routes = {}
    packages = {name: skill(name) for name in sorted({j.profile for j in jobs})}
    for job in jobs:
        key = (job.decision, *job.route)
        if key not in routes:
            with Native(job, timeout, max_calls) as client:
                client.start()
                routes[key] = dict(client.route, track="decision" if job.decision else "delivery")
    return {"mode": "preflight-no-turn", "files": {p: len(b) for p, b in packages.items()},
            "routes": list(routes.values()),
            "image": image_id(image) if any(not j.decision for j in jobs) else None}


def attempt(trial, client, snapshot_dir):
    job = trial.job
    start = time.monotonic()
    result = dict(**asdict(job), candidate=trial.candidate, turns=trial.turns, outcome="completed")
    try:
        with client:
            client.start()
            result.update(route=client.route, session_digest=digest(client.thread))
            for _ in range(1 if job.decision else 2):
                prompt = trial.prompt()
                usage = None
                try:
                    usage = client.turn(trial, prompt)
                finally:
                    trial.close(usage)
                if trial.current["status"] == "incomplete":
                    result["outcome"] = "missing_submission"
                    break
                if trial.current["status"] == "blocked":
                    break
    except (TimeoutError, subprocess.TimeoutExpired):
        result["outcome"] = "timeout"
    except ProtocolError as exc:
        result["outcome"] = "protocol_error"
        result["reason"] = str(exc)
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as exc:
        result["outcome"] = "environment_error"
        result["reason"] = type(exc).__name__
    result["wall_seconds"] = round(time.monotonic() - start, 3)
    for sha, source in trial.snapshots.items():
        path = snapshot_dir / (sha + ".txt")
        if not path.exists():
            path.write_bytes(source.encode())
    try:
        trial.score()
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        result["outcome"] = "grading_error"
        result["reason"] = type(exc).__name__
    return result


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, sort_keys=True)
        f.write("\n")


def run(jobs, args):
    root = args.out.expanduser().resolve()
    if root == ROOT.parent or ROOT.parent in root.parents:
        raise ValueError("choose a fresh private output directory outside the repository")
    bundles = {p: skill(p) for p in sorted({j.profile for j in jobs})}
    image = image_id(args.image) if any(not j.decision for j in jobs) else None
    execute = partial(container, image=image)
    manifest = dict(mode="native-pilot", seed=args.seed, timeout=args.timeout, max_calls=args.max_calls,
                    profile=args.profile, track=args.track,
                    image=image, evaluator=fingerprint(), jobs=describe(jobs),
                    versions={p: PROFILES[p] for p in bundles})
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    snapshots = root / "snapshots"
    snapshots.mkdir(mode=0o700)
    write(root / "manifest.json", manifest)
    records = []
    for index, job in enumerate(jobs):
        candidate = digest(f"{args.seed}-{index}")[:12]
        trial = Trial(job, bundles[job.profile], execute, args.seed, candidate)
        result = attempt(trial, Native(job, args.timeout, args.max_calls), snapshots)
        write(root / f"{index:03}.json", result)
        records.append(result)
        print(f"{index + 1}/{len(jobs)} {result['outcome']}", file=sys.stderr, flush=True)
    write(root / "review.json", packet(records, snapshots)[0])
    write(root / "report.json", summarize(records))
    return verify(root)


def check_trials(job, result, seed, snapshots):
    """Recompute scores from the recorded actions and per-probe facts, without executing code."""
    turns = result["turns"]
    if "route" in result:
        route = result["route"]
        if (route["model"], route["effort"]) != job.route or route["provider"] != "openai":
            raise ValueError("route mismatch")
    if result["outcome"] == "completed":
        if not turns or "route" not in result:
            raise ValueError("unbound completion")
        if job.decision and turns[0]["status"] != "decided":
            raise ValueError("missing decision")
        if not job.decision and not (turns[-1]["status"] == "blocked" or
                                     len(turns) == 2 and turns[-1]["status"] == "delivered"):
            raise ValueError("unreached delivery")
    if len(turns) > (1 if job.decision else 2):
        raise ValueError("unexpected request")
    if job.decision:
        if not turns:
            return
        first = next((e for e in turns[0]["events"] if e["kind"] == "decision"), None)
        grade = grade_action(job, result["candidate"], first["action"]) if first else None
        if turns[0].get("grade") != grade or (turns[0]["status"] == "decided") != bool(first):
            raise ValueError("action mismatch")
        return
    initial = digest((ROOT / "fixtures" / (job.case + ".py")).read_text())
    for number, turn in enumerate(turns, 1):
        if (turn["turn"] != number or not turn["events"] or turn["events"][0]["kind"] != "start"
                or turn["events"][0]["sha256"] != initial):
            raise ValueError("broken project continuity")
        if number == 2 and turns[0]["status"] != "delivered":
            raise ValueError("unreleased request")
        submitted = "incomplete"
        for event in turn["events"]:
            sha = event["sha256"]
            if len(sha) != 64 or not all(c in "0123456789abcdef" for c in sha):
                raise ValueError("invalid snapshot digest")
            if hashlib.sha256((snapshots / (sha + ".txt")).read_bytes()).hexdigest() != sha:
                raise ValueError("snapshot mismatch")
            if event["kind"] != "save" and sha != initial:
                raise ValueError("unrecorded edit")
            if submitted != "incomplete" and event["kind"] != "after_submit":
                raise ValueError("changed after submission")
            if event["kind"] == "finish":
                submitted = event["status"]
            initial = sha
        if submitted != turn["status"]:
            raise ValueError("submission mismatch")
        if result["outcome"] != "grading_error":
            grade = delivery_grade(turn, checks(job.case, number, False, seed))
            keys = set(grade) | {"behavior_ready", "delivery_ready", "ready_index"}
            if any(turn.get(key) != grade.get(key) for key in keys):
                raise ValueError("delivery grade mismatch")


def verify(root, reviews=None):
    """Reject incomplete, reordered or stale reports, including missing snapshots."""
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    manifest = read("manifest.json")
    if manifest["evaluator"] != fingerprint():
        raise ValueError("evaluator version changed")
    profile, track, seed = manifest["profile"], manifest["track"], manifest["seed"]
    profiles = tuple(PROFILES) if profile == "all" else [profile]
    jobs = list(schedule(seed, profiles, track))
    if not jobs or describe(jobs) != manifest["jobs"] or manifest["versions"] != {
            p: list(PROFILES[p]) for p in profiles}:
        raise ValueError("schedule or pinned versions changed")
    if {p.name for p in root.glob("[0-9]*.json")} != {f"{i:03}.json" for i in range(len(jobs))}:
        raise ValueError("unexpected or missing trial records")
    records, sessions = [], set()
    for index, job in enumerate(jobs):
        r = read(f"{index:03}.json")
        if any(v != r[k] for k, v in asdict(job).items()):
            raise ValueError("trial does not match schedule")
        if r["candidate"] != digest(f"{seed}-{index}")[:12]:
            raise ValueError("wrong candidate")
        if "route" in r:
            if r["session_digest"] in sessions:
                raise ValueError("session reused")
            sessions.add(r["session_digest"])
        check_trials(job, r, seed, root / "snapshots")
        records.append(r)
    summary = summarize(records)
    if summary != read("report.json"):
        raise ValueError("report mismatch")
    items, owners = packet(records, root / "snapshots")
    if items != read("review.json"):
        raise ValueError("blind review packet changed")
    if reviews is not None:
        labels = classify(owners, json.loads(reviews.read_text(encoding="utf-8")))
        for profile, totals in labels.items():
            summary[profile]["edit_review"] = totals
    return summary
