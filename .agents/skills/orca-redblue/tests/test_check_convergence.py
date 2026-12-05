"""Purpose: Verify convergence gate evaluation and preflight checks via local CLI.

Inputs/Outputs: Synthetic round states and Git patches exercise gating, delta routing,
adjudication clearance, circuit breakers, and host/payload preflight checks.
Boundaries: Does not invoke Orca workers or read real workspace artifacts.
"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_convergence.py"
REPO = SCRIPT.parents[4]


def make_patch(files=1, body_lines_per_file=2, line_width=20):
    chunks = []
    payload = "x" * line_width
    for idx in range(files):
        path = f"src/mod_{idx}.py"
        lines = [f"+line_{n}_{payload}" for n in range(body_lines_per_file)]
        chunks.append(
            f"diff --git a/{path} b/{path}\n"
            f"--- a/{path}\n"
            f"+++ b/{path}\n"
            f"@@ -1,0 +1,{body_lines_per_file} @@\n"
            + "\n".join(lines)
            + "\n"
        )
    return "".join(chunks)


def receipt(role, candidate_id="cand-1", verdict="PASS", findings=None):
    data = {"role": role, "candidate_id": candidate_id, "verdict": verdict}
    if findings is not None:
        data["findings"] = findings
    return data


class ConvergenceCLITests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def run_evaluate(self, state):
        state_file = self.scratch / "state.json"
        state_file.write_text(
            state if isinstance(state, str) else json.dumps(state), encoding="utf-8"
        )
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "evaluate", "--state", str(state_file)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )

    def eval_json(self, state, expected_exit=0):
        proc = self.run_evaluate(state)
        self.assertEqual(proc.returncode, expected_exit, proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def run_preflight(self, *args, patch=None):
        cmd = [sys.executable, "-B", str(SCRIPT), "preflight", *args]
        if patch is not None:
            patch_file = self.scratch / "candidate.patch"
            patch_file.write_text(patch, encoding="utf-8")
            cmd.extend(["--patch", str(patch_file)])
        return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)

    def test_round1_group1_pass_dispatches_group2_full(self):
        state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [receipt("gemini-red"), receipt("gemini-blue")],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "wait_or_dispatch")
        self.assertEqual(report["active_group"], "group2")
        self.assertEqual(report["next_dispatch_roles"], ["astra-red", "astra-blue"])
        self.assertEqual(report["dispatch_review_scope"], "full")
        self.assertEqual(report["review_scope"], "full")

    def test_round1_all_four_pass_advances_gate(self):
        state = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red", "plan-1"),
                receipt("gemini-blue", "plan-1"),
                receipt("astra-red", "plan-1"),
                receipt("astra-blue", "plan-1"),
            ],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "advance_gate")

    def test_role_normalization_accepts_display_variants(self):
        state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("Gemini  Red"),
                receipt("gemini_blue"),
                receipt("ASTRA_RED"),
                receipt("Astra Blue"),
            ],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "advance_gate")
        self.assertEqual(
            report["role_statuses"],
            {
                "gemini-red": "satisfied",
                "gemini-blue": "satisfied",
                "astra-red": "satisfied",
                "astra-blue": "satisfied",
            },
        )

    def test_p2_p3_only_changes_required_defers_and_advances(self):
        state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="CHANGES_REQUIRED",
                    findings=[
                        {"id": "F-1", "severity": "P2", "summary": "synthetic NUL status code"},
                        {"id": "F-2", "severity": "p3", "summary": "counter off by whitespace"},
                    ],
                ),
                receipt("astra-blue"),
            ],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "advance_gate")
        self.assertEqual(report["role_statuses"]["astra-red"], "satisfied_non_blocking")
        self.assertEqual(len(report["deferred_followups"]), 2)

    def test_p1_in_group2_triggers_rework_with_delta_group2_first(self):
        state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "ISS-1", "severity": "P1", "summary": "revoked session accepted"}],
                ),
                receipt("astra-blue"),
            ],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "rework")
        self.assertEqual(report["next_round"], 2)
        self.assertEqual(report["next_review_scope"], "delta")
        self.assertEqual(report["next_first_group"], "group2")
        self.assertEqual(report["blocking_count"], 1)

    def test_partial_group_waits_for_peer_before_rework(self):
        state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "ISS-1", "severity": "P1", "summary": "missing boundary check"}],
                ),
            ],
        }
        report = self.eval_json(state, expected_exit=0)
        self.assertEqual(report["action"], "wait_or_dispatch")
        self.assertEqual(report["active_group"], "group2")
        self.assertEqual(report["next_dispatch_roles"], ["astra-blue"])

    def test_rejecting_group_first_round2_sequence(self):
        base_state = {
            "stage": "code",
            "candidate_id": "cand-2",
            "round": 2,
            "last_rejecting_group": "group2",
            "group1_passed_candidate_id": "cand-1",
        }
        step1 = self.eval_json({**base_state, "receipts": []}, expected_exit=0)
        self.assertEqual(step1["action"], "wait_or_dispatch")
        self.assertEqual(step1["active_group"], "group2")
        self.assertEqual(step1["next_dispatch_roles"], ["astra-red", "astra-blue"])
        self.assertEqual(step1["dispatch_review_scope"], "delta")

        step2 = self.eval_json(
            {
                **base_state,
                "receipts": [receipt("astra-red", "cand-2"), receipt("astra-blue", "cand-2")],
            },
            expected_exit=0,
        )
        self.assertEqual(step2["action"], "wait_or_dispatch")
        self.assertEqual(step2["active_group"], "group1")
        self.assertEqual(step2["next_dispatch_roles"], ["gemini-red", "gemini-blue"])
        self.assertEqual(step2["dispatch_review_scope"], "delta")
        self.assertEqual(step2["delta_base_candidate_id"], "cand-1")

        step3 = self.eval_json(
            {
                **base_state,
                "receipts": [
                    receipt("astra-red", "cand-2"),
                    receipt("astra-blue", "cand-2"),
                    receipt("gemini-red", "cand-2"),
                    receipt("gemini-blue", "cand-2"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(step3["action"], "advance_gate")

    def test_adjudication_clearance_pending_and_blocked_invariants(self):
        cleared = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="CHANGES_REQUIRED",
                    findings=[
                        {"id": "F-1", "severity": "P1", "adjudication": "downgraded_non_blocking"},
                        {"id": "F-2", "severity": "P0", "adjudication": "ruled_out"},
                    ],
                ),
                receipt("astra-blue"),
            ],
        }
        cleared_report = self.eval_json(cleared, expected_exit=0)
        self.assertEqual(cleared_report["action"], "advance_gate")
        self.assertEqual(len(cleared_report["deferred_followups"]), 1)
        self.assertEqual(len(cleared_report["ruled_out_findings"]), 1)

        pending = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "F-3", "severity": "P1", "adjudication": "pending_verification"}],
                ),
                receipt("astra-blue"),
            ],
        }
        pending_report = self.eval_json(pending, expected_exit=1)
        self.assertEqual(pending_report["action"], "hold_verification")
        self.assertEqual(len(pending_report["pending_verification"]), 1)

        blocked = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red"),
                receipt("gemini-blue"),
                receipt(
                    "astra-red",
                    verdict="BLOCKED",
                    findings=[{"id": "F-4", "severity": "P2", "adjudication": "ruled_out"}],
                ),
                receipt("astra-blue"),
            ],
        }
        blocked_report = self.eval_json(blocked, expected_exit=1)
        self.assertEqual(blocked_report["action"], "hold_blocked")
        self.assertEqual(blocked_report["blocked_roles"], ["astra-red"])

    def test_failsafes_stale_and_schema_errors(self):
        pass_with_p1 = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red", verdict="PASS", findings=[{"severity": "P1"}]),
                receipt("gemini-blue"),
            ],
        }
        self.assertEqual(self.eval_json(pass_with_p1, expected_exit=0)["action"], "rework")

        empty_reject = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red", verdict="CHANGES_REQUIRED", findings=[]),
                receipt("gemini-blue"),
            ],
        }
        empty_report = self.eval_json(empty_reject, expected_exit=0)
        self.assertEqual(empty_report["action"], "rework")
        self.assertEqual(empty_report["unstructured_rejections"], ["gemini-red"])

        omitted_sev = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt("gemini-red", verdict="CHANGES_REQUIRED", findings=[{"summary": "uncategorized"}]),
                receipt("gemini-blue"),
            ],
        }
        self.assertEqual(self.eval_json(omitted_sev, expected_exit=0)["action"], "rework")

        stale = {
            "stage": "code",
            "candidate_id": "cand-2",
            "round": 2,
            "receipts": [
                receipt("gemini-red", candidate_id="cand-1"),
                receipt("gemini-red", candidate_id="cand-2"),
                receipt("gemini-blue", candidate_id="cand-2"),
                receipt("astra-red", candidate_id="cand-2"),
                receipt("astra-blue", candidate_id="cand-2"),
            ],
        }
        stale_report = self.eval_json(stale, expected_exit=0)
        self.assertEqual(stale_report["action"], "advance_gate")
        self.assertEqual(len(stale_report["stale_receipts"]), 1)
        self.assertEqual(stale_report["stale_receipts"][0]["candidate_id"], "cand-1")

        bad_inputs = [
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "receipts": [receipt("gemini-red"), receipt("Gemini Red")],
            },
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "receipts": [receipt("unknown-reviewer")],
            },
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": True,
                "receipts": [],
            },
            '{"stage": "code", "stage": "plan"}',
        ]
        for bad in bad_inputs:
            with self.subTest(bad=bad):
                proc = self.run_evaluate(bad)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

    def test_circuit_breakers(self):
        budget = {
            "stage": "code",
            "candidate_id": "cand-3",
            "round": 3,
            "max_rounds": 3,
            "receipts": [
                receipt("gemini-red", "cand-3"),
                receipt("gemini-blue", "cand-3"),
                receipt(
                    "astra-red",
                    "cand-3",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "ISS-1", "severity": "P1", "outside_delta": True}],
                ),
                receipt("astra-blue", "cand-3"),
            ],
        }
        r_budget = self.eval_json(budget, expected_exit=1)
        self.assertEqual(r_budget["action"], "pause_circuit_breaker")
        self.assertIn("round_budget_exhausted", r_budget["circuit_breakers"])
        self.assertTrue(r_budget["blocking_findings"][0]["outside_delta"])

        same_root = {
            "stage": "code",
            "candidate_id": "cand-2",
            "round": 2,
            "max_rounds": 5,
            "same_root_rework_counts": {"ISS-1": 2},
            "receipts": [
                receipt("gemini-red", "cand-2"),
                receipt("gemini-blue", "cand-2"),
                receipt("astra-red", "cand-2", verdict="CHANGES_REQUIRED", findings=[{"id": "ISS-1", "severity": "P1"}]),
                receipt("astra-blue", "cand-2"),
            ],
        }
        r_same = self.eval_json(same_root, expected_exit=1)
        self.assertEqual(r_same["action"], "pause_circuit_breaker")
        self.assertIn("same_root_cap_reached", r_same["circuit_breakers"])

        non_mono_pos = {
            "stage": "code",
            "candidate_id": "cand-3",
            "round": 3,
            "max_rounds": 5,
            "round_blocking_history": [2, 2],
            "receipts": [
                receipt("gemini-red", "cand-3"),
                receipt("gemini-blue", "cand-3"),
                receipt(
                    "astra-red",
                    "cand-3",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "A", "severity": "P1"}, {"id": "B", "severity": "P1"}],
                ),
                receipt("astra-blue", "cand-3"),
            ],
        }
        r_mono_pos = self.eval_json(non_mono_pos, expected_exit=1)
        self.assertEqual(r_mono_pos["action"], "pause_circuit_breaker")
        self.assertIn("non_monotonic_convergence", r_mono_pos["circuit_breakers"])

        non_mono_neg = {
            "stage": "code",
            "candidate_id": "cand-3",
            "round": 3,
            "max_rounds": 5,
            "round_blocking_history": [3, 2],
            "receipts": non_mono_pos["receipts"],
        }
        r_mono_neg = self.eval_json(non_mono_neg, expected_exit=0)
        self.assertEqual(r_mono_neg["action"], "rework")

        infra = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "consecutive_infra_failures": 2,
            "receipts": [],
        }
        r_infra = self.eval_json(infra, expected_exit=1)
        self.assertEqual(r_infra["action"], "pause_circuit_breaker")
        self.assertEqual(r_infra["circuit_breakers"], ["consecutive_infra_failures"])

    def test_preflight_checks(self):
        small_proc = self.run_preflight(
            "--path", str(REPO), "--min-free-mib", "1", patch=make_patch(files=1, body_lines_per_file=2)
        )
        self.assertEqual(small_proc.returncode, 0, small_proc.stderr)
        small = json.loads(small_proc.stdout)
        self.assertEqual(small["delivery_mode"], "inline_or_snapshot")
        self.assertFalse(small["decomposition_recommended"])
        self.assertEqual(small["warnings"], [])

        # > 64 KiB and <= 120 KiB: ~80 KiB
        med_proc = self.run_preflight(
            "--path", str(REPO), "--min-free-mib", "1", patch=make_patch(files=2, body_lines_per_file=400, line_width=90)
        )
        self.assertEqual(med_proc.returncode, 1, med_proc.stderr)
        med = json.loads(med_proc.stdout)
        self.assertEqual(med["delivery_mode"], "snapshot_manifest_only")
        self.assertIn("inline_payload_exceeded", med["warnings"])
        self.assertFalse(med["decomposition_recommended"])

        # > 120 KiB
        big_proc = self.run_preflight(
            "--path", str(REPO), "--min-free-mib", "1", patch=make_patch(files=2, body_lines_per_file=700, line_width=90)
        )
        self.assertEqual(big_proc.returncode, 1)
        big = json.loads(big_proc.stdout)
        self.assertTrue(big["decomposition_recommended"])
        self.assertIn("patch_bytes", big["split_triggers"])
        self.assertIn("oversized_candidate_split_recommended", big["warnings"])

        # > 15 files
        many_files = json.loads(
            self.run_preflight(
                "--path", str(REPO), "--min-free-mib", "1", patch=make_patch(files=16, body_lines_per_file=1)
            ).stdout
        )
        self.assertTrue(many_files["decomposition_recommended"])
        self.assertIn("changed_files", many_files["split_triggers"])

        # > 1500 changed lines (small line width so bytes < 120 KiB)
        many_lines = json.loads(
            self.run_preflight(
                "--path", str(REPO), "--min-free-mib", "1", patch=make_patch(files=2, body_lines_per_file=760, line_width=5)
            ).stdout
        )
        self.assertTrue(many_lines["decomposition_recommended"])
        self.assertIn("changed_lines", many_lines["split_triggers"])

        # --subsystems 3
        sub_proc = self.run_preflight("--path", str(REPO), "--min-free-mib", "1", "--subsystems", "3")
        self.assertEqual(sub_proc.returncode, 1)
        sub = json.loads(sub_proc.stdout)
        self.assertTrue(sub["decomposition_recommended"])
        self.assertIn("subsystems", sub["split_triggers"])

        # low disk + --container-tests default 5120
        low_disk = self.run_preflight("--path", str(REPO), "--min-free-mib", "999999999")
        self.assertEqual(low_disk.returncode, 1)
        self.assertIn("disk_low", json.loads(low_disk.stdout)["warnings"])

        ct_proc = self.run_preflight("--path", str(REPO), "--container-tests")
        self.assertIn(ct_proc.returncode, (0, 1))
        self.assertEqual(json.loads(ct_proc.stdout)["min_free_mib"], 5120)

        # Invalid patch or missing path -> exit 2
        self.assertEqual(self.run_preflight("--path", str(self.scratch / "missing")).returncode, 2)
        self.assertEqual(self.run_preflight("--path", str(REPO), patch="").returncode, 2)
        self.assertEqual(self.run_preflight("--path", str(REPO), patch="diff --git invalid\n").returncode, 2)


if __name__ == "__main__":
    unittest.main()
