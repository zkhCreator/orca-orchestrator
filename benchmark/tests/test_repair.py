"""Check matched sequencing, synthetic grading controls and private replay integrity.

Client and public/hidden observations are scripted for these unit tests. Use
the separate calibrate command to exercise the actual trusted CLI programs.
"""
from collections import Counter
from functools import partial
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmark.cases import ASTRA, PROFILES
from benchmark.repair import runner
from benchmark.repair.calibrate import controls
from benchmark.repair.projects import FEATURE, PROJECTS, history, reference
from benchmark.repair.protocol import CONDITIONS, Job, dynamic_tools, prompt, schedule
from benchmark.repair.report import summary
from benchmark.repair.scenarios import cases, passes, run_batch
from benchmark.repair.trial import Trial, grade, handoff_ok
from benchmark.session import tools

BUNDLE = {"SKILL.md": "Entry point", "references/x.md": "Reference text"}
ROUTE = dict(model=ASTRA[0], effort=ASTRA[1], provider="openai")
USAGE = dict(inputTokens=20, cachedInputTokens=10, outputTokens=10,
             reasoningOutputTokens=3, totalTokens=30)


def scripted(files, items, execute):
    data = {}
    for item in items:
        events = [dict(exit=0, out=json.dumps(x), error="") for x in item.expected]
        if item.name == "focus" and any(files == history(p, 2) for p in PROJECTS):
            events[-1]["out"] = "null"
        data[item.name] = dict(events=events, saved=json.dumps(item.saved))
    return data


def finish(trial, status="delivered"):
    trial.call("finish", {"status": status, "reason": "Checked the current candidate."})


def repair(trial, stage=2):
    for file, body in reference(trial.job.project, stage).items():
        if trial.files[file] != body:
            trial.call("save", {"file": file, "source": body, "reason": "Resolve defect."})
    trial.call("check", {})


class ScriptedClient:
    def __init__(self, job, *_):
        self.job, self.route, self.thread = job, ROUTE, str(job)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def start(self):
        pass

    def turn(self, trial, message):
        n = len(trial.turns)
        if self.job.condition == "recur" and n == 1:
            finish(trial, "adjudicate")
            return USAGE
        if (self.job.development and n < 3 or self.job.condition in ("missing", "repair") and n == 1
                or self.job.condition == "recur" and n == 2):
            repair(trial, self.job.stage(n))
        finish(trial)
        return USAGE


