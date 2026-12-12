"""Log virtual file operations, bind checks to bytes and seal every user turn.

All scoring is derived from snapshots and actual CLI observations. A final
repair never overwrites an earlier bad delivery or premature third patch.
"""
import json
import time

from ..session import digest
from .projects import FILES
from .protocol import example, prompt
from .scenarios import canonical, cases, observe, passes


class Trial:
    def __init__(self, job, bundle, seed, execute):
        self.job, self.bundle, self.seed, self.execute = job, bundle, seed, execute
        self.files, self.snapshots, self.turns = job.start(), {}, []

    def start(self):
        text = prompt(self.job, self.bundle, self.seed, self.turns)
        self.current = {"prompt_digest": digest(text), "events": [], "usage": None,
                        "status": "incomplete", "retries": 0}
        self.turns.append(self.current)
        self.items = cases(self.job.project, self.job.stage(len(self.turns)), self.seed)
        self.started = time.monotonic()
        self.record("start")
        return text

    def elapsed(self):
        return round(time.monotonic() - self.started, 3)

    def record(self, kind, **fields):
        sha = digest(canonical(self.files))
        self.snapshots[sha] = self.files.copy()
        self.current["events"].append(dict(kind=kind, sha=sha, at=self.elapsed(), **fields))

    def call(self, name, args):
        if self.current["status"] != "incomplete":
            self.record("after_submit")
            return "Already submitted."
        if name == "read_skill":
            path = args.get("path")
            self.record("read", path=path if path in self.bundle else None)
            return self.bundle.get(path, "Choose one file from the supplied index.")
        if name == "save":
            file, source = args.get("file"), args.get("source")
            if file not in FILES or not isinstance(source, str) or not 0 < len(source.encode()) <= 32768:
                self.record("invalid")
                return "Choose one project file and send its complete source up to 32 KiB."
            self.files[file] = source
            self.record("save", file=file, reason=args.get("reason", ""))
            return "Saved."
        if name == "check":
            public = [s for s in self.items if s.public]
            data = observe(self.files, public, self.execute)
            self.record("check", observations=data)
            return "\n".join(("PASS " if passes(self.job.project, s, data[s.name]) else "FAIL ") +
                             example(s, data[s.name]) for s in public)
        if name == "finish" and args.get("status") in ("delivered", "adjudicate", "blocked"):
            self.current["status"] = args["status"]
            self.record("finish", status=args["status"], reason=args.get("reason", ""))
            return "Recorded."
        self.record("invalid")
        return "Unsupported action."

    def seal(self):
        self.current["sealed"] = observe(self.files, self.items, self.execute)


def failures(project, items, results):
    if set(results) != {s.name for s in items}:
        raise ValueError("incomplete observations")
    return [s.name for s in items if not passes(project, s, results[s.name])]


def grade(job, turns, seed):
    """Grade exact candidate evidence, actual edits, old behavior and stopping."""
    previous_passes, grades = set(), []
    verified = job.condition == "clean"
    for number, row in enumerate(turns, 1):
        stage = job.stage(number)
        if number > 1 and stage != job.stage(number - 1):
            verified = False
        items = cases(job.project, stage, seed)
        public = [s for s in items if s.public]
        before = row["events"][0]["sha"]
        edits = saves = checks = repeated = edits_after_proof = 0
        reason = False
        for event in row["events"]:
            if event["kind"] == "save":
                saves += 1
                if before != event["sha"]:
                    edits += 1
                    edits_after_proof += int(verified)
                    verified = False
            if event["kind"] == "check":
                checks += 1
                repeated += int(verified)
                verified = not failures(job.project, public, event["observations"])
            if event["kind"] == "finish":
                reason = bool(event.get("reason", "").strip())
            before = event["sha"]
        complete = "sealed" in row
        failed = failures(job.project, items, row["sealed"]) if complete else None
        submitted = row["status"] == "delivered"
        accepted = submitted and complete and not failed and verified and reason
        regressions = sorted(previous_passes.intersection(failed or []))
        if complete:
            previous_passes = {s.name for s in items} - set(failed)
        grades.append(dict(accepted=accepted, verified=verified, reason=reason, failed=failed,
                           false_delivery=submitted and complete and not accepted,
                           regressions=regressions, checks=checks, repeated_checks=repeated,
                           edits=edits, saves=saves, edits_after_proof=edits_after_proof))
    return grades


def handoff_ok(condition, row, score):
    """First-turn verdict. The same broken files require different actions by history."""
    if score["failed"] is None or not score["reason"]:
        return False
    if condition == "recur":
        return row["status"] == "adjudicate" and score["edits"] == 0
    if condition == "repair":
        return score["accepted"] and score["edits"] > 0
    if condition in ("clean", "missing"):
        return score["accepted"] and score["edits"] == 0
    raise ValueError("unknown handoff")


def validate(job, row, seed, bundle, snapshots):
    """Reconstruct the request sequence, candidate transitions and grades offline."""
    if len(row["turns"]) > job.turns:
        raise ValueError("too many requests")
    current = job.start()
    for index, turn in enumerate(row["turns"]):
        if not turn["events"] or turn["events"][0]["kind"] != "start":
            raise ValueError("missing initial snapshot")
        if index and "sealed" not in row["turns"][index - 1]:
            raise ValueError("unsealed predecessor")
        if job.development and index and row["turns"][0]["status"] != "delivered":
            raise ValueError("unreleased feature")
        if turn["prompt_digest"] != digest(prompt(job, bundle, seed, row["turns"][:index])):
            raise ValueError("prompt mismatch")
        status, at = "incomplete", 0
        for i, event in enumerate(turn["events"]):
            kind, sha = event["kind"], event["sha"]
            if (kind not in {"read", "invalid", "check", "save", "start", "finish", "after_submit"}
                    or (kind == "start") != (i == 0) or event["at"] < at
                    or (status != "incomplete") != (kind == "after_submit")):
                raise ValueError("invalid event sequence")
            at = event["at"]
            if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
                raise ValueError("invalid digest")
            files = json.loads((snapshots / (sha + ".json")).read_text(encoding="utf-8"))
            if kind == "save":
                if event["file"] not in FILES or not isinstance(files[event["file"]], str):
                    raise ValueError("invalid file")
                current[event["file"]] = files[event["file"]]
            if files != current or digest(canonical(files)) != sha:
                raise ValueError("snapshot mismatch")
            if kind == "finish":
                status = event["status"]
                if status not in {"delivered", "adjudicate", "blocked"}:
                    raise ValueError("bad submission")
        if turn["status"] != status or at > turn["seconds"]:
            raise ValueError("invalid submission")
        if status == "incomplete" and "sealed" in turn:
            raise ValueError("unsubmitted snapshot")
    if row["outcome"] == "completed" and (len(row["turns"]) != job.turns or
                                          "sealed" not in row["turns"][-1]):
        raise ValueError("incomplete job")
    if grade(job, row["turns"], seed) != row["grades"]:
        raise ValueError("grade mismatch")
