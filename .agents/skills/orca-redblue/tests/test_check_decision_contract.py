"""Purpose: Verify decision contract G0/G1/G2/G4 gates, diff invalidation,
Markdown rendering, AC-01..AC-13 coverage, and documented-case synthetic replays.

Inputs/Outputs: Synthetic decision contracts and clearly labeled synthetic replay
fixtures derived from documented repository cases exercised via check_decision_contract.py.
Boundaries: Read-only and local-only; never fabricates historical execution logs.
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_decision_contract.py"
RISK_SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_review_risk.py"
REPO = SCRIPT.parents[4]


def make_base_contract():
    return {
        "contract_id": "annual-recap-steps",
        "contract_version": "v1",
        "frozen": False,
        "requirements": [
            {
                "id": "REQ-01",
                "source": "user_prompt:msg-1",
                "authority": "product_owner",
                "version": "1.0",
                "scope": "Annual step visibility",
                "text": "Compute annual steps eligibility across year and dataSource.",
            }
        ],
        "axes": [
            {"id": "year", "values": [2025, 2026]},
            {"id": "recordsOnly", "values": [True, False]},
            {"id": "dataSource", "values": ["raw", "aggregate-only"]},
        ],
        "exclusions": [],
        "rules": [
            {
                "id": "DT-01",
                "requirement_refs": ["REQ-01"],
                "when": {"year": [2025, 2026], "recordsOnly": True, "dataSource": "raw"},
                "expected": {"status": "DEFINED", "value": "use_raw"},
                "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:msg-1"]},
                "decision": {"status": "CONFIRMED", "authority": "product_owner"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/StepsTests.swift::testRaw"]},
            },
            {
                "id": "DT-02",
                "requirement_refs": ["REQ-01"],
                "when": {"year": [2025, 2026], "recordsOnly": True, "dataSource": "aggregate-only"},
                "expected": {"status": "DEFINED", "value": "fallback_aggregate"},
                "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:msg-1"]},
                "decision": {"status": "CONFIRMED", "authority": "product_owner"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/StepsTests.swift::testAgg"]},
            },
            {
                "id": "DT-03",
                "requirement_refs": ["REQ-01"],
                "when": {"year": [2025, 2026], "recordsOnly": False, "dataSource": "*"},
                "expected": {"status": "DEFINED", "value": "merge_all"},
                "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:msg-1"]},
                "decision": {"status": "CONFIRMED", "authority": "product_owner"},
                "risk": "MEDIUM",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/StepsTests.swift::testFull"]},
            },
        ],
        "invariants": [],
        "metamorphic_relations": [],
        "conflicts": [],
        "verification_plan": [
            {
                "id": "VP-01",
                "targets": ["DT-01", "DT-02", "DT-03"],
                "mode": "automated",
                "test_refs": ["Tests/StepsTests.swift"],
            }
        ],
    }


class DecisionContractCLITests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def write_json(self, name, payload):
        path = self.scratch / name
        path.write_text(
            payload if isinstance(payload, str) else json.dumps(payload, indent=2),
            encoding="utf-8",
        )
        return path

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            cwd=REPO,
            capture_output=True,
            text=True,
        )

    def check_contract(self, payload, *extra_args, name="contract.json"):
        path = self.write_json(name, payload)
        return self.run_cli("check", "--contract", str(path), *extra_args)

    def test_valid_contract_passes_all_gates_and_freeze(self):
        c = make_base_contract()
        c["frozen"] = True
        proc = self.check_contract(c, "--require-frozen")
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["overall_status"], "PASS")
        self.assertEqual(rep["gates"], {"G0": "PASS", "G1": "PASS", "G2": "PASS", "G4": "PASS"})
        self.assertEqual(rep["metrics"]["total_domain_size"], 8)
        self.assertEqual(rep["metrics"]["legal_domain_size"], 8)
        self.assertEqual(rep["metrics"]["rule_coverage_rate"], 1.0)

        # Unfrozen fails --require-frozen at G4
        c["frozen"] = False
        unfrozen = self.check_contract(c, "--require-frozen", name="unfrozen.json")
        self.assertEqual(unfrozen.returncode, 1)
        urep = json.loads(unfrozen.stdout)
        self.assertEqual(urep["gates"]["G4"], "FAIL")
        self.assertIn("contract_not_frozen", urep["g4_findings"]["freeze_errors"])

    def test_ac01_ac02_missing_combinations_fail_g2(self):
        # AC-01: Drop 2025 from DT-01 -> G2 fails and pinpoints 2025 gap
        c1 = make_base_contract()
        c1["rules"][0]["when"]["year"] = [2026]
        proc1 = self.check_contract(c1, name="ac01.json")
        self.assertEqual(proc1.returncode, 1)
        rep1 = json.loads(proc1.stdout)
        self.assertEqual(rep1["gates"]["G2"], "FAIL")
        self.assertEqual(rep1["g2_findings"]["uncovered_count"], 1)
        self.assertEqual(
            rep1["g2_findings"]["uncovered_combinations"],
            [{"year": 2025, "recordsOnly": True, "dataSource": "raw"}],
        )

        # AC-02: Remove DT-02 so recordsOnly=true + aggregate-only is uncovered
        c2 = make_base_contract()
        c2["rules"] = [c2["rules"][0], c2["rules"][2]]
        c2["verification_plan"][0]["targets"] = ["DT-01", "DT-03"]
        proc2 = self.check_contract(c2, name="ac02.json")
        self.assertEqual(proc2.returncode, 1)
        rep2 = json.loads(proc2.stdout)
        self.assertEqual(rep2["gates"]["G2"], "FAIL")
        self.assertEqual(rep2["g2_findings"]["uncovered_count"], 2)
        self.assertIn("recordsOnly", rep2["g2_findings"]["uncovered_axes_summary"])
        self.assertIn("true", rep2["g2_findings"]["uncovered_axes_summary"]["recordsOnly"])

    def test_ac03_mutually_exclusive_rule_conflict_and_priority_resolution(self):
        # AC-03: Equal priority overlapping rules with different expected values -> G2 conflict
        c = make_base_contract()
        c["rules"].append({
            "id": "DT-CONFLICT",
            "requirement_refs": ["REQ-01"],
            "when": {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
            "expected": {"status": "DEFINED", "value": "reject_raw"},
            "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:msg-1"]},
            "decision": {"status": "CONFIRMED", "authority": "product_owner"},
            "risk": "HIGH",
            "priority": 0,
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/StepsTests.swift::testConflict"]},
        })
        c["verification_plan"][0]["targets"].append("DT-CONFLICT")
        proc = self.check_contract(c, name="ac03_conflict.json")
        self.assertEqual(proc.returncode, 1)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["gates"]["G2"], "FAIL")
        self.assertEqual(len(rep["g2_findings"]["rule_conflicts"]), 1)
        self.assertEqual(rep["g2_findings"]["rule_conflicts"][0]["rule_ids"], ["DT-01", "DT-CONFLICT"])
        self.assertEqual(
            rep["g2_findings"]["rule_conflicts"][0]["counterexample"],
            {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
        )

        # Explicit higher priority resolves conflict cleanly
        c["rules"][-1]["priority"] = 10
        ok_proc = self.check_contract(c, name="ac03_resolved.json")
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr or ok_proc.stdout)

        # Same priority + same expected + exclusive mode + distinct effects -> still conflicts
        c_eff = make_base_contract()
        c_eff["rules"][0]["effects"] = ["emit_metric"]
        c_eff["rules"].append({
            **copy.deepcopy(c_eff["rules"][0]),
            "id": "DT-EFF",
            "when": {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
            "effects": ["emit_warning"],
        })
        c_eff["verification_plan"][0]["targets"].append("DT-EFF")
        self.assertEqual(self.check_contract(c_eff, name="ac03_eff.json").returncode, 1)

        # merge_effects allows merging distinct effects when expected agrees
        c_eff["rules"][0]["combine_mode"] = "merge_effects"
        c_eff["rules"][-1]["combine_mode"] = "merge_effects"
        self.assertEqual(self.check_contract(c_eff, name="ac03_merge.json").returncode, 0)

    def test_ac04_ac05_unbacked_assumption_and_test_pass_laundering_blocked(self):
        # AC-04: High-risk ASSUMPTION or UNKNOWN expected -> G1 fails -> targeted_grill_me
        c = make_base_contract()
        c["rules"][1]["expected"] = {"status": "UNKNOWN", "value": None}
        c["rules"][1]["evidence"] = {"type": "NONE", "refs": []}
        c["rules"][1]["decision"] = {
            "status": "UNRESOLVED",
            "authority": "product_owner",
            "reason": "Missing spec for aggregate-only with recordsOnly=true",
        }
        proc = self.check_contract(c, name="ac04.json")
        self.assertEqual(proc.returncode, 1)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["gates"]["G1"], "FAIL")
        self.assertEqual(rep["recommended_action"], "targeted_grill_me")
        self.assertGreaterEqual(len(rep["grill_me_questions"]), 1)

        # AC-05: Passing verification NEVER converts ASSUMPTION/UNRESOLVED into CONFIRMED
        c5 = make_base_contract()
        c5["rules"][1]["evidence"] = {"type": "ASSUMPTION", "refs": []}
        c5["rules"][1]["decision"] = {"status": "CONFIRMED", "authority": "product_owner"}
        c5["rules"][1]["verification"] = {
            "status": "PASS",
            "test_refs": ["Tests/StepsTests.swift::testAgg"],
        }
        proc5 = self.check_contract(c5, name="ac05.json")
        self.assertEqual(proc5.returncode, 1)
        rep5 = json.loads(proc5.stdout)
        self.assertEqual(rep5["gates"]["G1"], "FAIL")
        self.assertIn("DT-02", rep5["verification_pass_without_authority"])
        self.assertEqual(rep5["metrics"]["verification_counts"]["PASS"], 1)

    def test_ac06_existing_behavior_vs_user_decision_conflict(self):
        # Unresolved conflict or unauthorized HIGH-risk EXISTING_BEHAVIOR fails G1
        c = make_base_contract()
        c["rules"][1]["evidence"] = {"type": "EXISTING_BEHAVIOR", "refs": ["src/Legacy.swift#L42"]}
        c["rules"][1]["decision"] = {"status": "CONFIRMED", "authority": "product_owner"}
        proc_unauth = self.check_contract(c, name="ac06_unauth.json")
        self.assertEqual(proc_unauth.returncode, 1)
        self.assertEqual(json.loads(proc_unauth.stdout)["gates"]["G1"], "FAIL")

        c["conflicts"] = [{
            "id": "CONF-01",
            "status": "OPEN",
            "sources": ["src/Legacy.swift#L42", "user_prompt:msg-5"],
            "rule_ids": ["DT-02"],
            "description": "Legacy returns null while user requested fallback_aggregate.",
            "risk": "HIGH",
        }]
        proc_open = self.check_contract(c, name="ac06_open.json")
        self.assertEqual(proc_open.returncode, 1)
        rep_open = json.loads(proc_open.stdout)
        self.assertEqual(rep_open["gates"]["G1"], "FAIL")
        self.assertEqual(rep_open["recommended_action"], "targeted_grill_me")

        # Resolved in favor of user: legacy rule REJECTED, new USER_EXPLICIT rule active
        c["conflicts"][0].update({
            "status": "RESOLVED",
            "chosen_authority": "user",
            "resolution": "Adopt latest explicit user decision over legacy behavior.",
            "resolution_evidence_refs": ["user_prompt:msg-6"],
        })
        c["rules"][1]["decision"]["status"] = "REJECTED"
        c["rules"].append({
            "id": "DT-02-USER",
            "requirement_refs": ["REQ-01"],
            "when": {"year": [2025, 2026], "recordsOnly": True, "dataSource": "aggregate-only"},
            "expected": {"status": "DEFINED", "value": "fallback_aggregate"},
            "evidence": {"type": "USER_EXPLICIT", "refs": ["user_prompt:msg-6"]},
            "decision": {"status": "CONFIRMED", "authority": "user", "conflict_refs": ["CONF-01"]},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/StepsTests.swift::testAggUser"]},
        })
        c["verification_plan"][0]["targets"] = ["DT-01", "DT-02-USER", "DT-03"]
        ok_proc = self.check_contract(c, name="ac06_resolved.json")
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr or ok_proc.stdout)

    def test_ac08_diff_detects_frozen_mutation_and_reverification_scope(self):
        c1 = make_base_contract()
        c1["frozen"] = True
        p1 = self.write_json("v1.json", c1)

        # Mutate rule expected WITHOUT bumping contract_version -> frozen_version_violation (exit 1)
        c1_mut = copy.deepcopy(c1)
        c1_mut["rules"][1]["expected"]["value"] = "exclude_aggregate"
        p1_mut = self.write_json("v1_mut.json", c1_mut)
        mut_proc = self.run_cli("diff", "--old", str(p1), "--new", str(p1_mut))
        self.assertEqual(mut_proc.returncode, 1)
        mut_rep = json.loads(mut_proc.stdout)
        self.assertTrue(mut_rep["frozen_version_violation"])
        self.assertEqual(mut_rep["reverification_scope"], "targeted")
        self.assertEqual(mut_rep["affected_rule_ids"], ["DT-02"])

        # Bump contract_version properly -> exit 0 with targeted invalidation
        c2 = copy.deepcopy(c1_mut)
        c2["contract_version"] = "v2"
        p2 = self.write_json("v2.json", c2)
        v2_proc = self.run_cli("diff", "--old", str(p1), "--new", str(p2))
        self.assertEqual(v2_proc.returncode, 0, v2_proc.stderr)
        v2_rep = json.loads(v2_proc.stdout)
        self.assertFalse(v2_rep["frozen_version_violation"])
        self.assertEqual(v2_rep["reverification_scope"], "targeted")
        self.assertIn("Tests/StepsTests.swift::testAgg", v2_rep["invalidated_test_refs"])

        # Adding a new decision axis triggers full reverification scope
        c3 = make_base_contract()
        c3["contract_version"] = "v3"
        c3["axes"].append({"id": "tzMatched", "values": [True, False]})
        for r in c3["rules"]:
            r["when"]["tzMatched"] = "*"
        p3 = self.write_json("v3.json", c3)
        v3_proc = self.run_cli("diff", "--old", str(p1), "--new", str(p3))
        self.assertEqual(v3_proc.returncode, 0, v3_proc.stderr)
        v3_rep = json.loads(v3_proc.stdout)
        self.assertEqual(v3_rep["axes_added"], ["tzMatched"])
        self.assertEqual(v3_rep["reverification_scope"], "full")

    def test_ac10_bounds_and_timeout_return_unknown_not_pass(self):
        c = make_base_contract()
        over = self.check_contract(c, "--max-combinations", "4", name="over_max.json")
        self.assertEqual(over.returncode, 1)
        over_rep = json.loads(over.stdout)
        self.assertEqual(over_rep["overall_status"], "UNKNOWN")
        self.assertEqual(over_rep["gates"]["G2"], "UNKNOWN")
        self.assertEqual(over_rep["g2_findings"]["indeterminate_reason"], "domain_exceeds_max_combinations")

        timed_out = self.check_contract(c, "--timeout-seconds", "0", name="timeout.json")
        self.assertEqual(timed_out.returncode, 1)
        to_rep = json.loads(timed_out.stdout)
        self.assertEqual(to_rep["overall_status"], "UNKNOWN")
        self.assertEqual(to_rep["gates"]["G2"], "UNKNOWN")
        self.assertEqual(to_rep["g2_findings"]["indeterminate_reason"], "verification_timeout")

    def test_ac11_ac12_low_risk_delegation_and_lightweight_applicability(self):
        # AC-11: LOW-risk DELEGATED rule with recorded authorization_ref passes without Grill-me;
        # missing authorization_ref or HIGH-risk DELEGATED fails G1
        c = make_base_contract()
        c["applicability"] = {
            "mode": "lightweight",
            "high_risk": False,
            "reason": "Low-risk presentation formatting choice delegated by user.",
        }
        c["rules"][2]["risk"] = "LOW"
        c["rules"][2]["decision"] = {
            "status": "DELEGATED",
            "authority": "agent_delegated",
            "delegation_scope": "Presentation formatting defaults",
            "reason": "User authorized agent to choose reversible formatting fallback.",
            "authorization_ref": "user_prompt:delegation-1",
        }
        ok_proc = self.check_contract(c, name="ac11_low.json")
        self.assertEqual(ok_proc.returncode, 0, ok_proc.stderr or ok_proc.stdout)
        ok_rep = json.loads(ok_proc.stdout)
        self.assertEqual(ok_rep["grill_me_questions"], [])
        self.assertEqual(ok_rep["applicability"]["mode"], "lightweight")

        c_missing_grant = copy.deepcopy(c)
        del c_missing_grant["rules"][2]["decision"]["authorization_ref"]
        grant_proc = self.check_contract(c_missing_grant, name="ac11_no_grant.json")
        self.assertEqual(grant_proc.returncode, 1)
        grant_rep = json.loads(grant_proc.stdout)
        self.assertEqual(grant_rep["gates"]["G1"], "FAIL")
        self.assertGreaterEqual(len(grant_rep["grill_me_questions"]), 1)

        c_bad = copy.deepcopy(c)
        c_bad["rules"][2]["risk"] = "HIGH"
        bad_proc = self.check_contract(c_bad, name="ac11_high_bad.json")
        self.assertEqual(bad_proc.returncode, 1)
        self.assertEqual(json.loads(bad_proc.stdout)["gates"]["G1"], "FAIL")

        # P2-3: CONFIRMED signed by agent_delegated emits actionable Grill-me question
        c_bad_auth = make_base_contract()
        c_bad_auth["rules"][0]["decision"] = {"status": "CONFIRMED", "authority": "agent_delegated"}
        bad_auth_proc = self.check_contract(c_bad_auth, name="bad_conf_auth.json")
        self.assertEqual(bad_auth_proc.returncode, 1)
        bad_auth_rep = json.loads(bad_auth_proc.stdout)
        self.assertEqual(bad_auth_rep["gates"]["G1"], "FAIL")
        self.assertTrue(
            any(q["issue_type"] == "invalid_confirmation_authority" for q in bad_auth_rep["grill_me_questions"])
        )

        # AC-12 cross-check: standard risk metadata routes to standard profile
        meta = self.write_json("std_risk.json", {
            "access_or_privacy": False,
            "stored_data_or_compatibility": False,
            "async_state_or_retry": False,
            "public_contract_or_external_effect": False,
            "material_review_conflict": False,
            "high_dimensional_decision_logic": False,
            "confirmed_rework_rounds": 0,
        })
        risk_proc = subprocess.run(
            [sys.executable, "-B", str(RISK_SCRIPT), "--stage", "plan", "--metadata", str(meta)],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(risk_proc.returncode, 0, risk_proc.stderr)
        self.assertEqual(json.loads(risk_proc.stdout)["profile"], "standard")

    def test_bool_int_null_unknown_and_schema_edges(self):
        # bool vs int must NOT conflate True/1 or False/0, and DEFINED null != UNKNOWN
        c = {
            "contract_id": "typed-scalars",
            "contract_version": "v1",
            "frozen": True,
            "requirements": [{"id": "R1", "source": "spec:1", "text": "Typed scalar distinction"}],
            "axes": [
                {"id": "flag", "values": [True, False, 1, 0]},
                {"id": "mode", "values": ["*"]},  # literal '*'
            ],
            "rules": [
                {
                    "id": "R-BOOL",
                    "requirement_refs": ["R1"],
                    "when": {"flag": [True, False], "mode": "*"},
                    "expected": {"status": "DEFINED", "value": None},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "LOW",
                    "verification": {"status": "NOT_RUN", "test_refs": []},
                },
                {
                    "id": "R-INT",
                    "requirement_refs": ["R1"],
                    "when": {"flag": [0, 1], "mode": "*"},
                    "expected": {"status": "DEFINED", "value": 1.5},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "LOW",
                    "verification": {"status": "NOT_RUN", "test_refs": []},
                },
            ],
        }
        proc = self.check_contract(c, "--require-frozen", name="typed.json")
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["metrics"]["legal_domain_size"], 4)

        # Invariant violation + dead rule + missing G4 verification plan + render-md
        c_inv = make_base_contract()
        c_inv["invariants"] = [{
            "id": "INV-1",
            "requirement_refs": ["REQ-01"],
            "description": "recordsOnly=true must never merge_all",
            "scope": {"recordsOnly": True},
            "assert_expected": {"op": "not_equals", "value": "merge_all"},
            "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": []},
        }]
        c_inv["rules"][0]["expected"]["value"] = "merge_all"
        inv_proc = self.check_contract(c_inv, name="inv_viol.json")
        self.assertEqual(inv_proc.returncode, 1)
        inv_rep = json.loads(inv_proc.stdout)
        self.assertEqual(inv_rep["gates"]["G2"], "FAIL")
        self.assertEqual(inv_rep["g2_findings"]["invariant_violations"][0]["invariant_id"], "INV-1")
        self.assertIn("INV-1", inv_rep["g4_findings"]["missing_verification_targets"])

        # Shadowed / dead rule fails G2, and 0-legal-domain exclusions fail G2
        c_dead = make_base_contract()
        c_dead["rules"].append({
            **copy.deepcopy(c_dead["rules"][0]),
            "id": "DT-SHADOWED",
            "priority": -5,
        })
        dead_proc = self.check_contract(c_dead, name="dead.json")
        self.assertEqual(dead_proc.returncode, 1)
        self.assertEqual(json.loads(dead_proc.stdout)["g2_findings"]["dead_or_shadowed_rules"][0]["rule_id"], "DT-SHADOWED")

        c_empty = make_base_contract()
        c_empty["exclusions"] = [{
            "id": "EX-ALL",
            "when": {"year": "*"},
            "reason": "over-broad exclusion masks all cases",
            "evidence_refs": ["doc:1"],
        }]
        empty_proc = self.check_contract(c_empty, name="empty_legal.json")
        self.assertEqual(empty_proc.returncode, 1)
        self.assertTrue(json.loads(empty_proc.stdout)["g2_findings"]["empty_legal_domain"])

        # render-md from canonical JSON
        md_path = self.write_json("render.json", make_base_contract())
        md_proc = self.run_cli("render-md", "--contract", str(md_path))
        self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
        self.assertIn("# Decision Contract: annual-recap-steps", md_proc.stdout)
        self.assertIn("## Decision Table", md_proc.stdout)
        self.assertIn("`DT-01`", md_proc.stdout)

        # Malformed contracts -> exit 2 with empty stdout
        bad_empty_excl = make_base_contract()
        bad_empty_excl["exclusions"] = [{"id": "E1", "when": {"year": 2025}, "reason": "bad", "evidence_refs": []}]
        bad_missing_axis = make_base_contract()
        del bad_missing_axis["rules"][0]["when"]["dataSource"]
        for bad in (
            '{"contract_id": "a", "contract_id": "b"}',
            bad_empty_excl,
            bad_missing_axis,
        ):
            with self.subTest(bad=bad):
                bad_proc = self.check_contract(bad, name="bad.json")
                self.assertEqual(bad_proc.returncode, 2)
                self.assertEqual(bad_proc.stdout, "")

    def test_synthetic_replay_joyday_a1_and_roster_editor(self):
        """Synthetic replay fixtures derived strictly from documented repo cases:
        1) docs/iterations/orca-redblue/v2-orthogonal-invariant-convergence.md (A1-001/A1-002/A1-003/2025-2026 symmetry)
        2) docs/iterations/orca-redblue/review-evidence.md (Roster Editor manual vs preload orderings)
        """
        joyday_base = {
            "contract_id": "synthetic-replay-joyday-a1-workout-coverage",
            "contract_version": "v1",
            "frozen": True,
            "requirements": [
                {
                    "id": "REQ-A1",
                    "source": "docs/iterations/orca-redblue/v2-orthogonal-invariant-convergence.md#L18-L22,L124-L160",
                    "authority": "approved_spec",
                    "text": "Synthetic replay of documented A1 workout coverage & 2025/2026 symmetry rules.",
                }
            ],
            "axes": [
                {"id": "year", "values": [2025, 2026]},
                {"id": "readStatus", "values": ["read", "limited"]},
                {"id": "proofMode", "values": ["sameTransaction_full", "recordsOnly_separateReads"]},
                {"id": "has2025RetainedHealth", "values": [True, False]},
            ],
            "exclusions": [],
            "rules": [
                {
                    "id": "A1-R1",
                    "requirement_refs": ["REQ-A1"],
                    "when": {
                        "year": [2025, 2026],
                        "readStatus": "limited",
                        "proofMode": "*",
                        "has2025RetainedHealth": "*",
                    },
                    "expected": {"status": "DEFINED", "value": "incomplete_limited_with_unproven_if_history"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["v2-orthogonal-invariant-convergence.md#L18"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["ReplayA1Tests::testLimited"]},
                },
                {
                    "id": "A1-R2",
                    "requirement_refs": ["REQ-A1"],
                    "when": {
                        "year": [2025, 2026],
                        "readStatus": "read",
                        "proofMode": "sameTransaction_full",
                        "has2025RetainedHealth": "*",
                    },
                    "expected": {"status": "DEFINED", "value": "complete"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["v2-orthogonal-invariant-convergence.md#L139"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["ReplayA1Tests::testFull"]},
                },
                {
                    "id": "A1-R3-MISSING-RECORDS-ONLY-2025",
                    "requirement_refs": ["REQ-A1"],
                    "when": {
                        "year": 2026,
                        "readStatus": "read",
                        "proofMode": "recordsOnly_separateReads",
                        "has2025RetainedHealth": False,
                    },
                    "expected": {"status": "DEFINED", "value": "incomplete_no_unproven"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["v2-orthogonal-invariant-convergence.md#L22"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["ReplayA1Tests::testRecordsOnlyEmpty"]},
                },
            ],
            "metamorphic_relations": [
                {
                    "id": "MR-2025-2026-SYMMETRY",
                    "requirement_refs": ["REQ-A1"],
                    "description": "2025 and 2026 must follow symmetric proof/status semantics.",
                    "transform": {"axis": "year", "from": 2025, "to": 2026},
                    "relation": "equal_expected",
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["v2-orthogonal-invariant-convergence.md#L160"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["ReplayA1Tests::testSymmetry"]},
                }
            ],
            "verification_plan": [
                {
                    "id": "VP-A1",
                    "targets": ["A1-R1", "A1-R2", "A1-R3-MISSING-RECORDS-ONLY-2025", "MR-2025-2026-SYMMETRY"],
                    "mode": "automated",
                    "test_refs": ["ReplayA1Tests"],
                }
            ],
        }
        # Buggy replay 1: catches missing 2025 recordsOnly at G2 before implementation
        buggy_proc = self.check_contract(joyday_base, "--require-frozen", name="joyday_buggy.json")
        self.assertEqual(buggy_proc.returncode, 1)
        buggy_rep = json.loads(buggy_proc.stdout)
        self.assertEqual(buggy_rep["gates"]["G2"], "FAIL")
        self.assertGreater(buggy_rep["g2_findings"]["uncovered_count"], 0)

        # Buggy replay 2 (P1-10): A1-003 retained 2025 Health workout mistakenly returns incomplete_no_unproven
        joyday_i4 = copy.deepcopy(joyday_base)
        joyday_i4["invariants"] = [{
            "id": "INV-I4-RETAINED-HISTORY",
            "requirement_refs": ["REQ-A1"],
            "description": "recordsOnly with retained 2025 Health history must report unproven coverage.",
            "scope": {"readStatus": "read", "proofMode": "recordsOnly_separateReads", "has2025RetainedHealth": True},
            "assert_expected": {"op": "equals", "value": "incomplete_unproven_coverage"},
            "evidence": {"type": "APPROVED_SPEC", "refs": ["v2-orthogonal-invariant-convergence.md#L161"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["ReplayA1Tests::testI4"]},
        }]
        joyday_i4["verification_plan"][0]["targets"].append("INV-I4-RETAINED-HISTORY")

        buggy_r3 = copy.deepcopy(joyday_i4)
        buggy_r3["rules"][2]["when"] = {
            "year": [2025, 2026],
            "readStatus": "read",
            "proofMode": "recordsOnly_separateReads",
            "has2025RetainedHealth": "*",
        }
        r3_proc = self.check_contract(buggy_r3, "--require-frozen", name="joyday_r3_bug.json")
        self.assertEqual(r3_proc.returncode, 1)
        r3_rep = json.loads(r3_proc.stdout)
        self.assertEqual(r3_rep["gates"]["G2"], "FAIL")
        self.assertEqual(
            r3_rep["g2_findings"]["invariant_violations"][0]["invariant_id"],
            "INV-I4-RETAINED-HISTORY",
        )

        # Buggy replay 3: Asymmetric 2025 vs 2026 recordsOnly output triggers MR-2025-2026-SYMMETRY at G2
        asym = copy.deepcopy(joyday_i4)
        asym["rules"][2]["when"] = {
            "year": [2025, 2026],
            "readStatus": "read",
            "proofMode": "recordsOnly_separateReads",
            "has2025RetainedHealth": False,
        }
        asym["rules"].extend([
            {
                **copy.deepcopy(asym["rules"][2]),
                "id": "A1-R4-RETAINED-2026",
                "when": {
                    "year": 2026,
                    "readStatus": "read",
                    "proofMode": "recordsOnly_separateReads",
                    "has2025RetainedHealth": True,
                },
                "expected": {"status": "DEFINED", "value": "incomplete_unproven_coverage"},
            },
            {
                **copy.deepcopy(asym["rules"][2]),
                "id": "A1-R5-ASYM-2025",
                "when": {
                    "year": 2025,
                    "readStatus": "read",
                    "proofMode": "recordsOnly_separateReads",
                    "has2025RetainedHealth": True,
                },
                "expected": {"status": "DEFINED", "value": "complete"},  # violates symmetry & I4
            },
        ])
        asym["verification_plan"][0]["targets"].extend(["A1-R4-RETAINED-2026", "A1-R5-ASYM-2025"])
        asym_proc = self.check_contract(asym, "--require-frozen", name="joyday_asym.json")
        self.assertEqual(asym_proc.returncode, 1)
        asym_rep = json.loads(asym_proc.stdout)
        self.assertEqual(asym_rep["gates"]["G2"], "FAIL")
        self.assertGreater(len(asym_rep["g2_findings"]["metamorphic_violations"]), 0)

        # Fixed A1 replay distinguishes both historical states symmetrically & passes G0/G1/G2/G4
        fixed = copy.deepcopy(asym)
        fixed["rules"][-1]["expected"]["value"] = "incomplete_unproven_coverage"
        fixed_proc = self.check_contract(fixed, "--require-frozen", name="joyday_fixed.json")
        self.assertEqual(fixed_proc.returncode, 0, fixed_proc.stderr or fixed_proc.stdout)

        # Roster Editor synthetic replay (docs/iterations/orca-redblue/review-evidence.md#L7-L35)
        roster_missing_preload_first = {
            "contract_id": "synthetic-replay-roster-editor",
            "contract_version": "v1",
            "frozen": True,
            "requirements": [
                {
                    "id": "REQ-ROSTER",
                    "source": "docs/iterations/orca-redblue/review-evidence.md#L7-L35",
                    "authority": "approved_spec",
                    "text": "Both manual-first and preload-first completion orders must end waiting with valid roster.",
                }
            ],
            "axes": [
                {"id": "completionOrder", "values": ["manual_first", "preload_first"]},
                {"id": "archiveState", "values": ["active", "explicitly_archived"]},
            ],
            "rules": [
                {
                    "id": "ROS-1",
                    "requirement_refs": ["REQ-ROSTER"],
                    "when": {"completionOrder": "manual_first", "archiveState": "active"},
                    "expected": {"status": "DEFINED", "value": "reply_roster_end_waiting"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["review-evidence.md#L33"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["RosterTests::testManualFirst"]},
                },
                {
                    "id": "ROS-2",
                    "requirement_refs": ["REQ-ROSTER"],
                    "when": {"completionOrder": "*", "archiveState": "explicitly_archived"},
                    "expected": {"status": "DEFINED", "value": "keep_archived"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["review-evidence.md#L7"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["RosterTests::testArchived"]},
                },
            ],
            "verification_plan": [
                {"id": "VP-ROS", "targets": ["ROS-1", "ROS-2"], "mode": "automated", "test_refs": ["RosterTests"]}
            ],
        }
        ros_bad = self.check_contract(roster_missing_preload_first, "--require-frozen", name="roster_bad.json")
        self.assertEqual(ros_bad.returncode, 1)
        ros_rep = json.loads(ros_bad.stdout)
        self.assertEqual(
            ros_rep["g2_findings"]["uncovered_combinations"],
            [{"completionOrder": "preload_first", "archiveState": "active"}],
        )

        roster_fixed = copy.deepcopy(roster_missing_preload_first)
        roster_fixed["rules"][0]["when"]["completionOrder"] = ["manual_first", "preload_first"]
        ros_ok = self.check_contract(roster_fixed, "--require-frozen", name="roster_ok.json")
        self.assertEqual(ros_ok.returncode, 0, ros_ok.stderr or ros_ok.stdout)

    def test_astra_p1_p2_regressions_g4_verif_diff_timeout_merge_decimal(self):
        # P1-1: G4 cannot PASS when frozen=true and prerequisite G1 fails
        c_g4 = make_base_contract()
        c_g4["frozen"] = True
        c_g4["rules"][1]["expected"] = {"status": "UNKNOWN", "value": None}
        c_g4["rules"][1]["evidence"] = {"type": "NONE", "refs": []}
        c_g4["rules"][1]["decision"] = {"status": "UNRESOLVED", "authority": "product_owner"}
        g4_rep = json.loads(self.check_contract(c_g4, name="g4_unmet.json").stdout)
        self.assertEqual(g4_rep["gates"]["G1"], "FAIL")
        self.assertEqual(g4_rep["gates"]["G4"], "FAIL")
        self.assertIn("prerequisite_gates_unmet", g4_rep["g4_findings"]["freeze_errors"])

        # P1-3: Active verification FAIL or UNKNOWN blocks overall PASS
        c_fail = make_base_contract()
        c_fail["frozen"] = True
        c_fail["rules"][0]["verification"]["status"] = "FAIL"
        fail_proc = self.check_contract(c_fail, "--require-frozen", name="verif_fail.json")
        self.assertEqual(fail_proc.returncode, 1)
        fail_rep = json.loads(fail_proc.stdout)
        self.assertEqual(fail_rep["overall_status"], "FAIL")
        self.assertEqual(fail_rep["recommended_action"], "rework_implementation")
        self.assertEqual(fail_rep["verification_findings"]["failed_targets"], ["DT-01"])

        c_unk = make_base_contract()
        c_unk["frozen"] = True
        c_unk["rules"][0]["verification"]["status"] = "UNKNOWN"
        unk_proc = self.check_contract(c_unk, "--require-frozen", name="verif_unk.json")
        self.assertEqual(unk_proc.returncode, 1)
        unk_rep = json.loads(unk_proc.stdout)
        self.assertEqual(unk_rep["overall_status"], "UNKNOWN")
        self.assertEqual(unk_rep["verification_findings"]["unknown_targets"], ["DT-01"])

        # P1-5: diff on contract with formal invariants ('not_equals', 'in') and MRs against itself -> exit 0, 'none'
        c_formal = make_base_contract()
        c_formal["frozen"] = True
        c_formal["invariants"] = [
            {
                "id": "INV-NE",
                "requirement_refs": ["REQ-01"],
                "description": "Never forbidden",
                "assert_expected": {"op": "not_equals", "value": "forbidden"},
                "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/InvOnly.swift"]},
            },
            {
                "id": "INV-IN",
                "requirement_refs": ["REQ-01"],
                "description": "Value in allowed set",
                "assert_expected": {"op": "in", "values": ["use_raw", "fallback_aggregate", "merge_all"]},
                "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/InvIn.swift"]},
            },
        ]
        c_formal["metamorphic_relations"] = [{
            "id": "MR-YEAR",
            "requirement_refs": ["REQ-01"],
            "description": "2025->2026 symmetry",
            "transform": {"axis": "year", "from": 2025, "to": 2026},
            "relation": "equal_expected",
            "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/MR.swift"]},
        }]
        c_formal["verification_plan"][0]["targets"].extend(["INV-NE", "INV-IN", "MR-YEAR"])
        self.assertEqual(self.check_contract(c_formal, "--require-frozen", name="formal.json").returncode, 0)
        p_formal = self.scratch / "formal.json"
        self_diff = self.run_cli("diff", "--old", str(p_formal), "--new", str(p_formal))
        self.assertEqual(self_diff.returncode, 0, self_diff.stderr)
        self.assertEqual(json.loads(self_diff.stdout)["reverification_scope"], "none")

        # P1-6: diff detects OPEN conflict, verification_plan edit, priority override overlap, and full invariant tests
        c_conf = copy.deepcopy(c_formal)
        c_conf["contract_version"] = "v2"
        c_conf["conflicts"] = [{
            "id": "C-1",
            "status": "OPEN",
            "sources": ["src/A.swift", "user:1"],
            "rule_ids": ["DT-01"],
            "description": "Discrepancy on DT-01",
            "risk": "HIGH",
        }]
        p_conf = self.write_json("conf_v2.json", c_conf)
        d_conf = json.loads(self.run_cli("diff", "--old", str(p_formal), "--new", str(p_conf)).stdout)
        self.assertTrue(d_conf["conflicts_changed"])
        self.assertEqual(d_conf["reverification_scope"], "targeted")
        self.assertIn("DT-01", d_conf["affected_rule_ids"])
        self.assertIn("Tests/StepsTests.swift::testRaw", d_conf["invalidated_test_refs"])

        c_vp = copy.deepcopy(c_formal)
        c_vp["contract_version"] = "v2"
        c_vp["verification_plan"][0]["test_refs"] = ["Tests/NewStepsTests.swift"]
        p_vp = self.write_json("vp_v2.json", c_vp)
        d_vp = json.loads(self.run_cli("diff", "--old", str(p_formal), "--new", str(p_vp)).stdout)
        self.assertTrue(d_vp["verification_plan_changed"])
        self.assertEqual(d_vp["reverification_scope"], "targeted")
        self.assertIn("Tests/StepsTests.swift", d_vp["invalidated_test_refs"])
        self.assertIn("Tests/NewStepsTests.swift", d_vp["invalidated_test_refs"])

        c_ovr = copy.deepcopy(c_formal)
        c_ovr["contract_version"] = "v2"
        c_ovr["rules"].append({
            **copy.deepcopy(c_ovr["rules"][0]),
            "id": "DT-EXC-2025",
            "when": {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
            "expected": {"status": "DEFINED", "value": "use_raw"},
            "priority": 10,
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/Exc.swift"]},
        })
        p_ovr = self.write_json("ovr_v2.json", c_ovr)
        d_ovr = json.loads(self.run_cli("diff", "--old", str(p_formal), "--new", str(p_ovr)).stdout)
        self.assertIn("DT-01", d_ovr["overlapping_rule_ids"])
        self.assertIn("DT-01", d_ovr["affected_rule_ids"])
        self.assertIn("Tests/StepsTests.swift::testRaw", d_ovr["invalidated_test_refs"])

        c_full = copy.deepcopy(c_formal)
        c_full["contract_version"] = "v2"
        c_full["axes"].append({"id": "extra", "values": [0, 1]})
        for r in c_full["rules"]:
            r["when"]["extra"] = "*"
        p_full = self.write_json("full_v2.json", c_full)
        d_full = json.loads(self.run_cli("diff", "--old", str(p_formal), "--new", str(p_full)).stdout)
        self.assertEqual(d_full["reverification_scope"], "full")
        self.assertIn("Tests/InvOnly.swift", d_full["invalidated_test_refs"])

        # P1-7: Non-finite timeouts rejected (exit 2); tight/expired clock returns UNKNOWN (exit 1)
        for bad_to in ("nan", "inf", "-inf", "-1"):
            bad_to_proc = self.check_contract(make_base_contract(), "--timeout-seconds", bad_to, name="bad_to.json")
            self.assertEqual(bad_to_proc.returncode, 2)
            self.assertEqual(bad_to_proc.stdout, "")

        # In-process monotonic clock expiry test across 256 combinations
        script_dir = str(SCRIPT.parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import check_decision_contract as cdc
        from unittest import mock

        c_256 = {
            "contract_id": "256-combos",
            "contract_version": "v1",
            "frozen": False,
            "requirements": [{"id": "R1", "source": "s:1", "text": "t"}],
            "axes": [{"id": "x", "values": list(range(256))}],
            "rules": [{
                "id": "R-ALL",
                "requirement_refs": ["R1"],
                "when": {"x": "*"},
                "expected": {"status": "DEFINED", "value": "ok"},
                "evidence": {"type": "APPROVED_SPEC", "refs": ["s:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "LOW",
                "verification": {"status": "NOT_RUN", "test_refs": []},
            }],
        }
        raw_256 = json.dumps(c_256).encode("utf-8")
        ticks = iter([100.0, 100.0, 100.5])  # expires before final PASS
        with mock.patch.object(cdc.time, "monotonic", side_effect=lambda: next(ticks, 100.5)):
            exit_to, rep_to = cdc.evaluate_contract(raw_256, timeout_seconds=0.01)
        self.assertEqual(exit_to, 1)
        self.assertEqual(rep_to["gates"]["G2"], "UNKNOWN")
        self.assertEqual(rep_to["g2_findings"]["indeterminate_reason"], "verification_timeout")

        # P1-8: Conflicting merge_effects fails G2; reversed merge_effects order preserves equal_expected
        c_merge_bad = make_base_contract()
        c_merge_bad["rules"][0]["effects"] = [{"display_unit": "km"}]
        c_merge_bad["rules"][0]["combine_mode"] = "merge_effects"
        c_merge_bad["rules"].append({
            **copy.deepcopy(c_merge_bad["rules"][0]),
            "id": "DT-01-MI",
            "effects": [{"display_unit": "mi"}],
            "combine_mode": "merge_effects",
        })
        c_merge_bad["verification_plan"][0]["targets"].append("DT-01-MI")
        mb_proc = self.check_contract(c_merge_bad, name="merge_bad.json")
        self.assertEqual(mb_proc.returncode, 1)
        mb_rep = json.loads(mb_proc.stdout)
        self.assertEqual(mb_rep["gates"]["G2"], "FAIL")
        self.assertEqual(mb_rep["g2_findings"]["rule_conflicts"][0]["conflict_reason"], "incompatible_merge_effects")

        c_merge_ord = make_base_contract()
        c_merge_ord["rules"] = [
            {
                **copy.deepcopy(c_merge_ord["rules"][0]),
                "id": "DT-25-A",
                "when": {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
                "effects": [{"unit": "km"}],
                "combine_mode": "merge_effects",
            },
            {
                **copy.deepcopy(c_merge_ord["rules"][0]),
                "id": "DT-25-B",
                "when": {"year": 2025, "recordsOnly": True, "dataSource": "raw"},
                "effects": [{"audit": True}],
                "combine_mode": "merge_effects",
            },
            {
                **copy.deepcopy(c_merge_ord["rules"][0]),
                "id": "DT-26-B",
                "when": {"year": 2026, "recordsOnly": True, "dataSource": "raw"},
                "effects": [{"audit": True}],
                "combine_mode": "merge_effects",
            },
            {
                **copy.deepcopy(c_merge_ord["rules"][0]),
                "id": "DT-26-A",
                "when": {"year": 2026, "recordsOnly": True, "dataSource": "raw"},
                "effects": [{"unit": "km"}],
                "combine_mode": "merge_effects",
            },
            c_merge_ord["rules"][1],
            c_merge_ord["rules"][2],
        ]
        c_merge_ord["metamorphic_relations"] = [{
            "id": "MR-EFF-SYM",
            "requirement_refs": ["REQ-01"],
            "description": "Symmetry preserved regardless of merge_effects order",
            "transform": {"axis": "year", "from": 2025, "to": 2026},
            "relation": "equal_expected",
            "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/MR.swift"]},
        }]
        c_merge_ord["verification_plan"][0]["targets"] = [r["id"] for r in c_merge_ord["rules"]] + ["MR-EFF-SYM"]
        self.assertEqual(self.check_contract(c_merge_ord, name="merge_ord.json").returncode, 0)

        # P1-9: Decimal precision (9007199254740993.0, 1e400) preserved; 1e999999999999999999 exits 2
        c_prec = make_base_contract()
        raw_prec = json.dumps(c_prec).replace('"use_raw"', "9007199254740993.0")
        prec_path = self.write_json("prec.json", raw_prec)
        prec_proc = self.run_cli("check", "--contract", str(prec_path))
        self.assertEqual(prec_proc.returncode, 0, prec_proc.stderr)
        md_prec = self.run_cli("render-md", "--contract", str(prec_path))
        self.assertEqual(md_prec.returncode, 0, md_prec.stderr)
        self.assertIn("9007199254740993.0", md_prec.stdout)

        raw_1e400 = json.dumps(make_base_contract()).replace('"use_raw"', "1e400")
        p_1e400 = self.write_json("p_1e400.json", raw_1e400)
        proc_1e400 = self.run_cli("check", "--contract", str(p_1e400))
        self.assertEqual(proc_1e400.returncode, 0, proc_1e400.stderr)

        raw_huge = json.dumps(make_base_contract()).replace('"use_raw"', "1e9999999999999999999")
        p_huge = self.write_json("p_huge.json", raw_huge)
        proc_huge = self.run_cli("check", "--contract", str(p_huge))
        self.assertEqual(proc_huge.returncode, 2)
        self.assertEqual(proc_huge.stdout, "")

        # P2-2: Zero-work invariant/MR records formal_check_counts and vacuous_checks warning
        c_vac = copy.deepcopy(c_formal)
        c_vac["exclusions"] = [{
            "id": "EX-2026",
            "when": {"year": 2026},
            "reason": "2026 excluded",
            "evidence_refs": ["doc:1"],
        }]
        c_vac["invariants"][0]["scope"] = {"year": 2026}
        vac_proc = self.check_contract(c_vac, name="vacuous.json")
        vac_rep = json.loads(vac_proc.stdout)
        self.assertEqual(vac_rep["g2_findings"]["formal_check_counts"]["invariants"]["INV-NE"], 0)
        self.assertEqual(vac_rep["g2_findings"]["formal_check_counts"]["metamorphic_relations"]["MR-YEAR"], 0)
        self.assertEqual(len(vac_rep["g2_findings"]["vacuous_checks"]), 2)

        # P2-4: RESOLVED conflict requires resolution & rule_ids; render-md includes Effects/Conflicts/VP
        c_res_bad = make_base_contract()
        c_res_bad["conflicts"] = [{
            "id": "C-BAD",
            "status": "RESOLVED",
            "sources": ["a", "b"],
            "description": "Missing resolution text and rule_ids",
            "chosen_authority": "user",
            "resolution_evidence_refs": ["user:1"],
        }]
        res_bad_rep = json.loads(self.check_contract(c_res_bad, name="res_bad.json").stdout)
        self.assertEqual(res_bad_rep["gates"]["G0"], "FAIL")

        c_md_full = make_base_contract()
        c_md_full["rules"][0]["effects"] = ["emit_metric"]
        c_md_full["conflicts"] = [{
            "id": "C-OK",
            "status": "RESOLVED",
            "sources": ["src/Old.swift", "user:1"],
            "rule_ids": ["DT-01"],
            "description": "User wins",
            "chosen_authority": "user",
            "resolution": "Use user rule",
            "resolution_evidence_refs": ["user:1"],
        }]
        md_full_path = self.write_json("md_full.json", c_md_full)
        md_full = self.run_cli("render-md", "--contract", str(md_full_path)).stdout
        self.assertIn("Effects", md_full)
        self.assertIn("## Evidence Conflicts", md_full)
        self.assertIn("## Verification Plan", md_full)

    def test_astra_round2_diff_merge_precision_and_timeout(self):
        # P1-R2-5a: Removing DT-01's only inline test_ref (when no VP covers DT-01) -> targeted + invalidated_test_refs
        c_inline_old = make_base_contract()
        c_inline_old["frozen"] = False
        c_inline_old["verification_plan"] = [
            {"id": "VP-REST", "targets": ["DT-02", "DT-03"], "mode": "automated", "test_refs": ["Tests/Rest.swift"]}
        ]
        c_inline_new = copy.deepcopy(c_inline_old)
        c_inline_new["rules"][0]["verification"]["test_refs"] = []
        self.assertEqual(self.check_contract(c_inline_old, name="inline_old.json").returncode, 0)
        self.assertEqual(self.check_contract(c_inline_new, name="inline_new.json").returncode, 1)
        d_inline = json.loads(
            self.run_cli(
                "diff",
                "--old",
                str(self.scratch / "inline_old.json"),
                "--new",
                str(self.scratch / "inline_new.json"),
            ).stdout
        )
        self.assertEqual(d_inline["reverification_scope"], "targeted")
        self.assertIn("DT-01", d_inline["affected_rule_ids"])
        self.assertIn("Tests/StepsTests.swift::testRaw", d_inline["invalidated_test_refs"])

        # P1-R2-5b & P2-R3-2a: Modifying ONLY a strictly 2026 destination rule of a 2025->2026 MR (scope year=2025) invalidates test-MR
        c_mr_old = make_base_contract()
        c_mr_old["frozen"] = True
        r25_only = copy.deepcopy(c_mr_old["rules"][2])
        r25_only["id"] = "DT-03-25"
        r25_only["when"]["year"] = 2025
        r26_only = copy.deepcopy(c_mr_old["rules"][2])
        r26_only["id"] = "DT-03-26"
        r26_only["when"]["year"] = 2026
        c_mr_old["rules"] = [c_mr_old["rules"][0], c_mr_old["rules"][1], r25_only, r26_only]
        c_mr_old["metamorphic_relations"] = [{
            "id": "MR-25-26",
            "requirement_refs": ["REQ-01"],
            "description": "2025->2026 symmetry",
            "scope": {"year": 2025},
            "transform": {"axis": "year", "from": 2025, "to": 2026},
            "relation": "equal_expected",
            "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["test-MR"]},
        }]
        c_mr_old["verification_plan"][0]["targets"] = ["DT-01", "DT-02", "DT-03-25", "DT-03-26", "MR-25-26"]
        c_mr_new = copy.deepcopy(c_mr_old)
        c_mr_new["contract_version"] = "v2"
        # Modify ONLY the strictly destination-only rule DT-03-26 (when.year == 2026)
        c_mr_new["rules"][3]["expected"]["value"] = "use_raw"
        p_mr_old = self.write_json("mr_diff_old.json", c_mr_old)
        p_mr_new = self.write_json("mr_diff_new.json", c_mr_new)
        d_mr = json.loads(self.run_cli("diff", "--old", str(p_mr_old), "--new", str(p_mr_new)).stdout)
        self.assertEqual(d_mr["reverification_scope"], "targeted")
        self.assertEqual(d_mr["rules_modified"], ["DT-03-26"])
        self.assertIn("MR-25-26", d_mr["affected_target_ids"])
        self.assertIn("test-MR", d_mr["invalidated_test_refs"])

        # P1-R2-5c: Broadening an OPEN conflict from ["DT-01"] to [] produces 'full'
        c_conf_narrow = copy.deepcopy(c_mr_old)
        c_conf_narrow["contract_version"] = "v2"
        c_conf_narrow["conflicts"] = [{
            "id": "C-BROADEN",
            "status": "OPEN",
            "sources": ["spec:1", "user:1"],
            "rule_ids": ["DT-01"],
            "description": "Scoped conflict",
            "risk": "HIGH",
        }]
        c_conf_broad = copy.deepcopy(c_conf_narrow)
        c_conf_broad["contract_version"] = "v3"
        c_conf_broad["conflicts"][0]["rule_ids"] = []
        p_cn = self.write_json("conf_narrow.json", c_conf_narrow)
        p_cb = self.write_json("conf_broad.json", c_conf_broad)
        d_broad = json.loads(self.run_cli("diff", "--old", str(p_cn), "--new", str(p_cb)).stdout)
        self.assertEqual(d_broad["reverification_scope"], "full")
        self.assertIn("test-MR", d_broad["invalidated_test_refs"])

        # P1-R2-5d: Axis metadata-only change (dependencies) -> 'full' + axes_metadata_changed
        c_ax_meta = copy.deepcopy(c_mr_old)
        c_ax_meta["contract_version"] = "v2"
        c_ax_meta["axes"][1]["dependencies"] = "year==2025 -> recordsOnly matters"
        p_ax = self.write_json("ax_meta.json", c_ax_meta)
        d_ax = json.loads(self.run_cli("diff", "--old", str(p_mr_old), "--new", str(p_ax)).stdout)
        self.assertEqual(d_ax["reverification_scope"], "full")
        self.assertEqual(d_ax["axes_metadata_changed"], ["recordsOnly"])

        # P1-R2-6: Mixed dict & string merge_effects forms conflict uniformly
        for eff_a, eff_b, should_pass in (
            ([{"display_unit": "km"}], ["display_unit=mi"], False),
            ([{"target": "display_unit", "value": "km"}], ["display_unit=mi"], False),
            ([{"target": "display_unit", "value": "km"}], [{"display_unit": "mi"}], False),
            ([{"limit": 10}], ["limit=10"], False),
            ([{"display_unit": "km"}], ["display_unit=km"], True),
            ([{"target": "display_unit", "value": "km"}], [{"display_unit": "km"}], True),
        ):
            with self.subTest(eff_a=eff_a, eff_b=eff_b, should_pass=should_pass):
                cm = make_base_contract()
                cm["rules"][0]["effects"] = eff_a
                cm["rules"][0]["combine_mode"] = "merge_effects"
                cm["rules"].append({
                    **copy.deepcopy(cm["rules"][0]),
                    "id": "DT-01-B",
                    "effects": eff_b,
                    "combine_mode": "merge_effects",
                })
                cm["verification_plan"][0]["targets"].append("DT-01-B")
                cm_proc = self.check_contract(cm, name="mix_merge.json")
                cm_rep = json.loads(cm_proc.stdout)
                if should_pass:
                    self.assertEqual(cm_rep["gates"]["G2"], "PASS")
                else:
                    self.assertEqual(cm_rep["gates"]["G2"], "FAIL")
                    self.assertEqual(
                        cm_rep["g2_findings"]["rule_conflicts"][0]["conflict_reason"],
                        "incompatible_merge_effects",
                    )

        # P1-R2-7: 1.0 vs 1.00 effects equality passes equal_expected; true vs 1 fails; unordered [A, B] vs [B, A] passes
        def make_mr_effects_raw(eff_25, eff_26):
            c_num = make_base_contract()
            c_num["rules"] = [
                {
                    **copy.deepcopy(c_num["rules"][0]),
                    "id": "DT-25",
                    "when": {"year": 2025, "recordsOnly": "*", "dataSource": "*"},
                    "expected": {"status": "DEFINED", "value": "same"},
                    "effects": eff_25,
                },
                {
                    **copy.deepcopy(c_num["rules"][0]),
                    "id": "DT-26",
                    "when": {"year": 2026, "recordsOnly": "*", "dataSource": "*"},
                    "expected": {"status": "DEFINED", "value": "same"},
                    "effects": eff_26,
                },
            ]
            c_num["metamorphic_relations"] = [{
                "id": "MR-NUM",
                "requirement_refs": ["REQ-01"],
                "description": "Typed numeric & unordered effects equality",
                "transform": {"axis": "year", "from": 2025, "to": 2026},
                "relation": "equal_expected",
                "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "HIGH",
                "verification": {"status": "NOT_RUN", "test_refs": ["Tests/MRNum.swift"]},
            }]
            c_num["verification_plan"][0]["targets"] = ["DT-25", "DT-26", "MR-NUM"]
            return c_num

        raw_eq_num = json.dumps(make_mr_effects_raw([{"limit": "__A__"}], [{"limit": "__B__"}]))
        raw_eq_num = raw_eq_num.replace('"__A__"', "1.0").replace('"__B__"', "1.00")
        p_eq_num = self.write_json("mr_eq_num.json", raw_eq_num)
        self.assertEqual(self.run_cli("check", "--contract", str(p_eq_num)).returncode, 0)

        c_unord = make_mr_effects_raw([{"a": 1}, {"b": 2}], [{"b": 2}, {"a": 1}])
        self.assertEqual(self.check_contract(c_unord, name="mr_unord.json").returncode, 0)

        c_bool_int = make_mr_effects_raw([{"flag": True}], [{"flag": 1}])
        bool_rep = json.loads(self.check_contract(c_bool_int, name="mr_bool_int.json").stdout)
        self.assertEqual(bool_rep["gates"]["G2"], "FAIL")
        self.assertEqual(bool_rep["g2_findings"]["metamorphic_violations"][0]["metamorphic_id"], "MR-NUM")

        # P1-R2-8 & P2-R3-2b: Controlled clock staying pre-deadline through enumeration & 128 invariants,
        # expiring ONLY inside final aggregation (vacuous_checks) and at final return boundary -> UNKNOWN
        script_dir = str(SCRIPT.parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import check_decision_contract as cdc
        from unittest import mock

        c_vac_to = {
            "contract_id": "agg-timeout",
            "contract_version": "v1",
            "frozen": False,
            "requirements": [{"id": "R1", "source": "s:1", "text": "t"}],
            "axes": [{"id": "x", "values": [0, 1]}],
            "exclusions": [{"id": "EX-1", "when": {"x": 1}, "reason": "excluded", "evidence_refs": ["doc:1"]}],
            "rules": [{
                "id": "R-ALL",
                "requirement_refs": ["R1"],
                "when": {"x": "*"},
                "expected": {"status": "DEFINED", "value": "ok"},
                "evidence": {"type": "APPROVED_SPEC", "refs": ["s:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "LOW",
                "verification": {"status": "NOT_RUN", "test_refs": []},
            }],
            "invariants": [
                {
                    "id": f"INV-{i}",
                    "requirement_refs": ["R1"],
                    "description": f"Scoped to excluded value {i}",
                    "scope": {"x": 1},
                    "assert_expected": {"op": "equals", "value": "ok"},
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["s:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "LOW",
                    "verification": {"status": "NOT_RUN", "test_refs": []},
                }
                for i in range(128)
            ],
        }
        raw_vac_to = json.dumps(c_vac_to).encode("utf-8")
        # 1: deadline init; 2: enum idx=0; 3..10: inv_idx 0..112 (8 calls); 11: dead_rules[0];
        # 12: dead_exclusions[0]; 13: vacuous_checks[0]; 14+: expires mid vacuous_checks aggregation!
        pre_agg_ticks = [100.0 + i * 0.0001 for i in range(13)]
        agg_iter = iter(pre_agg_ticks)
        with mock.patch.object(cdc.time, "monotonic", side_effect=lambda: next(agg_iter, 100.025)):
            exit_agg, rep_agg = cdc.evaluate_contract(raw_vac_to, timeout_seconds=0.01)
        self.assertEqual(exit_agg, 1)
        self.assertEqual(rep_agg["gates"]["G2"], "UNKNOWN")
        self.assertEqual(rep_agg["g2_findings"]["indeterminate_reason"], "verification_timeout")

        # Sub-case 2: Expire strictly at the final return guard after all aggregation loops succeed
        c_ret_to = {
            "contract_id": "final-guard-timeout",
            "contract_version": "v1",
            "frozen": False,
            "requirements": [{"id": "R1", "source": "s:1", "text": "t"}],
            "axes": [{"id": "x", "values": [0]}],
            "rules": [{
                "id": "R-ALL",
                "requirement_refs": ["R1"],
                "when": {"x": "*"},
                "expected": {"status": "DEFINED", "value": "ok"},
                "evidence": {"type": "APPROVED_SPEC", "refs": ["s:1"]},
                "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                "risk": "LOW",
                "verification": {"status": "NOT_RUN", "test_refs": []},
            }],
        }
        raw_ret_to = json.dumps(c_ret_to).encode("utf-8")
        # Calls: 1 deadline, 2 enum idx=0, 3 dead_rules idx=0, 4 final return check
        final_ticks = iter([100.0, 100.001, 100.002])
        with mock.patch.object(cdc.time, "monotonic", side_effect=lambda: next(final_ticks, 100.025)):
            exit_fin, rep_fin = cdc.evaluate_contract(raw_ret_to, timeout_seconds=0.01)
        self.assertEqual(exit_fin, 1)
        self.assertEqual(rep_fin["gates"]["G2"], "UNKNOWN")
        self.assertEqual(rep_fin["g2_findings"]["indeterminate_reason"], "verification_timeout")

    def test_astra_round3_planned_targets_bidirectional_conflicts_and_effects(self):
        # P1-R3-3: Explicitly planned LOW-risk rule (VP-01 target) & rule with inline test_refs appear in required_targets,
        # whereas unplanned LOW rule with empty test_refs does not
        c_low = make_base_contract()
        c_low["rules"][0]["risk"] = "LOW"
        c_low["rules"][0]["verification"]["test_refs"] = []
        c_low["rules"].append({
            **copy.deepcopy(c_low["rules"][0]),
            "id": "DT-LOW-UNPLANNED",
            "risk": "LOW",
            "priority": -1,
            "verification": {"status": "NOT_RUN", "test_refs": []},
        })
        c_low["rules"].append({
            **copy.deepcopy(c_low["rules"][0]),
            "id": "DT-LOW-INLINE",
            "risk": "LOW",
            "priority": -2,
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/Inline.swift"]},
        })
        # DT-LOW-UNPLANNED and DT-LOW-INLINE would be shadowed unless priority matches or disjoint; give separate axis val
        c_low["axes"][2]["values"].extend(["low1", "low2"])
        c_low["rules"][-2]["when"] = {"year": "*", "recordsOnly": "*", "dataSource": "low1"}
        c_low["rules"][-1]["when"] = {"year": "*", "recordsOnly": "*", "dataSource": "low2"}
        c_low["verification_plan"] = [{"id": "VP-01", "targets": ["DT-01"], "mode": "automated", "test_refs": ["Tests/VP.swift"]}]
        low_rep = json.loads(self.check_contract(c_low, name="low_req.json").stdout)
        req_targets = low_rep["verification_findings"]["required_targets"]
        self.assertIn("DT-01", req_targets)
        self.assertIn("DT-02", req_targets)
        self.assertIn("DT-03", req_targets)
        self.assertIn("DT-LOW-INLINE", req_targets)
        self.assertNotIn("DT-LOW-UNPLANNED", req_targets)

        # P1-R3-4: Bidirectional conflict links (conflict.rule_ids AND decision.conflict_refs) in authorization & diff invalidation
        script_dir = str(SCRIPT.parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import check_decision_contract as cdc

        c_bidir_open = {
            "contract_id": "bidir-conflict",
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
                    "verification": {"status": "PASS", "test_refs": ["test2025"]},
                },
                {
                    "id": "R2026",
                    "requirement_refs": ["REQ-1"],
                    "when": {"year": 2026},
                    "expected": {"status": "DEFINED", "value": "v1"},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["user:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user", "conflict_refs": ["C"]},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["test2026"]},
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
                    "verification": {"status": "PASS", "test_refs": ["test-INV26"]},
                }
            ],
            "conflicts": [
                {
                    "id": "C",
                    "status": "OPEN",
                    "sources": ["user:1", "legacy:1"],
                    "rule_ids": ["R2025"],
                    "description": "Conflict affecting both 2025 and linked 2026 targets",
                    "risk": "HIGH",
                }
            ],
            "verification_plan": [
                {"id": "VP-1", "targets": ["R2025", "R2026", "INV26"], "mode": "automated", "test_refs": ["suite"]}
            ],
        }
        parsed_open = cdc.parse_and_validate_contract(json.dumps(c_bidir_open).encode("utf-8"))
        self.assertEqual(cdc.authorized_target_ids(parsed_open), set())
        g1_open_rep = json.loads(self.check_contract(c_bidir_open, name="bidir_open.json").stdout)
        self.assertEqual(sorted(g1_open_rep["grill_me_questions"][0]["rule_ids"]), ["INV26", "R2025", "R2026"])
        self.assertEqual(sorted(g1_open_rep["verification_pass_without_authority"]), ["INV26", "R2025", "R2026"])

        # Resolving C without editing R2026/INV26 still invalidates test2025, test2026, and test-INV26
        c_bidir_resolved = copy.deepcopy(c_bidir_open)
        c_bidir_resolved["contract_version"] = "v2"
        c_bidir_resolved["conflicts"][0] = {
            "id": "C",
            "status": "RESOLVED",
            "sources": ["user:1", "legacy:1"],
            "rule_ids": ["R2025"],
            "description": "Conflict resolved",
            "chosen_authority": "user",
            "resolution": "Use v1 across 2025 and 2026",
            "resolution_evidence_refs": ["user:1"],
            "risk": "HIGH",
        }
        p_res = self.write_json("bidir_resolved.json", c_bidir_resolved)
        d_bidir = json.loads(
            self.run_cli("diff", "--old", str(self.scratch / "bidir_open.json"), "--new", str(p_res)).stdout
        )
        self.assertEqual(d_bidir["reverification_scope"], "targeted")
        self.assertIn("INV26", d_bidir["affected_target_ids"])
        self.assertIn("R2026", d_bidir["affected_target_ids"])
        for tref in ("test2025", "test2026", "test-INV26"):
            self.assertIn(tref, d_bidir["invalidated_test_refs"])

        # P1-R3-5: Unified parse_string_effect + sole/merged normalize_effects + equal_expected normalization
        # 5a: URL query with '=' after ':' parses leading ':' delimiter -> conflict with dict redirect_url
        c_url = make_base_contract()
        c_url["rules"][0]["effects"] = [{"redirect_url": "https://example.invalid/check?v=1"}]
        c_url["rules"][0]["combine_mode"] = "merge_effects"
        c_url["rules"].append({
            **copy.deepcopy(c_url["rules"][0]),
            "id": "DT-01-URL",
            "effects": ["redirect_url:https://example.invalid/check?v=2"],
            "combine_mode": "merge_effects",
        })
        c_url["verification_plan"][0]["targets"].append("DT-01-URL")
        url_rep = json.loads(self.check_contract(c_url, name="url_merge.json").stdout)
        self.assertEqual(url_rep["gates"]["G2"], "FAIL")
        self.assertEqual(url_rep["g2_findings"]["rule_conflicts"][0]["conflict_reason"], "incompatible_merge_effects")

        # 5b: Sole winner self-conflict & ambiguous empty-LHS strings fail G2 (both merge_effects and exclusive)
        for bad_mode, bad_effs in (
            ("merge_effects", ["display_unit=km", "display_unit=mi"]),
            ("exclusive", ["display_unit=km", "display_unit=mi"]),
            ("merge_effects", ["=foo"]),
            ("exclusive", [":foo"]),
        ):
            with self.subTest(bad_mode=bad_mode, bad_effs=bad_effs):
                c_sole = make_base_contract()
                c_sole["rules"][0]["combine_mode"] = bad_mode
                c_sole["rules"][0]["effects"] = bad_effs
                sole_rep = json.loads(self.check_contract(c_sole, name="sole_bad.json").stdout)
                self.assertEqual(sole_rep["gates"]["G2"], "FAIL")

        # 5c: Equivalent dict / named-target / string assignment in equal_expected MR -> G2 PASS
        for eq_25, eq_26 in (
            ([{"display_unit": "km"}], ["display_unit=km"]),
            ([{"target": "display_unit", "value": "km"}], ["display_unit: km"]),
            ([{"display_unit": "km"}], [{"target": "display_unit", "value": "km"}]),
        ):
            with self.subTest(eq_25=eq_25, eq_26=eq_26):
                c_eq = make_base_contract()
                c_eq["rules"] = [
                    {
                        **copy.deepcopy(c_eq["rules"][0]),
                        "id": "DT-25",
                        "when": {"year": 2025, "recordsOnly": "*", "dataSource": "*"},
                        "expected": {"status": "DEFINED", "value": "same"},
                        "effects": eq_25,
                    },
                    {
                        **copy.deepcopy(c_eq["rules"][0]),
                        "id": "DT-26",
                        "when": {"year": 2026, "recordsOnly": "*", "dataSource": "*"},
                        "expected": {"status": "DEFINED", "value": "same"},
                        "effects": eq_26,
                    },
                ]
                c_eq["metamorphic_relations"] = [{
                    "id": "MR-UNIT",
                    "requirement_refs": ["REQ-01"],
                    "description": "Normalized effects equivalence across 2025->2026",
                    "transform": {"axis": "year", "from": 2025, "to": 2026},
                    "relation": "equal_expected",
                    "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
                    "risk": "HIGH",
                    "verification": {"status": "NOT_RUN", "test_refs": ["Tests/MRUnit.swift"]},
                }]
                c_eq["verification_plan"][0]["targets"] = ["DT-25", "DT-26", "MR-UNIT"]
                eq_proc = self.check_contract(c_eq, name="mr_norm_eq.json")
                self.assertEqual(eq_proc.returncode, 0, eq_proc.stderr or eq_proc.stdout)

    def test_astra_round4_effect_grammar_and_conflict_diagnostics(self):
        script_dir = str(SCRIPT.parent)
        if script_dir not in sys.path:
            sys.path.insert(0, script_dir)
        import check_decision_contract as cdc

        # P1-R4-1a: Alias-independent target identity (target:7 + field:7 -> G2 FAIL)
        c_alias_bad = make_base_contract()
        c_alias_bad["frozen"] = True
        c_alias_bad["rules"][0]["combine_mode"] = "merge_effects"
        c_alias_bad["rules"][0]["effects"] = [{"target": 7, "value": "km"}]
        c_alias_bad["rules"].append({
            **copy.deepcopy(c_alias_bad["rules"][0]),
            "id": "DT-01-ALIAS",
            "effects": [{"field": 7, "value": "mi"}],
            "combine_mode": "merge_effects",
        })
        c_alias_bad["verification_plan"][0]["targets"].append("DT-01-ALIAS")
        ab_rep = json.loads(self.check_contract(c_alias_bad, name="alias_bad.json").stdout)
        self.assertEqual(ab_rep["gates"]["G2"], "FAIL")
        self.assertEqual(ab_rep["g2_findings"]["rule_conflicts"][0]["conflict_reason"], "incompatible_merge_effects")

        # Same pair inside a single winner also fails G2
        c_alias_sole = make_base_contract()
        c_alias_sole["rules"][0]["combine_mode"] = "merge_effects"
        c_alias_sole["rules"][0]["effects"] = [{"target": 7, "value": "km"}, {"field": 7, "value": "mi"}]
        self.assertEqual(json.loads(self.check_contract(c_alias_sole, name="alias_sole.json").stdout)["gates"]["G2"], "FAIL")

        # Numeric equivalence across target aliases passes merge_effects AND equal_expected MR
        raw_alias_eq = json.dumps(make_base_contract()).encode("utf-8")
        c_alias_eq = json.loads(raw_alias_eq)
        c_alias_eq["rules"] = [
            {
                **copy.deepcopy(c_alias_eq["rules"][0]),
                "id": "DT-25",
                "when": {"year": 2025, "recordsOnly": "*", "dataSource": "*"},
                "expected": {"status": "DEFINED", "value": "same"},
                "effects": [{"target": 7, "value": "km"}],
            },
            {
                **copy.deepcopy(c_alias_eq["rules"][0]),
                "id": "DT-26",
                "when": {"year": 2026, "recordsOnly": "*", "dataSource": "*"},
                "expected": {"status": "DEFINED", "value": "same"},
                "effects": [{"key": 7, "value": "km"}],
            },
        ]
        c_alias_eq["metamorphic_relations"] = [{
            "id": "MR-ALIAS",
            "requirement_refs": ["REQ-01"],
            "description": "Alias-independent target identity symmetry",
            "transform": {"axis": "year", "from": 2025, "to": 2026},
            "relation": "equal_expected",
            "evidence": {"type": "APPROVED_SPEC", "refs": ["spec:1"]},
            "decision": {"status": "CONFIRMED", "authority": "approved_spec"},
            "risk": "HIGH",
            "verification": {"status": "NOT_RUN", "test_refs": ["Tests/MRAlias.swift"]},
        }]
        c_alias_eq["verification_plan"][0]["targets"] = ["DT-25", "DT-26", "MR-ALIAS"]
        self.assertEqual(self.check_contract(c_alias_eq, name="alias_eq.json").returncode, 0)

        # P1-R4-1b: Blank/unsupported named IDs, plain domain keys (channel/resource/metric/name),
        # and ambiguous mixed structured dicts behave cleanly
        for bad_eff in (
            [{"target": "", "value": "km"}],
            [{"field": "   ", "value": "km"}],
            [{"key": None, "value": "km"}],
            [{"target": True, "value": "km"}],
            [{"field": ["x"], "value": "km"}],
            [{"target": "display_unit", "op": "set", "value": "km"}],
            [{"target": "a", "field": "b"}],
            [{"channel": "red"}, {"channel": "blue"}],
            [{"channel": "red", "label": "a"}, {"channel": "blue", "label": "a"}],
            [{"resource": "db"}, {"resource": "cache"}],
        ):
            with self.subTest(bad_eff=bad_eff):
                c_bad = make_base_contract()
                c_bad["rules"][0]["combine_mode"] = "merge_effects"
                c_bad["rules"][0]["effects"] = bad_eff
                rep_bad = json.loads(self.check_contract(c_bad, name="bad_grammar.json").stdout)
                self.assertEqual(rep_bad["gates"]["G2"], "FAIL")

        # P2-R4-1: G0 failure on rule 'DT-01' does NOT bleed onto conflict 'DT-01' targeting 'DT-02'
        c_same_id = make_base_contract()
        c_same_id["rules"][0]["evidence"] = {"type": "USER_EXPLICIT", "refs": []}  # DT-01 fails G0
        c_same_id["conflicts"] = [{
            "id": "DT-01",
            "status": "RESOLVED",
            "sources": ["user:1", "legacy:1"],
            "rule_ids": ["DT-02"],
            "description": "Same-ID resolved conflict",
            "chosen_authority": "user",
            "resolution": "Confirmed DT-02",
            "resolution_evidence_refs": ["user:1"],
            "risk": "HIGH",
        }]
        parsed_same = cdc.parse_and_validate_contract(json.dumps(c_same_id).encode("utf-8"))
        auth_same = cdc.authorized_target_ids(parsed_same)
        self.assertNotIn("DT-01", auth_same)
        self.assertIn("DT-02", auth_same)
        self.assertIn("DT-03", auth_same)

        # P2-R4-2: Global OPEN conflict (empty rule_ids, no reverse refs) flags all PASS targets in verification_pass_without_authority
        c_global_pass = make_base_contract()
        for r in c_global_pass["rules"]:
            r["verification"]["status"] = "PASS"
        c_global_pass["conflicts"] = [{
            "id": "C-GLOB",
            "status": "OPEN",
            "sources": ["user:1", "spec:1"],
            "rule_ids": [],
            "description": "Global unresolved conflict",
            "risk": "HIGH",
        }]
        gp_rep = json.loads(self.check_contract(c_global_pass, name="global_pass.json").stdout)
        self.assertEqual(gp_rep["verification_pass_without_authority"], ["DT-01", "DT-02", "DT-03"])
        self.assertEqual(gp_rep["metrics"]["unauthorized_high_risk_count"], 2)
        self.assertEqual(cdc.authorized_target_ids(cdc.parse_and_validate_contract(json.dumps(c_global_pass).encode("utf-8"))), set())

        # P2-R5-1: unauthorized_high_risk_count is invariant to conflict ID collisions and ignores LOW-scoped conflicts
        for conf_id in ("C-other", "DT-01"):
            with self.subTest(conflict_id=conf_id):
                c_scoped_low = make_base_contract()
                c_scoped_low["rules"][1]["risk"] = "LOW"
                c_scoped_low["rules"][2]["risk"] = "LOW"
                c_scoped_low["conflicts"] = [{
                    "id": conf_id,
                    "status": "OPEN",
                    "sources": ["user:1", "spec:1"],
                    "rule_ids": ["DT-02"],
                    "description": "Conflict scoped strictly to LOW DT-02",
                    "risk": "LOW",
                }]
                scoped_rep = json.loads(self.check_contract(c_scoped_low, name="scoped_low_conf.json").stdout)
                self.assertEqual(scoped_rep["metrics"]["unauthorized_high_risk_count"], 0)

    def test_factored_tables_gates_pinpoint_render_diff_and_acceptance(self):
        accept_script = SCRIPT.parent / "check_acceptance.py"
        factored = {
            "contract_id": "factored-recap-contract",
            "contract_version": "1.0.0",
            "frozen": True,
            "requirements": [
                {
                    "id": "REQ-TIMING",
                    "source": "spec:timing",
                    "authority": "user",
                    "text": "Compute timing slot.",
                },
                {
                    "id": "REQ-VENUE",
                    "source": "spec:venue",
                    "authority": "user",
                    "text": "Compute venue slot.",
                },
            ],
            "tables": [
                {
                    "id": "timing",
                    "name": "Timing Gate",
                    "description": "Morning/night ratio vs sleep nights",
                    "axes": [
                        {"id": "mode", "values": ["none", "qualify"]},
                        {"id": "nights", "values": ["below60", "at60plus"]},
                    ],
                    "rules": [
                        {
                            "id": "T-NONE",
                            "requirement_refs": ["REQ-TIMING"],
                            "when": {"mode": "none", "nights": "below60"},
                            "expected": {"status": "DEFINED", "value": "insufficientData"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["TimingTests::testNone"]},
                        },
                        {
                            "id": "T-SLEEP",
                            "requirement_refs": ["REQ-TIMING"],
                            "when": {"mode": "none", "nights": "at60plus"},
                            "expected": {"status": "DEFINED", "value": "sleepOnly"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["TimingTests::testSleep"]},
                        },
                        {
                            "id": "T-WORK",
                            "requirement_refs": ["REQ-TIMING"],
                            "when": {"mode": "qualify", "nights": "below60"},
                            "expected": {"status": "DEFINED", "value": "workoutOnly"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["TimingTests::testWork"]},
                        },
                        {
                            "id": "T-BOTH",
                            "requirement_refs": ["REQ-TIMING"],
                            "when": {"mode": "qualify", "nights": "at60plus"},
                            "expected": {"status": "DEFINED", "value": "combined"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["TimingTests::testBoth"]},
                        },
                    ],
                    "invariants": [
                        {
                            "id": "INV-TIMING-QUAL",
                            "requirement_refs": ["REQ-TIMING"],
                            "description": "Qualified nights cannot return insufficientData.",
                            "scope": {"nights": "at60plus"},
                            "assert_expected": {"op": "not_equals", "value": "insufficientData"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["TimingTests::testInv"]},
                        }
                    ],
                },
                {
                    "id": "venue",
                    "name": "Venue Gate",
                    "axes": [
                        {"id": "mode", "values": ["none", "qualify"]},
                        {"id": "year", "values": [2025, 2026]},
                    ],
                    "rules": [
                        {
                            "id": "V-NONE",
                            "requirement_refs": ["REQ-VENUE"],
                            "when": {"mode": "none", "year": [2025, 2026]},
                            "expected": {"status": "DEFINED", "value": "insufficientData"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:venue"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["VenueTests::testNone"]},
                        },
                        {
                            "id": "V-QUAL",
                            "requirement_refs": ["REQ-VENUE"],
                            "when": {"mode": "qualify", "year": [2025, 2026]},
                            "expected": {"status": "DEFINED", "value": "knownEnvironment"},
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:venue"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["VenueTests::testQual"]},
                        },
                    ],
                    "metamorphic_relations": [
                        {
                            "id": "MR-VENUE-SYM",
                            "requirement_refs": ["REQ-VENUE"],
                            "description": "Venue projection is year-symmetric.",
                            "transform": {"axis": "year", "from": 2025, "to": 2026},
                            "relation": "equal_expected",
                            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:venue"]},
                            "decision": {"status": "CONFIRMED", "authority": "user"},
                            "risk": "HIGH",
                            "verification": {"status": "PASS", "test_refs": ["VenueTests::testSym"]},
                        }
                    ],
                },
            ],
            "invariants": [
                {
                    "id": "INV-CROSS-ORDER",
                    "requirement_refs": ["REQ-TIMING", "REQ-VENUE"],
                    "description": "Slots keep fixed order [timing, venue].",
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "HIGH",
                    "verification": {"status": "PASS", "test_refs": ["CrossTests::testOrder"]},
                }
            ],
            "verification_plan": [
                {
                    "id": "VP-ALL",
                    "targets": [
                        "T-NONE", "T-SLEEP", "T-WORK", "T-BOTH", "INV-TIMING-QUAL",
                        "V-NONE", "V-QUAL", "MR-VENUE-SYM", "INV-CROSS-ORDER",
                    ],
                    "mode": "automated",
                    "test_refs": ["AllTests"],
                }
            ],
        }
        proc = self.check_contract(factored, "--require-frozen", name="factored_ok.json")
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        rep = json.loads(proc.stdout)
        self.assertEqual(rep["gates"], {"G0": "PASS", "G1": "PASS", "G2": "PASS", "G4": "PASS"})
        self.assertEqual(rep["metrics"]["table_count"], 2)
        self.assertEqual(rep["metrics"]["total_domain_size"], 8)
        self.assertEqual(rep["metrics"]["legal_domain_size"], 8)
        self.assertEqual(rep["metrics"]["exclusion_ratio"], 0.0)
        self.assertEqual([t["table_id"] for t in rep["g2_findings"]["tables"]], ["timing", "venue"])
        self.assertFalse(any("complexity_warning" in w for w in rep["warnings"]))

        # render-md emits per-table sections and cross-table invariants
        md_proc = self.run_cli("render-md", "--contract", str(self.scratch / "factored_ok.json"))
        self.assertEqual(md_proc.returncode, 0, md_proc.stderr)
        self.assertIn("- **Tables**: 2", md_proc.stdout)
        self.assertIn("- **Complexity**:", md_proc.stdout)
        self.assertIn("## Table: `timing` (Timing Gate)", md_proc.stdout)
        self.assertIn("## Table: `venue` (Venue Gate)", md_proc.stdout)
        self.assertIn("## Cross-Table Invariants", md_proc.stdout)

        # Pinpoint uncovered combination in venue
        c_uncov = copy.deepcopy(factored)
        c_uncov["tables"][1]["rules"][1]["when"]["year"] = [2026]
        rep_uncov = json.loads(self.check_contract(c_uncov, name="factored_uncov.json").stdout)
        self.assertEqual(rep_uncov["gates"]["G2"], "FAIL")
        self.assertEqual(
            rep_uncov["g2_findings"]["uncovered_combinations"],
            [{"table_id": "venue", "input": {"mode": "qualify", "year": 2025}}],
        )
        self.assertIn("venue.year", rep_uncov["g2_findings"]["uncovered_axes_summary"])
        by_tid = {t["table_id"]: t for t in rep_uncov["g2_findings"]["tables"]}
        self.assertEqual(by_tid["timing"]["status"], "PASS")
        self.assertEqual(by_tid["venue"]["status"], "FAIL")

        # Pinpoint conflict + dead rule in timing
        c_conf = copy.deepcopy(factored)
        c_conf["tables"][0]["rules"][1]["when"] = {"mode": "none", "nights": "below60"}
        c_conf["tables"][0]["rules"][1]["priority"] = 10
        rep_conf = json.loads(self.check_contract(c_conf, name="factored_conf.json").stdout)
        self.assertEqual(rep_conf["gates"]["G2"], "FAIL")
        self.assertEqual(rep_conf["g2_findings"]["dead_or_shadowed_rules"][0]["table_id"], "timing")
        c_eq_conf = copy.deepcopy(factored)
        c_eq_conf["tables"][0]["rules"].append({
            **copy.deepcopy(c_eq_conf["tables"][0]["rules"][0]),
            "id": "T-CONFLICT",
            "expected": {"status": "DEFINED", "value": "other"},
        })
        c_eq_conf["verification_plan"][0]["targets"].append("T-CONFLICT")
        rep_eq_conf = json.loads(self.check_contract(c_eq_conf, name="factored_eq_conf.json").stdout)
        self.assertEqual(rep_eq_conf["g2_findings"]["rule_conflicts"][0]["table_id"], "timing")

        # Pinpoint formal invariant violation in timing & formal MR violation in venue
        c_inv_fail = copy.deepcopy(factored)
        c_inv_fail["tables"][0]["rules"][1]["expected"]["value"] = "insufficientData"
        rep_inv_fail = json.loads(self.check_contract(c_inv_fail, name="factored_inv_fail.json").stdout)
        self.assertEqual(rep_inv_fail["g2_findings"]["invariant_violations"][0]["table_id"], "timing")

        c_mr_fail = copy.deepcopy(factored)
        c_mr_fail["tables"][1]["rules"][1]["when"]["year"] = [2026]
        c_mr_fail["tables"][1]["rules"].append({
            **copy.deepcopy(c_mr_fail["tables"][1]["rules"][1]),
            "id": "V-QUAL-2025",
            "when": {"mode": "qualify", "year": 2025},
            "expected": {"status": "DEFINED", "value": "differentVenue"},
        })
        c_mr_fail["verification_plan"][0]["targets"].append("V-QUAL-2025")
        rep_mr_fail = json.loads(self.check_contract(c_mr_fail, name="factored_mr_fail.json").stdout)
        self.assertEqual(rep_mr_fail["g2_findings"]["metamorphic_violations"][0]["table_id"], "venue")

        # Schema rejections: duplicate IDs across tables, mixing flat + tables, formal top-level cross-table
        dup_rule = copy.deepcopy(factored)
        dup_rule["tables"][1]["rules"][0]["id"] = "T-NONE"
        self.assertEqual(self.check_contract(dup_rule, name="dup_rule.json").returncode, 2)

        mixed_flat = copy.deepcopy(factored)
        mixed_flat["axes"] = [{"id": "x", "values": [1]}]
        self.assertEqual(self.check_contract(mixed_flat, name="mixed_flat.json").returncode, 2)

        formal_top_inv = copy.deepcopy(factored)
        formal_top_inv["invariants"][0]["assert_expected"] = {"op": "equals", "value": "x"}
        self.assertEqual(self.check_contract(formal_top_inv, name="formal_top_inv.json").returncode, 2)

        formal_top_mr = copy.deepcopy(factored)
        formal_top_mr["metamorphic_relations"] = [{
            "id": "MR-TOP",
            "requirement_refs": ["REQ-TIMING"],
            "description": "Invalid formal top-level MR",
            "transform": {"axis": "mode", "from": "none", "to": "qualify"},
            "relation": "equal_expected",
            "evidence": {"type": "USER_EXPLICIT", "refs": ["spec:timing"]},
            "decision": {"status": "CONFIRMED", "authority": "user"},
            "risk": "HIGH",
            "verification": {"status": "PASS", "test_refs": ["CrossTests::testTop"]},
        }]
        self.assertEqual(self.check_contract(formal_top_mr, name="formal_top_mr.json").returncode, 2)

        # diff isolates timing rule edit without false overlap with venue's identically named 'mode' axis
        factored_v2 = copy.deepcopy(factored)
        factored_v2["contract_version"] = "1.1.0"
        factored_v2["tables"][0]["rules"][0]["expected"]["value"] = "insufficient"
        p_v2 = self.write_json("factored_v2.json", factored_v2)
        d_targeted = json.loads(
            self.run_cli("diff", "--old", str(self.scratch / "factored_ok.json"), "--new", str(p_v2)).stdout
        )
        self.assertEqual(d_targeted["reverification_scope"], "targeted")
        self.assertEqual(d_targeted["affected_table_ids"], ["timing"])
        self.assertEqual(d_targeted["overlapping_rule_ids"], [])
        self.assertEqual(d_targeted["rules_modified"], ["T-NONE"])

        # Adding a table or converting flat <-> factored -> full reverification
        factored_add_t = copy.deepcopy(factored)
        factored_add_t["contract_version"] = "1.2.0"
        factored_add_t["tables"].append({
            "id": "extra",
            "axes": [{"id": "flag", "values": [True, False]}],
            "rules": [{
                **copy.deepcopy(factored["tables"][0]["rules"][0]),
                "id": "E-1",
                "when": {"flag": "*"},
            }],
        })
        p_add_t = self.write_json("factored_add_t.json", factored_add_t)
        d_add_t = json.loads(
            self.run_cli("diff", "--old", str(self.scratch / "factored_ok.json"), "--new", str(p_add_t)).stdout
        )
        self.assertEqual(d_add_t["reverification_scope"], "full")
        self.assertEqual(d_add_t["tables_added"], ["extra"])
        self.assertEqual(d_add_t["affected_table_ids"], ["extra"])

        flat_p = self.write_json("flat_for_diff.json", make_base_contract())
        d_conv = json.loads(self.run_cli("diff", "--old", str(flat_p), "--new", str(p_v2)).stdout)
        self.assertEqual(d_conv["reverification_scope"], "full")
        self.assertEqual(sorted(d_conv["affected_table_ids"]), ["timing", "venue"])

        # check_acceptance.py --contract works with factored rule IDs
        exp_p = self.write_json("acc_exp.json", [{
            "case": "c1",
            "path": ["slot"],
            "expect": {"value": "combined"},
            "rule_ids": ["T-BOTH", "INV-CROSS-ORDER"],
        }])
        obs_p = self.write_json("acc_obs.json", {"slot": {"value": "combined"}})
        acc_proc = subprocess.run(
            [sys.executable, "-B", str(accept_script), str(exp_p), str(obs_p), "--contract", str(self.scratch / "factored_ok.json")],
            cwd=REPO,
            capture_output=True,
            text=True,
        )
        self.assertEqual(acc_proc.returncode, 0, acc_proc.stderr or acc_proc.stdout)

    def test_complexity_smell_warnings_and_strict_mode(self):
        # 1. Small contract (< 64 combos) with > 70% exclusions should NOT trigger high_exclusion_ratio
        small = make_base_contract()
        small["axes"] = [
            {"id": "a", "values": [0, 1]},
            {"id": "b", "values": [0, 1]},
            {"id": "c", "values": [0, 1]},
            {"id": "d", "values": [0, 1]},
        ]  # 16 combinations
        small["exclusions"] = [
            {"id": "EX-1", "when": {"a": 1}, "reason": "r", "evidence_refs": ["s:1"]},
            {"id": "EX-2", "when": {"b": 1}, "reason": "r", "evidence_refs": ["s:1"]},
            {"id": "EX-3", "when": {"c": 1}, "reason": "r", "evidence_refs": ["s:1"]},
        ]  # leaves only 2/16 legal (87.5% excluded, but domain=16 < 64)
        small["rules"] = [{
            **copy.deepcopy(small["rules"][0]),
            "id": "ONLY-1",
            "when": {"a": "*", "b": "*", "c": "*", "d": "*"},
            "verification": {"status": "NOT_RUN", "test_refs": ["T::1"]},
        }]
        small["verification_plan"] = [{"id": "VP-1", "targets": ["ONLY-1"], "mode": "automated", "test_refs": ["T"]}]
        small_proc = self.check_contract(small, "--strict-complexity", name="small_excl.json")
        self.assertEqual(small_proc.returncode, 0, small_proc.stderr or small_proc.stdout)
        small_rep = json.loads(small_proc.stdout)
        self.assertFalse(any("complexity_warning" in w for w in small_rep["warnings"]))

        # 2. Flat pseudo-node Cartesian product (>64 combos, >70% excluded, >30 rules, >2000 domain, >24 KB)
        nodes = [f"n{i}" for i in range(40)]
        vals = [f"v{i}" for i in range(60)]  # 40 * 60 = 2400 (> 2000)
        bloated = {
            "contract_id": "bloated-flat",
            "contract_version": "1.0.0",
            "frozen": False,
            "requirements": [{"id": "REQ-1", "source": "s:1", "text": "Bloated test."}],
            "axes": [
                {"id": "node", "values": nodes},
                {"id": "x", "values": vals},
            ],
            "exclusions": [
                {
                    "id": "EX-CROSS",
                    "when": {"node": nodes[1:], "x": vals[2:]},
                    "reason": "Cross-node incompatibility",
                    "evidence_refs": ["s:1"],
                }
            ],
            "rules": [
                {
                    "id": f"R-{i:02d}",
                    "requirement_refs": ["REQ-1"],
                    "when": {"node": nodes[i], "x": "*"},
                    "expected": {"status": "DEFINED", "value": f"out_{i}" + ("_" * 650)},
                    "evidence": {"type": "USER_EXPLICIT", "refs": ["s:1"]},
                    "decision": {"status": "CONFIRMED", "authority": "user"},
                    "risk": "LOW",
                    "verification": {"status": "NOT_RUN", "test_refs": []},
                }
                for i in range(40)
            ],
        }
        warn_proc = self.check_contract(bloated, name="bloated.json")
        self.assertEqual(warn_proc.returncode, 0, warn_proc.stderr or warn_proc.stdout)
        warn_rep = json.loads(warn_proc.stdout)
        self.assertEqual(warn_rep["overall_status"], "PASS")
        warning_kinds = {w["complexity_warning"] for w in warn_rep["warnings"] if "complexity_warning" in w}
        self.assertEqual(
            warning_kinds,
            {"high_exclusion_ratio", "oversized_contract_bytes", "high_rule_count", "large_table_domain"},
        )

        strict_proc = self.check_contract(bloated, "--strict-complexity", name="bloated_strict.json")
        self.assertEqual(strict_proc.returncode, 1)
        strict_rep = json.loads(strict_proc.stdout)
        self.assertEqual(strict_rep["overall_status"], "FAIL")
        self.assertEqual(strict_rep["recommended_action"], "factor_contract")


if __name__ == "__main__":
    unittest.main()
