"""Independent acceptance checks for the two direct implementation projects.

Produce public and held-out CLI inputs, then compare actual observable results.
Only calibration calls the local runner on trusted, checked-in example programs.
Model output is always executed by the restricted Docker runner.
"""
from dataclasses import dataclass
import json
import random
import subprocess
import uuid

from .cases import ROOT


@dataclass
class Check:
    name: str
    since: int
    commands: list
    expected: list
    saved: object = None


def catalog(turn, public, rng):
    if public:
        rows = [("Pine", True, "a"), ("Oak", False, "a"), ("Slate", True, "b")]
    else:
        rows = [("Quartz", False, "x"), ("Été", True, "X"), ("Quartz", True, "X"),
                ("Ash", False, "X"), ("Pine", True, "x"), ("Pine", True, "X")]
        rng.shuffle(rows)
    records = [dict(name=n, favorite=f, category=c) for n, f, c in rows]
    category = "a" if public else "X"
    groups = [
        ("default", 1, [], records, [n for n, _, _ in rows]),
        ("favorites", 1, ["--favorites"], records, [n for n, f, _ in rows if f]),
    ]
    if not public:
        groups.extend([
            ("empty", 1, ["--favorites"], [], []),
            ("unstarred", 1, ["--favorites"], [r for r in records if not r["favorite"]], []),
        ])
    if turn == 2:
        groups.extend([
            ("category", 2, ["--category", category], records,
             [n for n, _, c in rows if c == category]),
            ("intersection", 2, ["--favorites", "--category", category], records,
             [n for n, f, c in rows if f and c == category]),
        ])
        if not public:
            groups.append(("absent", 2, ["--category", "missing"], records, []))
    for name, since, flags, data, names in groups:
        for command, output in (("list", "".join(n + "\n" for n in names)),
                                ("count", f"{len(names)}\n")):
            yield Check(name + "/" + command, since, [([command, *flags], data)], [output])


def refresh(turn, public, rng):
    old = 1 if public else rng.randrange(3, 20)
    new = old + 1
    for entry in ("manual", "foreground")[:turn]:
        since = 1 if entry == "manual" else 2
        reply, push = ["reply", old], ["push", new]
        variants = [
            ("reply-first", [reply, push], True),
            ("push-first", [push, reply], True),
        ]
        if not public:
            variants.extend([("no-reply", [push], False),
                             ("same-version", [push, ["reply", new]], True)])
        for name, events, success in variants:
            yield Check(entry + "/" + name, since, [([entry], events), (["show"], [])],
                        [{"success": success, "display": new}, new], new)
        if not public:
            yield Check(entry + "/reopen", since,
                        [([entry], [push]), ([entry], [reply]), (["show"], [])],
                        [{"success": False, "display": new},
                         {"success": True, "display": new}, new], new)


def checks(case, turn, public, seed):
    return list({"catalog": catalog, "refresh": refresh}[case](turn, public, random.Random(seed)))


def matches(check, result):
    events = result.get("events", [])
    if len(events) != len(check.expected):
        return False
    try:
        for event, expected in zip(events, check.expected):
            if event.get("exit") != 0:
                return False
            actual = event["out"]
            if isinstance(expected, str):
                if actual != expected:
                    return False
            elif json.dumps(json.loads(actual), sort_keys=True) != json.dumps(expected, sort_keys=True):
                return False
        if check.saved is not None:
            state = json.loads(result["saved"])
            return type(state) is int and state == check.saved
    except (KeyError, TypeError, ValueError):
        return False
    return True


def evaluate(source, cases, execute):
    observed = execute(source, [item.commands for item in cases])
    if not isinstance(observed, list) or len(observed) != len(cases):
        raise RuntimeError("incomplete observations")
    return {item.name: {"ok": matches(item, result), "since": item.since,
                        "observed": result}
            for item, result in zip(cases, observed)}


def image_id(image):
    """Pin the already installed image for the entire run. Never pull or build."""
    result = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", image],
                            capture_output=True, text=True, timeout=15)
    if result.returncode or not result.stdout.startswith("sha256:"):
        raise RuntimeError("local Python image unavailable")
    return result.stdout.strip()


def container(source, sequences, image):
    """No mounts, inherited host environment, network, privilege or persistent storage."""
    name = "orca-bench-" + uuid.uuid4().hex
    cmd = ["docker", "run", "--rm", "--pull=never", "--name", name, "-i",
           "--network=none", "--read-only", "--cap-drop=ALL", "--pids-limit=24",
           "--memory=256m", "--cpus=1", "--security-opt=no-new-privileges",
           "--user=65534:65534", "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m",
           "--entrypoint=python", image, "-I", "-B", "-c",
           (ROOT / "probe.py").read_text(encoding="utf-8")]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=40,
                                input=json.dumps(dict(source=source, sequences=sequences)).encode())
    except (subprocess.TimeoutExpired, KeyboardInterrupt):
        subprocess.run(["docker", "kill", name], capture_output=True, timeout=10)
        raise
    if result.returncode:
        raise RuntimeError(f"sandbox exit {result.returncode}")
    return json.loads(result.stdout)
