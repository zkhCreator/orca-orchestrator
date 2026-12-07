"""Purpose: Verify risk classification through the documented local CLI.

Inputs/Outputs: Synthetic task facts and Git patches exercise expected routes.
Boundaries: Does not start reviewers or read prior runs or product data.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_review_risk.py"
REPO = SCRIPT.parents[4]
LEGACY_V1_STANDARD = {
    "access_or_privacy": False,
    "stored_data_or_compatibility": False,
    "async_state_or_retry": False,
    "public_contract_or_external_effect": False,
    "material_review_conflict": False,
    "confirmed_rework_rounds": 0,
}
VERIFIED_STANDARD = {
    **LEGACY_V1_STANDARD,
    "high_dimensional_decision_logic": False,
}


def edit(path, old, new):
    return (
        f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n"
        f"@@ -1 +1 @@\n-{old}\n+{new}\n"
    )


class ReviewRiskCLITests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def run_cli(self, facts, *, patch=None, stage=None, cwd=REPO, legacy_v1=False):
        metadata = self.scratch / "risk.json"
        metadata.write_text(facts if isinstance(facts, str) else json.dumps(facts), encoding="utf-8")
        stage = stage or ("code" if patch is not None else "plan")
        args = [sys.executable, "-B", str(SCRIPT), "--stage", stage, "--metadata", str(metadata)]
        if legacy_v1:
            args.append("--legacy-v1")
        if patch is not None:
            frozen_patch = self.scratch / "changes.patch"
            frozen_patch.write_text(patch, encoding="utf-8")
            args.extend(["--patch", str(frozen_patch)])
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True)

    def report(self, facts, **kwargs):
        result = self.run_cli(facts, **kwargs)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def test_plan_with_all_affirmatively_bounded_facts(self):
        result = self.report(VERIFIED_STANDARD)
        self.assertEqual(result["risk"], "standard")
        self.assertEqual(result["profile"], "standard")
        self.assertEqual(result["schema_version"], "v2")
        self.assertEqual(result["triggers"], [])

    def test_plan_with_omitted_or_unknown_facts_is_elevated(self):
        once_unknown = dict(VERIFIED_STANDARD, async_state_or_retry=None)
        once_unknown.pop("access_or_privacy")
        result = self.report(once_unknown)
        self.assertEqual(result["risk"], "elevated")
        self.assertCountEqual(result["triggers"], ["async_state_or_retry:unknown", "access_or_privacy:unknown"])

    def test_confirmed_risk_and_rework_are_independent_triggers(self):
        result = self.report(dict(VERIFIED_STANDARD, public_contract_or_external_effect=True))
        self.assertEqual(result["risk"], "elevated")
        self.assertIn("public_contract_or_external_effect:confirmed", result["triggers"])
        self.assertEqual(self.report(dict(VERIFIED_STANDARD, confirmed_rework_rounds=1))["risk"], "standard")
        repeated = self.report(dict(VERIFIED_STANDARD, confirmed_rework_rounds=2))
        self.assertEqual(repeated["risk"], "elevated")
        self.assertIn("confirmed_rework_rounds:multiple", repeated["triggers"])

    def test_invalid_facts_cannot_return_a_standard_report(self):
        for facts in (
            dict(VERIFIED_STANDARD, confirmed_rework_rounds=False),
            dict(VERIFIED_STANDARD, access_or_privacy="no"),
            '{"access_or_privacy": true, "access_or_privacy": false}',
        ):
            with self.subTest(facts=facts):
                result = self.run_cli(facts)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_cosmetic_change_retains_standard_route_and_binds_patch(self):
        patch = edit("App/ThemeView.swift", 'Text("Preview")', 'Text("Theme preview")')
        result = self.report(VERIFIED_STANDARD, patch=patch)
        self.assertEqual(result["risk"], "standard")
        self.assertEqual(result["patch_sha256"], hashlib.sha256(patch.encode()).hexdigest())

    def test_small_hidden_risk_overrides_false_metadata(self):
        patch = (
            edit("App/ThemeView.swift", "render()", "try Task.checkCancellation()")
            + edit("api/resource.py", "require_permission(owner)", "theme = load()")
            + edit("App/Overview.swift", "render()", 'db.execute("ALTER TABLE health ADD COLUMN status")')
            + edit("api/routes.py", '@router.get("/themes")', '@router.get("/v2/themes")')
        )
        result = self.report(VERIFIED_STANDARD, patch=patch, cwd=SCRIPT.parent)
        self.assertEqual(result["risk"], "elevated")
        self.assertCountEqual(result["triggers"], [
            "App/ThemeView.swift:async_or_retry", "api/resource.py:permission",
            "App/Overview.swift:data_format", "api/routes.py:public_contract",
        ])

    def test_sensitive_path_and_removed_assertion_trigger_review(self):
        patch = (
            edit("Persistence/ThemeRepository.swift", "var retries = 1", "var retries = 2")
            + edit("UITests/SettingsTests.swift", "XCTAssertTrue(code.isEmpty)", "capture()")
        )
        result = self.report(VERIFIED_STANDARD, patch=patch)
        self.assertEqual(result["risk"], "elevated")
        self.assertIn("Persistence/ThemeRepository.swift:sensitive_path", result["triggers"])
        self.assertIn("UITests/SettingsTests.swift:removed_assertion", result["triggers"])

    def test_move_from_sensitive_path_does_not_downgrade(self):
        patch = (
            "diff --git a/api/auth.py b/api/util.py\nsimilarity index 100%\n"
            "rename from api/auth.py\nrename to api/util.py\n"
        )
        result = self.report(VERIFIED_STANDARD, patch=patch)
        self.assertEqual(result["risk"], "elevated")
        self.assertIn("api/util.py:rename_or_copy", result["triggers"])

    def test_code_requires_a_parseable_patch(self):
        for kwargs in ({"stage": "code"}, {"patch": ""}, {"patch": "diff --git invalid\n"}):
            with self.subTest(kwargs=kwargs):
                result = self.run_cli(VERIFIED_STANDARD, **kwargs)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")

    def test_high_dimensional_decision_logic_and_rework_drive_invariant_profile(self):
        confirmed = self.report(dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True))
        self.assertEqual(confirmed["risk"], "elevated")
        self.assertEqual(confirmed["profile"], "invariant_driven")
        self.assertIn("high_dimensional_decision_logic:confirmed", confirmed["triggers"])

        for missing_fact in (
            dict(LEGACY_V1_STANDARD),
            dict(VERIFIED_STANDARD, high_dimensional_decision_logic=None),
        ):
            with self.subTest(missing_fact=missing_fact):
                unknown = self.report(missing_fact)
                self.assertEqual(unknown["risk"], "elevated")
                self.assertEqual(unknown["profile"], "invariant_driven")
                self.assertIn("high_dimensional_decision_logic:unknown", unknown["triggers"])

        reworked = self.report(dict(VERIFIED_STANDARD, confirmed_rework_rounds=2))
        self.assertEqual(reworked["risk"], "elevated")
        self.assertEqual(reworked["profile"], "invariant_driven")
        self.assertIn("confirmed_rework_rounds:multiple", reworked["triggers"])

        for invalid in (
            dict(VERIFIED_STANDARD, high_dimensional_decision_logic="no"),
            dict(VERIFIED_STANDARD, high_dimensional_decision_logic=1),
            dict(VERIFIED_STANDARD, high_dimensional_decision_logic=0),
            "[" * 2000 + "]" * 2000,
        ):
            with self.subTest(invalid=invalid):
                proc = self.run_cli(invalid)
                self.assertEqual(proc.returncode, 2)
                self.assertEqual(proc.stdout, "")

        for rounds_omitted_or_null in (
            dict(VERIFIED_STANDARD, confirmed_rework_rounds=None),
            {k: v for k, v in VERIFIED_STANDARD.items() if k != "confirmed_rework_rounds"},
        ):
            with self.subTest(rounds_fact=rounds_omitted_or_null):
                res = self.report(rounds_omitted_or_null)
                self.assertEqual(res["risk"], "elevated")
                self.assertEqual(res["profile"], "standard")
                self.assertIn("confirmed_rework_rounds:unknown", res["triggers"])

    def test_legacy_v1_flag_and_swift_testing_assertions(self):
        v1_std = self.report(LEGACY_V1_STANDARD, legacy_v1=True)
        self.assertEqual(v1_std["risk"], "standard")
        self.assertEqual(v1_std["profile"], "standard")
        self.assertEqual(v1_std["schema_version"], "v1")
        self.assertEqual(v1_std["triggers"], [])

        v1_unknown_rounds = self.report(dict(LEGACY_V1_STANDARD, confirmed_rework_rounds=None), legacy_v1=True)
        self.assertEqual(v1_unknown_rounds["risk"], "elevated")
        self.assertEqual(v1_unknown_rounds["profile"], "standard")

        v1_rework = self.report(dict(LEGACY_V1_STANDARD, confirmed_rework_rounds=2), legacy_v1=True)
        self.assertEqual(v1_rework["risk"], "elevated")
        self.assertEqual(v1_rework["profile"], "invariant_driven")

        v1_reject_v2 = self.run_cli(VERIFIED_STANDARD, legacy_v1=True)
        self.assertEqual(v1_reject_v2.returncode, 2)
        self.assertEqual(v1_reject_v2.stdout, "")

        for macro in (
            "#expect(result == 42)",
            "#expect(throws: MyError.self) { run() }",
            "try #require(value != nil)",
        ):
            with self.subTest(macro=macro):
                patch = edit("Tests/AnnualRecapTests.swift", macro, "// relaxed")
                report = self.report(VERIFIED_STANDARD, patch=patch)
                self.assertEqual(report["risk"], "elevated")
                self.assertIn("Tests/AnnualRecapTests.swift:removed_assertion", report["triggers"])

        for non_macro in (
            "// #expected and #requires check",
            "// see https://example.com/doc#expect",
            "#expect empty list comment",
        ):
            with self.subTest(non_macro=non_macro):
                comment_patch = edit("Tests/AnnualRecapTests.swift", non_macro, "// cleaned")
                comment_report = self.report(VERIFIED_STANDARD, patch=comment_patch)
                self.assertEqual(comment_report["risk"], "standard")
                self.assertEqual(comment_report["triggers"], [])

    def test_governance_tiers_l1_l2_l3(self):
        # L1_standard: standard facts and elevated non-high-dimensional facts
        std = self.report(VERIFIED_STANDARD)
        self.assertEqual(std["governance_tier"], "L1_standard")
        self.assertEqual(std["recommended_test_contract_lock_mode"], "none")
        self.assertEqual(std["recommended_decision_contract_mode"], "none")

        elev_std = self.report(dict(VERIFIED_STANDARD, access_or_privacy=True, high_dimensional_decision_logic=False))
        self.assertEqual(elev_std["risk"], "elevated")
        self.assertEqual(elev_std["profile"], "standard")
        self.assertEqual(elev_std["governance_tier"], "L1_standard")

        # L2_scoped_invariant: reversible high-dimensional logic / state machine (< 2 reworks, no irreversible risk)
        for l2_facts, patch in (
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, async_state_or_retry=True, material_review_conflict=True, confirmed_rework_rounds=1), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=None), None),
            (
                dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, async_state_or_retry=True),
                edit("Features/Loader.swift", "run()", "try Task.checkCancellation()"),
            ),
        ):
            with self.subTest(l2_facts=l2_facts, has_patch=patch is not None):
                rep = self.report(l2_facts, patch=patch)
                self.assertEqual(rep["profile"], "invariant_driven")
                self.assertEqual(rep["governance_tier"], "L2_scoped_invariant")
                self.assertEqual(rep["recommended_test_contract_lock_mode"], "scoped_lite")
                self.assertEqual(rep["recommended_decision_contract_mode"], "optional")

        # L3_full_contract: irreversible risk field, >=2 reworks, unknown rounds, or irreversible patch signal
        l3_cases = [
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, access_or_privacy=True), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, stored_data_or_compatibility=None), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, public_contract_or_external_effect=True), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, confirmed_rework_rounds=2), None),
            (dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True, confirmed_rework_rounds=None), None),
            (
                dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True),
                edit("Persistence/StateRepo.swift", "v1", "v2"),
            ),
            (
                dict(VERIFIED_STANDARD, high_dimensional_decision_logic=True),
                edit("App/Routes.py", '@router.get("/a")', '@router.get("/b")'),
            ),
        ]
        for l3_facts, patch in l3_cases:
            with self.subTest(l3_facts=l3_facts, has_patch=patch is not None):
                rep = self.report(l3_facts, patch=patch)
                self.assertEqual(rep["profile"], "invariant_driven")
                self.assertEqual(rep["governance_tier"], "L3_full_contract")
                self.assertEqual(rep["recommended_test_contract_lock_mode"], "enforced")
                self.assertEqual(rep["recommended_decision_contract_mode"], "enforced")

        # Legacy v1 keeps L1_standard unless confirmed_rework_rounds >= 2 triggers L3_full_contract
        v1_std = self.report(LEGACY_V1_STANDARD, legacy_v1=True)
        self.assertEqual(v1_std["governance_tier"], "L1_standard")
        v1_rework = self.report(dict(LEGACY_V1_STANDARD, confirmed_rework_rounds=2), legacy_v1=True)
        self.assertEqual(v1_rework["governance_tier"], "L3_full_contract")
        self.assertEqual(v1_rework["recommended_test_contract_lock_mode"], "enforced")


if __name__ == "__main__":
    unittest.main()
