"""Run a single matched experiment and verify private, append-only results.

Reuse the original pilot's native transport, container limits and pinned skill
loader. Never execute model output on the host. The turn timer includes tool
calls, excludes the host's sealed evaluation, and never resets on a retry.
"""
from dataclasses import asdict
from functools import partial
import hashlib
import json
import subprocess
import sys
import time

from ..cases import ASTRA, PROFILES, ROOT
from ..checks import container, image_id
from ..native import ProtocolError
from ..runner import fingerprint, write
from ..session import digest, skill
from .calibrate import calibrate
from .protocol import RepairNative, schedule
from .report import summary
from .trial import Trial, grade, validate

IMAGE = "python:3.12-slim"
TIMEOUT = 420
MAX_CALLS = 36


def evaluator():
    files = fingerprint()
    for path in sorted((ROOT / "repair").glob("*.py")):
        files[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def plan(seed):
    return dict(suite="repair-v2", jobs=[asdict(j) for j in schedule(seed)], seed=seed,
                versions={k: list(v) for k, v in PROFILES.items()}, route=list(ASTRA),
                timeout=TIMEOUT, max_calls=MAX_CALLS, evaluator=evaluator())


def preflight(seed):
    packages = {name: len(skill(name)) for name in PROFILES}
    image = image_id(IMAGE)
    with RepairNative(schedule(seed)[0], TIMEOUT, MAX_CALLS) as client:
        client.start()
        return dict(mode="preflight-no-turn", route=client.route, packages=packages, image=image)


def attempt(trial, client):
    job = trial.job
    record = dict(job=asdict(job), outcome="completed", turns=trial.turns)
    start = time.monotonic()
    grading_seconds = 0
    phase = "session"
    try:
        with client:
            client.start()
            record.update(route=client.route, session_digest=digest(client.thread))
            for number in range(1, job.turns + 1):
                message = trial.start()
                try:
                    trial.current["usage"] = client.turn(trial, message)
                finally:
                    trial.current["seconds"] = trial.elapsed()
                if trial.current["status"] == "incomplete":
                    record["outcome"] = "missing_submission"
                    break
                phase = "grading"
                tick = time.monotonic()
                try:
                    trial.seal()
                finally:
                    grading_seconds += time.monotonic() - tick
                phase = "session"
                if job.development and number == 1 and trial.current["status"] != "delivered":
                    record["outcome"] = "feature_unreached"
                    break
    except (TimeoutError, subprocess.TimeoutExpired):
        record["outcome"] = phase + "_timeout"
    except ProtocolError:
        record["outcome"] = "protocol_error"
    except (OSError, RuntimeError, KeyError, TypeError, ValueError, subprocess.SubprocessError) as exc:
        record.update(outcome=phase + "_error", error_type=type(exc).__name__)
    record["seconds"] = round(time.monotonic() - start - grading_seconds, 3)
    record["grading_seconds"] = round(grading_seconds, 3)
    record["grades"] = grade(job, trial.turns, trial.seed)
    return record


def run(root, seed):
    root = root.expanduser().resolve()
    if root == ROOT.parent or ROOT.parent in root.parents:
        raise ValueError("choose a new private directory outside the repository")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    snapshots = root / "snapshots"
    snapshots.mkdir(mode=0o700)
    jobs = schedule(seed)
    flight = preflight(seed)
    execute = partial(container, image=flight["image"])
    bundles = {name: skill(name) for name in PROFILES}
    manifest = dict(**plan(seed), preflight=flight, calibration=calibrate(seed, execute))
    write(root / "manifest.json", manifest)
    print("calibrated", file=sys.stderr, flush=True)
    records = []
    for i, job in enumerate(jobs):
        trial = Trial(job, bundles[job.profile], seed, execute)
        record = attempt(trial, RepairNative(job, TIMEOUT, MAX_CALLS))
        for sha, files in trial.snapshots.items():
            path = snapshots / (sha + ".json")
            if not path.exists():
                write(path, files)
        write(root / f"{i:03}.json", record)
        records.append(record)
        print(f"{i + 1}/{len(jobs)} {record['outcome']}", file=sys.stderr, flush=True)
    write(root / "report.json", summary(records))
    return verify(root)


def verify(root):
    """Recalculate grades and aggregate data without Docker or model calls."""
    def read(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    manifest = read("manifest.json")
    seed = manifest["seed"]
    expected = plan(seed)
    if any(manifest[k] != v for k, v in expected.items()):
        raise ValueError("experiment definition changed")
    jobs = schedule(seed)
    if {p.name for p in root.glob("[0-9]*.json")} != {f"{i:03}.json" for i in range(len(jobs))}:
        raise ValueError("missing or unexpected records")
    bundles = {name: skill(name) for name in PROFILES}
    route = manifest["preflight"]["route"]
    if (route["model"], route["effort"], route["provider"]) != (*ASTRA, "openai"):
        raise ValueError("unexpected route")
    records, seen = [], set()
    for index, job in enumerate(jobs):
        row = read(f"{index:03}.json")
        if row["job"] != asdict(job):
            raise ValueError("wrong job order")
        if "route" in row:
            session = row["session_digest"]
            if row["route"] != route or not session or session in seen:
                raise ValueError("reused session or mismatched route")
            seen.add(session)
        elif row["turns"] or row["outcome"] == "completed":
            raise ValueError("unbound session")
        validate(job, row, seed, bundles[job.profile], root / "snapshots")
        records.append(row)
    report = summary(records)
    if report != read("report.json"):
        raise ValueError("summary mismatch")
    return report
