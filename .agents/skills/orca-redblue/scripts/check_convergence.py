#!/usr/bin/env python3
"""Purpose: Evaluate formal review convergence gates, lock test contracts, and run preflight checks.

Inputs/Outputs: Read a JSON round state file (`evaluate`), hash locked test-contract files
(`test-contract-hash`), or inspect host free disk space and an optional Git patch (`preflight`),
printing deterministic JSON decisions to stdout.
Boundaries: Read-only and local-only. Does not dispatch Orca workers, modify Git state,
or infer reviewer identity outside the supplied receipt records.
"""
import argparse
from decimal import InvalidOperation
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_acceptance import read_json
from check_decision_contract import dumps_json, evaluate_contract


CANONICAL_ROLES = ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
GROUPS = {
    "group1": ("gemini-red", "gemini-blue"),
    "group2": ("astra-red", "astra-blue"),
}
VERDICTS = frozenset({"PASS", "CHANGES_REQUIRED", "BLOCKED", "CONDITIONAL_PASS_PENDING_EVIDENCE"})
SEVERITIES = frozenset({"P0", "P1", "P2", "P3"})
BLOCKING_SEVERITIES = frozenset({"P0", "P1"})
ADJUDICATIONS = frozenset({
    "confirmed_blocking",
    "downgraded_non_blocking",
    "ruled_out",
    "pending_verification",
})

STATE_REQUIRED = frozenset({"stage", "candidate_id", "round", "receipts"})
STATE_OPTIONAL = frozenset({
    "max_rounds",
    "max_same_root_reworks",
    "max_consecutive_infra_failures",
    "consecutive_infra_failures",
    "round_blocking_history",
    "same_root_rework_counts",
    "last_rejecting_group",
    "group1_passed_candidate_id",
    "slice_id",
    "review_shards",
    "invariant_driven",
    "invariant_spec_sha256",
    "test_contract_lock_mode",
    "locked_test_contract_sha256",
    "observed_test_contract_sha256",
    "test_contract_dispute_status",
    "test_contract_dispute_count",
    "max_test_contract_disputes",
    "matrix_evidence_sha256",
    "matrix_case_count",
    "sibling_audit_sha256",
    "audited_sibling_branches",
    "decision_contract_mode",
    "decision_contract_sha256",
    "decision_contract_verified_sha256",
    "decision_contract_version",
    "decision_contract_check_status",
    "decision_contract_frozen",
    "decision_contract_verified_stage",
    "decision_contract_g4_status",
    "open_semantic_questions",
    "test_contract_bound_decision_sha256",
    "rule_verification_evidence",
    "supplemental_evidence_closures",
})
TEST_CONTRACT_LOCK_MODES = frozenset({"enforced", "scoped_lite", "legacy_v2_lite"})
DISPUTE_STATUSES = frozenset({"open", "resolved_update_test", "resolved_fix_code"})
DECISION_CONTRACT_MODES = frozenset({"enforced", "optional"})
DECISION_CONTRACT_CHECK_STATUSES = frozenset({
    "pass",
    "fail_grounding",
    "fail_semantic",
    "fail_structural",
    "fail_freeze",
    "fail_verification",
    "unknown",
})
DECISION_CONTRACT_G4_STATUSES = frozenset({"PASS", "UNFROZEN", "FAIL"})
RULE_VERIF_STATUSES = frozenset({"PASS", "FAIL", "UNKNOWN", "NOT_RUN"})
QUESTION_REQUIRED = frozenset({"id", "rule_ids", "question", "risk", "blocking"})
QUESTION_RISKS = frozenset({"HIGH", "MEDIUM", "LOW"})
SHA256_HEX_RE = re.compile(r"\A[0-9a-f]{64}\Z")
MAX_MCP_READ_BYTES = 7000
EFFECTIVE_MCP_BUNDLE_PAGE_BYTES = 6500
RECEIPT_REQUIRED = frozenset({"role", "candidate_id", "verdict"})
RECEIPT_ALLOWED = RECEIPT_REQUIRED | {
    "shard_id",
    "findings",
    "contract_version",
    "contract_sha256",
    "review_budget_exhausted",
    "unchecked_required_items",
    "required_evidence_cases",
}
FINDING_ALLOWED = frozenset({
    "id",
    "severity",
    "adjudication",
    "outside_delta",
    "summary",
    "category",
    "rule_ids",
})
FINDING_CATEGORIES = frozenset({
    "missing_axis",
    "semantic_ambiguity",
    "contract_defect",
    "structural_error",
    "implementation_defect",
    "test_defect",
})
DECISION_OPTIONS = (
    "grant_closure_round",
    "accept_with_waivers",
    "split_scope",
    "abort_or_rearchitect",
)
EVIDENCE_CASE_STATUSES = frozenset({"MATCH", "MISMATCH", "UNVERIFIED"})
CLOSURE_REQUIRED = frozenset({"candidate_id", "evidence_sha256", "cases"})
CLOSURE_ALLOWED = CLOSURE_REQUIRED | {"contract_sha256"}
CLOSURE_CASE_REQUIRED = frozenset({"case", "status"})
CLOSURE_CASE_ALLOWED = CLOSURE_CASE_REQUIRED | {
    "rule_ids",
    "missing",
    "mismatched",
    "invalid_rule_ids",
    "evidence_ref",
}


