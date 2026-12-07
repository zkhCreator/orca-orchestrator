"""Verify synthetic benchmark views and oracle without invoking external models.

Inputs/Outputs: Temporary fixtures exercise candidate identity, coverage, and
per-shard read restrictions. Boundaries: No user data, Orca workers, or network.
"""
import json
import os
from pathlib import Path
import re
import runpy
import sys
import tempfile
import unittest
from decimal import Decimal, ROUND_HALF_UP, localcontext


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import prepare_shard_evaluation as evaluation
import read_review_snapshot_mcp as mcp


class PrepareShardEvaluationTests(unittest.TestCase):
    def test_views_cover_the_same_candidate_without_cross_shard_reads(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "evaluation"
            task_ids = {
                "baseline_task": "task_baseline",
                "pricing_task": "task_pricing",
                "delivery_task": "task_delivery",
            }
            metadata = evaluation.prepare(output, "run_synthetic", task_ids)
            try:
                baseline_root = Path(metadata["lanes"]["baseline"]["snapshot"])
                pricing_root = Path(metadata["lanes"]["pricing"]["snapshot"])
                delivery_root = Path(metadata["lanes"]["delivery"]["snapshot"])
                candidate = metadata["candidate_id"]
                baseline = mcp.Snapshot(baseline_root, candidate)
                pricing = mcp.Snapshot(pricing_root, candidate, shard_view=True)
                delivery = mcp.Snapshot(delivery_root, candidate, shard_view=True)
                self.assertEqual(pricing.view_sha256, metadata["lanes"]["pricing"]["view_sha256"])
                self.assertEqual(delivery.view_sha256, metadata["lanes"]["delivery"]["view_sha256"])
                self.assertEqual(pricing.allowed_files | delivery.allowed_files, baseline.allowed_files)
                self.assertEqual(
                    pricing.allowed_files & delivery.allowed_files,
                    {"sequence.json", "requirements.md", "contracts.md"},
                )
                with self.assertRaisesRegex(ValueError, "outside the text allowlist"):
                    pricing.text_file("delivery.py")
                with self.assertRaisesRegex(ValueError, "outside the text allowlist"):
                    delivery.text_file("pricing.py")
                self.assertFalse((pricing_root / "delivery.py").exists())
                self.assertFalse((delivery_root / "pricing.py").exists())
                for lane in metadata["lanes"].values():
                    config = json.loads(Path(lane["config"]).read_text())
                    self.assertEqual(config["candidate_id"], candidate)
                    self.assertNotIn("price-half-up", config["review_instruction"])
                    self.assertNotIn("failed-send-retry", config["review_instruction"])
            finally:
                for snapshot in output.glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_refuses_to_overwrite_an_existing_output_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaises(FileExistsError):
                evaluation.prepare(Path(temporary), "run_synthetic", {})

    def test_clean_candidate_has_a_distinct_identity_and_no_seeded_defects(self):
        with tempfile.TemporaryDirectory() as temporary:
            tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                     "delivery_task": "task_delivery"}
            defective = evaluation.prepare(Path(temporary) / "defective", "run_synthetic", tasks)
            clean = evaluation.prepare(Path(temporary) / "clean", "run_synthetic", tasks, "clean")
            try:
                self.assertNotEqual(defective["candidate_id"], clean["candidate_id"])
                oracle = json.loads((Path(temporary) / "clean" / "oracle.json").read_text())
                self.assertEqual(oracle["defects"], [])
                self.assertEqual(oracle["candidate_id"], clean["candidate_id"])
            finally:
                for snapshot in Path(temporary).glob("*/*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_clean_candidate_satisfies_the_synthetic_price_and_delivery_cases(self):
        with tempfile.TemporaryDirectory() as temporary:
            tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                     "delivery_task": "task_delivery"}
            metadata = evaluation.prepare(Path(temporary) / "clean", "run_synthetic", tasks, "clean")
            root = Path(metadata["lanes"]["baseline"]["snapshot"])
            try:
                price = runpy.run_path(str(root / "pricing.py"))["discounted_cents"]
                deliver = runpy.run_path(str(root / "delivery.py"))["deliver_once"]
                cases = re.findall(r"cents=(\d+), percent=(\d+)", (root / "pricing-cases.md").read_text())
                self.assertEqual(len(cases), 180)
                pairs = [(int(cents), int(percent)) for cents, percent in cases]
                pairs.extend((cents, percent) for cents in (0, 1, 109, 2**53 + 1, 10**80 + 3)
                             for percent in range(101))
                with localcontext() as context:
                    context.prec = 120
                    for cents, percent in pairs:
                        expected = int((Decimal(cents) * Decimal(100 - percent) / Decimal(100))
                                       .quantize(Decimal(1), rounding=ROUND_HALF_UP))
                        self.assertEqual(price(cents, percent), expected, (cents, percent))
                for cents, percent in ((True, 0), (0, True), (-1, 0), (0, -1), (0, 101),
                                       (1.0, 0), (1, None), ("1", 0)):
                    with self.assertRaises(ValueError):
                        price(cents, percent)

                cases = re.findall(r"prior=(absent|present), first=(success|error), retry=(no|yes)",
                                   (root / "delivery-cases.md").read_text())
                self.assertEqual(len(cases), 180)
                for prior, first, retry in cases:
                    delivered = {"event"} if prior == "present" else set()
                    calls = []

                    def send(event):
                        calls.append(event)
                        if first == "error" and len(calls) == 1:
                            raise RuntimeError("transient")

                    if prior == "present":
                        self.assertFalse(deliver("event", delivered, send))
                    elif first == "error":
                        with self.assertRaises(RuntimeError):
                            deliver("event", delivered, send)
                        self.assertNotIn("event", delivered)
                    else:
                        self.assertTrue(deliver("event", delivered, send))
                    if retry == "yes":
                        self.assertEqual(deliver("event", delivered, send), prior == "absent" and first == "error")
                    self.assertEqual(len(calls), 0 if prior == "present" else 2 if first == "error" and retry == "yes" else 1)
                    self.assertEqual("event" in delivered, prior == "present" or first == "success" or retry == "yes")
            finally:
                for snapshot in (Path(temporary) / "clean").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_lane_configs_match_production_acp_deadline_defaults(self):
        with tempfile.TemporaryDirectory() as temporary:
            tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                     "delivery_task": "task_delivery"}
            metadata = evaluation.prepare(Path(temporary) / "evaluation", "run_synthetic", tasks)
            try:
                for lane in metadata["lanes"].values():
                    config = json.loads(Path(lane["config"]).read_text())
                    self.assertEqual(config["review_deadline_seconds"], 1500)
                    self.assertEqual(config["review_idle_seconds"], 300)
                    self.assertEqual(config["audit_deadline_seconds"], 600)
                    self.assertEqual(config["audit_idle_seconds"], 240)
            finally:
                for snapshot in (Path(temporary) / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)


if __name__ == "__main__":
    unittest.main()
