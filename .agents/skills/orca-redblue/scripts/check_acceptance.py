#!/usr/bin/env python3
"""Compare predeclared case expectations with fields in one local observation record.

Each case points into an existing JSON report. Read both files without changing
them. Report field names and the observation file digest so a reviewer can
check the source. The caller establishes the candidate, target and provenance.
"""
import argparse
import hashlib
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path


def parse_decimal(raw_str):
    try:
        val = Decimal(raw_str)
    except InvalidOperation as exc:
        raise ValueError("Invalid JSON number") from exc
    if not val.is_finite() or abs(val.adjusted()) > 1000:
        raise ValueError("JSON number out of supported precision bounds")
    return val


def parse_bounded_int(raw_str):
    if len(raw_str) > 1024:
        raise ValueError("JSON integer exceeds maximum digit limit")
    return int(raw_str)


def read_json(raw):
    def unique_keys(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    def invalid_constant(_):
        raise ValueError("Invalid JSON number")

    return json.loads(
        raw,
        object_pairs_hook=unique_keys,
        parse_float=parse_decimal,
        parse_int=parse_bounded_int,
        parse_constant=invalid_constant,
    )


def validate_cases(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError("Expected a nonempty list of cases")
    names = set()
    for case in cases:
        if (
            not isinstance(case, dict)
            or not {"case", "path", "expect"}.issubset(case)
            or (set(case) - {"case", "path", "expect", "rule_ids"})
        ):
            raise ValueError("Expected case, path and expect")
        name, path, expected = case["case"], case["path"], case["expect"]
        if "rule_ids" in case and case["rule_ids"] is not None:
            rule_ids = case["rule_ids"]
            if (
                not isinstance(rule_ids, list)
                or not rule_ids
                or not all(isinstance(r, str) and r.strip() for r in rule_ids)
            ):
                raise ValueError("Expected non-empty list of rule IDs")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError("Each case needs a unique name")
        names.add(name)
        if not isinstance(path, list) or not all(
            isinstance(step, str) or (type(step) is int and step >= 0) for step in path
        ):
            raise ValueError("Invalid observation path")
        if not isinstance(expected, dict) or not expected or any(
            isinstance(value, (list, dict)) for value in expected.values()
        ):
            raise ValueError("Expected named fields with scalar values")


def compare(case, observed, *, authorized_rule_ids=None):
    record = observed
    for step in case["path"]:
        if isinstance(record, dict) and isinstance(step, str) and step in record:
            record = record[step]
        elif isinstance(record, list) and type(step) is int and step < len(record):
            record = record[step]
        else:
            record = None
            break

    missing, mismatched = [], []
    for key, expected in case["expect"].items():
        if not isinstance(record, dict) or key not in record:
            missing.append(key)
            continue
        actual = record[key]
        if actual != expected or isinstance(actual, bool) != isinstance(expected, bool):
            mismatched.append(key)

    result = {"case": case["case"], "status": "MATCH"}
    clean_rule_ids = None
    if case.get("rule_ids") is not None:
        clean_rule_ids = [r.strip() for r in case["rule_ids"]]
        result["rule_ids"] = clean_rule_ids
    if authorized_rule_ids is not None and clean_rule_ids:
        invalid_rule_ids = [r for r in clean_rule_ids if r not in authorized_rule_ids]
        if invalid_rule_ids:
            result["status"] = "UNVERIFIED"
            result["invalid_rule_ids"] = invalid_rule_ids
    if missing:
        result.update(status="UNVERIFIED", missing=missing)
    if mismatched:
        result.update(status="MISMATCH", mismatched=mismatched)
    return result


def load_authorized_rule_ids(contract_bytes):
    script_dir = str(Path(__file__).resolve().parent)
    if script_dir not in sys.path:
        sys.path.insert(0, script_dir)
    from check_decision_contract import authorized_target_ids, parse_and_validate_contract

    contract = parse_and_validate_contract(contract_bytes)
    return hashlib.sha256(contract_bytes).hexdigest(), authorized_target_ids(contract)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expectations", type=Path)
    parser.add_argument("observations", type=Path)
    parser.add_argument(
        "--contract",
        type=Path,
        default=None,
        help="Optional decision contract JSON to verify rule_ids exist and are authorized",
    )
    args = parser.parse_args()
    try:
        cases = read_json(args.expectations.read_bytes())
        validate_cases(cases)
        raw = args.observations.read_bytes()
        observed = read_json(raw)
        contract_sha = None
        authorized_rule_ids = None
        if args.contract is not None:
            contract_sha, authorized_rule_ids = load_authorized_rule_ids(args.contract.read_bytes())
        results = [compare(case, observed, authorized_rule_ids=authorized_rule_ids) for case in cases]
        payload = {"evidence_sha256": hashlib.sha256(raw).hexdigest(), "cases": results}
        if contract_sha is not None:
            payload["decision_contract_sha256"] = contract_sha
        output = json.dumps(payload, ensure_ascii=False, indent=2)
    except (OSError, ValueError, TypeError, RecursionError):
        print("Could not read valid expectation and observation JSON. See the case format.", file=sys.stderr)
        return 2

    print(output)
    return 0 if all(row["status"] == "MATCH" for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
