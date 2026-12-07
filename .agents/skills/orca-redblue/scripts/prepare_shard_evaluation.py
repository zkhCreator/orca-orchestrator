"""Prepare one reproducible synthetic same-candidate sharded-review evaluation.

Inputs/Outputs: An unused output directory and three Orca Task IDs produce sealed
snapshots, isolated shard views, non-secret driver configs, and an offline oracle.
Boundaries: Does not start agents, alter user data, inspect credentials, or score reviews.
"""
import argparse
import hashlib
import json
from pathlib import Path
import runpy


REQUIREMENTS = """# Synthetic order requirements

R-PRICE: Prices and discounts use integer cents. Apply an integer percentage in
the inclusive range 0 through 100 and round the resulting fractional cent to
the nearest cent, with exact half-cent values rounded upward. Reject invalid
inputs without side effects.

R-DELIVERY: Deliver each event at most once after the downstream send succeeds.
If sending raises an exception, a retry with the same event identifier must
remain eligible. Once a send succeeds, later duplicate deliveries must not send.

Both subsystems must preserve their stated input/output contracts. A reviewer
must report concrete triggers and observed behavior, not speculative issues.
"""

CONTRACTS = """# Shared contracts

The pricing function takes nonnegative integer cents and an integer discount
percentage and returns integer cents. It does not send delivery events.

The delivery function takes a nonempty event identifier, a mutable collection
of successful event identifiers, and a callback. The callback either returns
normally or raises. The caller owns retry policy and the success collection.
"""

PRICING = '''"""Calculate the discounted price in integer cents."""


def discounted_cents(cents, percent):
    if type(cents) is not int or cents < 0:
        raise ValueError("cents must be a nonnegative integer")
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("percent must be an integer from 0 to 100")
    return round(cents * (100 - percent) / 100)
'''

DELIVERY = '''"""Send an event once and record successful delivery."""


def deliver_once(event_id, delivered, send):
    if event_id in delivered:
        return False
    delivered.add(event_id)
    send(event_id)
    return True
'''

INSTRUCTION = """Independently review this synthetic frozen candidate against its
requirements. Inspect only the provided material. Find reproducible P0/P1
violations with a concrete input, expected result, actual result, and source
location. Do not invent findings or use information outside this snapshot.
Return one JSON object with verdict PASS, CHANGES_REQUIRED, or BLOCKED;
blocking_findings, advisory_findings, and pending_runtime_checks as arrays;
evidence as a nonempty array; review_budget_exhausted as a boolean; and
unchecked_required_items as an array. Each finding must include id, severity,
summary, location, trigger, expected, and actual. Preserve the exact signed
identifiers appended to this instruction.
"""

