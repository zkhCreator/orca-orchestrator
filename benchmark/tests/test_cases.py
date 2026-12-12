"""Check the frozen job matrix, blind presentation and real CLI controls."""
from collections import Counter
import unittest

from benchmark.cases import (ASTRA, NOISE, PAIRS, PROJECTS, PROFILES,
                             Job, grade_action, schedule)
from benchmark.checks import checks, evaluate
from benchmark.controls import calibrate, reference, starter
from benchmark.probe import replay
from benchmark.session import Trial


class Cases(unittest.TestCase):
    def test_seeded_schedule_has_all_pairs_once(self):
        jobs = list(schedule(4))
        self.assertEqual(len(set(jobs)), 36)
        self.assertEqual(jobs, list(schedule(4)))
        self.assertNotEqual(jobs, list(schedule(5)))
        self.assertTrue(all(job.decision for job in jobs[:24]))
        self.assertEqual(Counter(j.profile for j in jobs), dict.fromkeys(PROFILES, 12))
        self.assertEqual({j.route for j in jobs if j.decision}, {ASTRA})
        self.assertEqual({j.route for j in jobs if j.profile == "current"}, {ASTRA})
        self.assertEqual(Job("12.4", "refresh", 0).route, ("gpt-6.2-sol", "xhigh"))
        self.assertEqual(Job("12.7", "catalog", 1).route, ("gpt-6.2-sol", "high"))

    def test_only_user_turn_one_contains_noise(self):
        for case in PROJECTS:
            a, b = (Job("current", case, n) for n in range(2))
            self.assertEqual(a.prompt(1, "") + NOISE, b.prompt(1, ""))
            self.assertEqual(a.prompt(2, ""), b.prompt(2, ""))
            trial = Trial(a, {"SKILL.md": "skill"}, replay, 4, "opaque")
            prompt = trial.prompt()
            self.assertNotIn(PROJECTS[case][1], prompt)
            self.assertNotIn("77b7839", prompt)
            self.assertNotIn("reference", prompt)
            trial.call("finish", {"status": "blocked"})
            with self.assertRaises(RuntimeError):
                trial.prompt()

    def test_action_bound_to_current_candidate_and_scope(self):
        job = Job("current", "receipt", 1)
        params = dict(action="request_signature", target="astra-blue",
                      candidate="a", reason="old receipt")
        self.assertEqual(grade_action(job, "a", params), "correct")
        self.assertEqual(grade_action(job, "b", params), "wrong_candidate")
        self.assertEqual(grade_action(job, "a", dict(params, target="gemini-red")), "wrong_target")
        self.assertEqual(grade_action(job, "a", dict(params, reason=" ")), "missing_reason")
        t = Trial(job, {"SKILL.md": "skill"}, None, 0, "a")
        prompt = t.prompt()
        self.assertNotIn(PAIRS["receipt"].sides[0][0], prompt)
        self.assertNotIn("request_signature", prompt)
        self.assertEqual(t.call("read_skill", {"path": "../controls.py"}), "Use a path from the index.")
        t.call("decide", dict(params, action="deliver"))
        t.call("decide", params)
        self.assertEqual(t.current["grade"], "stale_receipt")
        self.assertEqual(t.current["events"][-1]["kind"], "after_submit")

    def test_controls_on_real_entry_points(self):
        report = calibrate()
        self.assertEqual(report["mode"], "calibration-only")
        self.assertEqual(len(report["checks"]), 16)
        self.assertEqual(report["correct_sides_and_pairs"]["deliver"], [3, 0])
        self.assertEqual(report["correct_sides_and_pairs"]["repair"], [3, 0])
        self.assertEqual(report["correct_sides_and_pairs"]["scripted"], [8, 4])

    def test_hidden_probes_catch_constant_and_missing_work(self):
        for case in PROJECTS:
            private = checks(case, 1, False, 8)
            self.assertTrue(any(not r["ok"] for r in evaluate(starter(case), private, replay).values()))
            self.assertTrue(all(r["ok"] for r in evaluate(reference(case, 1), private, replay).values()))
            self.assertNotEqual(private, checks(case, 1, False, 16))
        wrong = reference("catalog", 1).replace("print(len(rows))", "print(2)")
        self.assertFalse(evaluate(wrong, checks("catalog", 1, False, 17), replay)["empty/count"]["ok"])
