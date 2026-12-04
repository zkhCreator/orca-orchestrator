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
VERIFIED_STANDARD = {
    "access_or_privacy": False,
    "stored_data_or_compatibility": False,
    "async_state_or_retry": False,
    "public_contract_or_external_effect": False,
    "material_review_conflict": False,
    "confirmed_rework_rounds": 0,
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

    def run_cli(self, facts, *, patch=None, stage=None, cwd=REPO):
        metadata = self.scratch / "risk.json"
        metadata.write_text(facts if isinstance(facts, str) else json.dumps(facts), encoding="utf-8")
        stage = stage or ("code" if patch is not None else "plan")
        args = [sys.executable, "-B", str(SCRIPT), "--stage", stage, "--metadata", str(metadata)]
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


if __name__ == "__main__":
    unittest.main()