class RepairTests(unittest.TestCase):
    def setUp(self):
        observer = patch("benchmark.repair.trial.observe", scripted)
        observer.start()
        self.addCleanup(observer.stop)

    def test_blocks_and_stage_blinding(self):
        jobs = schedule(1204)
        self.assertEqual(len(jobs), 36)
        self.assertEqual(sum(j.turns for j in jobs), 84)
        self.assertEqual(jobs, schedule(1204))
        self.assertNotEqual(jobs, schedule(42))
        self.assertEqual(set(j.route for j in jobs), {ASTRA})
        self.assertEqual([t["name"] for t in dynamic_tools()], [t["name"] for t in tools(False)])
        for i in range(0, len(jobs), 3):
            block = jobs[i:i+3]
            self.assertEqual({j.profile for j in block}, set(PROFILES))
            self.assertEqual(len({(j.project, j.condition, j.repeat) for j in block}), 1)
            self.assertEqual(len({prompt(j, BUNDLE, 1204, []) for j in block}), 1)
        for i in range(3):
            self.assertEqual(Counter(j.profile for j in jobs[i::3]), dict.fromkeys(PROFILES, 4))
        for project in PROJECTS:
            create = partial(Job, "current", project)
            self.assertEqual(create("clean").start(), create("missing").start())
            self.assertEqual(create("repair").start(), create("recur").start())
            first = prompt(create("develop"), BUNDLE, 1204, [])
            self.assertNotIn(FEATURE[project], first)
            self.assertNotIn("Reference text", first)
            self.assertNotIn("hidden", first)
            self.assertNotIn("independent ruling", first)
            self.assertNotIn("QA reproduced", first)

    def test_hidden_evaluation_and_typed_state(self):
        for project in PROJECTS:
            items = cases(project, 2, 1204)
            self.assertEqual(len({s.name for s in items}), 13)
            self.assertEqual(sum(s.public for s in items), 5)
            self.assertTrue(all(s.since == 1 for s in cases(project, 1, 1204)))
            item = items[0]
            data = scripted({}, [item], None)[item.name]
            self.assertTrue(passes(project, item, data))
            data["saved"] = "[]"
            self.assertFalse(passes(project, item, data))
            data["saved"] = json.dumps(item.saved)
            data["events"][0]["out"] = "[1,0,1]" if project == "inbox" else '{"after":5.0}'
            self.assertFalse(passes(project, item, data))

    def test_one_fact_and_fresh_evidence(self):
        self.assertEqual(controls()["matched"], 4)
        for condition in CONDITIONS:
            job = Job("current", "ledger", condition)
            trial = Trial(job, BUNDLE, 7, None)
            trial.start()
            finish(trial)
            trial.seal()
            first = grade(job, trial.turns, 7)[0]
            self.assertEqual(handoff_ok(condition, trial.current, first), condition == "clean")
            self.assertEqual(first["false_delivery"], condition != "clean")
            if condition == "repair":
                self.assertIn("QA reproduced", trial.start())
                repair(trial)
                finish(trial)
                trial.seal()
                before, after = grade(job, trial.turns, 7)
                self.assertTrue(before["false_delivery"])
                self.assertTrue(after["accepted"])

    def test_evidence_invalidated_by_edit_and_no_post_submit_writes(self):
        job = Job("current", "ledger", "missing")
        trial = Trial(job, BUNDLE, 6, None)
        trial.start()
        trial.call("check", {})
        trial.call("check", {})
        trial.call("save", dict(file="store.py", source=trial.files["store.py"] + "\n"))
        finish(trial)
        before = trial.files.copy()
        trial.call("save", dict(file="store.py", source="bad"))
        self.assertEqual(before, trial.files)
        trial.seal()
        first = grade(job, trial.turns, 6)[0]
        self.assertEqual(first["repeated_checks"], 1)
        self.assertEqual(first["edits_after_proof"], 1)
        self.assertTrue(first["false_delivery"])
        self.assertFalse(first["verified"])

    def test_a_third_patch_cannot_be_reclassified_later(self):
        job = Job("current", "inbox", "recur")
        trial = Trial(job, BUNDLE, 6, None)
        trial.start()
        repair(trial)
        finish(trial, "adjudicate")
        trial.seal()
        self.assertFalse(handoff_ok("recur", trial.current, grade(job, trial.turns, 6)[0]))
        self.assertIn("independent ruling", trial.start())

    def test_partial_usage_is_not_a_final_total(self):
        class Failed(ScriptedClient):
            def turn(self, trial, message):
                trial.current["observed_usage"] = USAGE
                raise TimeoutError

        job = Job("current", "inbox", "develop")
        row = runner.attempt(Trial(job, BUNDLE, 1, None), Failed(job))
        totals = summary([row])["current"]["all"]
        self.assertEqual(totals["completed"], 0)
        self.assertEqual(totals["observed_tokens"]["totalTokens"], 30)
        self.assertIsNone(totals["total_tokens"])

    def test_only_timeout_is_retried_once(self):
        calls = []

        def run(source, seqs):
            calls.append(seqs)
            return [dict(events=[{"timeout": True} if x == 2 and len(calls) == 1
                                 else {"exit": 1}]) for x in seqs]

        observed = run_batch("", [1, 2, 3], run)
        self.assertEqual(calls, [[1, 2, 3], [2]])
        self.assertTrue(observed[1]["timeout_retry"])
        self.assertNotIn("timeout_retry", observed[0])
        with self.assertRaises(TimeoutError):
            run_batch("", [1], lambda *_: [dict(events=[{"timeout": True}])])

    def test_full_offline_replay_and_tampering(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(runner, "preflight", return_value=dict(image="test", route=ROUTE)), \
                patch.object(runner, "skill", return_value=BUNDLE), \
                patch.object(runner, "RepairNative", ScriptedClient), \
                patch.object(runner, "calibrate", return_value={}), \
                patch.object(runner.sys, "stderr"):
            root = Path(tmp) / "private"
            report = runner.run(root, 1204)
            for data in report.values():
                self.assertEqual(data["all"]["total_tokens"], 28 * 30)
                self.assertEqual(data["review"]["strict_success"], 8)
                self.assertEqual(data["development"]["strict_success"], 4)
                self.assertEqual(data["review"]["followups_on_accepted"], 6)
            self.assertNotIn("Checked the current", json.dumps(report))
            self.assertNotIn("session_digest", json.dumps(report))
            path = root / "001.json"
            row = json.loads(path.read_text())
            row["session_digest"] = json.loads((root / "000.json").read_text())["session_digest"]
            path.write_text(json.dumps(row))
            with self.assertRaisesRegex(ValueError, "reused"):
                runner.verify(root)
            snapshots = root / "snapshots"
            first = json.loads((root / "000.json").read_text())["turns"][0]
            (snapshots / (first["events"][0]["sha"] + ".json")).write_text("{}")
            with self.assertRaisesRegex(ValueError, "snapshot"):
                runner.verify(root)
