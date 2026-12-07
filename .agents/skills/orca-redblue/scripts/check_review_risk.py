#!/usr/bin/env python3
"""Purpose: Classify review risk from recorded task facts and a frozen code patch.

Inputs/Outputs: Read local metadata and an optional Git patch, then print the
risk, its triggers and the hashes that bind the result to those inputs.
Boundaries: Read-only. Does not dispatch reviewers, choose a model or approve
a candidate. The caller verifies the underlying business facts.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from check_acceptance import read_json


LEGACY_V1_RISK_FIELDS = (
    "access_or_privacy",
    "stored_data_or_compatibility",
    "async_state_or_retry",
    "public_contract_or_external_effect",
    "material_review_conflict",
)
INVARIANT_FIELD = "high_dimensional_decision_logic"
RISK_FIELDS = (*LEGACY_V1_RISK_FIELDS, INVARIANT_FIELD)
ROUND_FIELD = "confirmed_rework_rounds"
IRREVERSIBLE_RISK_FIELDS = (
    "access_or_privacy",
    "stored_data_or_compatibility",
    "public_contract_or_external_effect",
)
IRREVERSIBLE_PATCH_SIGNALS = frozenset({
    "sensitive_path",
    "permission",
    "data_format",
    "public_contract",
    "rename_or_copy",
})

CODE_SUFFIXES = frozenset({
    ".swift", ".m", ".mm", ".py", ".sql", ".sh", ".yml", ".yaml",
    ".json", ".plist", ".toml", ".proto", ".graphql", ".js", ".ts",
})
SENSITIVE_PATH_WORDS = frozenset({
    "acl", "auth", "authentication", "authorization", "billing", "credential",
    "credentials", "database", "deploy", "deployment", "encryption", "entitlement", "entitlements",
    "migration", "migrations", "openapi", "permission", "permissions",
    "persistence", "repository", "schema", "serialization", "sqlite",
})
CHANGE_SIGNALS = {
    "permission": re.compile(
        rb"\b(?:(?:check|require|verify|validate)[_ ]?(?:auth\w*|permissions?|token|signature)"
        rb"|allow[_ ]?anonymous|check[_ ]?ownership|authorization|permission_scope)\b", re.I
    ),
    "data_format": re.compile(
        rb"\b(?:(?:ALTER|CREATE|DROP)\s+TABLE|(?:ADD|DROP)\s+COLUMN|user_version"
        rb"|CodingKeys|schema[_ ]?version|(?:encode|decode)IfPresent)\b", re.I
    ),
    "async_or_retry": re.compile(
        rb"\b(?:withTaskCancellationHandler|Task\.checkCancellation|withChecked\w*Continuation"
        rb"|asyncio\.Lock|NSLock|SELECT[^\r\n]*\bFOR\s+UPDATE|ON\s+CONFLICT"
        rb"|idempotency(?:_?key)?|idempotent|retry_?policy)\b", re.I
    ),
    "public_contract": re.compile(
        rb"\b(?:APIRouter|URLRequest|HTTPMethod)\b|@\w+\.(?:get|post|put|patch|delete|route)\s*\("
    ),
}
ASSERTION = re.compile(
    rb"(?:\b(?:XCTAssert\w*|XCTFail|assert|self\.assert\w+)\b|(?<!\w)#(?:expect|require)\s*\()"
)


def metadata_triggers(raw, *, legacy_v1=False):
    metadata = read_json(raw) if isinstance(raw, (bytes, bytearray, str)) else raw
    active_fields = LEGACY_V1_RISK_FIELDS if legacy_v1 else RISK_FIELDS
    if not isinstance(metadata, dict) or metadata.keys() - {*active_fields, ROUND_FIELD}:
        raise ValueError("Expected only the documented risk fields")

    triggers = []
    for name in active_fields:
        value = metadata.get(name)
        if value is None:
            triggers.append(f"{name}:unknown")
        elif value is True:
            triggers.append(f"{name}:confirmed")
        elif value is not False:
            raise ValueError(f"{name} must be true, false or null")

    rounds = metadata.get(ROUND_FIELD)
    if rounds is None:
        triggers.append(f"{ROUND_FIELD}:unknown")
    elif type(rounds) is not int or rounds < 0:
        raise ValueError(f"{ROUND_FIELD} must be a nonnegative integer or null")
    elif rounds >= 2:
        triggers.append(f"{ROUND_FIELD}:multiple")

    rework_triggered = type(rounds) is int and rounds >= 2
    if legacy_v1:
        invariant_driven = rework_triggered
    else:
        invariant_driven = (metadata.get(INVARIANT_FIELD) is not False) or rework_triggered
    profile = "invariant_driven" if invariant_driven else "standard"
    return triggers, profile


def classify_governance_tier(metadata, profile, triggers):
    if profile == "standard":
        return "L1_standard", "none", "none"
    rounds = metadata.get(ROUND_FIELD)
    rework_triggered = type(rounds) is int and rounds >= 2
    escalate_l3 = (
        rework_triggered
        or rounds is None
        or any(metadata.get(field) is not False for field in IRREVERSIBLE_RISK_FIELDS)
        or any(trigger.rsplit(":", 1)[-1] in IRREVERSIBLE_PATCH_SIGNALS for trigger in triggers)
    )
    if escalate_l3:
        return "L3_full_contract", "enforced", "enforced"
    return "L2_scoped_invariant", "scoped_lite", "optional"


def changed_paths(raw):
    # Git filters numstat entries to the current directory when run below the repo root.
    root = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, check=False
    )
    cwd = os.fsdecode(root.stdout.rstrip(b"\n")) if root.returncode == 0 else None
    stat = subprocess.run(
        ["git", "apply", "--numstat", "-z", "-"], input=raw, cwd=cwd,
        capture_output=True, check=False,
    )
    if stat.returncode != 0 or not stat.stdout:
        raise ValueError("Expected a complete, nonempty Git patch")
    return [
        os.fsdecode(entry.split(b"\t", 2)[2])
        for entry in stat.stdout.split(b"\0") if entry
    ]


def patch_triggers(raw):
    header, *sections = re.split(rb"(?m)^diff --git ", raw)
    paths = changed_paths(raw)
    if header.strip() or len(paths) != len(sections):
        raise ValueError("Expected a raw Git diff with one section per file")

    triggers = []
    for path, section in zip(paths, sections):
        if re.search(rb"(?m)^(?:rename|copy) from ", section):
            triggers.append(f"{path}:rename_or_copy")
        if Path(path).suffix.lower() not in CODE_SUFFIXES:
            continue
        tokens = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", path)
        words = set(re.findall(r"[a-z0-9]+", tokens.lower()))
        if words & SENSITIVE_PATH_WORDS or path.startswith(".github/workflows/"):
            triggers.append(f"{path}:sensitive_path")

        added = re.findall(rb"(?m)^\+(?!\+\+)(.*)$", section)
        removed = re.findall(rb"(?m)^-(?!--)(.*)$", section)
        changed = b"\n".join(added + removed)
        for name, pattern in CHANGE_SIGNALS.items():
            if pattern.search(changed):
                triggers.append(f"{path}:{name}")
        if any(word in words for word in ("test", "tests", "uitests")):
            if sum(bool(ASSERTION.search(line)) for line in removed) > sum(
                bool(ASSERTION.search(line)) for line in added
            ):
                triggers.append(f"{path}:removed_assertion")
    return triggers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, choices=("plan", "code"))
    parser.add_argument("--metadata", required=True, type=Path)
    parser.add_argument("--patch", type=Path)
    parser.add_argument(
        "--legacy-v1",
        action="store_true",
        help="Accept the legacy 6-field v1 metadata schema for resumed pre-v2 Runs",
    )
    args = parser.parse_args()
    if (args.stage == "code") != (args.patch is not None):
        parser.error("--patch is required for code and only accepted for code")

    try:
        metadata_bytes = args.metadata.read_bytes()
        metadata = read_json(metadata_bytes)
        triggers, profile = metadata_triggers(metadata, legacy_v1=args.legacy_v1)
        report = {
            "stage": args.stage,
            "schema_version": "v1" if args.legacy_v1 else "v2",
            "profile": profile,
            "metadata_sha256": hashlib.sha256(metadata_bytes).hexdigest(),
        }
        if args.patch:
            patch = args.patch.read_bytes()
            triggers.extend(patch_triggers(patch))
            report["patch_sha256"] = hashlib.sha256(patch).hexdigest()
    except (OSError, ValueError, RecursionError) as error:
        print(f"Risk check unavailable: {error}", file=sys.stderr)
        return 2

    governance_tier, lock_mode, dc_mode = classify_governance_tier(metadata, profile, triggers)
    report.update(
        risk="elevated" if triggers else "standard",
        governance_tier=governance_tier,
        recommended_test_contract_lock_mode=lock_mode,
        recommended_decision_contract_mode=dc_mode,
        triggers=triggers,
    )
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
