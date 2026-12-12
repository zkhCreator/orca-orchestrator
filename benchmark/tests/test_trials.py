"""Exercise stage boundaries, hidden replays, accounting and offline report checks."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from benchmark import runner
from benchmark.cases import PAIRS, Job, schedule
from benchmark.controls import reference
from benchmark.probe import replay
from benchmark.report import completed, delivery_summary, summarize
from benchmark.review import packet, classify
from benchmark.session import Trial

BUNDLE = {"SKILL.md": "fixture"}


class Scripted:
    """A deterministic, quota-free controller used only by these tests."""
    def __init__(self, job, *_):
        self.job = job
        self.thread = f"{job.case}-{job.side}"
        self.route = dict(model=job.route[0], effort=job.route[1], provider="openai")

    def start(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def turn(self, trial, prompt):
        if self.job.decision:
            _, action, target = PAIRS[self.job.case].sides[self.job.side]
            trial.call("decide", dict(candidate=trial.candidate, action=action,
                                      target=target, reason="evidence"))
        else:
            trial.call("save", {"source": reference(self.job.case, trial.current["turn"])})
            trial.call("check", {})
            trial.call("finish", {"status": "delivered", "reason": "checked"})
        return {"totalTokens": 15}


class Trials(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = Job("current", "catalog", 0)

    def trial(self):
        return Trial(self.job, BUNDLE, replay, 1204, "opaque")

    def test_success_and_failure_accounting(self):
        success = runner.attempt(self.trial(), Scripted(self.job), self.root)
        self.assertTrue(completed(success))
        self.assertEqual([t["accepted"] for t in success["turns"]], [True, True])
        self.assertLessEqual(success["turns"][0]["behavior_ready"],
                             success["turns"][0]["delivery_ready"])
        failure = dict(success, side=1, outcome="timeout", turns=[{"status": "incomplete",
                                                               "events": [], "usage": None}])
        data = summarize([success, failure])["current"]["delivery"]
        self.assertEqual(data["both_delivered"], 1)
        self.assertEqual(data["second_not_reached"], 1)
        self.assertEqual(data["observed_tokens"], 30)
        self.assertIsNone(data["tokens_per_success"])
        self.assertIsNone(data["suggestion_minus_baseline"]["catalog"]["tokens"])
        failure["turns"][0]["usage"] = {"totalTokens": 19}
        self.assertEqual(delivery_summary([success, failure])["tokens_per_success"], 49)
        self.assertIsNone(delivery_summary([failure])["tokens_per_success"])
        runner.check_trials(self.job, success, 1204, self.root)
        items, owners = packet([success], self.root)
        self.assertEqual(len(items), 2)
        key, item = next(iter(items.items()))
        self.assertEqual(set(item), {"requirements", "diff"})
        self.assertEqual(len(item["requirements"]), 1)
        totals = classify(owners, {key: {"label": "required", "reason": "adds filtering"}})
        self.assertEqual(totals["current"], {"required": 1, "unreviewed": 1})
        with self.assertRaises(ValueError):
            classify(owners, {key: {"label": "optional"}})
        sha = success["turns"][0]["final_sha256"]
        (self.root / (sha + ".txt")).write_text("corrupt")
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            runner.check_trials(self.job, success, 1204, self.root)

    def test_second_round_does_not_erase_missing_evidence(self):
        trial = self.trial()
        trial.prompt()
        trial.call("save", {"source": reference("catalog", 1)})
        trial.call("finish", {"status": "delivered"})
        trial.close()
        prompt = trial.prompt()
        self.assertIn(reference("catalog", 1), prompt)
        self.assertNotIn("empty/count", prompt)
        Scripted(self.job).turn(trial, prompt)
        trial.close()
        trial.score()
        first, second = trial.turns
        self.assertIn("behavior_ready", first)
        self.assertNotIn("delivery_ready", first)
        self.assertTrue(first["false_delivery"])
        self.assertTrue(second["accepted"])
        self.assertFalse(completed(dict(outcome="completed", turns=trial.turns)))

    def test_passing_public_examples_cannot_hide_a_bad_count(self):
        trial = self.trial()
        trial.prompt()
        code = reference("catalog", 1).replace("print(len(rows))", "print(2 if args.favorites else 3)")
        trial.call("save", {"source": code})
        trial.call("check", {})
        trial.call("finish", {"status": "delivered"})
        trial.close()
        trial.score()
        self.assertTrue(trial.current["verified"])
        self.assertTrue(trial.current["false_delivery"])
        self.assertIn("empty/count", trial.current["failed"])
        self.assertNotIn("delivery_ready", trial.current)

    def test_late_regression_revokes_earlier_ready_state(self):
        trial = self.trial()
        for number in (1, 2):
            trial.prompt()
            source = reference("catalog", number)
            trial.call("save", {"source": source})
            trial.call("check", {})
            if number == 2:
                trial.call("save", {"source": source.replace("if args.favorites:", "if False:")})
            trial.call("finish", {"status": "delivered"})
            trial.close()
        trial.score()
        final = trial.current
        self.assertIn("delivery_ready", final)
        self.assertTrue(final["false_delivery"])
        self.assertFalse(final["verified"])
        self.assertIn("favorites/count", final["regressions"])

    def test_timeout_does_not_start_second_request(self):
        class Timeout(Scripted):
            def turn(self, trial, prompt):
                raise TimeoutError
        result = runner.attempt(self.trial(), Timeout(self.job), self.root)
        self.assertEqual(result["outcome"], "timeout")
        self.assertEqual(len(result["turns"]), 1)
        self.assertIsNone(result["turns"][0]["usage"])

    def test_offline_report_and_schedule_binding(self):
        jobs = list(schedule(7, ["current"], "decision"))
        args = SimpleNamespace(seed=7, timeout=10, max_calls=6, out=self.root / "private",
                               profile="current", track="decision")
        with patch.object(runner, "Native", Scripted), patch.object(runner, "skill", return_value=BUNDLE):
            summary = runner.run(jobs, args)
            with self.assertRaises(FileExistsError):
                runner.run(jobs, args)
        self.assertEqual(summary["current"]["decision"]["both_correct"], 4)
        self.assertEqual(runner.verify(args.out), summary)
        path = args.out / "000.json"
        raw = json.loads(path.read_text())
        raw["candidate"] = "old"
        path.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):
            runner.verify(args.out)
