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


RISK_FIELDS = (
    "access_or_privacy",
    "stored_data_or_compatibility",
    "async_state_or_retry",
    "public_contract_or_external_effect",
    "material_review_conflict",
)
ROUND_FIELD = "confirmed_rework_rounds"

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
ASSERTION = re.compile(rb"\b(?:XCTAssert\w*|XCTFail|assert|self\.assert\w+)\b")


def metadata_triggers(raw):
    metadata = read_json(raw)
    if not isinstance(metadata, dict) or metadata.keys() - {*RISK_FIELDS, ROUND_FIELD}:
        raise ValueError("Expected only the documented risk fields")

    triggers = []
    for name in RISK_FIELDS:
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
    return triggers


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
    args = parser.parse_args()
    if (args.stage == "code") != (args.patch is not None):
        parser.error("--patch is required for code and only accepted for code")

    try:
        metadata = args.metadata.read_bytes()
        triggers = metadata_triggers(metadata)
        report = {"stage": args.stage, "metadata_sha256": hashlib.sha256(metadata).hexdigest()}
        if args.patch:
            patch = args.patch.read_bytes()
            triggers.extend(patch_triggers(patch))
            report["patch_sha256"] = hashlib.sha256(patch).hexdigest()
    except (OSError, ValueError) as error:
        print(f"Risk check unavailable: {error}", file=sys.stderr)
        return 2

    report.update(risk="elevated" if triggers else "standard", triggers=triggers)
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
