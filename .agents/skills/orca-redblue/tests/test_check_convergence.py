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
ACCEPTANCE_SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_acceptance.py"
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

    def run_evaluate(self, state, *, decision_contract=None):
        state_file = self.scratch / "state.json"
        state_file.write_text(
            state if isinstance(state, str) else json.dumps(state), encoding="utf-8"
        )
        cmd = [sys.executable, "-B", str(SCRIPT), "evaluate", "--state", str(state_file)]
        if decision_contract is not None:
            dc_file = self.scratch / "decision_contract.json"
            dc_file.write_text(
                decision_contract if isinstance(decision_contract, str) else json.dumps(decision_contract),
                encoding="utf-8",
            )
            cmd.extend(["--decision-contract", str(dc_file)])
        return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)

    def eval_json(self, state, expected_exit=0, *, decision_contract=None):
        proc = self.run_evaluate(state, decision_contract=decision_contract)
        self.assertEqual(proc.returncode, expected_exit, proc.stderr or proc.stdout)
        return json.loads(proc.stdout)

    def run_preflight(self, *args, patch=None):
        cmd = [sys.executable, "-B", str(SCRIPT), "preflight", *args]
        if patch is not None:
            patch_file = self.scratch / "candidate.patch"
            patch_file.write_text(patch, encoding="utf-8")
            cmd.extend(["--patch", str(patch_file)])
        return subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)

    def run_contract_hash(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "test-contract-hash", *args],
            cwd=REPO,
            capture_output=True,
            text=True,
        )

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

    def test_invariant_driven_prerequisites_and_priority(self):
        spec_sha = "a" * 64
        matrix_sha = "b" * 64
        audit_sha = "c" * 64
        contract_sha = "d" * 64
        tampered_sha = "e" * 64

        # 1. Plan stage under invariant_driven
        plan_missing = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "invariant_driven": True,
            "receipts": [],
        }
        plan_missing_report = self.eval_json(plan_missing, expected_exit=1)
        self.assertEqual(plan_missing_report["action"], "hold_prerequisite")
        self.assertEqual(plan_missing_report["missing_prerequisites"], ["invariant_spec_sha256"])

        plan_ready = {
            **plan_missing,
            "invariant_spec_sha256": spec_sha,
        }
        plan_ready_report = self.eval_json(plan_ready, expected_exit=0)
        self.assertEqual(plan_ready_report["action"], "wait_or_dispatch")
        self.assertTrue(plan_ready_report["invariant_driven"])
        self.assertEqual(
            plan_ready_report["verified_prerequisites"],
            {"invariant_spec_sha256": spec_sha},
        )

        # Plan round >= 2 requires ONLY invariant_spec_sha256 (not matrix_*, lock_*, or sibling_audit_*)
        plan_r2_ready = {**plan_ready, "round": 2}
        plan_r2_report = self.eval_json(plan_r2_ready, expected_exit=0)
        self.assertEqual(plan_r2_report["action"], "wait_or_dispatch")
        self.assertEqual(
            plan_r2_report["verified_prerequisites"],
            {"invariant_spec_sha256": spec_sha},
        )

        # 2. Code round 1 under invariant_driven (default test_contract_lock_mode='enforced')
        code_r1_missing = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "slice_id": "A1",
            "invariant_driven": True,
            "invariant_spec_sha256": spec_sha,
            "matrix_case_count": 0,
            "receipts": [],
        }
        r1_missing_report = self.eval_json(code_r1_missing, expected_exit=1)
        self.assertEqual(r1_missing_report["action"], "hold_prerequisite")
        self.assertEqual(r1_missing_report["slice_id"], "A1")
        self.assertNotIn("verified_prerequisites", r1_missing_report)
        self.assertEqual(
            r1_missing_report["missing_prerequisites"],
            [
                "locked_test_contract_sha256",
                "observed_test_contract_sha256",
                "matrix_evidence_sha256",
                "matrix_case_count",
            ],
        )

        code_r1_ready = {
            **code_r1_missing,
            "locked_test_contract_sha256": contract_sha,
            "observed_test_contract_sha256": contract_sha,
            "matrix_evidence_sha256": matrix_sha,
            "matrix_case_count": 640,
        }
        r1_ready_report = self.eval_json(code_r1_ready, expected_exit=0)
        self.assertEqual(r1_ready_report["action"], "wait_or_dispatch")
        self.assertEqual(r1_ready_report["slice_id"], "A1")
        self.assertTrue(r1_ready_report["invariant_driven"])
        self.assertEqual(
            r1_ready_report["verified_prerequisites"],
            {
                "invariant_spec_sha256": spec_sha,
                "test_contract_lock_mode": "enforced",
                "locked_test_contract_sha256": contract_sha,
                "observed_test_contract_sha256": contract_sha,
                "matrix_evidence_sha256": matrix_sha,
                "matrix_case_count": 640,
            },
        )

        # Tampered test contract on Code R1 -> hold_prerequisite with test_contract_sha256_mismatch
        r1_tampered = self.eval_json(
            {**code_r1_ready, "observed_test_contract_sha256": tampered_sha},
            expected_exit=1,
        )
        self.assertEqual(r1_tampered["action"], "hold_prerequisite")
        self.assertEqual(r1_tampered["missing_prerequisites"], ["test_contract_sha256_mismatch"])

        # 3. Code round 2 enforces lock, matrix, AND sibling-branch audit prerequisites
        code_r2_missing_all = {
            "stage": "code",
            "candidate_id": "cand-2",
            "round": 2,
            "last_rejecting_group": "group2",
            "group1_passed_candidate_id": "cand-1",
            "invariant_driven": True,
            "invariant_spec_sha256": spec_sha,
            "receipts": [],
        }
        r2_missing_report = self.eval_json(code_r2_missing_all, expected_exit=1)
        self.assertEqual(r2_missing_report["action"], "hold_prerequisite")
        self.assertEqual(
            r2_missing_report["missing_prerequisites"],
            [
                "locked_test_contract_sha256",
                "observed_test_contract_sha256",
                "matrix_evidence_sha256",
                "matrix_case_count",
                "sibling_audit_sha256",
                "audited_sibling_branches",
            ],
        )

        # Empty audited_sibling_branches list -> hold_prerequisite
        r2_empty_branches = self.eval_json(
            {
                **code_r2_missing_all,
                "locked_test_contract_sha256": contract_sha,
                "observed_test_contract_sha256": contract_sha,
                "matrix_evidence_sha256": matrix_sha,
                "matrix_case_count": 640,
                "sibling_audit_sha256": audit_sha,
                "audited_sibling_branches": [],
            },
            expected_exit=1,
        )
        self.assertEqual(r2_empty_branches["action"], "hold_prerequisite")
        self.assertEqual(r2_empty_branches["missing_prerequisites"], ["audited_sibling_branches"])

        # Dropping matrix_evidence_sha256 on round 2 still holds even when lock & sibling audit are supplied
        code_r2_drop_matrix = {
            **code_r2_missing_all,
            "locked_test_contract_sha256": contract_sha,
            "observed_test_contract_sha256": contract_sha,
            "matrix_case_count": 640,
            "sibling_audit_sha256": audit_sha,
            "audited_sibling_branches": ["sameTransaction", "recordsOnly"],
        }
        r2_drop_matrix = self.eval_json(code_r2_drop_matrix, expected_exit=1)
        self.assertEqual(r2_drop_matrix["action"], "hold_prerequisite")
        self.assertEqual(r2_drop_matrix["missing_prerequisites"], ["matrix_evidence_sha256"])

        # Tampered test contract on Code R2 -> hold_prerequisite
        r2_tampered = self.eval_json(
            {
                **code_r2_drop_matrix,
                "matrix_evidence_sha256": matrix_sha,
                "observed_test_contract_sha256": tampered_sha,
            },
            expected_exit=1,
        )
        self.assertEqual(r2_tampered["action"], "hold_prerequisite")
        self.assertEqual(r2_tampered["missing_prerequisites"], ["test_contract_sha256_mismatch"])

        code_r2_ready = {
            **code_r2_drop_matrix,
            "matrix_evidence_sha256": matrix_sha,
            "receipts": [
                receipt("astra-red", "cand-2"),
                receipt("astra-blue", "cand-2"),
                receipt("gemini-red", "cand-2"),
                receipt("gemini-blue", "cand-2"),
            ],
        }
        r2_ready_report = self.eval_json(code_r2_ready, expected_exit=0)
        self.assertEqual(r2_ready_report["action"], "advance_gate")
        self.assertEqual(
            r2_ready_report["verified_prerequisites"],
            {
                "invariant_spec_sha256": spec_sha,
                "test_contract_lock_mode": "enforced",
                "locked_test_contract_sha256": contract_sha,
                "observed_test_contract_sha256": contract_sha,
                "matrix_evidence_sha256": matrix_sha,
                "matrix_case_count": 640,
                "sibling_audit_sha256": audit_sha,
                "audited_sibling_branches": ["sameTransaction", "recordsOnly"],
            },
        )

        # legacy_v2_lite skips test-contract lock fields while keeping spec/matrix/sibling gates
        legacy_v2_lite_r2 = {
            **code_r2_missing_all,
            "test_contract_lock_mode": "legacy_v2_lite",
            "matrix_evidence_sha256": matrix_sha,
            "matrix_case_count": 640,
            "sibling_audit_sha256": audit_sha,
            "audited_sibling_branches": ["sameTransaction", "recordsOnly"],
            "receipts": code_r2_ready["receipts"],
        }
        legacy_r2_report = self.eval_json(legacy_v2_lite_r2, expected_exit=0)
        self.assertEqual(legacy_r2_report["action"], "advance_gate")
        self.assertEqual(
            legacy_r2_report["verified_prerequisites"],
            {
                "invariant_spec_sha256": spec_sha,
                "test_contract_lock_mode": "legacy_v2_lite",
                "matrix_evidence_sha256": matrix_sha,
                "matrix_case_count": 640,
                "sibling_audit_sha256": audit_sha,
                "audited_sibling_branches": ["sameTransaction", "recordsOnly"],
            },
        )

        # Standard Runs (invariant_driven=False) omit verified_prerequisites
        standard_report = self.eval_json(
            {"stage": "code", "candidate_id": "cand-1", "round": 1, "invariant_driven": False, "receipts": []},
            expected_exit=0,
        )
        self.assertNotIn("verified_prerequisites", standard_report)

        # 4. Priority checks: infra > dispute_cap > hold_blocked > hold_dispute > hold_prerequisite > per-group
        infra_over_all = {
            **plan_missing,
            "consecutive_infra_failures": 2,
            "test_contract_dispute_count": 2,
            "test_contract_dispute_status": "open",
        }
        self.assertEqual(self.eval_json(infra_over_all, expected_exit=1)["action"], "pause_circuit_breaker")
        self.assertEqual(
            self.eval_json(infra_over_all, expected_exit=1)["circuit_breakers"],
            ["consecutive_infra_failures"],
        )

        dispute_cap = {
            **code_r1_ready,
            "test_contract_dispute_status": "open",
            "test_contract_dispute_count": 2,
            "max_test_contract_disputes": 1,
            "receipts": [receipt("gemini-red", "cand-1", verdict="BLOCKED")],
        }
        dispute_cap_report = self.eval_json(dispute_cap, expected_exit=1)
        self.assertEqual(dispute_cap_report["action"], "pause_circuit_breaker")
        self.assertEqual(dispute_cap_report["circuit_breakers"], ["test_contract_dispute_cap_reached"])
        self.assertEqual(dispute_cap_report["test_contract_dispute_count"], 2)
        self.assertEqual(dispute_cap_report["max_test_contract_disputes"], 1)

        blocked_over_dispute_and_prereq = {
            **code_r1_missing,
            "test_contract_dispute_status": "open",
            "test_contract_dispute_count": 1,
            "receipts": [receipt("gemini-red", "cand-1", verdict="BLOCKED")],
        }
        blocked_report = self.eval_json(blocked_over_dispute_and_prereq, expected_exit=1)
        self.assertEqual(blocked_report["action"], "hold_blocked")
        self.assertEqual(blocked_report["blocked_roles"], ["gemini-red"])

        # Group 1 passed + Group 2 BLOCKED + missing prerequisites -> hold_blocked (group2)
        g2_blocked_missing = {
            **code_r1_missing,
            "receipts": [
                receipt("gemini-red", "cand-1"),
                receipt("gemini-blue", "cand-1"),
                receipt("astra-red", "cand-1", verdict="BLOCKED"),
            ],
        }
        g2_blocked_report = self.eval_json(g2_blocked_missing, expected_exit=1)
        self.assertEqual(g2_blocked_report["action"], "hold_blocked")
        self.assertEqual(g2_blocked_report["active_group"], "group2")
        self.assertEqual(g2_blocked_report["blocked_roles"], ["astra-red"])

        # Monotonic hold_blocked when Group 1 incomplete and Group 2 BLOCKED (with and without prerequisites)
        for base in (code_r1_missing, code_r1_ready):
            mono_report = self.eval_json(
                {**base, "receipts": [receipt("astra-red", "cand-1", verdict="BLOCKED")]},
                expected_exit=1,
            )
            self.assertEqual(mono_report["action"], "hold_blocked")
            self.assertEqual(mono_report["active_group"], "group2")
            self.assertEqual(mono_report["blocked_roles"], ["astra-red"])

        # Open dispute pauses at hold_dispute even when observed_test_contract_sha256 is missing
        open_dispute = {
            **code_r1_missing,
            "locked_test_contract_sha256": contract_sha,
            "test_contract_dispute_status": "open",
            "test_contract_dispute_count": 1,
            "max_test_contract_disputes": 1,
        }
        dispute_report = self.eval_json(open_dispute, expected_exit=1)
        self.assertEqual(dispute_report["action"], "hold_dispute")
        self.assertEqual(dispute_report["test_contract_dispute_status"], "open")
        self.assertEqual(dispute_report["test_contract_dispute_count"], 1)

        # Resolved disputes proceed normally once matching digests & matrix are supplied
        for resolved_status in ("resolved_update_test", "resolved_fix_code"):
            resolved_report = self.eval_json(
                {
                    **code_r1_ready,
                    "test_contract_dispute_status": resolved_status,
                    "test_contract_dispute_count": 1,
                },
                expected_exit=0,
            )
            self.assertEqual(resolved_report["action"], "wait_or_dispatch")

        pending_after_prereqs = {
            **code_r1_ready,
            "receipts": [
                receipt(
                    "gemini-red",
                    "cand-1",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "F-1", "severity": "P1", "adjudication": "pending_verification"}],
                ),
                receipt("gemini-blue", "cand-1"),
            ],
        }
        self.assertEqual(self.eval_json(pending_after_prereqs, expected_exit=1)["action"], "hold_verification")

        # 5. Schema validation errors -> exit 2 with empty stdout (including whitespace-padded digests & contradictions)
        bad_states = [
            {**plan_ready, "invariant_driven": "yes"},
            {**plan_ready, "invariant_driven": None},
            {**plan_ready, "invariant_spec_sha256": f"sha256:{spec_sha}"},
            {**plan_ready, "invariant_spec_sha256": "A" * 64},
            {**plan_ready, "invariant_spec_sha256": f" {spec_sha}\n"},
            {"stage": "plan", "candidate_id": "plan-1", "round": 1, "invariant_driven": False, "invariant_spec_sha256": "bad", "receipts": []},
            {"stage": "code", "candidate_id": "cand-1", "round": 1, "matrix_case_count": -1, "receipts": []},
            {**code_r1_ready, "test_contract_lock_mode": None},
            {**code_r1_ready, "test_contract_lock_mode": "loose"},
            {**code_r1_ready, "locked_test_contract_sha256": f"{contract_sha} "},
            {**code_r1_ready, "observed_test_contract_sha256": "bad"},
            {**code_r1_ready, "test_contract_dispute_status": "unknown", "test_contract_dispute_count": 1},
            {**code_r1_ready, "test_contract_dispute_status": "open", "test_contract_dispute_count": 0},
            {**code_r1_ready, "test_contract_dispute_count": -1},
            {**code_r1_ready, "max_test_contract_disputes": 0},
            {**code_r1_ready, "matrix_evidence_sha256": "deadbeef"},
            {**code_r1_ready, "matrix_case_count": True},
            {**code_r1_ready, "matrix_case_count": -1},
            {**code_r2_ready, "sibling_audit_sha256": "bad"},
            {**code_r2_ready, "audited_sibling_branches": "sameTransaction"},
            {**code_r2_ready, "audited_sibling_branches": ["ok", ""]},
            {**code_r1_ready, "slice_id": ""},
        ]
        for bad in bad_states:
            with self.subTest(bad=bad):
                proc = self.run_evaluate(bad)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

    def test_test_contract_hash_subcommand(self):
        root = self.scratch / "repo"
        tests_dir = root / "Tests"
        tests_dir.mkdir(parents=True)
        file_a = tests_dir / "A_MatrixTests.swift"
        file_b = tests_dir / "B_SymmetryTests.swift"
        file_a.write_text("assert(a == 1)\n", encoding="utf-8")
        file_b.write_text("assert(b == 2)\n", encoding="utf-8")

        # Deterministic ordering regardless of --files argument order
        proc1 = self.run_contract_hash("--root", str(root), "--files", "Tests/B_SymmetryTests.swift", "Tests/A_MatrixTests.swift")
        self.assertEqual(proc1.returncode, 0, proc1.stderr)
        report1 = json.loads(proc1.stdout)

        proc2 = self.run_contract_hash("--root", str(root), "--files", "Tests/A_MatrixTests.swift", "Tests/B_SymmetryTests.swift")
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        report2 = json.loads(proc2.stdout)

        self.assertEqual(report1["test_contract_sha256"], report2["test_contract_sha256"])
        self.assertEqual(report1["file_count"], 2)
        self.assertEqual([f["path"] for f in report1["files"]], ["Tests/A_MatrixTests.swift", "Tests/B_SymmetryTests.swift"])

        digest = report1["test_contract_sha256"]
        match_proc = self.run_contract_hash(
            "--root", str(root), "--files", "Tests/A_MatrixTests.swift", "Tests/B_SymmetryTests.swift", "--expected", digest
        )
        self.assertEqual(match_proc.returncode, 0, match_proc.stderr)
        match_report = json.loads(match_proc.stdout)
        self.assertTrue(match_report["matched"])
        self.assertEqual(match_report["expected_sha256"], digest)

        # 1-character test weakening triggers exit 1 mismatch
        file_a.write_text("assert(a >= 1)\n", encoding="utf-8")
        mismatch_proc = self.run_contract_hash(
            "--root", str(root), "--files", "Tests/A_MatrixTests.swift", "Tests/B_SymmetryTests.swift", "--expected", digest
        )
        self.assertEqual(mismatch_proc.returncode, 1)
        mismatch_report = json.loads(mismatch_proc.stdout)
        self.assertFalse(mismatch_report["matched"])
        self.assertNotEqual(mismatch_report["test_contract_sha256"], digest)

        # Traversal, absolute, duplicate, missing, directory, symlink escape, malformed expected -> exit 2
        outside = self.scratch / "outside.swift"
        outside.write_text("secret\n", encoding="utf-8")
        escape_link = tests_dir / "Escape.swift"
        escape_link.symlink_to(outside)

        bad_invocations = [
            ("--root", str(root), "--files", "../outside.swift"),
            ("--root", str(root), "--files", str(file_a)),
            ("--root", str(root), "--files", "Tests/A_MatrixTests.swift", "./Tests/A_MatrixTests.swift"),
            ("--root", str(root), "--files", "Tests/Missing.swift"),
            ("--root", str(root), "--files", "Tests"),
            ("--root", str(root), "--files", "Tests/Escape.swift"),
            ("--root", str(root), "--files", "Tests/A_MatrixTests.swift", "--expected", f" {digest}"),
            ("--root", str(self.scratch / "missing_root"), "--files", "Tests/A_MatrixTests.swift"),
        ]
        for bad_args in bad_invocations:
            with self.subTest(bad_args=bad_args):
                proc = self.run_contract_hash(*bad_args)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

    def make_sample_contract(self, *, frozen=True, g1_unknown=False, g2_gap=False):
        rules = [
            {
                "id": "DT-01",
                "requirement_refs": ["REQ-01"],
                "when": {"year": 2025},
                "expected": {"status": "DEFINED", "value": "use_raw"},
                "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:1"]},
                "decision": {"status": "CONFIRMED", "authority": "user"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/T.swift::t25"]},
            }
        ]
        if not g2_gap:
            rules.append({
                "id": "DT-02",
                "requirement_refs": ["REQ-01"],
                "when": {"year": 2026},
                "expected": (
                    {"status": "UNKNOWN", "value": None}
                    if g1_unknown
                    else {"status": "DEFINED", "value": "use_raw"}
                ),
                "evidence": (
                    {"type": "NONE", "refs": []}
                    if g1_unknown
                    else {"type": "USER_EXPLICIT", "refs": ["user_prompt:1"]}
                ),
                "decision": (
                    {"status": "UNRESOLVED", "authority": "product_owner", "reason": "Need 2026 decision"}
                    if g1_unknown
                    else {"status": "CONFIRMED", "authority": "user"}
                ),
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/T.swift::t26"]},
            })
        return {
            "contract_id": "sample-dc",
            "contract_version": "v1",
            "frozen": frozen,
            "requirements": [{"id": "REQ-01", "source": "user_prompt:1", "text": "Year stats rule."}],
            "axes": [{"id": "year", "values": [2025, 2026]}],
            "rules": rules,
            "verification_plan": [
                {
                    "id": "VP-1",
                    "targets": [r["id"] for r in rules],
                    "mode": "automated",
                    "test_refs": ["Tests/T.swift"],
                }
            ],
        }

    def test_decision_contract_live_gates_in_convergence(self):
        # AC-04: G1 semantic unknown routes to hold_clarification (targeted_grill_me)
        plan_state = {"stage": "plan", "candidate_id": "plan-1", "round": 1, "receipts": []}
        clarif = self.eval_json(
            plan_state,
            expected_exit=1,
            decision_contract=self.make_sample_contract(frozen=False, g1_unknown=True),
        )
        self.assertEqual(clarif["action"], "hold_clarification")
        self.assertEqual(clarif["recommended_route"], "targeted_grill_me")
        self.assertEqual(len(clarif["blocking_questions"]), 1)

        # AC-01/AC-02: G2 structural gap routes to hold_prerequisite
        g2_fail = self.eval_json(
            plan_state,
            expected_exit=1,
            decision_contract=self.make_sample_contract(frozen=False, g2_gap=True),
        )
        self.assertEqual(g2_fail["action"], "hold_prerequisite")
        self.assertEqual(g2_fail["missing_prerequisites"], ["decision_contract_structural_failed"])

        # Unfrozen contract at code stage fails G4 -> hold_prerequisite
        code_state = {"stage": "code", "candidate_id": "cand-1", "round": 1, "receipts": []}
        unfrozen_code = self.eval_json(
            code_state,
            expected_exit=1,
            decision_contract=self.make_sample_contract(frozen=False),
        )
        self.assertEqual(unfrozen_code["action"], "hold_prerequisite")
        self.assertEqual(unfrozen_code["missing_prerequisites"], ["decision_contract_not_frozen"])

        # AC-10: cached or unknown check status holds at hold_prerequisite
        unknown_state = {
            **plan_state,
            "decision_contract_mode": "enforced",
            "decision_contract_sha256": "a" * 64,
            "decision_contract_verified_sha256": "a" * 64,
            "decision_contract_check_status": "unknown",
        }
        unk_rep = self.eval_json(unknown_state, expected_exit=1)
        self.assertEqual(unk_rep["action"], "hold_prerequisite")
        self.assertEqual(unk_rep["missing_prerequisites"], ["decision_contract_check_unknown"])

        # Frozen valid contract at code stage proceeds cleanly
        ready_code = self.eval_json(
            code_state,
            expected_exit=0,
            decision_contract=self.make_sample_contract(frozen=True),
        )
        self.assertEqual(ready_code["action"], "wait_or_dispatch")
        self.assertEqual(ready_code["decision_contract"]["overall_status"], "PASS")
        self.assertEqual(ready_code["verified_decision_contract"]["check_status"], "pass")

    def test_ac08_contract_version_hash_binding_and_invalidation(self):
        import hashlib

        dc = self.make_sample_contract(frozen=True)
        dc_bytes = json.dumps(dc).encode("utf-8")
        dc_sha = hashlib.sha256(dc_bytes).hexdigest()
        old_sha = "f" * 64

        # Stale decision_contract_verified_sha256 -> hold_prerequisite
        stale_check = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "decision_contract_mode": "enforced",
            "decision_contract_sha256": dc_sha,
            "decision_contract_verified_sha256": old_sha,
            "decision_contract_version": "v1",
            "decision_contract_check_status": "pass",
            "receipts": [],
        }
        stale_rep = self.eval_json(stale_check, expected_exit=1)
        self.assertEqual(stale_rep["action"], "hold_prerequisite")
        self.assertEqual(stale_rep["missing_prerequisites"], ["decision_contract_stale_check"])

        # Stale test_contract_bound_decision_sha256 at code stage -> hold_prerequisite
        stale_test = {
            **stale_check,
            "stage": "code",
            "candidate_id": "cand-1",
            "decision_contract_verified_sha256": dc_sha,
            "decision_contract_frozen": True,
            "decision_contract_g4_status": "PASS",
            "decision_contract_verified_stage": "code",
            "test_contract_bound_decision_sha256": old_sha,
        }
        stale_test_rep = self.eval_json(stale_test, expected_exit=1)
        self.assertEqual(stale_test_rep["action"], "hold_prerequisite")
        self.assertEqual(
            stale_test_rep["missing_prerequisites"],
            ["test_contract_stale_for_decision_contract"],
        )

        # Receipts carrying old contract_sha256, old version, or missing binding under enforced mode become stale
        receipt_stale_state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "decision_contract_mode": "enforced",
            "decision_contract_sha256": dc_sha,
            "decision_contract_verified_sha256": dc_sha,
            "decision_contract_version": "v2",
            "decision_contract_check_status": "pass",
            "decision_contract_frozen": True,
            "decision_contract_g4_status": "PASS",
            "decision_contract_verified_stage": "code",
            "receipts": [
                {**receipt("gemini-red", "cand-1"), "contract_sha256": old_sha, "contract_version": "v2"},
                {**receipt("gemini-blue", "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"},
                receipt("astra-red", "cand-1"),
            ],
        }
        rec_rep = self.eval_json(receipt_stale_state, expected_exit=0)
        self.assertEqual(rec_rep["action"], "wait_or_dispatch")
        self.assertEqual(rec_rep["next_dispatch_roles"], ["gemini-red", "gemini-blue"])
        self.assertEqual(
            [s["stale_reason"] for s in rec_rep["stale_receipts"]],
            ["contract_sha256_mismatch", "contract_version_mismatch", "missing_contract_sha256"],
        )

    def test_ac07_ac09_finding_triage_and_ac14_incomplete_review(self):
        # AC-07: missing_axis during code review routes back to plan_and_contract
        code_missing_axis = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt(
                    "gemini-red",
                    "cand-1",
                    verdict="CHANGES_REQUIRED",
                    findings=[{
                        "id": "F-AXIS",
                        "severity": "P1",
                        "category": "missing_axis",
                        "rule_ids": ["DT-01", "DT-02"],
                        "summary": "Missing timezone mismatch axis",
                    }],
                ),
                receipt("gemini-blue", "cand-1"),
            ],
        }
        axis_rep = self.eval_json(code_missing_axis, expected_exit=0)
        self.assertEqual(axis_rep["action"], "rework")
        self.assertEqual(axis_rep["rework_target"], "plan_and_contract")
        self.assertTrue(axis_rep["requires_plan_return"])
        self.assertFalse(axis_rep["clarification_required"])
        self.assertEqual(axis_rep["affected_rule_ids"], ["DT-01", "DT-02"])

        # semantic_ambiguity routes to clarification_then_plan
        code_ambig = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt(
                    "gemini-red",
                    "cand-1",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "F-AMB", "severity": "P1", "category": "semantic_ambiguity", "rule_ids": ["DT-02"]}],
                ),
                receipt("gemini-blue", "cand-1"),
            ],
        }
        amb_rep = self.eval_json(code_ambig, expected_exit=0)
        self.assertEqual(amb_rep["rework_target"], "clarification_then_plan")
        self.assertTrue(amb_rep["clarification_required"])
        self.assertTrue(amb_rep["requires_plan_return"])

        # AC-09: implementation_defect stays in implementation with rule_ids
        code_impl = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                receipt(
                    "gemini-red",
                    "cand-1",
                    verdict="CHANGES_REQUIRED",
                    findings=[{"id": "F-IMP", "severity": "P1", "category": "implementation_defect", "rule_ids": ["DT-01"]}],
                ),
                receipt("gemini-blue", "cand-1"),
            ],
        }
        imp_rep = self.eval_json(code_impl, expected_exit=0)
        self.assertEqual(imp_rep["rework_target"], "implementation")
        self.assertFalse(imp_rep["requires_plan_return"])
        self.assertEqual(imp_rep["affected_rule_ids"], ["DT-01"])

        # AC-14: review_budget_exhausted or unchecked_required_items on PASS must NOT advance_gate
        budget_exhausted = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                {**receipt("gemini-red", "cand-1", verdict="PASS"), "review_budget_exhausted": True},
                {**receipt("gemini-blue", "cand-1", verdict="PASS"), "unchecked_required_items": ["DT-03"]},
                receipt("astra-red", "cand-1"),
                receipt("astra-blue", "cand-1"),
            ],
        }
        inc_rep = self.eval_json(budget_exhausted, expected_exit=1)
        self.assertEqual(inc_rep["action"], "hold_incomplete_review")
        self.assertEqual(inc_rep["incomplete_roles"], ["gemini-red", "gemini-blue"])
        self.assertEqual(inc_rep["review_budget_exhausted_roles"], ["gemini-red"])
        self.assertEqual(inc_rep["unchecked_required_items"], {"gemini-blue": ["DT-03"]})

    def test_check_acceptance_rule_ids_traceability_and_compat(self):
        obs = self.scratch / "observed.json"
        obs.write_text(json.dumps({"orders": {"pushFirst": {"reply": "success", "savedVersion": 2}}}), encoding="utf-8")

        # With rule_ids
        exp_with_rules = self.scratch / "exp_rules.json"
        exp_with_rules.write_text(
            json.dumps([{
                "case": "push arrives first",
                "path": ["orders", "pushFirst"],
                "expect": {"reply": "success", "savedVersion": 2},
                "rule_ids": ["DT-01", "INV-2"],
            }]),
            encoding="utf-8",
        )
        ok_proc = subprocess.run(
            [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_with_rules), str(obs)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr)
        ok_data = json.loads(ok_proc.stdout)
        self.assertEqual(ok_data["cases"][0]["status"], "MATCH")
        self.assertEqual(ok_data["cases"][0]["rule_ids"], ["DT-01", "INV-2"])

        # Backward compatibility without rule_ids
        exp_legacy = self.scratch / "exp_legacy.json"
        exp_legacy.write_text(
            json.dumps([{
                "case": "legacy case",
                "path": ["orders", "pushFirst"],
                "expect": {"reply": "success", "savedVersion": 2},
            }]),
            encoding="utf-8",
        )
        leg_proc = subprocess.run(
            [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_legacy), str(obs)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(leg_proc.returncode, 0, leg_proc.stderr)
        leg_data = json.loads(leg_proc.stdout)
        self.assertNotIn("rule_ids", leg_data["cases"][0])

        # Invalid rule_ids -> exit 2
        exp_bad = self.scratch / "exp_bad.json"
        exp_bad.write_text(
            json.dumps([{
                "case": "bad rules",
                "path": ["orders", "pushFirst"],
                "expect": {"reply": "success"},
                "rule_ids": [],
            }]),
            encoding="utf-8",
        )
        bad_proc = subprocess.run(
            [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_bad), str(obs)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(bad_proc.returncode, 2)

        # P2-5: --contract validates rule_ids existence & authorization
        contract_path = self.scratch / "acc_contract.json"
        contract_path.write_text(json.dumps(self.make_sample_contract(frozen=True)), encoding="utf-8")

        exp_unknown_rule = self.scratch / "exp_unknown_rule.json"
        exp_unknown_rule.write_text(
            json.dumps([{
                "case": "nonexistent rule",
                "path": ["orders", "pushFirst"],
                "expect": {"reply": "success", "savedVersion": 2},
                "rule_ids": ["NONEXISTENT-99"],
            }]),
            encoding="utf-8",
        )
        unk_rule_proc = subprocess.run(
            [
                sys.executable, "-B", str(ACCEPTANCE_SCRIPT),
                str(exp_unknown_rule), str(obs), "--contract", str(contract_path),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(unk_rule_proc.returncode, 1)
        unk_rule_data = json.loads(unk_rule_proc.stdout)
        self.assertEqual(unk_rule_data["cases"][0]["status"], "UNVERIFIED")
        self.assertEqual(unk_rule_data["cases"][0]["invalid_rule_ids"], ["NONEXISTENT-99"])

        exp_valid_rule = self.scratch / "exp_valid_rule.json"
        exp_valid_rule.write_text(
            json.dumps([{
                "case": "authorized rule",
                "path": ["orders", "pushFirst"],
                "expect": {"reply": "success", "savedVersion": 2},
                "rule_ids": ["DT-01"],
            }]),
            encoding="utf-8",
        )
        val_rule_proc = subprocess.run(
            [
                sys.executable, "-B", str(ACCEPTANCE_SCRIPT),
                str(exp_valid_rule), str(obs), "--contract", str(contract_path),
            ],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(val_rule_proc.returncode, 0, val_rule_proc.stderr)

    def test_astra_p1_p2_convergence_regressions(self):
        import hashlib

        dc = self.make_sample_contract(frozen=True)
        dc_raw = json.dumps(dc).encode("utf-8")
        dc_sha = hashlib.sha256(dc_raw).hexdigest()

        # P1-1: Cached draft-only PASS cannot advance Code gate
        cached_draft_code = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "decision_contract_mode": "enforced",
            "decision_contract_sha256": dc_sha,
            "decision_contract_verified_sha256": dc_sha,
            "decision_contract_version": "v1",
            "decision_contract_check_status": "pass",
            "decision_contract_frozen": False,
            "decision_contract_g4_status": "UNFROZEN",
            "decision_contract_verified_stage": "plan",
            "receipts": [
                {**receipt("gemini-red", "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"},
                {**receipt("gemini-blue", "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"},
                {**receipt("astra-red", "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"},
                {**receipt("astra-blue", "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"},
            ],
        }
        draft_rep = self.eval_json(cached_draft_code, expected_exit=1)
        self.assertEqual(draft_rep["action"], "hold_prerequisite")
        self.assertIn("decision_contract_not_frozen", draft_rep["missing_prerequisites"])
        self.assertIn("decision_contract_g4_not_passed", draft_rep["missing_prerequisites"])
        self.assertIn("decision_contract_verified_stage_mismatch", draft_rep["missing_prerequisites"])

        # P1-2: Live --decision-contract in default optional mode still rejects version-only receipts without digest
        version_only_state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "receipts": [
                {**receipt("gemini-red", "cand-1"), "contract_version": "v1"},
                {**receipt("gemini-blue", "cand-1"), "contract_version": "v1"},
                {**receipt("astra-red", "cand-1"), "contract_version": "v1"},
                {**receipt("astra-blue", "cand-1"), "contract_version": "v1"},
            ],
        }
        live_ver_rep = self.eval_json(version_only_state, expected_exit=0, decision_contract=dc)
        self.assertEqual(live_ver_rep["action"], "wait_or_dispatch")
        self.assertEqual(len(live_ver_rep["stale_receipts"]), 4)
        self.assertTrue(all(s["stale_reason"] == "missing_contract_sha256" for s in live_ver_rep["stale_receipts"]))

        # P1-3: Frozen contract with DT-01 verification FAIL or failed rule_verification_evidence blocks Code gate
        dc_failed_rule = self.make_sample_contract(frozen=True)
        dc_failed_rule["rules"][0]["verification"]["status"] = "FAIL"
        dc_failed_sha = hashlib.sha256(json.dumps(dc_failed_rule).encode("utf-8")).hexdigest()
        bound_receipts = [
            {**receipt(r, "cand-1"), "contract_sha256": dc_failed_sha, "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]
        fail_rule_rep = self.eval_json(
            {"stage": "code", "candidate_id": "cand-1", "round": 1, "receipts": bound_receipts},
            expected_exit=1,
            decision_contract=dc_failed_rule,
        )
        self.assertEqual(fail_rule_rep["action"], "hold_verification_failure")
        self.assertEqual(fail_rule_rep["rework_target"], "implementation")
        self.assertEqual(fail_rule_rep["failed_rule_ids"], ["DT-01"])

        # rule_verification_evidence bound to candidate & contract blocks on FAIL and holds on stale candidate
        rve_fail_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_sha,
                    "results": [{"rule_id": "DT-02", "status": "FAIL", "evidence_ref": "junit:DT-02"}],
                },
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(rve_fail_rep["action"], "hold_verification_failure")
        self.assertEqual(rve_fail_rep["failed_rule_ids"], ["DT-02"])

        rve_stale = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-2",
                "round": 2,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_sha,
                    "results": [{"rule_id": "DT-01", "status": "PASS", "evidence_ref": "junit:DT-01"}],
                },
                "receipts": [],
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(rve_stale["action"], "hold_prerequisite")
        self.assertIn("rule_verification_stale_candidate", rve_stale["missing_prerequisites"])

        # P1-4: Single receipt with P1 + review_budget_exhausted + unchecked_required_items holds in Round 1 and Round 3
        for rnd in (1, 3):
            mixed_state = {
                "stage": "code",
                "candidate_id": "cand-r",
                "round": rnd,
                "max_rounds": 3,
                "receipts": [
                    {
                        **receipt(
                            "gemini-red",
                            "cand-r",
                            verdict="CHANGES_REQUIRED",
                            findings=[{"id": "F-1", "severity": "P1", "summary": "missing check"}],
                        ),
                        "review_budget_exhausted": True,
                        "unchecked_required_items": ["DT-02"],
                    },
                    receipt("gemini-blue", "cand-r"),
                ],
            }
            inc_rep = self.eval_json(mixed_state, expected_exit=1)
            self.assertEqual(inc_rep["action"], "hold_incomplete_review")
            self.assertEqual(inc_rep["incomplete_roles"], ["gemini-red"])
            self.assertEqual(inc_rep["unchecked_required_items"], {"gemini-red": ["DT-02"]})
            self.assertEqual(inc_rep["blocking_count"], 1)
            self.assertEqual(len(inc_rep["blocking_findings"]), 1)

        # P1-9: 1e400 finite Decimal inside live UNKNOWN rule serializes cleanly without traceback
        dc_1e400 = self.make_sample_contract(frozen=False, g1_unknown=True)
        dc_1e400["axes"] = [{"id": "year", "values": [2025, 2026]}]
        raw_dc_1e400 = json.dumps(dc_1e400).replace("2026", "1e400")
        p19_rep = self.eval_json(
            {"stage": "plan", "candidate_id": "plan-1", "round": 1, "receipts": []},
            expected_exit=1,
            decision_contract=raw_dc_1e400,
        )
        self.assertEqual(p19_rep["action"], "hold_clarification")

        # P1-11: Legacy state stale receipts must preserve exact 3-key shape without stale_reason
        legacy_stale = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-2",
                "round": 2,
                "receipts": [receipt("gemini-red", candidate_id="cand-1")],
            },
            expected_exit=0,
        )
        self.assertEqual(
            legacy_stale["stale_receipts"],
            [{"role": "gemini-red", "candidate_id": "cand-1", "verdict": "PASS"}],
        )

        # P2-1: Contradictory same-digest cached fail_semantic vs passing live contract -> hold_prerequisite
        conflict_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "decision_contract_sha256": dc_sha,
                "decision_contract_check_status": "fail_semantic",
                "receipts": [],
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(conflict_rep["action"], "hold_prerequisite")
        self.assertIn("decision_contract_status_conflict", conflict_rep["missing_prerequisites"])

    def test_astra_round2_convergence_and_acceptance_regressions(self):
        import copy
        import hashlib

        dc = self.make_sample_contract(frozen=True)
        dc_sha = hashlib.sha256(json.dumps(dc).encode("utf-8")).hexdigest()
        four_ver_only_receipts = [
            {**receipt(r, "cand-1"), "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]
        four_bound_receipts = [
            {**receipt(r, "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]

        # P1-R2-1: Plan check on frozen DT-01 UNKNOWN emits verified_stage='plan';
        # Code cache built from that Plan report (with verified_stage='plan' or omitted) CANNOT advance Code gate
        dc_unk = copy.deepcopy(dc)
        dc_unk["rules"][0]["verification"]["status"] = "UNKNOWN"
        dc_unk_sha = hashlib.sha256(json.dumps(dc_unk).encode("utf-8")).hexdigest()
        plan_unk_rep = self.eval_json(
            {"stage": "plan", "candidate_id": "plan-1", "round": 1, "receipts": []},
            expected_exit=0,
            decision_contract=dc_unk,
        )
        vdc_plan = plan_unk_rep["verified_decision_contract"]
        self.assertEqual(vdc_plan["check_status"], "pass")
        self.assertTrue(vdc_plan["frozen"])
        self.assertEqual(vdc_plan["g4_status"], "PASS")
        self.assertEqual(vdc_plan["verified_stage"], "plan")

        for cached_stage in ("plan", None):
            with self.subTest(cached_stage=cached_stage):
                code_from_plan = {
                    "stage": "code",
                    "candidate_id": "cand-1",
                    "round": 1,
                    "decision_contract_sha256": dc_unk_sha,
                    "decision_contract_verified_sha256": dc_unk_sha,
                    "decision_contract_version": "v1",
                    "decision_contract_check_status": vdc_plan["check_status"],
                    "decision_contract_frozen": vdc_plan["frozen"],
                    "decision_contract_g4_status": vdc_plan["g4_status"],
                    "receipts": [
                        {**receipt(r, "cand-1"), "contract_sha256": dc_unk_sha, "contract_version": "v1"}
                        for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                    ],
                }
                if cached_stage is not None:
                    code_from_plan["decision_contract_verified_stage"] = cached_stage
                cached_code_rep = self.eval_json(code_from_plan, expected_exit=1)
                self.assertEqual(cached_code_rep["action"], "hold_prerequisite")

        live_code_unk = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc_unk_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc_unk,
        )
        self.assertEqual(live_code_unk["action"], "hold_prerequisite")
        self.assertIn("rule_verification_unknown", live_code_unk["missing_prerequisites"])

        # P1-R2-2a: Optional cached Code state + 4 version-only receipts must reject all 4 as missing_contract_sha256
        opt_cached_code = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "decision_contract_mode": "optional",
            "decision_contract_sha256": dc_sha,
            "decision_contract_verified_sha256": dc_sha,
            "decision_contract_version": "v1",
            "decision_contract_check_status": "pass",
            "decision_contract_frozen": True,
            "decision_contract_g4_status": "PASS",
            "decision_contract_verified_stage": "code",
            "receipts": four_ver_only_receipts,
        }
        opt_ver_rep = self.eval_json(opt_cached_code, expected_exit=0)
        self.assertEqual(opt_ver_rep["action"], "wait_or_dispatch")
        self.assertEqual(len(opt_ver_rep["stale_receipts"]), 4)
        self.assertTrue(all(s["stale_reason"] == "missing_contract_sha256" for s in opt_ver_rep["stale_receipts"]))

        # P1-R2-2b: Optional cached state with only active digest must hold_prerequisite
        opt_digest_only = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "decision_contract_sha256": dc_sha,
            "receipts": four_bound_receipts,
        }
        opt_only_rep = self.eval_json(opt_digest_only, expected_exit=1)
        self.assertEqual(opt_only_rep["action"], "hold_prerequisite")
        self.assertIn("decision_contract_verified_sha256", opt_only_rep["missing_prerequisites"])

        # P1-R2-2c: Optional live contract + invariant_driven + enforced lock omitting test_contract_bound_decision_sha256
        lock_sha = "1" * 64
        opt_live_inv = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "decision_contract_mode": "optional",
            "invariant_driven": True,
            "invariant_spec_sha256": "2" * 64,
            "test_contract_lock_mode": "enforced",
            "locked_test_contract_sha256": lock_sha,
            "observed_test_contract_sha256": lock_sha,
            "matrix_evidence_sha256": "3" * 64,
            "matrix_case_count": 10,
            "receipts": four_bound_receipts,
        }
        opt_lock_rep = self.eval_json(opt_live_inv, expected_exit=1, decision_contract=dc)
        self.assertEqual(opt_lock_rep["action"], "hold_prerequisite")
        self.assertEqual(opt_lock_rep["missing_prerequisites"], ["test_contract_bound_decision_sha256"])

        # Confirm supplying matching test_contract_bound_decision_sha256 advances cleanly (AC-13 tie-in)
        opt_lock_ok = self.eval_json(
            {**opt_live_inv, "test_contract_bound_decision_sha256": dc_sha},
            expected_exit=0,
            decision_contract=dc,
        )
        self.assertEqual(opt_lock_ok["action"], "advance_gate")
        self.assertEqual(opt_lock_ok["verified_decision_contract"]["verified_stage"], "code")

        # P1-R2-2d: open_semantic_questions-only state without contract proof still routes to hold_clarification
        open_q_only = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "open_semantic_questions": [{
                "id": "Q-1",
                "rule_ids": ["DT-01"],
                "question": "What happens on 2026?",
                "risk": "HIGH",
                "blocking": True,
            }],
            "receipts": [],
        }
        open_q_rep = self.eval_json(open_q_only, expected_exit=1)
        self.assertEqual(open_q_rep["action"], "hold_clarification")

        # P1-R2-3a: Candidate-bound rve with DT-01=NOT_RUN, DT-02=PASS -> hold_prerequisite (rule_verification_incomplete)
        rve_not_run = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_sha,
                    "results": [
                        {"rule_id": "DT-01", "status": "NOT_RUN", "evidence_ref": "junit:DT-01"},
                        {"rule_id": "DT-02", "status": "PASS", "evidence_ref": "junit:DT-02"},
                    ],
                },
                "receipts": four_bound_receipts,
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(rve_not_run["action"], "hold_prerequisite")
        self.assertIn("rule_verification_incomplete", rve_not_run["missing_prerequisites"])
        self.assertEqual(rve_not_run["incomplete_verification_rule_ids"], ["DT-01"])

        # P1-R2-3b: Partial rve PASS omitting required DT-01 -> hold_prerequisite (rule_verification_incomplete)
        rve_partial_pass = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_sha,
                    "results": [
                        {"rule_id": "DT-02", "status": "PASS", "evidence_ref": "junit:DT-02"},
                    ],
                },
                "receipts": four_bound_receipts,
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(rve_partial_pass["action"], "hold_prerequisite")
        self.assertIn("rule_verification_incomplete", rve_partial_pass["missing_prerequisites"])

        # P1-R2-3c: Undeclared ABSENT rule with FAIL -> hold_prerequisite (rule_verification_unknown_target), never implementation FAIL
        rve_absent = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_sha,
                    "results": [
                        {"rule_id": "ABSENT", "status": "FAIL", "evidence_ref": "junit:ABSENT"},
                    ],
                },
                "receipts": four_bound_receipts,
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(rve_absent["action"], "hold_prerequisite")
        self.assertEqual(
            rve_absent["missing_prerequisites"],
            ["rule_verification_unknown_target", "rule_verification_incomplete"],
        )
        self.assertEqual(rve_absent["unknown_verification_rule_ids"], ["ABSENT"])
        self.assertEqual(rve_absent["incomplete_verification_rule_ids"], ["DT-01", "DT-02"])

        # P1-R2-3d: Duplicate rule_id in rule_verification_evidence.results -> exit 2
        dup_proc = self.run_evaluate({
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "rule_verification_evidence": {
                "candidate_id": "cand-1",
                "contract_sha256": dc_sha,
                "results": [
                    {"rule_id": "DT-01", "status": "PASS", "evidence_ref": "a"},
                    {"rule_id": "DT-01", "status": "FAIL", "evidence_ref": "b"},
                ],
            },
            "receipts": [],
        })
        self.assertEqual(dup_proc.returncode, 2)
        self.assertEqual(dup_proc.stdout, "")

        # P2-R2-1: Contradictory cached decision_contract_g4_status="FAIL" vs live PASS -> decision_contract_g4_conflict
        g4_conflict_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "decision_contract_sha256": dc_sha,
                "decision_contract_g4_status": "FAIL",
                "receipts": [],
            },
            expected_exit=1,
            decision_contract=dc,
        )
        self.assertEqual(g4_conflict_rep["action"], "hold_prerequisite")
        self.assertIn("decision_contract_g4_conflict", g4_conflict_rep["missing_prerequisites"])

        # P1-R2-4 & P2-R2-2 (AC-13): check_acceptance.py --contract enforces canonical G0/G1 authorization
        obs_path = self.scratch / "acc_obs_r2.json"
        obs_path.write_text(json.dumps({"case1": {"ok": True}}), encoding="utf-8")
        exp_path = self.scratch / "acc_exp_r2.json"

        # Case 1: CONFIRMED + DEFINED rule backed only by ASSUMPTION (empty refs) -> exit 1 UNVERIFIED
        c_assump = self.make_sample_contract(frozen=False)
        c_assump["rules"][0]["evidence"] = {"type": "ASSUMPTION", "refs": []}
        # Case 2: CONFIRMED rule with invalid authority agent_delegated -> exit 1 UNVERIFIED
        c_bad_auth = self.make_sample_contract(frozen=False)
        c_bad_auth["rules"][0]["decision"] = {"status": "CONFIRMED", "authority": "agent_delegated"}
        # Case 3: DELEGATED rule missing authorization_ref -> exit 1 UNVERIFIED
        c_bad_del = self.make_sample_contract(frozen=False)
        c_bad_del["rules"][0]["risk"] = "LOW"
        c_bad_del["rules"][0]["decision"] = {
            "status": "DELEGATED",
            "authority": "agent_delegated",
            "delegation_scope": "display formatting",
            "reason": "safe low-risk default",
        }
        # Case 4: Valid CONFIRMED rule covered by an OPEN conflict -> exit 1 UNVERIFIED
        c_open_conf = self.make_sample_contract(frozen=False)
        c_open_conf["conflicts"] = [{
            "id": "C-OPEN",
            "status": "OPEN",
            "sources": ["user:1", "legacy:1"],
            "rule_ids": ["DT-01"],
            "description": "Disputed output",
            "risk": "HIGH",
        }]

        exp_path.write_text(
            json.dumps([{"case": "dt01 check", "path": ["case1"], "expect": {"ok": True}, "rule_ids": ["DT-01"]}]),
            encoding="utf-8",
        )
        for label, bad_dc in (
            ("assumption", c_assump),
            ("invalid_authority", c_bad_auth),
            ("missing_delegation_auth_ref", c_bad_del),
            ("open_conflict", c_open_conf),
        ):
            with self.subTest(bad_acceptance_contract=label):
                cp = self.scratch / f"acc_{label}.json"
                cp.write_text(json.dumps(bad_dc), encoding="utf-8")
                ap = subprocess.run(
                    [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_path), str(obs_path), "--contract", str(cp)],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(ap.returncode, 1)
                adata = json.loads(ap.stdout)
                self.assertEqual(adata["cases"][0]["status"], "UNVERIFIED")
                self.assertEqual(adata["cases"][0]["invalid_rule_ids"], ["DT-01"])

    def test_astra_round3_stage_whitespace_rve_planned_and_conflicts(self):
        import copy
        import hashlib

        dc_unfrozen = self.make_sample_contract(frozen=False)
        dc_unf_sha = hashlib.sha256(json.dumps(dc_unfrozen).encode("utf-8")).hexdigest()
        four_unf_receipts = [
            {**receipt(r, "cand-1"), "contract_sha256": dc_unf_sha, "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]

        # P1-R3-1: Unfrozen contract with whitespace-padded Code stage (" code ", "code\t")
        # cannot advance in either optional or enforced mode
        for mode in ("optional", "enforced"):
            for stage_val in (" code ", "code\t"):
                with self.subTest(mode=mode, stage_val=stage_val):
                    ws_rep = self.eval_json(
                        {
                            "stage": stage_val,
                            "candidate_id": "cand-1",
                            "round": 1,
                            "decision_contract_mode": mode,
                            "receipts": four_unf_receipts,
                        },
                        expected_exit=1,
                        decision_contract=dc_unfrozen,
                    )
                    self.assertEqual(ws_rep["action"], "hold_prerequisite")
                    self.assertIn("decision_contract_not_frozen", ws_rep["missing_prerequisites"])

        # P1-R3-2: Same-digest cached Code state with rule_verification_evidence requires live --decision-contract
        dc = self.make_sample_contract(frozen=True)
        dc_sha = hashlib.sha256(json.dumps(dc).encode("utf-8")).hexdigest()
        four_bound = [
            {**receipt(r, "cand-1"), "contract_sha256": dc_sha, "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]
        for rve_rows in (
            [{"rule_id": "DT-01", "status": "PASS", "evidence_ref": "junit:1"}],
            [{"rule_id": "ABSENT", "status": "PASS", "evidence_ref": "junit:abs"}],
            [{"rule_id": "ABSENT", "status": "FAIL", "evidence_ref": "junit:abs"}],
        ):
            with self.subTest(rve_rows=rve_rows):
                cached_rve_rep = self.eval_json(
                    {
                        "stage": "code",
                        "candidate_id": "cand-1",
                        "round": 1,
                        "decision_contract_sha256": dc_sha,
                        "decision_contract_verified_sha256": dc_sha,
                        "decision_contract_version": "v1",
                        "decision_contract_check_status": "pass",
                        "decision_contract_frozen": True,
                        "decision_contract_g4_status": "PASS",
                        "decision_contract_verified_stage": "code",
                        "rule_verification_evidence": {
                            "candidate_id": "cand-1",
                            "contract_sha256": dc_sha,
                            "results": rve_rows,
                        },
                        "receipts": four_bound,
                    },
                    expected_exit=1,
                )
                self.assertEqual(cached_rve_rep["action"], "hold_prerequisite")
                self.assertIn("rule_verification_requires_live_contract", cached_rve_rep["missing_prerequisites"])

        # P1-R3-3: Explicitly planned LOW-risk rule (sole VP-01 target) is required; omitting it holds live Code
        dc_low_vp = copy.deepcopy(dc)
        dc_low_vp["rules"][0]["risk"] = "LOW"
        dc_low_vp["rules"][0]["verification"]["test_refs"] = []
        dc_low_vp["verification_plan"] = [{"id": "VP-01", "targets": ["DT-01"], "mode": "automated", "test_refs": ["Tests/VP.swift"]}]
        dc_low_sha = hashlib.sha256(json.dumps(dc_low_vp).encode("utf-8")).hexdigest()
        low_vp_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_low_sha,
                    "results": [{"rule_id": "DT-02", "status": "PASS", "evidence_ref": "junit:2"}],
                },
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc_low_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc_low_vp,
        )
        self.assertEqual(low_vp_rep["action"], "hold_prerequisite")
        self.assertEqual(low_vp_rep["missing_prerequisites"], ["rule_verification_incomplete"])
        self.assertEqual(low_vp_rep["incomplete_verification_rule_ids"], ["DT-01"])

        # P2-R3-1: Live FAIL + NOT_RUN + missing required target retains incomplete_verification_rule_ids on hold_verification_failure
        dc_3 = copy.deepcopy(dc)
        dc_3["axes"] = [{"id": "year", "values": [2024, 2025, 2026]}]
        dc_3["rules"] = [
            {**copy.deepcopy(dc["rules"][0]), "id": "DT-01", "when": {"year": 2024}},
            {**copy.deepcopy(dc["rules"][0]), "id": "DT-02", "when": {"year": 2025}},
            {**copy.deepcopy(dc["rules"][0]), "id": "DT-03", "when": {"year": 2026}},
        ]
        dc_3["verification_plan"][0]["targets"] = ["DT-01", "DT-02", "DT-03"]
        dc_3_sha = hashlib.sha256(json.dumps(dc_3).encode("utf-8")).hexdigest()
        partial_fail_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc_3_sha,
                    "results": [
                        {"rule_id": "DT-01", "status": "FAIL", "evidence_ref": "junit:1"},
                        {"rule_id": "DT-02", "status": "NOT_RUN", "evidence_ref": "junit:2"},
                    ],
                },
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc_3_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc_3,
        )
        self.assertEqual(partial_fail_rep["action"], "hold_verification_failure")
        self.assertEqual(partial_fail_rep["rework_target"], "implementation")
        self.assertEqual(partial_fail_rep["failed_rule_ids"], ["DT-01"])
        self.assertEqual(partial_fail_rep["incomplete_verification_rule_ids"], ["DT-02", "DT-03"])

        # P1-R3-4: check_acceptance.py --contract follows bidirectional conflict links (C.rule_ids and decision.conflict_refs)
        c_bidir = {
            "contract_id": "acc-bidir",
            "contract_version": "v1",
            "frozen": False,
            "requirements": [{"id": "REQ-1", "source": "user:1", "text": "Years"}],
            "axes": [{"id": "year", "values": [2025, 2026]}],
            "rules": [
                {
                    "id": "R2025",
                    "requirement_refs": ["REQ-1"],
                    "when": {"year": 2025},
                    "expected": {"status": "DEFINED", "value": "v1"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["t25"]},
                },
                {
                    "id": "R2026",
                    "requirement_refs": ["REQ-1"],
                    "when": {"year": 2026},
                    "expected": {"status": "DEFINED", "value": "v1"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user", "conflict_refs": ["C"]},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["t26"]},
                },
            ],
            "invariants": [
                {
                    "id": "INV26",
                    "requirement_refs": ["REQ-1"],
                    "description": "2026 invariant",
                    "scope": {"year": 2026},
                    "assert_expected": {"op": "equals", "value": "v1"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user", "conflict_refs": ["C"]},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["tinv"]},
                }
            ],
            "conflicts": [
                {
                    "id": "C",
                    "status": "OPEN",
                    "sources": ["user:1", "legacy:1"],
                    "rule_ids": ["R2025"],
                    "description": "Cross-year conflict",
                    "risk": "HIGH",
                }
            ],
        }
        c_bidir_path = self.scratch / "acc_bidir.json"
        c_bidir_path.write_text(json.dumps(c_bidir), encoding="utf-8")
        exp_bidir = self.scratch / "exp_bidir.json"
        obs_bidir = self.scratch / "obs_bidir.json"
        obs_bidir.write_text(json.dumps({"case1": {"ok": True}}), encoding="utf-8")
        for target_id in ("R2025", "R2026", "INV26"):
            with self.subTest(conflict_linked_target=target_id):
                exp_bidir.write_text(
                    json.dumps([{"case": f"c-{target_id}", "path": ["case1"], "expect": {"ok": True}, "rule_ids": [target_id]}]),
                    encoding="utf-8",
                )
                ap = subprocess.run(
                    [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_bidir), str(obs_bidir), "--contract", str(c_bidir_path)],
                    cwd=REPO,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(ap.returncode, 1)
                adata = json.loads(ap.stdout)
                self.assertEqual(adata["cases"][0]["status"], "UNVERIFIED")
                self.assertEqual(adata["cases"][0]["invalid_rule_ids"], [target_id])

    def test_astra_round4_convergence_effect_and_rve_diagnostics(self):
        import copy
        import hashlib

        # P1-R4-1: Conflicting named effects across target/field aliases (numeric target 7) fail live Code gate
        dc_alias = {
            "contract_id": "alias-code-gate",
            "contract_version": "v1",
            "frozen": True,
            "requirements": [{"id": "REQ-01", "source": "user:1", "text": "Units"}],
            "axes": [{"id": "year", "values": [2025, 2026]}],
            "rules": [
                {
                    "id": "DT-01",
                    "requirement_refs": ["REQ-01"],
                    "when": {"year": 2025},
                    "expected": {"status": "DEFINED", "value": "use_raw"},
                    "effects": [{"target": 7, "value": "km"}],
                    "combine_mode": "merge_effects",
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["Tests/T.swift::t1"]},
                },
                {
                    "id": "DT-01-OVER",
                    "requirement_refs": ["REQ-01"],
                    "when": {"year": 2025},
                    "expected": {"status": "DEFINED", "value": "use_raw"},
                    "effects": [{"field": 7, "value": "mi"}],
                    "combine_mode": "merge_effects",
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["Tests/T.swift::t1b"]},
                },
                {
                    "id": "DT-02",
                    "requirement_refs": ["REQ-01"],
                    "when": {"year": 2026},
                    "expected": {"status": "DEFINED", "value": "use_raw"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["Tests/T.swift::t2"]},
                },
            ],
            "verification_plan": [
                {"id": "VP-1", "targets": ["DT-01", "DT-01-OVER", "DT-02"], "mode": "automated", "test_refs": ["Tests/T.swift"]}
            ],
        }
        alias_sha = hashlib.sha256(json.dumps(dc_alias).encode("utf-8")).hexdigest()
        alias_receipts = [
            {**receipt(r, "cand-1"), "contract_sha256": alias_sha, "contract_version": "v1"}
            for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
        ]
        for mode in ("optional", "enforced"):
            with self.subTest(mode=mode):
                rep_alias = self.eval_json(
                    {
                        "stage": "code",
                        "candidate_id": "cand-1",
                        "round": 1,
                        "decision_contract_mode": mode,
                        "receipts": alias_receipts,
                    },
                    expected_exit=1,
                    decision_contract=dc_alias,
                )
                self.assertEqual(rep_alias["action"], "hold_prerequisite")
                self.assertEqual(rep_alias["missing_prerequisites"], ["decision_contract_structural_failed"])

        # P2-R4-1: check_acceptance.py --contract isolates rule G0 failure 'DT-01' from RESOLVED conflict 'DT-01' targeting 'DT-02'
        dc_same = self.make_sample_contract(frozen=False)
        dc_same["rules"][0]["evidence"] = {"type": "USER_EXPLICIT", "refs": []}
        dc_same["conflicts"] = [{
            "id": "DT-01",
            "status": "RESOLVED",
            "sources": ["user:1", "legacy:1"],
            "rule_ids": ["DT-02"],
            "description": "Same ID conflict",
            "chosen_authority": "user",
            "resolution": "Use DT-02",
            "resolution_evidence_refs": ["user:1"],
            "risk": "HIGH",
        }]
        dc_same_path = self.scratch / "acc_same_id.json"
        dc_same_path.write_text(json.dumps(dc_same), encoding="utf-8")
        exp_same = self.scratch / "exp_same_id.json"
        obs_same = self.scratch / "obs_same_id.json"
        obs_same.write_text(json.dumps({"c1": {"ok": True}}), encoding="utf-8")

        exp_same.write_text(
            json.dumps([{"case": "dt02", "path": ["c1"], "expect": {"ok": True}, "rule_ids": ["DT-02"]}]),
            encoding="utf-8",
        )
        ok_same = subprocess.run(
            [sys.executable, "-B", str(ACCEPTANCE_SCRIPT), str(exp_same), str(obs_same), "--contract", str(dc_same_path)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(ok_same.returncode, 0, ok_same.stderr or ok_same.stdout)
        self.assertEqual(json.loads(ok_same.stdout)["cases"][0]["status"], "MATCH")

        # P2-R4-3: Coexisting FAIL + UNKNOWN + missing DT-03 at live Code preserves all three rule-identity lists
        dc3 = copy.deepcopy(self.make_sample_contract(frozen=True))
        dc3["axes"] = [{"id": "year", "values": [2024, 2025, 2026]}]
        dc3["rules"] = [
            {**copy.deepcopy(dc3["rules"][0]), "id": "DT-01", "when": {"year": 2024}},
            {**copy.deepcopy(dc3["rules"][0]), "id": "DT-02", "when": {"year": 2025}},
            {**copy.deepcopy(dc3["rules"][0]), "id": "DT-03", "when": {"year": 2026}},
        ]
        dc3["verification_plan"][0]["targets"] = ["DT-01", "DT-02", "DT-03"]
        dc3_sha = hashlib.sha256(json.dumps(dc3).encode("utf-8")).hexdigest()
        rve_mix_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc3_sha,
                    "results": [
                        {"rule_id": "DT-01", "status": "FAIL", "evidence_ref": "junit:1"},
                        {"rule_id": "DT-02", "status": "UNKNOWN", "evidence_ref": "junit:2"},
                    ],
                },
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc3_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc3,
        )
        self.assertEqual(rve_mix_rep["action"], "hold_prerequisite")
        self.assertIn("rule_verification_unknown", rve_mix_rep["missing_prerequisites"])
        self.assertEqual(rve_mix_rep["failed_rule_ids"], ["DT-01"])
        self.assertEqual(rve_mix_rep["unknown_status_rule_ids"], ["DT-02"])
        self.assertEqual(rve_mix_rep["incomplete_verification_rule_ids"], ["DT-03"])

        # P2-R5-2: Adding ABSENT=PASS alongside DT-01=FAIL, DT-02=UNKNOWN, omitted DT-03 still retains DT-03
        rve_abs_mix_rep = self.eval_json(
            {
                "stage": "code",
                "candidate_id": "cand-1",
                "round": 1,
                "rule_verification_evidence": {
                    "candidate_id": "cand-1",
                    "contract_sha256": dc3_sha,
                    "results": [
                        {"rule_id": "DT-01", "status": "FAIL", "evidence_ref": "junit:1"},
                        {"rule_id": "DT-02", "status": "UNKNOWN", "evidence_ref": "junit:2"},
                        {"rule_id": "ABSENT", "status": "PASS", "evidence_ref": "junit:abs"},
                    ],
                },
                "receipts": [
                    {**receipt(r, "cand-1"), "contract_sha256": dc3_sha, "contract_version": "v1"}
                    for r in ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
                ],
            },
            expected_exit=1,
            decision_contract=dc3,
        )
        self.assertEqual(rve_abs_mix_rep["action"], "hold_prerequisite")
        self.assertIn("rule_verification_unknown_target", rve_abs_mix_rep["missing_prerequisites"])
        self.assertIn("rule_verification_unknown", rve_abs_mix_rep["missing_prerequisites"])
        self.assertEqual(rve_abs_mix_rep["failed_rule_ids"], ["DT-01"])
        self.assertEqual(rve_abs_mix_rep["unknown_status_rule_ids"], ["DT-02"])
        self.assertEqual(rve_abs_mix_rep["unknown_verification_rule_ids"], ["ABSENT"])
        self.assertEqual(rve_abs_mix_rep["incomplete_verification_rule_ids"], ["DT-03"])

    def test_orthogonal_review_shards_pass_partial_and_gate_advance(self):
        shards = ["numerics", "inputs-compat", "contract-matrix"]
        # 0 shards received -> wait_or_dispatch includes gemini-red + next_dispatch_shards
        empty_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [receipt("gemini-blue", "plan-1")],
            },
            expected_exit=0,
        )
        self.assertEqual(empty_rep["action"], "wait_or_dispatch")
        self.assertEqual(empty_rep["next_dispatch_roles"], ["gemini-red"])
        self.assertEqual(empty_rep["next_dispatch_shards"], {"gemini-red": shards})
        self.assertEqual(empty_rep["shard_statuses"], {"gemini-red": {}})
        self.assertEqual(empty_rep["role_statuses"], {"gemini-blue": "satisfied"})

        # Partial shards (2 of 3) received -> waiting_shards, surfaces P2s, asks for missing shard only
        partial_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {
                        **receipt("gemini-red", "plan-1", findings=[{"id": "N-1", "severity": "P2", "summary": "nit"}]),
                        "shard_id": "numerics",
                    },
                    {**receipt("gemini-red", "plan-1"), "shard_id": "inputs-compat"},
                    receipt("gemini-blue", "plan-1"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(partial_rep["action"], "wait_or_dispatch")
        self.assertEqual(partial_rep["active_group"], "group1")
        self.assertEqual(partial_rep["next_dispatch_roles"], ["gemini-red"])
        self.assertEqual(partial_rep["next_dispatch_shards"], {"gemini-red": ["contract-matrix"]})
        self.assertEqual(partial_rep["role_statuses"]["gemini-red"], "waiting_shards")
        self.assertEqual(partial_rep["shard_statuses"]["gemini-red"], {"numerics": "satisfied", "inputs-compat": "satisfied"})
        self.assertEqual(len(partial_rep["deferred_followups"]), 1)
        self.assertEqual(partial_rep["deferred_followups"][0]["shard_id"], "numerics")

        # All 3 shards PASS -> dispatches group2, then all 4 advance_gate
        g1_done = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"Gemini Red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {**receipt("gemini-red", "plan-1"), "shard_id": "inputs-compat"},
                    {**receipt("gemini-red", "plan-1"), "shard_id": "contract-matrix"},
                    receipt("gemini-blue", "plan-1"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(g1_done["action"], "wait_or_dispatch")
        self.assertEqual(g1_done["active_group"], "group2")
        self.assertEqual(g1_done["role_statuses"]["gemini-red"], "satisfied")
        self.assertEqual(
            g1_done["shard_statuses"]["gemini-red"],
            {"numerics": "satisfied", "inputs-compat": "satisfied", "contract-matrix": "satisfied"},
        )

        gate_pass = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {**receipt("gemini-red", "plan-1"), "shard_id": "inputs-compat"},
                    {**receipt("gemini-red", "plan-1"), "shard_id": "contract-matrix"},
                    receipt("gemini-blue", "plan-1"),
                    receipt("astra-red", "plan-1"),
                    receipt("astra-blue", "plan-1"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(gate_pass["action"], "advance_gate")

    def test_orthogonal_review_shards_blocking_non_blocking_incomplete_and_stale(self):
        shards = ["numerics", "inputs-compat"]

        # Any single BLOCKED shard (even with sibling missing) -> immediate hold_blocked
        blocked_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1", verdict="BLOCKED"), "shard_id": "inputs-compat"},
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(blocked_rep["action"], "hold_blocked")
        self.assertEqual(blocked_rep["blocked_roles"], ["gemini-red"])
        self.assertEqual(blocked_rep["blocked_shards"], {"gemini-red": ["inputs-compat"]})

        # P1 in one shard -> rework preserving shard_id and triage_rework_target
        rework_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {
                        **receipt(
                            "gemini-red",
                            "plan-1",
                            verdict="CHANGES_REQUIRED",
                            findings=[{
                                "id": "C-1",
                                "severity": "P1",
                                "category": "contract_defect",
                                "rule_ids": ["I-04"],
                                "summary": "missing precondition",
                            }],
                        ),
                        "shard_id": "inputs-compat",
                    },
                    receipt("gemini-blue", "plan-1"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(rework_rep["action"], "rework")
        self.assertEqual(rework_rep["rework_target"], "plan_and_contract")
        self.assertEqual(rework_rep["affected_rule_ids"], ["I-04"])
        self.assertEqual(rework_rep["blocking_findings"][0]["shard_id"], "inputs-compat")

        # P2-only / ruled_out / downgraded_non_blocking in shard -> satisfied_non_blocking & advances
        non_blocking_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {
                        **receipt(
                            "gemini-red",
                            "plan-1",
                            verdict="CHANGES_REQUIRED",
                            findings=[
                                {"id": "F-1", "severity": "P2", "summary": "nit"},
                                {"id": "F-2", "severity": "P1", "adjudication": "ruled_out", "summary": "false positive"},
                                {"id": "F-3", "severity": "P1", "adjudication": "downgraded_non_blocking", "summary": "minor"},
                            ],
                        ),
                        "shard_id": "inputs-compat",
                    },
                    receipt("gemini-blue", "plan-1"),
                    receipt("astra-red", "plan-1"),
                    receipt("astra-blue", "plan-1"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(non_blocking_rep["action"], "advance_gate")
        self.assertEqual(non_blocking_rep["role_statuses"]["gemini-red"], "satisfied_non_blocking")
        self.assertEqual(len(non_blocking_rep["deferred_followups"]), 2)
        self.assertEqual(len(non_blocking_rep["ruled_out_findings"]), 1)

        # Incomplete coverage (budget exhausted + unchecked_required_items) alongside P1 finding -> hold_incomplete_review
        incomp_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {
                        **receipt(
                            "gemini-red",
                            "plan-1",
                            verdict="CHANGES_REQUIRED",
                            findings=[{"id": "B-1", "severity": "P1", "summary": "tie defect"}],
                        ),
                        "shard_id": "numerics",
                        "review_budget_exhausted": True,
                    },
                    {
                        **receipt("gemini-red", "plan-1"),
                        "shard_id": "inputs-compat",
                        "unchecked_required_items": ["I-09"],
                    },
                    receipt("gemini-blue", "plan-1"),
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(incomp_rep["action"], "hold_incomplete_review")
        self.assertEqual(incomp_rep["incomplete_roles"], ["gemini-red"])
        self.assertEqual(incomp_rep["review_budget_exhausted_roles"], ["gemini-red"])
        self.assertEqual(incomp_rep["unchecked_required_items"], {"gemini-red": ["I-09"]})
        self.assertEqual(
            incomp_rep["incomplete_shards"],
            {
                "gemini-red": {
                    "numerics": {"review_budget_exhausted": True, "unchecked_required_items": []},
                    "inputs-compat": {"review_budget_exhausted": False, "unchecked_required_items": ["I-09"]},
                }
            },
        )
        self.assertEqual(incomp_rep["blocking_count"], 1)
        self.assertEqual(incomp_rep["blocking_findings"][0]["shard_id"], "numerics")

        # Pending verification in shard -> hold_verification
        pend_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-1",
                "round": 1,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {
                        **receipt(
                            "gemini-red",
                            "plan-1",
                            verdict="CHANGES_REQUIRED",
                            findings=[{"id": "PV-1", "severity": "P1", "adjudication": "pending_verification", "summary": "check"}],
                        ),
                        "shard_id": "inputs-compat",
                    },
                    receipt("gemini-blue", "plan-1"),
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(pend_rep["action"], "hold_verification")
        self.assertEqual(pend_rep["pending_verification"][0]["shard_id"], "inputs-compat")

        # Stale shard receipt preserves shard_id and keeps shard missing
        stale_rep = self.eval_json(
            {
                "stage": "plan",
                "candidate_id": "plan-2",
                "round": 2,
                "review_shards": {"gemini-red": shards},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "numerics"},
                    {**receipt("gemini-red", "plan-2"), "shard_id": "inputs-compat"},
                    receipt("gemini-blue", "plan-2"),
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(stale_rep["action"], "wait_or_dispatch")
        self.assertEqual(stale_rep["next_dispatch_shards"], {"gemini-red": ["numerics"]})
        self.assertEqual(stale_rep["stale_receipts"][0]["shard_id"], "numerics")

    def test_orthogonal_review_shards_schema_validation_errors(self):
        base = {"stage": "plan", "candidate_id": "plan-1", "round": 1}
        invalid_states = [
            {**base, "review_shards": {}, "receipts": []},
            {**base, "review_shards": {"gemini-red": ["only-one"]}, "receipts": []},
            {**base, "review_shards": {"gemini-red": ["s1", "s2", "s3", "s4", "s5"]}, "receipts": []},
            {**base, "review_shards": {"gemini-red": ["s1", " s1 "]}, "receipts": []},
            {**base, "review_shards": {"Gemini Red": ["s1", "s2"], "gemini-red": ["s3", "s4"]}, "receipts": []},
            {
                **base,
                "review_shards": {"gemini-red": ["s1", "s2"]},
                "receipts": [receipt("gemini-red", "plan-1")],
            },
            {
                **base,
                "review_shards": {"gemini-red": ["s1", "s2"]},
                "receipts": [{**receipt("gemini-red", "plan-1"), "shard_id": "unknown"}],
            },
            {
                **base,
                "review_shards": {"gemini-red": ["s1", "s2"]},
                "receipts": [
                    {**receipt("gemini-red", "plan-1"), "shard_id": "s1"},
                    {**receipt("gemini-red", "plan-1"), "shard_id": "s1"},
                ],
            },
            {
                **base,
                "review_shards": {"gemini-red": ["s1", "s2"]},
                "receipts": [{**receipt("gemini-blue", "plan-1"), "shard_id": "s1"}],
            },
        ]
        for idx, bad in enumerate(invalid_states):
            with self.subTest(case=idx):
                proc = self.run_evaluate(bad)
                self.assertEqual(proc.returncode, 2, proc.stdout)

    def test_preflight_snapshot_dir_limit_and_sharding_recommendation(self):
        small_snap = self.scratch / "small_snap"
        small_snap.mkdir()
        (small_snap / "manifest.json").write_text('{"candidate_id": "c1"}\n', encoding="utf-8")
        (small_snap / "sequence.json").write_text('["plan.md"]\n', encoding="utf-8")
        (small_snap / "plan.md").write_text("x" * 1024, encoding="utf-8")
        small_proc = self.run_preflight("--path", str(self.scratch), "--snapshot-dir", str(small_snap), "--min-free-mib", "1")
        self.assertEqual(small_proc.returncode, 0, small_proc.stderr or small_proc.stdout)
        small_rep = json.loads(small_proc.stdout)
        self.assertEqual(small_rep["snapshot_bytes"], 1024)
        self.assertEqual(small_rep["snapshot_files"], 1)
        self.assertEqual(small_rep["mcp_read_limit_bytes"], 7000)
        self.assertFalse(small_rep["orthogonal_sharding_recommended"])
        self.assertNotIn("orthogonal_sharding_recommended", small_rep["warnings"])

        large_snap = self.scratch / "large_snap"
        large_snap.mkdir()
        (large_snap / "manifest.json").write_text('{"candidate_id": "c2"}\n', encoding="utf-8")
        (large_snap / "sequence.json").write_text('["big.txt"]\n', encoding="utf-8")
        (large_snap / "big.txt").write_text("y" * (121 * 1024), encoding="utf-8")
        large_proc = self.run_preflight("--path", str(self.scratch), "--snapshot-dir", str(large_snap), "--min-free-mib", "1")
        self.assertEqual(large_proc.returncode, 1, large_proc.stderr or large_proc.stdout)
        large_rep = json.loads(large_proc.stdout)
        self.assertEqual(large_rep["snapshot_bytes"], 121 * 1024)
        self.assertEqual(large_rep["mcp_read_limit_bytes"], 7000)
        self.assertTrue(large_rep["orthogonal_sharding_recommended"])
        self.assertIn("orthogonal_sharding_recommended", large_rep["warnings"])

        outside_file = self.scratch / "outside.txt"
        outside_file.write_text("secret", encoding="utf-8")
        esc_snap = self.scratch / "esc_snap"
        esc_snap.mkdir()
        (esc_snap / "leak.txt").symlink_to(outside_file)
        esc_proc = self.run_preflight("--path", str(self.scratch), "--snapshot-dir", str(esc_snap), "--min-free-mib", "1")
        self.assertEqual(esc_proc.returncode, 2)

    def test_scoped_lite_and_single_source_decision_contract(self):
        import hashlib

        spec_sha = "1" * 64
        matrix_sha = "3" * 64
        audit_sha = "4" * 64
        lock_sha = "5" * 64
        bad_sha = "6" * 64

        factored_contract = {
            "contract_id": "scoped-lite-factored",
            "contract_version": "1.0.0",
            "frozen": True,
            "requirements": [
                {"id": "REQ-1", "source": "spec:1", "authority": "user", "text": "Gate rule."}
            ],
            "tables": [
                {
                    "id": "loader",
                    "axes": [{"id": "state", "values": ["idle", "done"]}],
                    "rules": [
                        {
                            "id": "L-IDLE",
                            "requirement_refs": ["REQ-1"],
                            "when": {"state": "idle"},
                            "expected": {"status": "DEFINED", "value": "wait"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:1"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "MEDIUM",
                            "verification": {"status": "PASS", "test_refs": ["LoaderTests::testIdle"]},
                        },
                        {
                            "id": "L-DONE",
                            "requirement_refs": ["REQ-1"],
                            "when": {"state": "done"},
                            "expected": {"status": "DEFINED", "value": "unlock"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:1"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "MEDIUM",
                            "verification": {"status": "PASS", "test_refs": ["LoaderTests::testDone"]},
                        },
                    ],
                }
            ],
            "verification_plan": [
                {"id": "VP-1", "targets": ["L-IDLE", "L-DONE"], "mode": "automated", "test_refs": ["LoaderTests"]}
            ],
        }
        contract_sha = hashlib.sha256(json.dumps(factored_contract).encode("utf-8")).hexdigest()

        def dc_receipt(role, cid):
            return {
                **receipt(role, cid),
                "contract_version": "1.0.0",
                "contract_sha256": contract_sha,
            }

        # 1. scoped_lite passes Code R1 without locked_test_contract_sha256 / observed_test_contract_sha256 / bound SHA
        r1_lite = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "invariant_driven": True,
            "invariant_spec_sha256": spec_sha,
            "test_contract_lock_mode": "scoped_lite",
            "matrix_evidence_sha256": matrix_sha,
            "matrix_case_count": 48,
            "receipts": [
                receipt("gemini-red", "cand-1"),
                receipt("gemini-blue", "cand-1"),
                receipt("astra-red", "cand-1"),
                receipt("astra-blue", "cand-1"),
            ],
        }
        r1_rep = self.eval_json(r1_lite, expected_exit=0)
        self.assertEqual(r1_rep["action"], "advance_gate")
        self.assertEqual(r1_rep["verified_prerequisites"]["test_contract_lock_mode"], "scoped_lite")
        self.assertNotIn("locked_test_contract_sha256", r1_rep["verified_prerequisites"])

        # Missing matrix evidence still holds in scoped_lite
        r1_no_matrix = dict(r1_lite)
        del r1_no_matrix["matrix_evidence_sha256"]
        r1_nm_rep = self.eval_json(r1_no_matrix, expected_exit=1)
        self.assertEqual(r1_nm_rep["action"], "hold_prerequisite")
        self.assertEqual(r1_nm_rep["missing_prerequisites"], ["matrix_evidence_sha256"])

        # Code R2 still requires sibling_audit_sha256 and audited_sibling_branches in scoped_lite
        r2_lite_missing = {
            **r1_lite,
            "round": 2,
            "receipts": [
                receipt("gemini-red", "cand-2"),
                receipt("gemini-blue", "cand-2"),
                receipt("astra-red", "cand-2"),
                receipt("astra-blue", "cand-2"),
            ],
            "candidate_id": "cand-2",
        }
        r2_miss_rep = self.eval_json(r2_lite_missing, expected_exit=1)
        self.assertEqual(r2_miss_rep["action"], "hold_prerequisite")
        self.assertCountEqual(
            r2_miss_rep["missing_prerequisites"],
            ["sibling_audit_sha256", "audited_sibling_branches"],
        )

        r2_lite_ok = {
            **r2_lite_missing,
            "sibling_audit_sha256": audit_sha,
            "audited_sibling_branches": ["idle", "done"],
        }
        r2_ok_rep = self.eval_json(r2_lite_ok, expected_exit=0)
        self.assertEqual(r2_ok_rep["action"], "advance_gate")

        # If locked_test_contract_sha256 IS supplied under scoped_lite, mismatch is still caught
        r1_lite_tamper = {
            **r1_lite,
            "locked_test_contract_sha256": lock_sha,
            "observed_test_contract_sha256": bad_sha,
        }
        tamper_rep = self.eval_json(r1_lite_tamper, expected_exit=1)
        self.assertEqual(tamper_rep["missing_prerequisites"], ["test_contract_sha256_mismatch"])

        r1_lite_locked = {
            **r1_lite,
            "locked_test_contract_sha256": lock_sha,
            "observed_test_contract_sha256": lock_sha,
        }
        locked_rep = self.eval_json(r1_lite_locked, expected_exit=0)
        self.assertEqual(locked_rep["verified_prerequisites"]["locked_test_contract_sha256"], lock_sha)

        # 2. Single-source Decision Contract satisfies invariant_spec_sha256 without separate invariant-spec.md
        no_spec_no_dc = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "invariant_driven": True,
            "receipts": [],
        }
        no_spec_rep = self.eval_json(no_spec_no_dc, expected_exit=1)
        self.assertEqual(no_spec_rep["action"], "hold_prerequisite")
        self.assertEqual(no_spec_rep["missing_prerequisites"], ["invariant_spec_sha256"])

        plan_single_src = {
            "stage": "plan",
            "candidate_id": "plan-1",
            "round": 1,
            "invariant_driven": True,
            "receipts": [
                dc_receipt("gemini-red", "plan-1"),
                dc_receipt("gemini-blue", "plan-1"),
                dc_receipt("astra-red", "plan-1"),
                dc_receipt("astra-blue", "plan-1"),
            ],
        }
        plan_ss_rep = self.eval_json(plan_single_src, expected_exit=0, decision_contract=factored_contract)
        self.assertEqual(plan_ss_rep["action"], "advance_gate")
        self.assertEqual(plan_ss_rep["verified_prerequisites"]["spec_source"], "decision_contract")
        self.assertEqual(plan_ss_rep["verified_prerequisites"]["decision_contract_sha256"], contract_sha)
        self.assertEqual(plan_ss_rep["decision_contract"]["metrics"]["table_count"], 1)

        code_single_src = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "invariant_driven": True,
            "test_contract_lock_mode": "scoped_lite",
            "matrix_evidence_sha256": matrix_sha,
            "matrix_case_count": 48,
            "receipts": [
                dc_receipt("gemini-red", "cand-1"),
                dc_receipt("gemini-blue", "cand-1"),
                dc_receipt("astra-red", "cand-1"),
                dc_receipt("astra-blue", "cand-1"),
            ],
        }
        code_ss_rep = self.eval_json(code_single_src, expected_exit=0, decision_contract=factored_contract)
        self.assertEqual(code_ss_rep["action"], "advance_gate")
        self.assertEqual(code_ss_rep["verified_prerequisites"]["spec_source"], "decision_contract")
        self.assertEqual(code_ss_rep["verified_prerequisites"]["decision_contract_sha256"], contract_sha)

    def test_conditional_pass_pending_evidence_fast_closure_and_failsafes(self):
        spec_sha = "1" * 64
        matrix_sha = "2" * 64
        ev_sha = "3" * 64
        dc_sha = "4" * 64
        other_dc_sha = "5" * 64

        def cond_receipt(role, cases, *, cid="cand-1", shard_id=None, with_dc=True):
            data = {
                "role": role,
                "candidate_id": cid,
                "verdict": "CONDITIONAL_PASS_PENDING_EVIDENCE",
                "required_evidence_cases": cases,
                "findings": [{"id": "ADV-1", "severity": "P2", "summary": "minor note"}],
            }
            if shard_id is not None:
                data["shard_id"] = shard_id
            if with_dc:
                data["contract_version"] = "1.0.0"
                data["contract_sha256"] = dc_sha
            return data

        base_state = {
            "stage": "code",
            "candidate_id": "cand-1",
            "round": 1,
            "invariant_driven": True,
            "invariant_spec_sha256": spec_sha,
            "test_contract_lock_mode": "scoped_lite",
            "matrix_evidence_sha256": matrix_sha,
            "matrix_case_count": 12,
            "decision_contract_sha256": dc_sha,
            "decision_contract_verified_sha256": dc_sha,
            "decision_contract_version": "1.0.0",
            "decision_contract_check_status": "pass",
            "decision_contract_frozen": True,
            "decision_contract_verified_stage": "code",
            "decision_contract_g4_status": "PASS",
        }

        def full_receipt(role, cid="cand-1", shard_id=None):
            data = {
                **receipt(role, cid),
                "contract_version": "1.0.0",
                "contract_sha256": dc_sha,
            }
            if shard_id is not None:
                data["shard_id"] = shard_id
            return data

        # 1. Unresolved conditional receipt holds before dispatching Group 2
        hold_rep = self.eval_json(
            {
                **base_state,
                "receipts": [
                    cond_receipt("gemini-red", ["C-1", "C-2"]),
                    full_receipt("gemini-blue"),
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(hold_rep["action"], "hold_evidence_gap")
        self.assertEqual(hold_rep["active_group"], "group1")
        self.assertEqual(hold_rep["evidence_gap_roles"], ["gemini-red"])
        self.assertEqual(hold_rep["missing_evidence_cases"], {"gemini-red": ["C-1", "C-2"]})
        self.assertEqual(hold_rep["role_statuses"]["gemini-red"], "conditional_pending_evidence")

        # 2. Partial / UNVERIFIED closure still holds with only remaining missing cases
        partial_rep = self.eval_json(
            {
                **base_state,
                "receipts": [
                    cond_receipt("gemini-red", ["C-1", "C-2"]),
                    full_receipt("gemini-blue"),
                ],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [
                            {"case": "C-1", "status": "MATCH", "rule_ids": ["R-1"]},
                            {"case": "C-2", "status": "UNVERIFIED", "missing": ["expected_out"]},
                        ],
                    }
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(partial_rep["action"], "hold_evidence_gap")
        self.assertEqual(partial_rep["missing_evidence_cases"], {"gemini-red": ["C-2"]})

        # 3. Full MATCH closure closes gemini-red cleanly and proceeds without re-running reviewer
        closed_rep = self.eval_json(
            {
                **base_state,
                "receipts": [
                    cond_receipt("gemini-red", ["C-1", "C-2"]),
                    full_receipt("gemini-blue"),
                ],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [
                            {"case": "C-1", "status": "MATCH", "rule_ids": ["R-1"]},
                            {"case": "C-2", "status": "MATCH", "rule_ids": ["R-2"]},
                        ],
                    }
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(closed_rep["action"], "wait_or_dispatch")
        self.assertEqual(closed_rep["active_group"], "group2")
        self.assertEqual(closed_rep["role_statuses"]["gemini-red"], "satisfied_evidence_closed")
        self.assertEqual(closed_rep["closed_evidence_gaps"], {"gemini-red": ["C-1", "C-2"]})
        self.assertEqual(len(closed_rep["deferred_followups"]), 1)

        # 4. MISMATCH in closure escalates directly to implementation rework
        mismatch_rep = self.eval_json(
            {
                **base_state,
                "receipts": [
                    cond_receipt("gemini-red", ["C-1", "C-2"]),
                    full_receipt("gemini-blue"),
                ],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [
                            {"case": "C-1", "status": "MATCH", "rule_ids": ["R-1"]},
                            {
                                "case": "C-2",
                                "status": "MISMATCH",
                                "rule_ids": ["R-2"],
                                "mismatched": ["actual_value"],
                            },
                        ],
                    }
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(mismatch_rep["action"], "rework")
        self.assertEqual(mismatch_rep["rework_target"], "implementation")
        self.assertEqual(mismatch_rep["affected_rule_ids"], ["R-2"])
        self.assertEqual(mismatch_rep["blocking_count"], 1)
        self.assertEqual(mismatch_rep["blocking_findings"][0]["id"], "evidence-mismatch:C-2")
        self.assertEqual(mismatch_rep["blocking_findings"][0]["severity"], "P1")

        # 5. Stale candidate or contract on closure fails closed via hold_prerequisite (exit 1)
        stale_cand_rep = self.eval_json(
            {
                **base_state,
                "receipts": [cond_receipt("gemini-red", ["C-1"]), full_receipt("gemini-blue")],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-0",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [{"case": "C-1", "status": "MATCH"}],
                    }
                ],
            },
            expected_exit=1,
        )
        self.assertEqual(stale_cand_rep["action"], "hold_prerequisite")
        self.assertEqual(stale_cand_rep["missing_prerequisites"], ["supplemental_evidence_stale_candidate"])

        for bad_contract_sha in (None, other_dc_sha):
            closure_obj = {
                "candidate_id": "cand-1",
                "evidence_sha256": ev_sha,
                "cases": [{"case": "C-1", "status": "MATCH"}],
            }
            if bad_contract_sha is not None:
                closure_obj["contract_sha256"] = bad_contract_sha
            stale_dc_rep = self.eval_json(
                {
                    **base_state,
                    "receipts": [cond_receipt("gemini-red", ["C-1"]), full_receipt("gemini-blue")],
                    "supplemental_evidence_closures": [closure_obj],
                },
                expected_exit=1,
            )
            self.assertEqual(stale_dc_rep["action"], "hold_prerequisite")
            self.assertEqual(stale_dc_rep["missing_prerequisites"], ["supplemental_evidence_stale_contract"])

        # 6. Sharded role with one conditional shard holds, closes, or triggers rework cleanly
        sharded_base = {
            **base_state,
            "review_shards": {"astra-red": ["s1", "s2"]},
            "receipts": [
                full_receipt("gemini-red"),
                full_receipt("gemini-blue"),
                full_receipt("astra-red", shard_id="s1"),
                cond_receipt("astra-red", ["C-3"], shard_id="s2"),
                full_receipt("astra-blue"),
            ],
        }
        shard_hold = self.eval_json(sharded_base, expected_exit=1)
        self.assertEqual(shard_hold["action"], "hold_evidence_gap")
        self.assertEqual(shard_hold["evidence_gap_shards"], {"astra-red": {"s2": ["C-3"]}})

        shard_closed = self.eval_json(
            {
                **sharded_base,
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [{"case": "C-3", "status": "MATCH", "rule_ids": ["R-3"]}],
                    }
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(shard_closed["action"], "advance_gate")
        self.assertEqual(shard_closed["role_statuses"]["astra-red"], "satisfied_evidence_closed")
        self.assertEqual(shard_closed["closed_evidence_gaps"], {"astra-red": ["C-3"]})

        shard_mismatch = self.eval_json(
            {
                **sharded_base,
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [{"case": "C-3", "status": "MISMATCH", "rule_ids": ["R-3"]}],
                    }
                ],
            },
            expected_exit=0,
        )
        self.assertEqual(shard_mismatch["action"], "rework")
        self.assertEqual(shard_mismatch["blocking_findings"][0]["shard_id"], "s2")

        # 7. Fail-closed schema validations (exit 2)
        invalid_states = [
            {
                **base_state,
                "receipts": [
                    {
                        "role": "gemini-red",
                        "candidate_id": "cand-1",
                        "verdict": "CONDITIONAL_PASS_PENDING_EVIDENCE",
                        "contract_version": "1.0.0",
                        "contract_sha256": dc_sha,
                    }
                ],
            },
            {
                **base_state,
                "receipts": [
                    {
                        "role": "gemini-red",
                        "candidate_id": "cand-1",
                        "verdict": "CONDITIONAL_PASS_PENDING_EVIDENCE",
                        "required_evidence_cases": ["C-1"],
                        "findings": [{"id": "B-1", "severity": "P1", "summary": "blocking"}],
                        "contract_version": "1.0.0",
                        "contract_sha256": dc_sha,
                    }
                ],
            },
            {
                **base_state,
                "receipts": [
                    {
                        "role": "gemini-red",
                        "candidate_id": "cand-1",
                        "verdict": "PASS",
                        "required_evidence_cases": ["C-1"],
                        "contract_version": "1.0.0",
                        "contract_sha256": dc_sha,
                    }
                ],
            },
            {
                **base_state,
                "receipts": [cond_receipt("gemini-red", ["C-1"]), full_receipt("gemini-blue")],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [{"case": "C-1", "status": "MATCH", "missing": ["field"]}],
                    }
                ],
            },
            {
                **base_state,
                "receipts": [cond_receipt("gemini-red", ["C-1"]), full_receipt("gemini-blue")],
                "supplemental_evidence_closures": [
                    {
                        "candidate_id": "cand-1",
                        "contract_sha256": dc_sha,
                        "evidence_sha256": ev_sha,
                        "cases": [
                            {"case": "C-1", "status": "MATCH"},
                            {"case": "C-1", "status": "MISMATCH"},
                        ],
                    }
                ],
            },
        ]
        for bad_state in invalid_states:
            proc = self.run_evaluate(bad_state)
            self.assertEqual(proc.returncode, 2, proc.stdout or proc.stderr)

    def test_preflight_duplicate_spec_budget_and_contract_complexity(self):
        snap_bloated = self.scratch / "snap_bloated"
        snap_bloated.mkdir()
        (snap_bloated / "invariant-spec.md").write_text("S" * 8000, encoding="utf-8")
        (snap_bloated / "decision-contract.md").write_text("D" * 8000, encoding="utf-8")

        bloated_contract = {
            "contract_id": "bloated-preflight",
            "contract_version": "1.0.0",
            "frozen": False,
            "requirements": [
                {"id": "REQ-1", "source": "spec:1", "authority": "user", "text": "Gate."}
            ],
            "axes": [
                {"id": "a", "values": [f"a{i}" for i in range(10)]},
                {"id": "b", "values": [f"b{i}" for i in range(20)]},
                {"id": "c", "values": [f"c{i}" for i in range(11)]},
            ],
            "exclusions": [
                {
                    "id": f"EX-{i}",
                    "when": {"a": f"a{i}"},
                    "reason": "excluded",
                    "evidence_refs": ["spec:1"],
                }
                for i in range(1, 10)
            ],
            "rules": [
                {
                    "id": "R-0",
                    "requirement_refs": ["REQ-1"],
                    "when": {"a": "a0", "b": "*", "c": "*"},
                    "expected": {"status": "DEFINED", "value": "ok"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "MEDIUM",
                    "verification": {"status": "PASS", "test_refs": ["Tests::testR0"]},
                }
            ],
            "verification_plan": [
                {"id": "VP-1", "targets": ["R-0"], "mode": "automated", "test_refs": ["Tests"]}
            ],
        }
        dc_file = snap_bloated / "decision-contract.json"
        dc_file.write_text(json.dumps(bloated_contract), encoding="utf-8")

        proc = self.run_preflight(
            "--path",
            str(REPO),
            "--snapshot-dir",
            str(snap_bloated),
            "--snapshot-budget-kb",
            "10",
            "--decision-contract",
            str(dc_file),
            "--min-free-mib",
            "1",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr or proc.stdout)
        rep = json.loads(proc.stdout)
        self.assertTrue(rep["duplicate_spec_artifacts"])
        self.assertTrue(rep["snapshot_budget_exceeded"])
        self.assertGreaterEqual(rep["estimated_mcp_pages"], 3)
        dc_warning_kinds = {
            w["complexity_warning"]
            for w in rep["decision_contract_warnings"]
            if "complexity_warning" in w
        }
        self.assertIn("high_exclusion_ratio", dc_warning_kinds)
        self.assertIn("large_table_domain", dc_warning_kinds)
        for expected_warning in (
            "duplicate_spec_artifacts",
            "snapshot_budget_exceeded",
            "decision_contract_complexity_warnings",
        ):
            self.assertIn(expected_warning, rep["warnings"])

        # Clean single-source compact snapshot under budget returns 0 with empty warnings
        snap_clean = self.scratch / "snap_clean"
        snap_clean.mkdir()
        compact_contract = {
            "contract_id": "clean-preflight",
            "contract_version": "1.0.0",
            "frozen": False,
            "requirements": [
                {"id": "REQ-1", "source": "spec:1", "authority": "user", "text": "Gate."}
            ],
            "tables": [
                {
                    "id": "loader",
                    "axes": [{"id": "state", "values": ["idle", "done"]}],
                    "rules": [
                        {
                            "id": "L-1",
                            "requirement_refs": ["REQ-1"],
                            "when": {"state": "idle"},
                            "expected": {"status": "DEFINED", "value": "wait"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:1"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "LOW",
                            "verification": {"status": "PASS", "test_refs": ["Tests::testL1"]},
                        },
                        {
                            "id": "L-2",
                            "requirement_refs": ["REQ-1"],
                            "when": {"state": "done"},
                            "expected": {"status": "DEFINED", "value": "go"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:1"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "LOW",
                            "verification": {"status": "PASS", "test_refs": ["Tests::testL2"]},
                        },
                    ],
                }
            ],
            "verification_plan": [
                {"id": "VP-1", "targets": ["L-1", "L-2"], "mode": "automated", "test_refs": ["Tests"]}
            ],
        }
        clean_dc = snap_clean / "decision-contract.json"
        clean_dc.write_text(json.dumps(compact_contract), encoding="utf-8")

        clean_proc = self.run_preflight(
            "--path",
            str(REPO),
            "--snapshot-dir",
            str(snap_clean),
            "--snapshot-budget-kb",
            "48",
            "--decision-contract",
            str(clean_dc),
            "--min-free-mib",
            "1",
        )
        self.assertEqual(clean_proc.returncode, 0, clean_proc.stderr or clean_proc.stdout)
        clean_rep = json.loads(clean_proc.stdout)
        self.assertFalse(clean_rep["duplicate_spec_artifacts"])
        self.assertFalse(clean_rep["snapshot_budget_exceeded"])
        self.assertEqual(clean_rep["warnings"], [])

    def test_preflight_single_session_bundle_budget_and_acp_recommendations(self):
        compact_snap = self.scratch / "compact_bundle_snap"
        compact_snap.mkdir()
        (compact_snap / "manifest.json").write_text('{"candidate_id": "c_compact"}\n', encoding="utf-8")
        (compact_snap / "sequence.json").write_text('["patch.diff"]\n', encoding="utf-8")
        (compact_snap / "patch.diff").write_text("a" * (20 * 1024), encoding="utf-8")
        compact_proc = self.run_preflight(
            "--path", str(self.scratch), "--snapshot-dir", str(compact_snap), "--min-free-mib", "1"
        )
        self.assertEqual(compact_proc.returncode, 0, compact_proc.stderr or compact_proc.stdout)
        compact_rep = json.loads(compact_proc.stdout)
        self.assertFalse(compact_rep["bundle_budget_exceeded"])
        self.assertFalse(compact_rep["orthogonal_sharding_recommended"])
        self.assertEqual(compact_rep["recommended_acp_execution"]["mode"], "single_turn")
        self.assertEqual(compact_rep["warnings"], [])

        # Medium snapshot (~80 KB in sequence.json, < 120 KB total dir, > 8 pages) triggers bundle budget & sharding/staging
        medium_snap = self.scratch / "medium_bundle_snap"
        medium_snap.mkdir()
        (medium_snap / "manifest.json").write_text('{"candidate_id": "c_med"}\n', encoding="utf-8")
        (medium_snap / "sequence.json").write_text('["patch.diff"]\n', encoding="utf-8")
        (medium_snap / "patch.diff").write_text("b" * (80 * 1024), encoding="utf-8")
        medium_proc = self.run_preflight(
            "--path", str(self.scratch), "--snapshot-dir", str(medium_snap), "--min-free-mib", "1"
        )
        self.assertEqual(medium_proc.returncode, 1, medium_proc.stderr or medium_proc.stdout)
        medium_rep = json.loads(medium_proc.stdout)
        self.assertTrue(medium_rep["bundle_budget_exceeded"])
        self.assertTrue(medium_rep["orthogonal_sharding_recommended"])
        self.assertGreater(medium_rep["estimated_bundle_pages"], 8)
        self.assertIn("oversized_single_session_bundle", medium_rep["warnings"])
        self.assertIn("orthogonal_sharding_recommended", medium_rep["warnings"])
        self.assertEqual(medium_rep["recommended_acp_execution"]["mode"], "orthogonal_shards_or_staged_audit")
        self.assertEqual(medium_rep["recommended_acp_execution"]["min_review_deadline_seconds"], 1500)

        # Escaping entry in sequence.json fails closed with exit 2
        outside_file = self.scratch / "secret.txt"
        outside_file.write_text("secret", encoding="utf-8")
        esc_seq_snap = self.scratch / "esc_seq_snap"
        esc_seq_snap.mkdir()
        (esc_seq_snap / "manifest.json").write_text('{"candidate_id": "c_esc"}\n', encoding="utf-8")
        (esc_seq_snap / "sequence.json").write_text('["../secret.txt"]\n', encoding="utf-8")
        esc_proc = self.run_preflight(
            "--path", str(self.scratch), "--snapshot-dir", str(esc_seq_snap), "--min-free-mib", "1"
        )
        self.assertEqual(esc_proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
