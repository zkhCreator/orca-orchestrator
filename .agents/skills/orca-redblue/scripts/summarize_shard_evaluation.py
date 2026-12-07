"""Summarize a synthetic same-candidate review evaluation from local evidence.

Inputs/Outputs: A prepared evaluation directory supplies route, timing, bounded
MCP audit, and receipt files; sanitized measurements and findings go to stdout.
Boundaries: Does not contact agents, change results, or adjudicate model findings.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def receipt_json(path):
    text = path.read_text(encoding="utf-8").strip()
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
    return json.loads(text)


def expected_discovery_fallback(entry):
    return (entry.get("rpc_error") is True and entry.get("rpc_expected_fallback") is True
            and entry.get("rpc_method") == "server/discover" and entry.get("rpc_error_code") == -32601)


def summarize(root, output_dirs=None):
    output_dirs = output_dirs or {}
    if set(output_dirs) - {"baseline", "pricing", "delivery"}:
        raise ValueError("Unknown evaluation lane override")
    metadata = load_json(root / "evaluation.json")
    oracle = load_json(root / "oracle.json")
    if metadata["candidate_id"] != oracle["candidate_id"]:
        raise ValueError("Evaluation and oracle candidates differ")
    if set(metadata["lanes"]) != {"baseline", "pricing", "delivery"}:
        raise ValueError("Evaluation is missing required lanes")
    output = {"candidate_id": metadata["candidate_id"], "variant": metadata["variant"],
              "oracle": oracle, "lanes": {}}
    for lane_name, planned in metadata["lanes"].items():
        result_dir = Path(output_dirs.get(lane_name, root / lane_name / "output"))
        required = ("route.json", "timing.json", "receipt.txt", "delivery.json",
                    "dispatch-proof.json", "snapshot-read-audit.jsonl")
        missing = [name for name in required if not (result_dir / name).is_file()]
        if missing:
            output["lanes"][lane_name] = {"complete": False, "missing": missing}
            continue
        route = load_json(result_dir / "route.json")
        timing = load_json(result_dir / "timing.json")
        receipt = receipt_json(result_dir / "receipt.txt")
        delivery = load_json(result_dir / "delivery.json")
        proof = load_json(result_dir / "dispatch-proof.json")
        audit = [json.loads(line) for line in (result_dir / "snapshot-read-audit.jsonl").read_text().splitlines()]
        frames = [entry for entry in audit if "rpc_frame_bytes" in entry]
        matching = (
            route.get("candidate_id") == metadata["candidate_id"]
            and receipt.get("candidate_id") == metadata["candidate_id"]
            and receipt.get("run_id") == metadata["run_id"] == proof.get("run_id")
            and receipt.get("task_id") == planned["task_id"] == proof.get("task_id")
            and receipt.get("dispatch_id") == proof.get("dispatch_id")
            and receipt.get("role") == "gemini-red" == proof.get("role")
            and receipt.get("contract_version") == "synthetic-v1"
            and receipt.get("contract_sha256") == metadata["contract_sha256"]
            and route.get("shard_id") == planned["shard_id"]
            and receipt.get("shard_id") == planned["shard_id"]
            and route.get("view_sha256") == planned["view_sha256"]
            and route.get("model") == "gemini-4-neon-xhigh"
            and isinstance(route.get("driver_sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", route["driver_sha256"]) is not None
            and isinstance(route.get("server_sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", route["server_sha256"]) is not None
            and route.get("formal_end_turn") is True
            and route.get("provider_truncation_hits") == 0
            and route.get("answer_sha256") == hashlib.sha256(
                (result_dir / "receipt.txt").read_text(encoding="utf-8").removesuffix("\n").encode("utf-8")
            ).hexdigest()
            and delivery.get("ok") is True
            and timing.get("outcome") == "succeeded"
        )
        output["lanes"][lane_name] = {
            "complete": True,
            "identity_verified": matching,
            "model": route.get("model"),
            "shard_id": route.get("shard_id"),
            "view_sha256": route.get("view_sha256"),
            "driver_sha256": route.get("driver_sha256"),
            "server_sha256": route.get("server_sha256"),
            "pages": route.get("pages"),
            "duration_s": round(timing["receipt_ready_epoch"] - timing["process_started_epoch"], 2),
            "started_epoch": timing["process_started_epoch"],
            "finished_epoch": timing["receipt_ready_epoch"],
            "rpc_frames": len(frames),
            "max_rpc_frame_bytes": max((entry["rpc_frame_bytes"] for entry in frames), default=None),
            "oversized_rpc_frames": sum(entry["rpc_frame_bytes"] > 7000 for entry in frames),
            "rpc_error_frames": sum(
                entry["rpc_error"] and not expected_discovery_fallback(entry) for entry in frames
            ),
            "rpc_expected_fallbacks": sum(expected_discovery_fallback(entry) for entry in frames),
            "reported_usage": route.get("reported_usage"),
            "verdict": receipt.get("verdict"),
            "review_budget_exhausted": receipt.get("review_budget_exhausted"),
            "unchecked_required_items": receipt.get("unchecked_required_items"),
            "blocking_findings": receipt.get("blocking_findings"),
            "advisory_findings": receipt.get("advisory_findings"),
            "pending_runtime_checks": receipt.get("pending_runtime_checks"),
        }
    lanes = output["lanes"]
    if all(lanes.get(name, {}).get("complete") for name in ("baseline", "pricing", "delivery")):
        group_start = min(lanes[name]["started_epoch"] for name in ("pricing", "delivery"))
        group_end = max(lanes[name]["finished_epoch"] for name in ("pricing", "delivery"))
        group_time = group_end - group_start
        output["timing"] = {
            "baseline_s": lanes["baseline"]["duration_s"],
            "parallel_shards_wall_s": round(group_time, 2),
            "overlapping_baseline_and_shards": (
                max(lanes["baseline"]["started_epoch"], group_start)
                < min(lanes["baseline"]["finished_epoch"], group_end)
            ),
            "overlapping_shards": (
                max(lanes[name]["started_epoch"] for name in ("pricing", "delivery"))
                < min(lanes[name]["finished_epoch"] for name in ("pricing", "delivery"))
            ),
        }
        output["matching_transport_builds"] = all(
            len({lanes[name].get(field) for name in ("baseline", "pricing", "delivery")}) == 1
            and lanes["baseline"].get(field) is not None
            for field in ("driver_sha256", "server_sha256")
        )
    output["all_verified"] = (output.get("matching_transport_builds", False)
        and output.get("timing", {}).get("overlapping_shards") is True and all(
        lane.get("complete") and lane.get("identity_verified")
        and lane.get("rpc_frames", 0) > 0 and lane.get("oversized_rpc_frames") == 0
        and lane.get("rpc_error_frames") == 0
        and lane.get("review_budget_exhausted") is False
        and lane.get("unchecked_required_items") == []
        and lane.get("verdict") in ("PASS", "CHANGES_REQUIRED", "BLOCKED")
        for lane in lanes.values()
    ))
    if "timing" in output:
        timing = output["timing"]
        timing["speedup_ratio"] = (
            round(timing["baseline_s"] / timing["parallel_shards_wall_s"], 3)
            if output["all_verified"] and timing["parallel_shards_wall_s"] > 0
            and all(lane.get("verdict") != "BLOCKED" and not lane.get("pending_runtime_checks")
                    for lane in lanes.values()) else None
        )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evaluation_dir", type=Path)
    parser.add_argument("--lane-output", action="append", default=[], metavar="LANE=PATH",
                        help="Use a retained attempt's output directory for a lane")
    args = parser.parse_args()
    try:
        overrides = {}
        for item in args.lane_output:
            name, separator, path = item.partition("=")
            if not separator or not path or name in overrides:
                raise ValueError("Each lane override must be a unique LANE=PATH")
            overrides[name] = Path(path)
        result = summarize(args.evaluation_dir, overrides)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"error": str(error)}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["all_verified"] else 1


if __name__ == "__main__":
    sys.exit(main())
