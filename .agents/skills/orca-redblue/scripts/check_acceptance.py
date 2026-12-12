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
from decimal import Decimal
from pathlib import Path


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

    return json.loads(raw, object_pairs_hook=unique_keys, parse_float=Decimal,
                      parse_constant=invalid_constant)


def validate_cases(cases):
    if not isinstance(cases, list) or not cases:
        raise ValueError("Expected a nonempty list of cases")
    names = set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"case", "path", "expect"}:
            raise ValueError("Expected case, path and expect")
        name, path, expected = case["case"], case["path"], case["expect"]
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


def compare(case, observed):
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
    if missing:
        result.update(status="UNVERIFIED", missing=missing)
    if mismatched:
        result.update(status="MISMATCH", mismatched=mismatched)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expectations", type=Path)
    parser.add_argument("observations", type=Path)
    args = parser.parse_args()
    try:
        cases = read_json(args.expectations.read_bytes())
        validate_cases(cases)
        raw = args.observations.read_bytes()
        observed = read_json(raw)
    except (OSError, ValueError, RecursionError):
        print("Could not read valid expectation and observation JSON. See the case format.", file=sys.stderr)
        return 2

    results = [compare(case, observed) for case in cases]
    print(json.dumps({"evidence_sha256": hashlib.sha256(raw).hexdigest(), "cases": results},
                     ensure_ascii=False, indent=2))
    return 0 if all(row["status"] == "MATCH" for row in results) else 1


if __name__ == "__main__":
    sys.exit(main())