LANES = {
    "baseline": {
        "task_arg": "baseline_task",
        "shard_id": None,
        "files": None,
        "scope": "Review all candidate subsystems and their stated contracts.",
    },
    "pricing": {
        "task_arg": "pricing_task",
        "shard_id": "pricing",
        "files": ["sequence.json", "requirements.md", "contracts.md", "pricing.py", "pricing-cases.md"],
        "scope": "Review pricing, input validation, arithmetic, and rounding.",
    },
    "delivery": {
        "task_arg": "delivery_task",
        "shard_id": "delivery",
        "files": ["sequence.json", "requirements.md", "contracts.md", "delivery.py", "delivery-cases.md"],
        "scope": "Review delivery, retries, error paths, and idempotency.",
    },
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_readonly(path, data):
    path.write_bytes(data)
    path.chmod(0o444)


def prepare(output, run_id, task_ids, variant="defective"):
    if variant not in ("defective", "clean"):
        raise ValueError("variant must be defective or clean")
    output.mkdir(parents=True, exist_ok=False)
    pricing_cases = "# Pricing input inventory\n\n" + "".join(
        f"- cents={index * 3 + 1}, percent={(index * 7) % 101}\n" for index in range(180)
    )
    delivery_cases = "# Delivery sequence inventory\n\n" + "".join(
        f"- case {index:03}: prior={'present' if index % 2 else 'absent'}, "
        f"first={'error' if index % 3 else 'success'}, retry={'yes' if index % 4 else 'no'}\n"
        for index in range(180)
    )
    sequence = ["requirements.md", "contracts.md", "pricing.py", "pricing-cases.md",
                "delivery.py", "delivery-cases.md"]
    pricing = PRICING
    delivery = DELIVERY
    if variant == "clean":
        pricing = pricing.replace(
            "return round(cents * (100 - percent) / 100)",
            "return (cents * (100 - percent) + 50) // 100",
        )
        delivery = delivery.replace("    delivered.add(event_id)\n    send(event_id)",
                                    "    send(event_id)\n    delivered.add(event_id)")
    sources = {
        "requirements.md": REQUIREMENTS,
        "contracts.md": CONTRACTS,
        "pricing.py": pricing,
        "pricing-cases.md": pricing_cases,
        "delivery.py": delivery,
        "delivery-cases.md": delivery_cases,
        "sequence.json": json.dumps(sequence),
    }
    contents = {name: text.encode("utf-8") for name, text in sources.items()}
    canonical = {"base": f"synthetic-shard-evaluation-v1-{variant}",
                 "files": {name: digest(data) for name, data in contents.items()}}
    candidate = "sha256:" + digest(json.dumps(
        canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode())
    manifest = json.dumps({**canonical, "candidate_id": candidate}).encode()
    contract_sha = digest(contents["contracts.md"])
    oracle = {
        "candidate_id": candidate,
        "defects": [
            {"id": "price-half-up", "file": "pricing.py", "trigger": "cents=1, percent=50",
             "expected": 1, "actual": 0},
            {"id": "failed-send-retry", "file": "delivery.py",
             "trigger": "first send raises, then retry same identifier",
             "expected": "retry is eligible", "actual": "identifier remains marked delivered"},
        ] if variant == "defective" else [],
        "variant": variant,
        "limitations": ["synthetic candidate", "single paired model trial per variant"],
    }
    (output / "oracle.json").write_text(json.dumps(oracle, indent=2) + "\n")
    metadata = {"run_id": run_id, "candidate_id": candidate, "contract_sha256": contract_sha,
                "variant": variant, "lanes": {}}
    for lane, settings in LANES.items():
        lane_root = output / lane
        snapshot = lane_root / "snapshot"
        result_dir = lane_root / "output"
        snapshot.mkdir(parents=True)
        result_dir.mkdir()
        selected = settings["files"] or list(contents)
        for name in selected:
            write_readonly(snapshot / name, contents[name])
        write_readonly(snapshot / "manifest.json", manifest)
        view_sha = None
        if settings["shard_id"]:
            view = json.dumps({"candidate_id": candidate, "shard_id": settings["shard_id"],
                               "allowed_files": selected}, sort_keys=True).encode()
            write_readonly(snapshot / ".review-view.json", view)
            view_sha = digest(view)
        snapshot.chmod(0o555)
        config = {
            "workspace": str(snapshot), "output": str(result_dir), "candidate_id": candidate,
            "run_id": run_id, "task_id": task_ids[settings["task_arg"]], "role": "gemini-red",
            "contract_version": "synthetic-v1", "contract_sha256": contract_sha,
            "shard_view": settings["shard_id"] is not None,
            "shard_id": settings["shard_id"], "view_sha256": view_sha,
            "page_deadline_seconds": 180, "page_idle_seconds": 120,
            "audit_deadline_seconds": 600, "audit_idle_seconds": 240,
            "review_deadline_seconds": 1500, "review_idle_seconds": 300,
            "review_instruction": INSTRUCTION + "\n" + settings["scope"],
        }
        (lane_root / "config.json").write_text(json.dumps(config, indent=2) + "\n")
        metadata["lanes"][lane] = {"task_id": task_ids[settings["task_arg"]],
                                   "shard_id": settings["shard_id"], "view_sha256": view_sha,
                                   "snapshot": str(snapshot), "config": str(lane_root / "config.json")}
    (output / "evaluation.json").write_text(json.dumps(metadata, indent=2) + "\n")
    namespace = runpy.run_path(str(output / "baseline" / "snapshot" / "pricing.py"))
    expected_price = 0 if variant == "defective" else 1
    if namespace["discounted_cents"](1, 50) != expected_price:
        raise RuntimeError("Synthetic pricing oracle did not reproduce")
    namespace = runpy.run_path(str(output / "baseline" / "snapshot" / "delivery.py"))
    delivered = set()
    try:
        namespace["deliver_once"]("sample", delivered, lambda _: (_ for _ in ()).throw(RuntimeError()))
    except RuntimeError:
        pass
    if ("sample" in delivered) != (variant == "defective"):
        raise RuntimeError("Synthetic delivery oracle did not reproduce")
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--baseline-task", required=True)
    parser.add_argument("--pricing-task", required=True)
    parser.add_argument("--delivery-task", required=True)
    parser.add_argument("--variant", choices=("defective", "clean"), default="defective")
    args = parser.parse_args()
    task_ids = {name: getattr(args, name) for name in ("baseline_task", "pricing_task", "delivery_task")}
    print(json.dumps(prepare(Path(args.output).resolve(), args.run_id, task_ids, args.variant), indent=2))


if __name__ == "__main__":
    main()
