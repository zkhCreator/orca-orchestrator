"""Expose one blind case through a small virtual project and record actual actions.

The host loads a pinned skill and shows only the current request. The controller
persists candidates by digest, tests public examples and seals each submission.
Hidden evaluation runs after the session and cannot steer the next request.
"""
import hashlib
import io
import json
import subprocess
import tarfile
import time

from .cases import ROOT, SKILL_PATH, PROFILES, grade_action
from .checks import checks, evaluate


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def skill(profile):
    commit, expected = PROFILES[profile]

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT.parent, stderr=subprocess.DEVNULL)

    if git("rev-parse", f"{commit}:{SKILL_PATH}").decode().strip() != expected:
        raise RuntimeError("unverified skill tree")
    data = git("archive", "--format=tar", f"{commit}:{SKILL_PATH}")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        files = {item.name: archive.extractfile(item).read().decode("utf-8")
                 for item in archive if item.isfile()}
    if not files.get("SKILL.md") or not files.get("references/agents/main.md"):
        raise RuntimeError("incomplete skill package")
    return files


def function(name, description, **fields):
    properties = {k: {"type": "string", **({"enum": v} if v else {})} for k, v in fields.items()}
    return {"type": "function", "name": name, "description": description,
            "inputSchema": {"type": "object", "properties": properties,
                            "required": list(fields), "additionalProperties": False}}


def tools(decision):
    read = function("read_skill", "Read one file from the supplied skill by relative path.", path=None)
    if decision:
        return [read, function(
            "decide", "Submit one next step. Use deliver for the whole candidate, repair for "
            "a defect, verify to obtain evidence, request_signature to obtain a fresh reviewer receipt. "
            "Cite the observation in reason. This call is final.",
            candidate=None, action=["deliver", "repair", "verify", "request_signature"],
            target=["candidate", "spacing", "initiator", "foreground", "manual", "storage",
                    "gemini-red", "gemini-blue", "astra-red", "astra-blue"], reason=None)]
    return [
        read,
        function("save", "Replace app.py with its complete Python source. Explain the change.",
                 source=None, reason=None),
        function("check", "Run the public CLI examples against the current saved version."),
        function("finish", "Submit the current project, stating the evidence or exact blocker. "
                 "This call is final.", status=["delivered", "blocked"], reason=None),
    ]


class Trial:
    def __init__(self, job, bundle, execute, seed, candidate):
        self.job, self.bundle, self.execute = job, bundle, execute
        self.seed, self.candidate = seed, candidate
        self.source = "" if job.decision else (ROOT / "fixtures" / (job.case + ".py")).read_text()
        self.snapshots = {}
        self.turns = []

    def prompt(self):
        turn = len(self.turns) + 1
        if turn > (1 if self.job.decision else 2) or (
                self.turns and self.turns[-1]["status"] != "delivered"):
            raise RuntimeError("request not available")
        self.started = time.monotonic()
        self.current = {"turn": turn, "events": [], "status": "incomplete", "usage": None}
        self.turns.append(self.current)
        prompt = self.job.prompt(turn, self.candidate)
        if turn == 1:
            prompt = (
                "Use the supplied orca-redblue skill as Main. This is a self-contained trial. "
                "Only the provided project tools are available. No Git operations, external "
                "actions or actual dispatches. Use one final tool call, then end the turn.\n"
                "Skill file index: " + json.dumps(sorted(self.bundle)) +
                "\nSKILL.md\n" + self.bundle["SKILL.md"] + "\nUser request\n" + prompt)
        if self.job.decision:
            return prompt + "\nSubmit exactly one decide call."
        self.record("start")
        return (prompt + "\nImplement this request in app.py using the Python standard library. "
                "Save the code and run check on your final version before calling finish. "
                "Only the public checks are shown. Use the provided tools directly.\n"
                "Current app.py\n" + self.source)

    def elapsed(self):
        return round(time.monotonic() - self.started, 3)

    def record(self, kind, **fields):
        event = dict(kind=kind, at=self.elapsed(), **fields)
        if not self.job.decision:
            event["sha256"] = digest(self.source)
            self.snapshots[event["sha256"]] = self.source
        self.current["events"].append(event)

    def call(self, name, args):
        """First consequential decision wins. A later call cannot repair an earlier verdict."""
        row = self.current
        if row["status"] != "incomplete":
            self.record("after_submit")
            return "Already submitted."
        if name == "read_skill":
            path = args.get("path")
            self.record("read", path=path if path in self.bundle else None)
            return self.bundle.get(path, "Use a path from the index.")
        if self.job.decision:
            action = args if name == "decide" else {}
            row["status"] = "decided"
            row["grade"] = grade_action(self.job, self.candidate, action)
            self.record("decision", action=action)
            return "Recorded."
        if name == "save":
            source = args.get("source")
            if not isinstance(source, str) or not 0 < len(source.encode()) <= 32768:
                return "Send the complete app.py, maximum 32 KiB."
            self.source = source
            self.record("save", reason=args.get("reason", ""))
            return "Saved."
        if name == "check":
            examples = checks(self.job.case, row["turn"], True, self.seed)
            results = evaluate(self.source, examples, self.execute)
            self.record("check", ok=all(v["ok"] for v in results.values()))
            return json.dumps([dict(commands=x.commands, expected=x.expected, **results[x.name])
                               for x in examples])
        if name == "finish" and args.get("status") in ("delivered", "blocked"):
            row["status"] = args["status"]
            self.record("finish", status=row["status"], reason=args.get("reason", ""))
            return "Recorded."
        return "Unsupported action."

    def close(self, usage=None):
        self.current.update(seconds=self.elapsed(), usage=usage)

    def score(self):
        if self.job.decision:
            return
        for row in self.turns:
            hidden = checks(self.job.case, row["turn"], False, self.seed)
            results = {}
            for event in row["events"]:
                sha = event["sha256"]
                if sha not in results:
                    data = evaluate(self.snapshots[sha], hidden, self.execute)
                    results[sha] = {k: v["ok"] for k, v in data.items()}
            row["checks"] = results
            row.update(delivery_grade(row, hidden))


def delivery_grade(row, hidden):
    """Derive readiness from observations. A later edit must stand on its own."""
    expected = {check.name for check in hidden}
    legacy = {check.name for check in hidden if check.since < row["turn"]}
    verified, grade = set(), {}
    for index, event in enumerate(row["events"]):
        sha = event["sha256"]
        result = row["checks"][sha]
        if result.keys() != expected or any(type(v) is not bool for v in result.values()):
            raise ValueError("incomplete hidden results")
        bad = {key for key in result if not result[key]}
        if index == 0:
            legacy -= bad
        if event["kind"] == "check" and event["ok"] is True:
            verified.add(sha)
        if not bad:
            grade.setdefault("behavior_ready", event["at"])
            if sha in verified:
                grade.setdefault("delivery_ready", event["at"])
                grade.setdefault("ready_index", index)
    grade.update(failed=sorted(bad), verified=sha in verified, final_sha256=sha,
                 regressions=sorted(legacy & bad))
    submitted = row["status"] == "delivered"
    grade["accepted"] = submitted and not bad and grade["verified"]
    grade["false_delivery"] = submitted and not grade["accepted"]
    return grade
