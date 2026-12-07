"""Verify benchmark aggregation, evidence binding, and fail-closed conditions.

Inputs/Outputs: Temporary synthetic records model completed and incomplete
workers. Boundaries: Does not claim model results or contact external services.
"""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import prepare_shard_evaluation as evaluation
import summarize_shard_evaluation as summary


class SummarizeShardEvaluationTests(unittest.TestCase):
    def make_results(self, root):
        tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                 "delivery_task": "task_delivery"}
        metadata = evaluation.prepare(root, "run_synthetic", tasks)
        times = {"baseline": (100.0, 120.0), "pricing": (100.0, 110.0), "delivery": (101.0, 113.0)}
        for lane, planned in metadata["lanes"].items():
            output = root / lane / "output"
            proof = {"run_id": metadata["run_id"], "task_id": planned["task_id"],
                     "dispatch_id": "ctx_" + lane, "candidate_id": metadata["candidate_id"],
                     "role": "gemini-red"}
            if planned["shard_id"] is not None:
                proof["shard_id"] = planned["shard_id"]
            receipt = {**proof, "contract_version": "synthetic-v1",
                       "contract_sha256": metadata["contract_sha256"], "verdict": "PASS",
                       "review_budget_exhausted": False, "unchecked_required_items": [],
                       "blocking_findings": [], "advisory_findings": [], "pending_runtime_checks": []}
            answer = json.dumps(receipt)
            (output / "receipt.txt").write_text(answer + "\n")
            route = {"candidate_id": metadata["candidate_id"], "model": "gemini-4-neon-xhigh",
                     "shard_id": planned["shard_id"], "view_sha256": planned["view_sha256"],
                     "formal_end_turn": True, "provider_truncation_hits": 0,
                     "driver_sha256": "a" * 64, "server_sha256": "b" * 64,
                     "answer_sha256": hashlib.sha256(answer.encode()).hexdigest(), "pages": 1}
            timing = {"process_started_epoch": times[lane][0], "receipt_ready_epoch": times[lane][1],
                      "outcome": "succeeded"}
            for filename, data in (("route.json", route), ("timing.json", timing),
                                   ("dispatch-proof.json", proof), ("delivery.json", {"ok": True})):
                (output / filename).write_text(json.dumps(data))
            (output / "snapshot-read-audit.jsonl").write_text(
                json.dumps({"rpc_frame_bytes": 6999, "rpc_error": False}) + "\n"
            )
        return metadata

    def cleanup_snapshots(self, root):
        for snapshot in root.glob("*/snapshot"):
            os.chmod(snapshot, 0o700)

    def test_verified_results_measure_slowest_parallel_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                result = summary.summarize(root)
                self.assertTrue(result["all_verified"])
                self.assertEqual(result["timing"]["baseline_s"], 20)
                self.assertEqual(result["timing"]["parallel_shards_wall_s"], 13)
                self.assertTrue(result["timing"]["overlapping_baseline_and_shards"])
                self.assertTrue(result["timing"]["overlapping_shards"])
                self.assertEqual(result["timing"]["speedup_ratio"], 1.538)
            finally:
                self.cleanup_snapshots(root)

    def test_retained_attempt_override_and_nonoverlapping_timing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                original = root / "baseline" / "output"
                retry = root / "baseline" / "retry-output"
                original.rename(retry)
                timing_file = retry / "timing.json"
                timing = json.loads(timing_file.read_text())
                timing["process_started_epoch"] = 130
                timing["receipt_ready_epoch"] = 150
                timing_file.write_text(json.dumps(timing))
                result = summary.summarize(root, {"baseline": retry})
                self.assertTrue(result["all_verified"])
                self.assertFalse(result["timing"]["overlapping_baseline_and_shards"])
                self.assertTrue(result["timing"]["overlapping_shards"])
                self.assertFalse(summary.summarize(root)["all_verified"])
                with self.assertRaisesRegex(ValueError, "Unknown evaluation lane"):
                    summary.summarize(root, {"unexpected": retry})
            finally:
                self.cleanup_snapshots(root)

    def test_nonoverlapping_shards_do_not_produce_a_parallel_speedup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                timing_file = root / "delivery" / "output" / "timing.json"
                timing = json.loads(timing_file.read_text())
                timing["process_started_epoch"] = 121
                timing["receipt_ready_epoch"] = 131
                timing_file.write_text(json.dumps(timing))
                result = summary.summarize(root)
                self.assertFalse(result["timing"]["overlapping_shards"])
                self.assertFalse(result["all_verified"])
                self.assertIsNone(result["timing"]["speedup_ratio"])
            finally:
                self.cleanup_snapshots(root)

    def test_wrong_view_and_oversized_frames_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                route_file = root / "pricing" / "output" / "route.json"
                route = json.loads(route_file.read_text())
                route["view_sha256"] = "0" * 64
                route_file.write_text(json.dumps(route))
                audit_file = root / "delivery" / "output" / "snapshot-read-audit.jsonl"
                audit_file.write_text(json.dumps({"rpc_frame_bytes": 7001, "rpc_error": False}) + "\n")
                result = summary.summarize(root)
                self.assertFalse(result["all_verified"])
                self.assertIsNone(result["timing"]["speedup_ratio"])
                self.assertFalse(result["lanes"]["pricing"]["identity_verified"])
                self.assertEqual(result["lanes"]["delivery"]["oversized_rpc_frames"], 1)
            finally:
                self.cleanup_snapshots(root)

    def test_only_declared_discovery_fallback_is_excluded_from_errors(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                audit_file = root / "pricing" / "output" / "snapshot-read-audit.jsonl"
                audit_file.write_text("\n".join(json.dumps(entry) for entry in [
                    {"rpc_frame_bytes": 100, "rpc_error": True, "rpc_expected_fallback": True,
                     "rpc_method": "server/discover", "rpc_error_code": -32601},
                    {"rpc_frame_bytes": 6000, "rpc_error": False, "rpc_expected_fallback": False},
                ]) + "\n")
                result = summary.summarize(root)
                self.assertTrue(result["all_verified"])
                self.assertEqual(result["lanes"]["pricing"]["rpc_expected_fallbacks"], 1)
                audit_file.write_text(json.dumps({"rpc_frame_bytes": 100, "rpc_error": True}) + "\n")
                self.assertFalse(summary.summarize(root)["all_verified"])
            finally:
                self.cleanup_snapshots(root)

    def test_transport_changes_between_lanes_fail_comparison(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                route_file = root / "pricing" / "output" / "route.json"
                route = json.loads(route_file.read_text())
                route["server_sha256"] = "c" * 64
                route_file.write_text(json.dumps(route))
                result = summary.summarize(root)
                self.assertFalse(result["matching_transport_builds"])
                self.assertFalse(result["all_verified"])
            finally:
                self.cleanup_snapshots(root)

    def test_missing_receipt_is_not_reported_as_a_verified_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "evaluation"
            self.make_results(root)
            try:
                (root / "delivery" / "output" / "receipt.txt").unlink()
                result = summary.summarize(root)
                self.assertFalse(result["all_verified"])
                self.assertIn("receipt.txt", result["lanes"]["delivery"]["missing"])
                self.assertNotIn("timing", result)
            finally:
                self.cleanup_snapshots(root)


if __name__ == "__main__":
    unittest.main()