def require_nonempty_str(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def require_int(value, field, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{field} must be an integer >= {minimum}")
    return value


def require_bool(value, field):
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return value


def require_sha256_hex(value, field):
    if not isinstance(value, str) or not SHA256_HEX_RE.fullmatch(value):
        raise ValueError(f"{field} must be a 64-character lowercase hex SHA-256 digest")
    return value


def require_nonempty_str_list(value, field):
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    return [require_nonempty_str(item, f"{field}[]") for item in value]


def normalize_role(raw_role):
    role_text = require_nonempty_str(raw_role, "receipt.role")
    slug = re.sub(r"[\s_-]+", "-", role_text.lower())
    if slug not in CANONICAL_ROLES:
        raise ValueError(f"Unknown reviewer role: {raw_role!r}")
    return slug


def validate_finding(raw_finding, role, verdict, *, shard_id=None):
    if not isinstance(raw_finding, dict) or raw_finding.keys() - FINDING_ALLOWED:
        raise ValueError("Finding contains unsupported fields or invalid structure")

    normalized = {"role": role}
    if shard_id is not None:
        normalized["shard_id"] = shard_id

    if "id" in raw_finding and raw_finding["id"] is not None:
        normalized["id"] = require_nonempty_str(raw_finding["id"], "finding.id")

    severity = None
    if "severity" in raw_finding and raw_finding["severity"] is not None:
        sev_text = require_nonempty_str(raw_finding["severity"], "finding.severity").upper()
        if sev_text not in SEVERITIES:
            raise ValueError(f"Unsupported finding severity: {raw_finding['severity']!r}")
        severity = sev_text
        normalized["severity"] = severity

    adjudication = None
    if "adjudication" in raw_finding and raw_finding["adjudication"] is not None:
        adj_text = require_nonempty_str(raw_finding["adjudication"], "finding.adjudication")
        if adj_text not in ADJUDICATIONS:
            raise ValueError(f"Unsupported adjudication value: {raw_finding['adjudication']!r}")
        adjudication = adj_text
        normalized["adjudication"] = adjudication

    if "outside_delta" in raw_finding and raw_finding["outside_delta"] is not None:
        if type(raw_finding["outside_delta"]) is not bool:
            raise ValueError("finding.outside_delta must be a boolean")
        normalized["outside_delta"] = raw_finding["outside_delta"]

    if "summary" in raw_finding and raw_finding["summary"] is not None:
        if not isinstance(raw_finding["summary"], str):
            raise ValueError("finding.summary must be a string")
        normalized["summary"] = raw_finding["summary"]

    if "category" in raw_finding and raw_finding["category"] is not None:
        cat_text = require_nonempty_str(raw_finding["category"], "finding.category").lower()
        if cat_text not in FINDING_CATEGORIES:
            raise ValueError(f"Unsupported finding category: {raw_finding['category']!r}")
        normalized["category"] = cat_text

    if "rule_ids" in raw_finding and raw_finding["rule_ids"] is not None:
        normalized["rule_ids"] = require_nonempty_str_list(raw_finding["rule_ids"], "finding.rule_ids")

    if adjudication == "ruled_out":
        bucket = "ruled_out"
    elif adjudication == "downgraded_non_blocking":
        bucket = "advisory"
    elif adjudication == "pending_verification":
        bucket = "pending"
    elif adjudication == "confirmed_blocking":
        bucket = "blocking"
    elif severity in BLOCKING_SEVERITIES:
        bucket = "blocking"
    elif severity in SEVERITIES:
        bucket = "advisory"
    else:
        bucket = "blocking" if verdict == "CHANGES_REQUIRED" else "advisory"

    return bucket, normalized


def classify_receipt(
    raw_receipt,
    expected_candidate_id,
    *,
    expected_contract_sha256=None,
    expected_contract_version=None,
    require_contract_binding=False,
    include_stale_reason=False,
):
    if not isinstance(raw_receipt, dict):
        raise ValueError("Each receipt must be a JSON object")
    if not RECEIPT_REQUIRED.issubset(raw_receipt) or (raw_receipt.keys() - RECEIPT_ALLOWED):
        raise ValueError("Receipt includes missing required fields or unsupported fields")

    role = normalize_role(raw_receipt["role"])
    candidate_id = require_nonempty_str(raw_receipt["candidate_id"], "receipt.candidate_id")
    verdict = require_nonempty_str(raw_receipt["verdict"], "receipt.verdict").upper()
    if verdict not in VERDICTS:
        raise ValueError(f"Unsupported verdict: {raw_receipt['verdict']!r}")

    shard_id = raw_receipt.get("shard_id")
    if shard_id is not None:
        shard_id = require_nonempty_str(shard_id, "receipt.shard_id")

    contract_version = raw_receipt.get("contract_version")
    if contract_version is not None:
        contract_version = require_nonempty_str(contract_version, "receipt.contract_version")

    contract_sha256 = raw_receipt.get("contract_sha256")
    if contract_sha256 is not None:
        contract_sha256 = require_sha256_hex(contract_sha256, "receipt.contract_sha256")

    if "review_budget_exhausted" in raw_receipt:
        review_budget_exhausted = require_bool(
            raw_receipt["review_budget_exhausted"], "receipt.review_budget_exhausted"
        )
    else:
        review_budget_exhausted = False

    if "unchecked_required_items" in raw_receipt and raw_receipt["unchecked_required_items"] is not None:
        unchecked_required_items = require_nonempty_str_list(
            raw_receipt["unchecked_required_items"], "receipt.unchecked_required_items"
        )
    else:
        unchecked_required_items = []

    raw_req_cases = raw_receipt.get("required_evidence_cases")
    if raw_req_cases is not None:
        required_evidence_cases = require_nonempty_str_list(
            raw_req_cases, "receipt.required_evidence_cases"
        )
        if len(set(required_evidence_cases)) != len(required_evidence_cases):
            raise ValueError("receipt.required_evidence_cases must not contain duplicates")
    else:
        required_evidence_cases = []

    raw_findings = raw_receipt.get("findings", [])
    if not isinstance(raw_findings, list):
        raise ValueError("receipt.findings must be a list")

    buckets = {"blocking": [], "advisory": [], "pending": [], "ruled_out": []}
    for raw_finding in raw_findings:
        bucket, item = validate_finding(raw_finding, role, verdict, shard_id=shard_id)
        buckets[bucket].append(item)

    if verdict != "CONDITIONAL_PASS_PENDING_EVIDENCE" and raw_req_cases is not None:
        raise ValueError(
            "receipt.required_evidence_cases is only allowed with verdict CONDITIONAL_PASS_PENDING_EVIDENCE"
        )
    if verdict == "CONDITIONAL_PASS_PENDING_EVIDENCE":
        if not required_evidence_cases:
            raise ValueError(
                "CONDITIONAL_PASS_PENDING_EVIDENCE requires non-empty receipt.required_evidence_cases"
            )
        if buckets["blocking"] or buckets["pending"] or review_budget_exhausted or unchecked_required_items:
            raise ValueError(
                "CONDITIONAL_PASS_PENDING_EVIDENCE cannot carry blocking/pending findings or incomplete review coverage"
            )

    stale_reason = None
    if candidate_id != expected_candidate_id:
        stale_reason = "candidate_id_mismatch"
    elif expected_contract_sha256 is not None:
        if contract_sha256 is None:
            if require_contract_binding:
                stale_reason = "missing_contract_sha256"
        elif contract_sha256 != expected_contract_sha256:
            stale_reason = "contract_sha256_mismatch"
    if stale_reason is None and expected_contract_version is not None:
        if contract_version is None:
            if require_contract_binding and expected_contract_sha256 is None:
                stale_reason = "missing_contract_version"
        elif contract_version != expected_contract_version:
            stale_reason = "contract_version_mismatch"

    if stale_reason is not None:
        stale_entry = {
            "role": role,
            "candidate_id": candidate_id,
            "verdict": verdict,
        }
        if include_stale_reason or stale_reason != "candidate_id_mismatch":
            stale_entry["stale_reason"] = stale_reason
        if shard_id is not None:
            stale_entry["shard_id"] = shard_id
        if contract_version is not None:
            stale_entry["contract_version"] = contract_version
        if contract_sha256 is not None:
            stale_entry["contract_sha256"] = contract_sha256
        return False, stale_entry

    incomplete = review_budget_exhausted or len(unchecked_required_items) > 0
    if verdict == "CONDITIONAL_PASS_PENDING_EVIDENCE":
        return True, {
            "role": role,
            "shard_id": shard_id,
            "verdict": verdict,
            "status": "conditional_pending_evidence",
            "required_evidence_cases": required_evidence_cases,
            "blocking": [],
            "advisory": buckets["advisory"],
            "pending": [],
            "ruled_out": buckets["ruled_out"],
            "unstructured_rejection": False,
            "incomplete_coverage": False,
            "review_budget_exhausted": False,
            "unchecked_required_items": [],
            "contract_version": contract_version,
            "contract_sha256": contract_sha256,
        }
    if verdict == "BLOCKED":
        return True, {
            "role": role,
            "shard_id": shard_id,
            "verdict": verdict,
            "status": "blocked",
            "blocking": [],
            "advisory": [],
            "pending": [],
            "ruled_out": [],
            "unstructured_rejection": False,
            "incomplete_coverage": incomplete,
            "review_budget_exhausted": review_budget_exhausted,
            "unchecked_required_items": unchecked_required_items,
            "contract_version": contract_version,
            "contract_sha256": contract_sha256,
        }

    unstructured = verdict == "CHANGES_REQUIRED" and len(raw_findings) == 0
    if buckets["pending"]:
        status = "pending_verification"
    elif buckets["blocking"] or unstructured:
        status = "changes_required"
    elif incomplete:
        status = "incomplete_coverage"
    elif verdict == "PASS":
        status = "satisfied"
    else:
        status = "satisfied_non_blocking"

    return True, {
        "role": role,
        "shard_id": shard_id,
        "verdict": verdict,
        "status": status,
        "blocking": buckets["blocking"],
        "advisory": buckets["advisory"],
        "pending": buckets["pending"],
        "ruled_out": buckets["ruled_out"],
        "unstructured_rejection": unstructured,
        "incomplete_coverage": incomplete,
        "review_budget_exhausted": review_budget_exhausted,
        "unchecked_required_items": unchecked_required_items,
        "contract_version": contract_version,
        "contract_sha256": contract_sha256,
    }


def validate_review_shards(raw_shards):
    if raw_shards is None:
        return {}
    if not isinstance(raw_shards, dict) or not raw_shards:
        raise ValueError("review_shards must be a non-empty object when provided")
    normalized = {}
    for raw_role, shard_list in raw_shards.items():
        role = normalize_role(raw_role)
        if role in normalized:
            raise ValueError(f"Duplicate role in review_shards: {role}")
        if not isinstance(shard_list, list):
            raise ValueError(f"review_shards[{role}] must be a list")
        clean_shards = [require_nonempty_str(s, f"review_shards[{role}][]") for s in shard_list]
        if not (2 <= len(clean_shards) <= 4):
            raise ValueError(f"review_shards[{role}] must contain 2 to 4 shards")
        if len(set(clean_shards)) != len(clean_shards):
            raise ValueError(f"Duplicate shard_id in review_shards[{role}]")
        normalized[role] = clean_shards
    return normalized


def synthesize_sharded_role(role, declared_shards, shard_map):
    shard_statuses = {sid: shard_map[sid]["status"] for sid in declared_shards if sid in shard_map}
    blocked_shards = [
        sid for sid in declared_shards
        if sid in shard_map and shard_map[sid]["status"] == "blocked"
    ]
    missing_shards = [sid for sid in declared_shards if sid not in shard_map]
    received = [shard_map[sid] for sid in declared_shards if sid in shard_map]

    advisory = [item for s in received for item in s["advisory"]]
    ruled_out = [item for s in received for item in s["ruled_out"]]

    if blocked_shards:
        review_budget_exhausted = any(s["review_budget_exhausted"] for s in received)
        unchecked_required_items = [item for s in received for item in s["unchecked_required_items"]]
        return True, {
            "role": role,
            "verdict": "BLOCKED",
            "status": "blocked",
            "blocking": [],
            "advisory": advisory,
            "pending": [],
            "ruled_out": ruled_out,
            "unstructured_rejection": False,
            "incomplete_coverage": review_budget_exhausted or bool(unchecked_required_items),
            "review_budget_exhausted": review_budget_exhausted,
            "unchecked_required_items": unchecked_required_items,
            "blocked_shards": blocked_shards,
            "shard_statuses": shard_statuses,
        }

    if missing_shards:
        return False, {
            "role": role,
            "received_count": len(received),
            "missing_shards": missing_shards,
            "shard_statuses": shard_statuses,
            "advisory": advisory,
            "ruled_out": ruled_out,
        }

    blocking = [item for s in received for item in s["blocking"]]
    pending = [item for s in received for item in s["pending"]]
    unstructured = any(s["unstructured_rejection"] for s in received)
    review_budget_exhausted = any(s["review_budget_exhausted"] for s in received)
    unchecked_required_items = [item for s in received for item in s["unchecked_required_items"]]
    incomplete = review_budget_exhausted or bool(unchecked_required_items)
    incomplete_shards = {
        sid: {
            "review_budget_exhausted": shard_map[sid]["review_budget_exhausted"],
            "unchecked_required_items": shard_map[sid]["unchecked_required_items"],
        }
        for sid in declared_shards
        if shard_map[sid]["incomplete_coverage"]
    }
    evidence_gap_shards = {
        sid: list(
            shard_map[sid].get("missing_evidence_cases")
            or shard_map[sid]["required_evidence_cases"]
        )
        for sid in declared_shards
        if shard_map[sid]["status"] == "conditional_pending_evidence"
    }
    closed_evidence_cases = sorted({
        cid
        for s in received
        for cid in s.get("closed_evidence_cases", [])
    })

    if pending:
        status = "pending_verification"
    elif blocking or unstructured:
        status = "changes_required"
    elif incomplete:
        status = "incomplete_coverage"
    elif evidence_gap_shards:
        status = "conditional_pending_evidence"
    elif all(s["status"] == "satisfied" for s in received):
        status = "satisfied"
    elif any(s["status"] == "satisfied_evidence_closed" for s in received):
        status = "satisfied_evidence_closed"
    else:
        status = "satisfied_non_blocking"

    verdict = "PASS"
    if status in ("changes_required", "pending_verification"):
        verdict = "CHANGES_REQUIRED"
    elif status == "conditional_pending_evidence":
        verdict = "CONDITIONAL_PASS_PENDING_EVIDENCE"

    result = {
        "role": role,
        "verdict": verdict,
        "status": status,
        "blocking": blocking,
        "advisory": advisory,
        "pending": pending,
        "ruled_out": ruled_out,
        "unstructured_rejection": unstructured,
        "incomplete_coverage": incomplete,
        "review_budget_exhausted": review_budget_exhausted,
        "unchecked_required_items": unchecked_required_items,
        "incomplete_shards": incomplete_shards,
        "shard_statuses": shard_statuses,
    }
    if evidence_gap_shards:
        result["evidence_gap_shards"] = evidence_gap_shards
        result["required_evidence_cases"] = sorted({
            cid for cases in evidence_gap_shards.values() for cid in cases
        })
    if closed_evidence_cases:
        result["closed_evidence_cases"] = closed_evidence_cases
    return True, result


def validate_supplemental_evidence_closures(raw_closures):
    if raw_closures is None:
        return []
    if not isinstance(raw_closures, list):
        raise ValueError("supplemental_evidence_closures must be a list")

    validated = []
    seen_cases = set()
    for idx, raw_closure in enumerate(raw_closures):
        prefix = f"supplemental_evidence_closures[{idx}]"
        if (
            not isinstance(raw_closure, dict)
            or not CLOSURE_REQUIRED.issubset(raw_closure)
            or (raw_closure.keys() - CLOSURE_ALLOWED)
        ):
            raise ValueError(f"{prefix} has missing required fields or unsupported fields")
        cid = require_nonempty_str(raw_closure["candidate_id"], f"{prefix}.candidate_id")
        evidence_sha256 = require_sha256_hex(
            raw_closure["evidence_sha256"], f"{prefix}.evidence_sha256"
        )
        contract_sha256 = raw_closure.get("contract_sha256")
        if contract_sha256 is not None:
            contract_sha256 = require_sha256_hex(contract_sha256, f"{prefix}.contract_sha256")

        raw_cases = raw_closure["cases"]
        if not isinstance(raw_cases, list) or not raw_cases:
            raise ValueError(f"{prefix}.cases must be a non-empty list")

        parsed_cases = []
        for cidx, raw_case in enumerate(raw_cases):
            cprefix = f"{prefix}.cases[{cidx}]"
            if (
                not isinstance(raw_case, dict)
                or not CLOSURE_CASE_REQUIRED.issubset(raw_case)
                or (raw_case.keys() - CLOSURE_CASE_ALLOWED)
            ):
                raise ValueError(f"{cprefix} has missing required fields or unsupported fields")
            case_id = require_nonempty_str(raw_case["case"], f"{cprefix}.case")
            if case_id in seen_cases:
                raise ValueError(f"Duplicate supplemental evidence case: {case_id}")
            seen_cases.add(case_id)

            status = require_nonempty_str(raw_case["status"], f"{cprefix}.status").upper()
            if status not in EVIDENCE_CASE_STATUSES:
                raise ValueError(f"{cprefix}.status unsupported: {raw_case['status']!r}")

            parsed_case = {"case": case_id, "status": status}
            for list_field in ("rule_ids", "missing", "mismatched", "invalid_rule_ids"):
                if list_field in raw_case and raw_case[list_field] is not None:
                    parsed_case[list_field] = require_nonempty_str_list(
                        raw_case[list_field], f"{cprefix}.{list_field}"
                    )
            if "evidence_ref" in raw_case and raw_case["evidence_ref"] is not None:
                parsed_case["evidence_ref"] = require_nonempty_str(
                    raw_case["evidence_ref"], f"{cprefix}.evidence_ref"
                )
            if status == "MATCH" and any(
                parsed_case.get(bad) for bad in ("missing", "mismatched", "invalid_rule_ids")
            ):
                raise ValueError(
                    f"{cprefix} with status MATCH cannot carry missing, mismatched, or invalid_rule_ids"
                )
            parsed_cases.append(parsed_case)

        entry = {
            "candidate_id": cid,
            "evidence_sha256": evidence_sha256,
            "cases": parsed_cases,
        }
        if contract_sha256 is not None:
            entry["contract_sha256"] = contract_sha256
        validated.append(entry)
    return validated


def resolve_conditional_receipt(parsed_receipt, closure_by_case):
    if parsed_receipt["status"] != "conditional_pending_evidence":
        return parsed_receipt

    req_cases = parsed_receipt["required_evidence_cases"]
    matched = []
    mismatched = []
    missing_ids = []
    for case_id in req_cases:
        entry = closure_by_case.get(case_id)
        if entry is None or entry["status"] == "UNVERIFIED":
            missing_ids.append(case_id)
        elif entry["status"] == "MISMATCH":
            mismatched.append(entry)
        else:
            matched.append(entry)

    resolved = dict(parsed_receipt)
    if mismatched:
        blocking = []
        role = parsed_receipt["role"]
        shard_id = parsed_receipt["shard_id"]
        for entry in mismatched:
            detail = (
                f" (mismatched fields: {', '.join(entry['mismatched'])})"
                if entry.get("mismatched")
                else ""
            )
            finding = {
                "role": role,
                "id": f"evidence-mismatch:{entry['case']}",
                "severity": "P1",
                "adjudication": "confirmed_blocking",
                "category": "implementation_defect",
                "summary": f"Supplemental acceptance evidence mismatched for required case {entry['case']}{detail}",
            }
            if shard_id is not None:
                finding["shard_id"] = shard_id
            if entry.get("rule_ids"):
                finding["rule_ids"] = list(entry["rule_ids"])
            blocking.append(finding)
        resolved.update(
            verdict="CHANGES_REQUIRED",
            status="changes_required",
            blocking=blocking,
            mismatched_evidence_cases=[entry["case"] for entry in mismatched],
        )
        if missing_ids:
            resolved["missing_evidence_cases"] = missing_ids
        return resolved

    if missing_ids:
        resolved["missing_evidence_cases"] = missing_ids
        if matched:
            resolved["closed_evidence_cases"] = [entry["case"] for entry in matched]
        return resolved

    resolved.update(
        verdict="PASS",
        status="satisfied_evidence_closed",
        closed_evidence_cases=[entry["case"] for entry in matched],
        closed_evidence_refs={entry["case"]: entry["evidence_sha256"] for entry in matched},
    )
    return resolved


def summarize_role_statuses(active, partial_sharded):
    deferred_followups = []
    ruled_out_findings = []
    role_statuses = {}
    for role in CANONICAL_ROLES:
        if role in active:
            role_statuses[role] = active[role]["status"]
            deferred_followups.extend(active[role]["advisory"])
            ruled_out_findings.extend(active[role]["ruled_out"])
        elif role in partial_sharded:
            if partial_sharded[role]["received_count"] > 0:
                role_statuses[role] = "waiting_shards"
            deferred_followups.extend(partial_sharded[role]["advisory"])
            ruled_out_findings.extend(partial_sharded[role]["ruled_out"])
    return role_statuses, deferred_followups, ruled_out_findings


def validate_semantic_questions(raw_questions):
    if raw_questions is None:
        return None
    if not isinstance(raw_questions, list):
        raise ValueError("open_semantic_questions must be a list")
    validated = []
    for idx, q in enumerate(raw_questions):
        if not isinstance(q, dict) or set(q.keys()) != QUESTION_REQUIRED:
            raise ValueError(f"open_semantic_questions[{idx}] must contain exact fields {sorted(QUESTION_REQUIRED)}")
        qid = require_nonempty_str(q["id"], f"open_semantic_questions[{idx}].id")
        rule_ids = require_nonempty_str_list(q["rule_ids"], f"open_semantic_questions[{idx}].rule_ids")
        question_text = require_nonempty_str(q["question"], f"open_semantic_questions[{idx}].question")
        risk = require_nonempty_str(q["risk"], f"open_semantic_questions[{idx}].risk").upper()
        if risk not in QUESTION_RISKS:
            raise ValueError(f"open_semantic_questions[{idx}].risk unsupported: {q['risk']!r}")
        blocking = require_bool(q["blocking"], f"open_semantic_questions[{idx}].blocking")
        validated.append({
            "id": qid,
            "rule_ids": rule_ids,
            "question": question_text,
            "risk": risk,
            "blocking": blocking,
        })
    return validated


def validate_state(raw_state, *, live_contract_report=None):
    if not isinstance(raw_state, dict):
        raise ValueError("State JSON must be an object")
    if not STATE_REQUIRED.issubset(raw_state) or (raw_state.keys() - (STATE_REQUIRED | STATE_OPTIONAL)):
        raise ValueError("State JSON contains missing required fields or unsupported fields")

    stage = require_nonempty_str(raw_state["stage"], "stage")
    if stage not in ("plan", "code"):
        raise ValueError("stage must be 'plan' or 'code'")

    candidate_id = require_nonempty_str(raw_state["candidate_id"], "candidate_id")
    round_num = require_int(raw_state["round"], "round", minimum=1)
    max_rounds = require_int(raw_state.get("max_rounds", 3), "max_rounds", minimum=1)
    max_same_root = require_int(
        raw_state.get("max_same_root_reworks", 2), "max_same_root_reworks", minimum=1
    )
    max_infra = require_int(
        raw_state.get("max_consecutive_infra_failures", 2),
        "max_consecutive_infra_failures",
        minimum=1,
    )
    infra_failures = require_int(
        raw_state.get("consecutive_infra_failures", 0),
        "consecutive_infra_failures",
        minimum=0,
    )

    history = raw_state.get("round_blocking_history", [])
    if not isinstance(history, list):
        raise ValueError("round_blocking_history must be a list")
    validated_history = [require_int(count, "round_blocking_history[]", minimum=0) for count in history]

    raw_counts = raw_state.get("same_root_rework_counts", {})
    if not isinstance(raw_counts, dict):
        raise ValueError("same_root_rework_counts must be an object")
    same_root_counts = {}
    for issue_id, count in raw_counts.items():
        clean_id = require_nonempty_str(issue_id, "same_root_rework_counts key")
        same_root_counts[clean_id] = require_int(count, f"same_root_rework_counts[{clean_id}]", minimum=0)

    last_rejecting = raw_state.get("last_rejecting_group")
    if last_rejecting is not None and last_rejecting not in ("group1", "group2"):
        raise ValueError("last_rejecting_group must be 'group1', 'group2', or null")

    g1_passed_cid = raw_state.get("group1_passed_candidate_id")
    if g1_passed_cid is not None:
        g1_passed_cid = require_nonempty_str(g1_passed_cid, "group1_passed_candidate_id")

    slice_id = raw_state.get("slice_id")
    if slice_id is not None:
        slice_id = require_nonempty_str(slice_id, "slice_id")

    review_shards = validate_review_shards(raw_state.get("review_shards"))

    if "invariant_driven" in raw_state:
        invariant_driven = require_bool(raw_state["invariant_driven"], "invariant_driven")
    else:
        invariant_driven = False

    invariant_spec_sha256 = raw_state.get("invariant_spec_sha256")
    if invariant_spec_sha256 is not None:
        invariant_spec_sha256 = require_sha256_hex(invariant_spec_sha256, "invariant_spec_sha256")

    if "test_contract_lock_mode" in raw_state:
        test_contract_lock_mode = require_nonempty_str(
            raw_state["test_contract_lock_mode"], "test_contract_lock_mode"
        )
    else:
        test_contract_lock_mode = "enforced"
    if test_contract_lock_mode not in TEST_CONTRACT_LOCK_MODES:
        raise ValueError("test_contract_lock_mode must be 'enforced', 'scoped_lite', or 'legacy_v2_lite'")

    locked_test_contract_sha256 = raw_state.get("locked_test_contract_sha256")
    if locked_test_contract_sha256 is not None:
        locked_test_contract_sha256 = require_sha256_hex(
            locked_test_contract_sha256, "locked_test_contract_sha256"
        )

    observed_test_contract_sha256 = raw_state.get("observed_test_contract_sha256")
    if observed_test_contract_sha256 is not None:
        observed_test_contract_sha256 = require_sha256_hex(
            observed_test_contract_sha256, "observed_test_contract_sha256"
        )

    dispute_status = raw_state.get("test_contract_dispute_status")
    if dispute_status is not None:
        dispute_status = require_nonempty_str(dispute_status, "test_contract_dispute_status")
        if dispute_status not in DISPUTE_STATUSES:
            raise ValueError(
                "test_contract_dispute_status must be 'open', 'resolved_update_test', 'resolved_fix_code', or null"
            )

    dispute_count = require_int(
        raw_state.get("test_contract_dispute_count", 0),
        "test_contract_dispute_count",
        minimum=0,
    )
    max_disputes = require_int(
        raw_state.get("max_test_contract_disputes", 1),
        "max_test_contract_disputes",
        minimum=1,
    )
    if dispute_status is not None and dispute_count < 1:
        raise ValueError("test_contract_dispute_status requires test_contract_dispute_count >= 1")

    matrix_evidence_sha256 = raw_state.get("matrix_evidence_sha256")
    if matrix_evidence_sha256 is not None:
        matrix_evidence_sha256 = require_sha256_hex(matrix_evidence_sha256, "matrix_evidence_sha256")

    matrix_case_count = raw_state.get("matrix_case_count")
    if matrix_case_count is not None:
        matrix_case_count = require_int(matrix_case_count, "matrix_case_count", minimum=0)

    sibling_audit_sha256 = raw_state.get("sibling_audit_sha256")
    if sibling_audit_sha256 is not None:
        sibling_audit_sha256 = require_sha256_hex(sibling_audit_sha256, "sibling_audit_sha256")

    audited_sibling_branches = raw_state.get("audited_sibling_branches")
    if audited_sibling_branches is not None:
        audited_sibling_branches = require_nonempty_str_list(
            audited_sibling_branches, "audited_sibling_branches"
        )

    if "decision_contract_mode" in raw_state:
        decision_contract_mode = require_nonempty_str(
            raw_state["decision_contract_mode"], "decision_contract_mode"
        )
    else:
        decision_contract_mode = "optional"
    if decision_contract_mode not in DECISION_CONTRACT_MODES:
        raise ValueError("decision_contract_mode must be 'enforced' or 'optional'")

    decision_contract_sha256 = raw_state.get("decision_contract_sha256")
    if decision_contract_sha256 is not None:
        decision_contract_sha256 = require_sha256_hex(
            decision_contract_sha256, "decision_contract_sha256"
        )

    decision_contract_verified_sha256 = raw_state.get("decision_contract_verified_sha256")
    if decision_contract_verified_sha256 is not None:
        decision_contract_verified_sha256 = require_sha256_hex(
            decision_contract_verified_sha256, "decision_contract_verified_sha256"
        )

    decision_contract_version = raw_state.get("decision_contract_version")
    if decision_contract_version is not None:
        decision_contract_version = require_nonempty_str(
            decision_contract_version, "decision_contract_version"
        )

    decision_contract_check_status = raw_state.get("decision_contract_check_status")
    if decision_contract_check_status is not None:
        decision_contract_check_status = require_nonempty_str(
            decision_contract_check_status, "decision_contract_check_status"
        )
        if decision_contract_check_status not in DECISION_CONTRACT_CHECK_STATUSES:
            raise ValueError(
                "decision_contract_check_status must be pass, fail_grounding, fail_semantic, "
                "fail_structural, fail_freeze, or unknown"
            )

    open_semantic_questions = validate_semantic_questions(raw_state.get("open_semantic_questions"))

    decision_contract_frozen = raw_state.get("decision_contract_frozen")
    if decision_contract_frozen is not None:
        decision_contract_frozen = require_bool(
            decision_contract_frozen, "decision_contract_frozen"
        )

    decision_contract_verified_stage = raw_state.get("decision_contract_verified_stage")
    if decision_contract_verified_stage is not None:
        decision_contract_verified_stage = require_nonempty_str(
            decision_contract_verified_stage, "decision_contract_verified_stage"
        )
        if decision_contract_verified_stage not in ("plan", "code"):
            raise ValueError("decision_contract_verified_stage must be 'plan' or 'code'")

    decision_contract_g4_status = raw_state.get("decision_contract_g4_status")
    if decision_contract_g4_status is not None:
        decision_contract_g4_status = require_nonempty_str(
            decision_contract_g4_status, "decision_contract_g4_status"
        ).upper()
        if decision_contract_g4_status not in DECISION_CONTRACT_G4_STATUSES:
            raise ValueError("decision_contract_g4_status must be 'PASS', 'UNFROZEN', or 'FAIL'")

    test_contract_bound_decision_sha256 = raw_state.get("test_contract_bound_decision_sha256")
    if test_contract_bound_decision_sha256 is not None:
        test_contract_bound_decision_sha256 = require_sha256_hex(
            test_contract_bound_decision_sha256, "test_contract_bound_decision_sha256"
        )

    rule_verification_evidence = raw_state.get("rule_verification_evidence")
    if rule_verification_evidence is not None:
        if not isinstance(rule_verification_evidence, dict):
            raise ValueError("rule_verification_evidence must be an object")
        rve_keys = set(rule_verification_evidence.keys())
        if not {"candidate_id", "results"}.issubset(rve_keys) or (
            rve_keys - {"candidate_id", "results", "contract_sha256"}
        ):
            raise ValueError("rule_verification_evidence has missing or unsupported fields")
        rve_cid = require_nonempty_str(
            rule_verification_evidence["candidate_id"], "rule_verification_evidence.candidate_id"
        )
        rve_sha = rule_verification_evidence.get("contract_sha256")
        if rve_sha is not None:
            rve_sha = require_sha256_hex(rve_sha, "rule_verification_evidence.contract_sha256")
        raw_results = rule_verification_evidence["results"]
        if not isinstance(raw_results, list) or not raw_results:
            raise ValueError("rule_verification_evidence.results must be a non-empty list")
        parsed_results = []
        seen_rve_rules = set()
        for idx, res in enumerate(raw_results):
            if not isinstance(res, dict) or set(res.keys()) != {"rule_id", "status", "evidence_ref"}:
                raise ValueError(
                    f"rule_verification_evidence.results[{idx}] must have exact keys rule_id, status, evidence_ref"
                )
            r_id = require_nonempty_str(
                res["rule_id"], f"rule_verification_evidence.results[{idx}].rule_id"
            )
            if r_id in seen_rve_rules:
                raise ValueError(f"Duplicate rule_id in rule_verification_evidence.results: {r_id}")
            seen_rve_rules.add(r_id)
            r_status = require_nonempty_str(
                res["status"], f"rule_verification_evidence.results[{idx}].status"
            ).upper()
            if r_status not in RULE_VERIF_STATUSES:
                raise ValueError(
                    f"rule_verification_evidence.results[{idx}].status unsupported: {res['status']!r}"
                )
            parsed_results.append({
                "rule_id": r_id,
                "status": r_status,
                "evidence_ref": require_nonempty_str(
                    res["evidence_ref"], f"rule_verification_evidence.results[{idx}].evidence_ref"
                ),
            })
        rule_verification_evidence = {
            "candidate_id": rve_cid,
            "contract_sha256": rve_sha,
            "results": parsed_results,
        }

    supplemental_evidence_closures = validate_supplemental_evidence_closures(
        raw_state.get("supplemental_evidence_closures")
    )

    expected_dc_sha = (
        live_contract_report["decision_contract_sha256"]
        if live_contract_report is not None
        else decision_contract_sha256
    )
    expected_dc_ver = (
        live_contract_report["contract_version"]
        if live_contract_report is not None
        else decision_contract_version
    )
    dc_active_in_state = (
        live_contract_report is not None
        or decision_contract_mode == "enforced"
        or any(
            v is not None
            for v in (
                decision_contract_sha256,
                decision_contract_verified_sha256,
                decision_contract_version,
                decision_contract_check_status,
                decision_contract_frozen,
                decision_contract_verified_stage,
                decision_contract_g4_status,
                open_semantic_questions,
                test_contract_bound_decision_sha256,
                rule_verification_evidence,
            )
        )
    )
    require_contract_binding = (
        live_contract_report is not None
        or expected_dc_sha is not None
        or expected_dc_ver is not None
    )

    raw_receipts = raw_state["receipts"]
    if not isinstance(raw_receipts, list):
        raise ValueError("receipts must be a list")

    active_receipts = {}
    sharded_receipts = {role: {} for role in review_shards}
    partial_sharded = {}
    shard_statuses = {}
    stale_receipts = []
    for raw_receipt in raw_receipts:
        is_active, parsed = classify_receipt(
            raw_receipt,
            candidate_id,
            expected_contract_sha256=expected_dc_sha,
            expected_contract_version=expected_dc_ver,
            require_contract_binding=require_contract_binding,
            include_stale_reason=dc_active_in_state,
        )
        if not is_active:
            stale_receipts.append(parsed)
            continue
        role = parsed["role"]
        shard_id = parsed["shard_id"]
        if role in review_shards:
            if shard_id is None:
                raise ValueError(f"Sharded role {role} requires receipt.shard_id")
            if shard_id not in review_shards[role]:
                raise ValueError(f"Unknown shard_id {shard_id!r} for role {role}")
            if shard_id in sharded_receipts[role]:
                raise ValueError(f"Duplicate active receipt for role {role} shard {shard_id}")
            sharded_receipts[role][shard_id] = parsed
        else:
            if shard_id is not None:
                raise ValueError(f"Unexpected shard_id for unsharded role: {role}")
            if role in active_receipts:
                raise ValueError(f"Duplicate active receipt for role: {role}")
            active_receipts[role] = parsed

    for role, declared_shards in review_shards.items():
        complete, synthesized = synthesize_sharded_role(role, declared_shards, sharded_receipts[role])
        shard_statuses[role] = synthesized["shard_statuses"]
        if complete:
            active_receipts[role] = synthesized
        else:
            partial_sharded[role] = synthesized

    return {
        "stage": stage,
        "candidate_id": candidate_id,
        "round": round_num,
        "max_rounds": max_rounds,
        "max_same_root_reworks": max_same_root,
        "max_consecutive_infra_failures": max_infra,
        "consecutive_infra_failures": infra_failures,
        "round_blocking_history": validated_history,
        "same_root_rework_counts": same_root_counts,
        "last_rejecting_group": last_rejecting,
        "group1_passed_candidate_id": g1_passed_cid,
        "slice_id": slice_id,
        "review_shards": review_shards,
        "partial_sharded": partial_sharded,
        "shard_statuses": shard_statuses,
        "invariant_driven": invariant_driven,
        "invariant_spec_sha256": invariant_spec_sha256,
        "test_contract_lock_mode": test_contract_lock_mode,
        "locked_test_contract_sha256": locked_test_contract_sha256,
        "observed_test_contract_sha256": observed_test_contract_sha256,
        "test_contract_dispute_status": dispute_status,
        "test_contract_dispute_count": dispute_count,
        "max_test_contract_disputes": max_disputes,
        "matrix_evidence_sha256": matrix_evidence_sha256,
        "matrix_case_count": matrix_case_count,
        "sibling_audit_sha256": sibling_audit_sha256,
        "audited_sibling_branches": audited_sibling_branches,
        "decision_contract_mode": decision_contract_mode,
        "decision_contract_sha256": decision_contract_sha256,
        "decision_contract_verified_sha256": decision_contract_verified_sha256,
        "decision_contract_version": decision_contract_version,
        "decision_contract_check_status": decision_contract_check_status,
        "decision_contract_frozen": decision_contract_frozen,
        "decision_contract_verified_stage": decision_contract_verified_stage,
        "decision_contract_g4_status": decision_contract_g4_status,
        "open_semantic_questions": open_semantic_questions,
        "test_contract_bound_decision_sha256": test_contract_bound_decision_sha256,
        "rule_verification_evidence": rule_verification_evidence,
        "supplemental_evidence_closures": supplemental_evidence_closures,
        "raw_sharded_receipts": sharded_receipts,
        "active_receipts": active_receipts,
        "stale_receipts": stale_receipts,
    }


def missing_invariant_prerequisites(state, *, verified_dc=None):
    if not state["invariant_driven"]:
        return []
    missing = []
    has_dc_spec = bool(verified_dc and verified_dc.get("decision_contract_sha256"))
    if state["invariant_spec_sha256"] is None and not has_dc_spec:
        missing.append("invariant_spec_sha256")
    if state["stage"] == "code":
        lock_mode = state["test_contract_lock_mode"]
        locked = state["locked_test_contract_sha256"]
        observed = state["observed_test_contract_sha256"]
        if lock_mode == "enforced":
            if locked is None:
                missing.append("locked_test_contract_sha256")
            if observed is None:
                missing.append("observed_test_contract_sha256")
            elif locked is not None and observed != locked:
                missing.append("test_contract_sha256_mismatch")
        elif lock_mode == "scoped_lite":
            if locked is not None:
                if observed is None:
                    missing.append("observed_test_contract_sha256")
                elif observed != locked:
                    missing.append("test_contract_sha256_mismatch")
        if state["matrix_evidence_sha256"] is None:
            missing.append("matrix_evidence_sha256")
        if state["matrix_case_count"] is None or state["matrix_case_count"] < 1:
            missing.append("matrix_case_count")
        if state["round"] >= 2:
            if state["sibling_audit_sha256"] is None:
                missing.append("sibling_audit_sha256")
            if not state["audited_sibling_branches"]:
                missing.append("audited_sibling_branches")
    return missing


def derive_live_contract_status(live_report, *, require_frozen=False):
    gates = live_report["gates"]
    if gates["G2"] == "UNKNOWN":
        return "unknown"
    if gates["G0"] == "FAIL":
        return "fail_grounding"
    if gates["G2"] == "FAIL":
        return "fail_structural"
    if gates["G1"] == "FAIL":
        return "fail_semantic"
    if gates["G4"] == "FAIL" or (
        require_frozen and (not live_report.get("frozen") or gates["G4"] != "PASS")
    ):
        return "fail_freeze"
    vf = live_report.get("verification_findings", {})
    if vf.get("failed_targets"):
        return "fail_verification"
    if require_frozen and vf.get("unknown_targets"):
        return "unknown"
    return "pass"


def evaluate_decision_contract_gate(state, live_contract_report):
    contract_fields_present = any(
        state[k] is not None
        for k in (
            "decision_contract_sha256",
            "decision_contract_verified_sha256",
            "decision_contract_version",
            "decision_contract_check_status",
            "decision_contract_frozen",
            "decision_contract_verified_stage",
            "decision_contract_g4_status",
            "test_contract_bound_decision_sha256",
            "rule_verification_evidence",
        )
    )
    contract_active = (
        live_contract_report is not None
        or state["decision_contract_mode"] == "enforced"
        or contract_fields_present
    )
    dc_active = contract_active or state["open_semantic_questions"] is not None
    if not dc_active:
        return False, [], [], None, [], {}, None

    prereq_errors = []
    active_sha = (
        live_contract_report["decision_contract_sha256"]
        if live_contract_report is not None
        else state["decision_contract_sha256"]
    )
    active_ver = (
        live_contract_report["contract_version"]
        if live_contract_report is not None
        else state["decision_contract_version"]
    )

    if live_contract_report is not None:
        if (
            state["decision_contract_sha256"] is not None
            and state["decision_contract_sha256"] != live_contract_report["decision_contract_sha256"]
        ):
            prereq_errors.append("decision_contract_sha256_mismatch")
        if (
            state["decision_contract_version"] is not None
            and state["decision_contract_version"] != live_contract_report["contract_version"]
        ):
            prereq_errors.append("decision_contract_version_mismatch")
        if (
            state["decision_contract_frozen"] is not None
            and state["decision_contract_frozen"] != live_contract_report["frozen"]
        ):
            prereq_errors.append("decision_contract_freeze_conflict")
        if (
            state["decision_contract_g4_status"] is not None
            and state["decision_contract_g4_status"] != live_contract_report["gates"]["G4"]
        ):
            prereq_errors.append("decision_contract_g4_conflict")

    if contract_active and active_sha is None:
        prereq_errors.append("decision_contract_sha256")

    if (
        state["decision_contract_verified_sha256"] is not None
        and active_sha is not None
        and state["decision_contract_verified_sha256"] != active_sha
    ):
        prereq_errors.append("decision_contract_stale_check")
    elif contract_active and live_contract_report is None:
        if state["decision_contract_verified_sha256"] is None:
            prereq_errors.append("decision_contract_verified_sha256")
        if state["decision_contract_check_status"] is None:
            prereq_errors.append("decision_contract_check_status")

    if contract_active and live_contract_report is None and state["stage"] == "code":
        if state["decision_contract_frozen"] is not True:
            prereq_errors.append("decision_contract_not_frozen")
        if state["decision_contract_g4_status"] != "PASS":
            prereq_errors.append("decision_contract_g4_not_passed")
        if state["decision_contract_verified_stage"] is None:
            prereq_errors.append("decision_contract_verified_stage")
        elif state["decision_contract_verified_stage"] != "code":
            prereq_errors.append("decision_contract_verified_stage_mismatch")

    live_status = (
        derive_live_contract_status(
            live_contract_report, require_frozen=(state["stage"] == "code")
        )
        if live_contract_report is not None
        else None
    )
    if (
        live_status is not None
        and state["decision_contract_check_status"] is not None
        and state["decision_contract_check_status"] != live_status
    ):
        prereq_errors.append("decision_contract_status_conflict")

    effective_status = (
        live_status if live_status is not None else state["decision_contract_check_status"]
    )

    if effective_status == "unknown":
        prereq_errors.append("decision_contract_check_unknown")
    elif effective_status == "fail_grounding":
        prereq_errors.append("decision_contract_grounding_failed")
    elif effective_status == "fail_structural":
        prereq_errors.append("decision_contract_structural_failed")
    elif effective_status == "fail_freeze":
        prereq_errors.append("decision_contract_not_frozen")

    failed_rule_ids = set()
    unknown_rule_ids = set()
    unknown_target_ids = set()
    incomplete_rule_ids = set()
    active_targets = set()
    required_targets = set()
    if live_contract_report is not None:
        vf = live_contract_report.get("verification_findings", {})
        active_targets.update(vf.get("active_targets", []))
        required_targets.update(vf.get("required_targets", []))
        if state["stage"] == "code":
            failed_rule_ids.update(vf.get("failed_targets", []))
            unknown_rule_ids.update(vf.get("unknown_targets", []))

    rve = state["rule_verification_evidence"]
    if rve is not None:
        if rve["candidate_id"] != state["candidate_id"]:
            prereq_errors.append("rule_verification_stale_candidate")
        if active_sha is not None and (
            rve["contract_sha256"] is None or rve["contract_sha256"] != active_sha
        ):
            prereq_errors.append("rule_verification_stale_contract")
        if live_contract_report is None:
            prereq_errors.append("rule_verification_requires_live_contract")
        else:
            for res in rve["results"]:
                rid = res["rule_id"]
                if rid not in active_targets:
                    unknown_target_ids.add(rid)
                    continue
                if res["status"] == "FAIL":
                    failed_rule_ids.add(rid)
                elif res["status"] == "UNKNOWN":
                    unknown_rule_ids.add(rid)
                elif res["status"] == "NOT_RUN" and state["stage"] == "code":
                    incomplete_rule_ids.add(rid)
            if state["stage"] == "code":
                rve_pass_ids = {
                    res["rule_id"]
                    for res in rve["results"]
                    if res["status"] == "PASS" and res["rule_id"] in active_targets
                }
                incomplete_rule_ids.update(
                    required_targets - rve_pass_ids - failed_rule_ids - unknown_rule_ids
                )

    if unknown_target_ids:
        prereq_errors.append("rule_verification_unknown_target")
    if unknown_rule_ids:
        prereq_errors.append("rule_verification_unknown")
    if incomplete_rule_ids and not failed_rule_ids:
        prereq_errors.append("rule_verification_incomplete")

    if state["stage"] == "code":
        bound_sha = state["test_contract_bound_decision_sha256"]
        if bound_sha is not None and active_sha is not None and bound_sha != active_sha:
            prereq_errors.append("test_contract_stale_for_decision_contract")
        elif (
            contract_active
            and state["invariant_driven"]
            and state["test_contract_lock_mode"] == "enforced"
            and bound_sha is None
        ):
            prereq_errors.append("test_contract_bound_decision_sha256")

    blocking_questions = []
    if state["open_semantic_questions"]:
        blocking_questions.extend(q for q in state["open_semantic_questions"] if q["blocking"])
    if live_contract_report is not None and effective_status == "fail_semantic":
        seen_ids = {q["id"] for q in blocking_questions}
        for gq in live_contract_report["grill_me_questions"]:
            if gq["question_id"] not in seen_ids:
                blocking_questions.append({
                    "id": gq["question_id"],
                    "rule_ids": gq["rule_ids"],
                    "question": gq["missing_decision_point"],
                    "risk": gq["risk"],
                    "blocking": True,
                    "scenario": gq["concrete_scenario"],
                    "required_authority": gq["required_authority"],
                })

    verified_dc = {"mode": state["decision_contract_mode"]}
    if active_sha is not None:
        verified_dc["decision_contract_sha256"] = active_sha
    if active_ver is not None:
        verified_dc["decision_contract_version"] = active_ver
    if effective_status is not None:
        verified_dc["check_status"] = effective_status
    if live_contract_report is not None:
        verified_dc["frozen"] = live_contract_report["frozen"]
        verified_dc["g4_status"] = live_contract_report["gates"]["G4"]
        verified_dc["verified_stage"] = state["stage"]
    else:
        if state["decision_contract_frozen"] is not None:
            verified_dc["frozen"] = state["decision_contract_frozen"]
        if state["decision_contract_g4_status"] is not None:
            verified_dc["g4_status"] = state["decision_contract_g4_status"]
        if state["decision_contract_verified_stage"] is not None:
            verified_dc["verified_stage"] = state["decision_contract_verified_stage"]
    if state["stage"] == "code" and state["test_contract_bound_decision_sha256"] is not None:
        verified_dc["test_contract_bound_decision_sha256"] = state["test_contract_bound_decision_sha256"]

    rve_details = {}
    if unknown_target_ids:
        rve_details["unknown_verification_rule_ids"] = sorted(unknown_target_ids)
    if unknown_rule_ids:
        rve_details["unknown_status_rule_ids"] = sorted(unknown_rule_ids)
    if failed_rule_ids:
        rve_details["failed_rule_ids"] = sorted(failed_rule_ids)
    if incomplete_rule_ids:
        rve_details["incomplete_verification_rule_ids"] = sorted(incomplete_rule_ids)

    return True, prereq_errors, blocking_questions, effective_status, sorted(failed_rule_ids), rve_details, verified_dc


def triage_rework_target(stage, blocking):
    cats = {item["category"] for item in blocking if "category" in item}
    rule_ids = sorted({rid for item in blocking for rid in item.get("rule_ids", [])})
    if not cats and not rule_ids:
        return None
    if "semantic_ambiguity" in cats:
        target = "clarification_then_plan"
        clarification_required = True
        requires_plan_return = stage == "code"
    elif cats & {"missing_axis", "contract_defect", "structural_error"}:
        target = "plan_and_contract"
        clarification_required = False
        requires_plan_return = stage == "code"
    elif "test_defect" in cats:
        target = "test_contract_adjudication"
        clarification_required = False
        requires_plan_return = False
    else:
        target = "implementation" if stage == "code" else "plan_and_contract"
        clarification_required = False
        requires_plan_return = False
    return {
        "rework_target": target,
        "affected_rule_ids": rule_ids,
        "requires_plan_return": requires_plan_return,
        "clarification_required": clarification_required,
    }


def evaluate_state(state, live_contract_report=None):
    round_num = state["round"]
    max_rounds = state["max_rounds"]
    primary_group = (
        "group2" if round_num >= 2 and state["last_rejecting_group"] == "group2" else "group1"
    )
    confirm_group = "group1" if primary_group == "group2" else "group2"
    review_scope = "full" if round_num == 1 else "delta"

    active = dict(state["active_receipts"])
    partial_sharded = dict(state["partial_sharded"])
    shard_statuses_map = dict(state["shard_statuses"])
    role_statuses, deferred_followups, ruled_out_findings = summarize_role_statuses(
        active, partial_sharded
    )

    report = {
        "stage": state["stage"],
        "candidate_id": state["candidate_id"],
        "round": round_num,
        "max_rounds": max_rounds,
        "invariant_driven": state["invariant_driven"],
        "convergence_mode": round_num >= max_rounds,
        "review_scope": review_scope,
        "primary_group": primary_group,
        "confirm_group": confirm_group,
        "role_statuses": role_statuses,
        "stale_receipts": state["stale_receipts"],
        "deferred_followups": deferred_followups,
        "ruled_out_findings": ruled_out_findings,
    }
    if state["review_shards"]:
        report["shard_statuses"] = shard_statuses_map
    if state["slice_id"] is not None:
        report["slice_id"] = state["slice_id"]
    if live_contract_report is not None:
        dc_summary = {
            "contract_id": live_contract_report["contract_id"],
            "contract_version": live_contract_report["contract_version"],
            "frozen": live_contract_report["frozen"],
            "decision_contract_sha256": live_contract_report["decision_contract_sha256"],
            "overall_status": live_contract_report["overall_status"],
            "recommended_action": live_contract_report["recommended_action"],
            "gates": live_contract_report["gates"],
            "metrics": live_contract_report["metrics"],
        }
        if live_contract_report.get("warnings"):
            dc_summary["warnings"] = live_contract_report["warnings"]
        report["decision_contract"] = dc_summary

    if state["consecutive_infra_failures"] >= state["max_consecutive_infra_failures"]:
        report.update(
            action="pause_circuit_breaker",
            circuit_breakers=["consecutive_infra_failures"],
            decision_options=list(DECISION_OPTIONS),
        )
        return 1, report

    if state["test_contract_dispute_count"] > state["max_test_contract_disputes"]:
        report.update(
            action="pause_circuit_breaker",
            circuit_breakers=["test_contract_dispute_cap_reached"],
            test_contract_dispute_count=state["test_contract_dispute_count"],
            max_test_contract_disputes=state["max_test_contract_disputes"],
            decision_options=list(DECISION_OPTIONS),
        )
        return 1, report

    for group_name in (primary_group, confirm_group):
        blocked_roles = [
            r for r in GROUPS[group_name]
            if r in active and active[r]["status"] == "blocked"
        ]
        if blocked_roles:
            report.update(
                action="hold_blocked",
                active_group=group_name,
                blocked_roles=blocked_roles,
            )
            blocked_shards = {
                r: active[r]["blocked_shards"]
                for r in blocked_roles
                if "blocked_shards" in active[r]
            }
            if blocked_shards:
                report["blocked_shards"] = blocked_shards
            return 1, report

    if state["test_contract_dispute_status"] == "open":
        report.update(
            action="hold_dispute",
            test_contract_dispute_status="open",
            test_contract_dispute_count=state["test_contract_dispute_count"],
            max_test_contract_disputes=state["max_test_contract_disputes"],
        )
        return 1, report

    dc_active, dc_prereqs, blocking_questions, dc_status, failed_rule_ids, rve_details, verified_dc = (
        evaluate_decision_contract_gate(state, live_contract_report)
    )
    if dc_active:
        if dc_prereqs:
            report.update(
                action="hold_prerequisite",
                missing_prerequisites=dc_prereqs,
                **rve_details,
            )
            return 1, report
        if dc_status == "fail_semantic" or blocking_questions:
            report.update(
                action="hold_clarification",
                recommended_route="targeted_grill_me",
                blocking_questions=blocking_questions,
            )
            return 1, report
        if failed_rule_ids or dc_status == "fail_verification":
            report.update(
                action="hold_verification_failure",
                rework_target="implementation",
                failed_rule_ids=failed_rule_ids,
            )
            if rve_details.get("incomplete_verification_rule_ids"):
                report["incomplete_verification_rule_ids"] = rve_details["incomplete_verification_rule_ids"]
            return 1, report
        report["verified_decision_contract"] = verified_dc

    closures = state.get("supplemental_evidence_closures", [])
    if closures:
        verified_dc_ref = report.get("verified_decision_contract")
        active_dc_sha = (
            verified_dc_ref.get("decision_contract_sha256")
            if verified_dc_ref
            else (
                live_contract_report["decision_contract_sha256"]
                if live_contract_report is not None
                else state["decision_contract_sha256"]
            )
        )
        stale_closure_errors = []
        closure_by_case = {}
        for closure in closures:
            if closure["candidate_id"] != state["candidate_id"]:
                if "supplemental_evidence_stale_candidate" not in stale_closure_errors:
                    stale_closure_errors.append("supplemental_evidence_stale_candidate")
            if active_dc_sha is not None and closure.get("contract_sha256") != active_dc_sha:
                if "supplemental_evidence_stale_contract" not in stale_closure_errors:
                    stale_closure_errors.append("supplemental_evidence_stale_contract")
            for case_entry in closure["cases"]:
                closure_by_case[case_entry["case"]] = {
                    **case_entry,
                    "evidence_sha256": closure["evidence_sha256"],
                }
        if stale_closure_errors:
            report.update(
                action="hold_prerequisite",
                missing_prerequisites=stale_closure_errors,
            )
            return 1, report

        for role, parsed in list(active.items()):
            if role not in state["review_shards"]:
                active[role] = resolve_conditional_receipt(parsed, closure_by_case)

        for role, declared_shards in state["review_shards"].items():
            resolved_shard_map = {
                sid: resolve_conditional_receipt(parsed, closure_by_case)
                for sid, parsed in state["raw_sharded_receipts"][role].items()
            }
            complete, synthesized = synthesize_sharded_role(role, declared_shards, resolved_shard_map)
            shard_statuses_map[role] = synthesized["shard_statuses"]
            if complete:
                active[role] = synthesized
                partial_sharded.pop(role, None)
            else:
                active.pop(role, None)
                partial_sharded[role] = synthesized

        role_statuses, deferred_followups, ruled_out_findings = summarize_role_statuses(
            active, partial_sharded
        )
        report["role_statuses"] = role_statuses
        report["deferred_followups"] = deferred_followups
        report["ruled_out_findings"] = ruled_out_findings
        if state["review_shards"]:
            report["shard_statuses"] = shard_statuses_map
        closed_evidence_gaps = {
            role: active[role]["closed_evidence_cases"]
            for role in CANONICAL_ROLES
            if (
                role in active
                and active[role]["status"] == "satisfied_evidence_closed"
                and active[role].get("closed_evidence_cases")
            )
        }
        if closed_evidence_gaps:
            report["closed_evidence_gaps"] = closed_evidence_gaps

    missing_prereqs = missing_invariant_prerequisites(
        state,
        verified_dc=report.get("verified_decision_contract"),
    )
    if missing_prereqs:
        report.update(
            action="hold_prerequisite",
            missing_prerequisites=missing_prereqs,
        )
        return 1, report

    if state["invariant_driven"]:
        verified = {}
        if state["invariant_spec_sha256"] is not None:
            verified["invariant_spec_sha256"] = state["invariant_spec_sha256"]
        else:
            verified["spec_source"] = "decision_contract"
            verified["decision_contract_sha256"] = report["verified_decision_contract"][
                "decision_contract_sha256"
            ]
        if state["stage"] == "code":
            verified["test_contract_lock_mode"] = state["test_contract_lock_mode"]
            if state["test_contract_lock_mode"] == "enforced" or (
                state["test_contract_lock_mode"] == "scoped_lite"
                and state["locked_test_contract_sha256"] is not None
            ):
                verified["locked_test_contract_sha256"] = state["locked_test_contract_sha256"]
                verified["observed_test_contract_sha256"] = state["observed_test_contract_sha256"]
            verified["matrix_evidence_sha256"] = state["matrix_evidence_sha256"]
            verified["matrix_case_count"] = state["matrix_case_count"]
            if round_num >= 2:
                verified["sibling_audit_sha256"] = state["sibling_audit_sha256"]
                verified["audited_sibling_branches"] = state["audited_sibling_branches"]
        report["verified_prerequisites"] = verified

    for group_name in (primary_group, confirm_group):
        roles = GROUPS[group_name]

        missing = [r for r in roles if r not in active]
        if missing:
            report.update(
                action="wait_or_dispatch",
                active_group=group_name,
                next_dispatch_roles=missing,
                dispatch_review_scope=review_scope,
            )
            next_dispatch_shards = {
                r: partial_sharded[r]["missing_shards"]
                for r in missing
                if r in partial_sharded
            }
            if next_dispatch_shards:
                report["next_dispatch_shards"] = next_dispatch_shards
            if (
                group_name == "group1"
                and primary_group == "group2"
                and state["group1_passed_candidate_id"] is not None
            ):
                report["delta_base_candidate_id"] = state["group1_passed_candidate_id"]
            return 0, report

        pending = [item for r in roles for item in active[r]["pending"]]
        if pending:
            report.update(
                action="hold_verification",
                active_group=group_name,
                pending_verification=pending,
            )
            return 1, report

        incomplete_roles = [r for r in roles if active[r]["incomplete_coverage"]]
        if incomplete_roles:
            blocking = [item for r in roles for item in active[r]["blocking"]]
            unstructured = [r for r in roles if active[r]["unstructured_rejection"]]
            report.update(
                action="hold_incomplete_review",
                active_group=group_name,
                incomplete_roles=incomplete_roles,
                review_budget_exhausted_roles=[
                    r for r in incomplete_roles if active[r]["review_budget_exhausted"]
                ],
                unchecked_required_items={
                    r: active[r]["unchecked_required_items"]
                    for r in incomplete_roles
                    if active[r]["unchecked_required_items"]
                },
            )
            incomplete_shards = {
                r: active[r]["incomplete_shards"]
                for r in incomplete_roles
                if active[r].get("incomplete_shards")
            }
            if incomplete_shards:
                report["incomplete_shards"] = incomplete_shards
            if blocking or unstructured:
                report.update(
                    blocking_count=len(blocking) + len(unstructured),
                    blocking_findings=blocking,
                    unstructured_rejections=unstructured,
                )
            return 1, report

        blocking = [item for r in roles for item in active[r]["blocking"]]
        unstructured = [r for r in roles if active[r]["unstructured_rejection"]]
        if blocking or unstructured:
            blocking_count = len(blocking) + len(unstructured)
            breakers = []
            if round_num >= max_rounds:
                breakers.append("round_budget_exhausted")
            if any(
                count >= state["max_same_root_reworks"]
                for count in state["same_root_rework_counts"].values()
            ):
                breakers.append("same_root_cap_reached")
            history = state["round_blocking_history"]
            if (
                len(history) >= 2
                and blocking_count > 0
                and blocking_count >= history[-1] >= history[-2]
            ):
                breakers.append("non_monotonic_convergence")

            report.update(
                active_group=group_name,
                blocking_count=blocking_count,
                blocking_findings=blocking,
                unstructured_rejections=unstructured,
            )
            if breakers:
                report.update(
                    action="pause_circuit_breaker",
                    circuit_breakers=breakers,
                    decision_options=list(DECISION_OPTIONS),
                )
                return 1, report

            report.update(
                action="rework",
                next_round=round_num + 1,
                next_review_scope="delta",
                next_first_group=group_name,
            )
            triage = triage_rework_target(state["stage"], blocking)
            if triage is not None:
                report.update(triage)
            return 0, report

        evidence_gap_roles = [
            r for r in roles if active[r]["status"] == "conditional_pending_evidence"
        ]
        if evidence_gap_roles:
            report.update(
                action="hold_evidence_gap",
                active_group=group_name,
                evidence_gap_roles=evidence_gap_roles,
                missing_evidence_cases={
                    r: list(
                        active[r].get("missing_evidence_cases")
                        or active[r].get("required_evidence_cases", [])
                    )
                    for r in evidence_gap_roles
                },
            )
            evidence_gap_shards = {
                r: active[r]["evidence_gap_shards"]
                for r in evidence_gap_roles
                if active[r].get("evidence_gap_shards")
            }
            if evidence_gap_shards:
                report["evidence_gap_shards"] = evidence_gap_shards
            return 1, report

    report["action"] = "advance_gate"
    return 0, report


def inspect_patch(raw_patch):
    if not raw_patch.strip():
        raise ValueError("Patch file must not be empty")
    header, *sections = re.split(rb"(?m)^diff --git ", raw_patch)
    if header.strip() or not sections:
        raise ValueError("Expected a raw Git diff starting with 'diff --git '")

    changed_lines = 0
    for section in sections:
        lines = section.splitlines()
        first_line = lines[0] if lines else b""
        if not re.match(rb'^"?a/.+"?\s+"?b/.+"?$', first_line):
            raise ValueError("Malformed Git diff section header")
        in_hunk = False
        for line in lines[1:]:
            if line.startswith(b"@@ "):
                in_hunk = True
            elif in_hunk and line[:1] in (b"+", b"-"):
                changed_lines += 1

    patch_bytes = len(raw_patch)
    return {
        "patch_bytes": patch_bytes,
        "patch_kb": round(patch_bytes / 1024, 2),
        "patch_sha256": hashlib.sha256(raw_patch).hexdigest(),
        "changed_files": len(sections),
        "changed_lines": changed_lines,
    }


def run_preflight(args):
    min_free_mib = (
        args.min_free_mib if args.min_free_mib is not None else (5120 if args.container_tests else 2048)
    )
    snapshot_budget_kb = getattr(args, "snapshot_budget_kb", 48)
    max_single_turn_pages = getattr(args, "max_single_turn_pages", 8)
    for label, val, minimum in (
        ("--min-free-mib", min_free_mib, 1),
        ("--max-inline-kb", args.max_inline_kb, 1),
        ("--split-patch-kb", args.split_patch_kb, 1),
        ("--split-files", args.split_files, 1),
        ("--split-lines", args.split_lines, 1),
        ("--split-subsystems", args.split_subsystems, 1),
        ("--snapshot-budget-kb", snapshot_budget_kb, 1),
        ("--max-single-turn-pages", max_single_turn_pages, 1),
    ):
        require_int(val, label, minimum=minimum)
    if args.subsystems is not None:
        require_int(args.subsystems, "--subsystems", minimum=0)

    if not args.path.exists():
        raise ValueError(f"Path does not exist: {args.path}")
    stat = os.statvfs(args.path)
    free_mib = (stat.f_bavail * stat.f_frsize) // (1024 * 1024)

    warnings = []
    if free_mib < min_free_mib:
        warnings.append("disk_low")

    report = {
        "path": str(args.path),
        "free_mib": free_mib,
        "min_free_mib": min_free_mib,
        "container_tests": args.container_tests,
    }

    split_triggers = []
    if args.patch is not None:
        patch_info = inspect_patch(args.patch.read_bytes())
        report.update(patch_info)
        if patch_info["patch_bytes"] > args.max_inline_kb * 1024:
            report["delivery_mode"] = "snapshot_manifest_only"
            warnings.append("inline_payload_exceeded")
        else:
            report["delivery_mode"] = "inline_or_snapshot"

        if patch_info["patch_bytes"] > args.split_patch_kb * 1024:
            split_triggers.append("patch_bytes")
        if patch_info["changed_files"] > args.split_files:
            split_triggers.append("changed_files")
        if patch_info["changed_lines"] > args.split_lines:
            split_triggers.append("changed_lines")

    if args.subsystems is not None:
        report["subsystems"] = args.subsystems
        if args.subsystems >= args.split_subsystems:
            split_triggers.append("subsystems")

    if args.snapshot_dir is not None:
        if not args.snapshot_dir.exists() or not args.snapshot_dir.is_dir():
            raise ValueError(f"Snapshot directory does not exist: {args.snapshot_dir}")
        snap_root = args.snapshot_dir.resolve()
        snapshot_bytes = 0
        snapshot_files = 0
        snapshot_basenames = set()
        for dirpath, dirnames, filenames in os.walk(snap_root, followlinks=False):
            dp = Path(dirpath)
            for dname in dirnames:
                dpath = dp / dname
                if dpath.is_symlink():
                    try:
                        dpath.resolve().relative_to(snap_root)
                    except ValueError as exc:
                        raise ValueError(
                            f"Snapshot symlink escapes directory: {dpath.relative_to(snap_root)}"
                        ) from exc
            for fname in filenames:
                fpath = dp / fname
                rel = fpath.relative_to(snap_root).as_posix()
                if fpath.is_symlink():
                    try:
                        fpath.resolve().relative_to(snap_root)
                    except ValueError as exc:
                        raise ValueError(f"Snapshot symlink escapes directory: {rel}") from exc
                    continue
                if rel in ("manifest.json", "sequence.json"):
                    continue
                if fpath.is_file():
                    snapshot_bytes += fpath.stat().st_size
                    snapshot_files += 1
                    snapshot_basenames.add(fname)
        estimated_mcp_pages = math.ceil(snapshot_bytes / MAX_MCP_READ_BYTES) if snapshot_bytes else 0
        duplicate_spec_artifacts = (
            "invariant-spec.md" in snapshot_basenames
            and bool(snapshot_basenames & {"decision-contract.json", "decision-contract.md"})
        )
        snapshot_budget_exceeded = snapshot_bytes > snapshot_budget_kb * 1024
        orthogonal_sharding_recommended = snapshot_bytes > args.split_patch_kb * 1024
        bundle_budget_exceeded = False
        seq_path = snap_root / "sequence.json"
        if seq_path.exists() or seq_path.is_symlink():
            try:
                seq_resolved = seq_path.resolve(strict=True)
                seq_resolved.relative_to(snap_root)
            except (OSError, ValueError) as exc:
                raise ValueError("Snapshot sequence.json escapes directory or is unreadable") from exc
            if not seq_resolved.is_file():
                raise ValueError("Snapshot sequence.json must be a regular file")
            raw_seq = read_json(seq_resolved.read_bytes())
            if not isinstance(raw_seq, list):
                raise ValueError("Snapshot sequence.json must be a JSON array")
            bundle_bytes = 0
            for entry in raw_seq:
                if not isinstance(entry, str) or not entry.strip():
                    raise ValueError("Snapshot sequence.json entries must be non-empty strings")
                entry_rel = Path(entry)
                if entry_rel.is_absolute() or ".." in entry_rel.parts:
                    raise ValueError(f"Snapshot sequence entry escapes directory: {entry!r}")
                entry_path = snap_root / entry_rel
                try:
                    entry_resolved = entry_path.resolve(strict=True)
                    entry_resolved.relative_to(snap_root)
                except (OSError, ValueError) as exc:
                    raise ValueError(f"Snapshot sequence entry escapes directory or is missing: {entry!r}") from exc
                if not entry_resolved.is_file():
                    raise ValueError(f"Snapshot sequence entry is not a regular file: {entry!r}")
                bundle_bytes += entry_resolved.stat().st_size
            estimated_bundle_pages = (
                math.ceil(bundle_bytes / EFFECTIVE_MCP_BUNDLE_PAGE_BYTES) if bundle_bytes else 0
            )
            bundle_budget_exceeded = (
                bundle_bytes > snapshot_budget_kb * 1024
                or estimated_bundle_pages > max_single_turn_pages
            )
            if bundle_budget_exceeded:
                orthogonal_sharding_recommended = True
            report.update(
                bundle_files=len(raw_seq),
                bundle_bytes=bundle_bytes,
                bundle_kb=round(bundle_bytes / 1024, 2),
                estimated_bundle_pages=estimated_bundle_pages,
                max_single_turn_pages=max_single_turn_pages,
                bundle_budget_exceeded=bundle_budget_exceeded,
            )

        needs_split_or_staging = (
            orthogonal_sharding_recommended or snapshot_budget_exceeded or bundle_budget_exceeded
        )
        report.update(
            snapshot_bytes=snapshot_bytes,
            snapshot_kb=round(snapshot_bytes / 1024, 2),
            snapshot_files=snapshot_files,
            mcp_read_limit_bytes=MAX_MCP_READ_BYTES,
            estimated_mcp_pages=estimated_mcp_pages,
            snapshot_budget_kb=snapshot_budget_kb,
            snapshot_budget_exceeded=snapshot_budget_exceeded,
            duplicate_spec_artifacts=duplicate_spec_artifacts,
            orthogonal_sharding_recommended=orthogonal_sharding_recommended,
            recommended_acp_execution={
                "mode": "orthogonal_shards_or_staged_audit" if needs_split_or_staging else "single_turn",
                "min_review_deadline_seconds": 1500,
                "min_review_idle_seconds": 300,
                "min_audit_deadline_seconds": 600,
                "min_audit_idle_seconds": 240,
                "min_staged_verdict_deadline_seconds": 300,
                "inline_manifest_summary": True,
                "verdict_allow_lookup": False,
            },
        )
        if duplicate_spec_artifacts:
            warnings.append("duplicate_spec_artifacts")
        if snapshot_budget_exceeded:
            warnings.append("snapshot_budget_exceeded")
        if bundle_budget_exceeded:
            warnings.append("oversized_single_session_bundle")
        if orthogonal_sharding_recommended:
            warnings.append("orthogonal_sharding_recommended")

    decision_contract = getattr(args, "decision_contract", None)
    if decision_contract is not None:
        _, dc_report = evaluate_contract(decision_contract.read_bytes(), require_frozen=False)
        report["decision_contract_metrics"] = dc_report["metrics"]
        dc_warnings = list(dc_report.get("warnings", []))
        if dc_warnings:
            report["decision_contract_warnings"] = dc_warnings
            warnings.append("decision_contract_complexity_warnings")

    decomposition_recommended = bool(split_triggers)
    if decomposition_recommended:
        warnings.append("oversized_candidate_split_recommended")

    report.update(
        split_triggers=split_triggers,
        decomposition_recommended=decomposition_recommended,
        warnings=warnings,
    )
    return (1 if warnings else 0), report


def run_test_contract_hash(args):
    if not args.root.exists() or not args.root.is_dir():
        raise ValueError(f"Root path must be an existing directory: {args.root}")
    root_resolved = args.root.resolve()

    expected_sha256 = None
    if args.expected is not None:
        expected_sha256 = require_sha256_hex(args.expected, "--expected")

    seen_paths = set()
    entries = []
    for raw_rel in args.files:
        if not isinstance(raw_rel, str) or not raw_rel.strip():
            raise ValueError("--files entries must be non-empty relative paths")
        rel_input = Path(raw_rel)
        if rel_input.is_absolute() or ".." in rel_input.parts:
            raise ValueError(f"Test-contract path must be relative inside root: {raw_rel!r}")
        rel_posix = rel_input.as_posix()
        if rel_posix in ("", "."):
            raise ValueError(f"Test-contract path must name a file: {raw_rel!r}")
        if rel_posix in seen_paths:
            raise ValueError(f"Duplicate test-contract file path: {rel_posix!r}")
        seen_paths.add(rel_posix)

        candidate = root_resolved / rel_input
        if not candidate.exists():
            raise ValueError(f"Test-contract file does not exist: {rel_posix!r}")
        target_resolved = candidate.resolve()
        try:
            target_resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise ValueError(f"Test-contract symlink escapes root: {rel_posix!r}") from exc
        if not target_resolved.is_file():
            raise ValueError(f"Test-contract path must be a regular file: {rel_posix!r}")

        raw_bytes = target_resolved.read_bytes()
        entries.append({
            "path": rel_posix,
            "bytes": len(raw_bytes),
            "sha256": hashlib.sha256(raw_bytes).hexdigest(),
        })

    entries.sort(key=lambda item: item["path"])
    manifest_payload = "".join(
        f"{item['path']}\0{item['sha256']}\n" for item in entries
    ).encode("utf-8")
    aggregate = hashlib.sha256(manifest_payload).hexdigest()

    report = {
        "root": str(root_resolved),
        "test_contract_sha256": aggregate,
        "file_count": len(entries),
        "files": entries,
    }
    exit_code = 0
    if expected_sha256 is not None:
        matched = aggregate == expected_sha256
        report["expected_sha256"] = expected_sha256
        report["matched"] = matched
        exit_code = 0 if matched else 1
    return exit_code, report


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    eval_parser = subparsers.add_parser("evaluate", help="Evaluate convergence gate state")
    eval_parser.add_argument("--state", required=True, type=Path, help="Path to round state JSON")
    eval_parser.add_argument(
        "--decision-contract",
        type=Path,
        default=None,
        help="Optional path to decision contract JSON for live G0/G1/G2/G4 gating",
    )

    hash_parser = subparsers.add_parser(
        "test-contract-hash",
        help="Compute or verify deterministic SHA-256 digest over locked test-contract files",
    )
    hash_parser.add_argument("--root", required=True, type=Path, help="Workspace root directory")
    hash_parser.add_argument(
        "--files",
        required=True,
        nargs="+",
        help="Relative paths (inside --root) of locked test-contract files",
    )
    hash_parser.add_argument(
        "--expected",
        type=str,
        default=None,
        help="Optional 64-hex lowercase SHA-256 digest to verify against",
    )

    pre_parser = subparsers.add_parser("preflight", help="Check host disk, payload transport, and split triggers")
    pre_parser.add_argument("--path", required=True, type=Path, help="Workspace or host directory to check")
    pre_parser.add_argument("--patch", type=Path, help="Optional Git patch file to measure")
    pre_parser.add_argument(
        "--snapshot-dir",
        type=Path,
        default=None,
        help="Optional read-only review snapshot directory to measure for MCP limits and orthogonal sharding",
    )
    pre_parser.add_argument(
        "--snapshot-budget-kb",
        type=int,
        default=48,
        help="Maximum recommended total snapshot size in KiB before flagging snapshot_budget_exceeded",
    )
    pre_parser.add_argument(
        "--max-single-turn-pages",
        type=int,
        default=8,
        help="Maximum recommended bundled MCP pages for single-turn ACP verdicts before recommending sharding or staging",
    )
    pre_parser.add_argument(
        "--decision-contract",
        type=Path,
        default=None,
        help="Optional decision contract JSON to inspect for complexity smell warnings",
    )
    pre_parser.add_argument(
        "--container-tests",
        action="store_true",
        help="Require higher default free disk threshold (5120 MiB) for container/browser suites",
    )
    pre_parser.add_argument("--min-free-mib", type=int, default=None)
    pre_parser.add_argument("--max-inline-kb", type=int, default=64)
    pre_parser.add_argument("--split-patch-kb", type=int, default=120)
    pre_parser.add_argument("--split-files", type=int, default=15)
    pre_parser.add_argument("--split-lines", type=int, default=1500)
    pre_parser.add_argument("--subsystems", type=int, default=None)
    pre_parser.add_argument("--split-subsystems", type=int, default=3)
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "evaluate":
            raw_state = read_json(args.state.read_bytes())
            if not isinstance(raw_state, dict):
                raise ValueError("State JSON must be an object")
            live_contract_report = None
            if args.decision_contract is not None:
                raw_stage = raw_state.get("stage")
                req_frozen = isinstance(raw_stage, str) and raw_stage.strip() == "code"
                _, live_contract_report = evaluate_contract(
                    args.decision_contract.read_bytes(),
                    require_frozen=req_frozen,
                )
            state = validate_state(raw_state, live_contract_report=live_contract_report)
            exit_code, report = evaluate_state(state, live_contract_report=live_contract_report)
        elif args.command == "test-contract-hash":
            exit_code, report = run_test_contract_hash(args)
        else:
            exit_code, report = run_preflight(args)
    except (OSError, ValueError, TypeError, RecursionError, InvalidOperation) as error:
        print(f"Convergence check failed: {error}", file=sys.stderr)
        return 2

    try:
        output = dumps_json(report)
    except (ValueError, TypeError, RecursionError, InvalidOperation) as error:
        print(f"Convergence check failed: {error}", file=sys.stderr)
        return 2
    print(output)
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
