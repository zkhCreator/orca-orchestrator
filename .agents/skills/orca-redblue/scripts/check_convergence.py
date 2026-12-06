#!/usr/bin/env python3
"""Purpose: Evaluate formal review convergence gates, lock test contracts, and run preflight checks.

Inputs/Outputs: Read a JSON round state file (`evaluate`), hash locked test-contract files
(`test-contract-hash`), or inspect host free disk space and an optional Git patch (`preflight`),
printing deterministic JSON decisions to stdout.
Boundaries: Read-only and local-only. Does not dispatch Orca workers, modify Git state,
or infer reviewer identity outside the supplied receipt records.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_acceptance import read_json


CANONICAL_ROLES = ("gemini-red", "gemini-blue", "astra-red", "astra-blue")
GROUPS = {
    "group1": ("gemini-red", "gemini-blue"),
    "group2": ("astra-red", "astra-blue"),
}
VERDICTS = frozenset({"PASS", "CHANGES_REQUIRED", "BLOCKED"})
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
})
TEST_CONTRACT_LOCK_MODES = frozenset({"enforced", "legacy_v2_lite"})
DISPUTE_STATUSES = frozenset({"open", "resolved_update_test", "resolved_fix_code"})
SHA256_HEX_RE = re.compile(r"\A[0-9a-f]{64}\Z")
RECEIPT_REQUIRED = frozenset({"role", "candidate_id", "verdict"})
RECEIPT_ALLOWED = RECEIPT_REQUIRED | {"findings"}
FINDING_ALLOWED = frozenset({"id", "severity", "adjudication", "outside_delta", "summary"})
DECISION_OPTIONS = (
    "grant_closure_round",
    "accept_with_waivers",
    "split_scope",
    "abort_or_rearchitect",
)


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


def validate_finding(raw_finding, role, verdict):
    if not isinstance(raw_finding, dict) or raw_finding.keys() - FINDING_ALLOWED:
        raise ValueError("Finding contains unsupported fields or invalid structure")

    normalized = {"role": role}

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


def classify_receipt(raw_receipt, expected_candidate_id):
    if not isinstance(raw_receipt, dict):
        raise ValueError("Each receipt must be a JSON object")
    if not RECEIPT_REQUIRED.issubset(raw_receipt) or (raw_receipt.keys() - RECEIPT_ALLOWED):
        raise ValueError("Receipt must include role, candidate_id, verdict and optional findings only")

    role = normalize_role(raw_receipt["role"])
    candidate_id = require_nonempty_str(raw_receipt["candidate_id"], "receipt.candidate_id")
    verdict = require_nonempty_str(raw_receipt["verdict"], "receipt.verdict").upper()
    if verdict not in VERDICTS:
        raise ValueError(f"Unsupported verdict: {raw_receipt['verdict']!r}")

    raw_findings = raw_receipt.get("findings", [])
    if not isinstance(raw_findings, list):
        raise ValueError("receipt.findings must be a list")

    buckets = {"blocking": [], "advisory": [], "pending": [], "ruled_out": []}
    for raw_finding in raw_findings:
        bucket, item = validate_finding(raw_finding, role, verdict)
        buckets[bucket].append(item)

    if candidate_id != expected_candidate_id:
        return False, {
            "role": role,
            "candidate_id": candidate_id,
            "verdict": verdict,
        }

    if verdict == "BLOCKED":
        return True, {
            "role": role,
            "verdict": verdict,
            "status": "blocked",
            "blocking": [],
            "advisory": [],
            "pending": [],
            "ruled_out": [],
            "unstructured_rejection": False,
        }

    unstructured = verdict == "CHANGES_REQUIRED" and len(raw_findings) == 0
    if buckets["pending"]:
        status = "pending_verification"
    elif buckets["blocking"] or unstructured:
        status = "changes_required"
    elif verdict == "PASS":
        status = "satisfied"
    else:
        status = "satisfied_non_blocking"

    return True, {
        "role": role,
        "verdict": verdict,
        "status": status,
        "blocking": buckets["blocking"],
        "advisory": buckets["advisory"],
        "pending": buckets["pending"],
        "ruled_out": buckets["ruled_out"],
        "unstructured_rejection": unstructured,
    }


def validate_state(raw_state):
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
        raise ValueError("test_contract_lock_mode must be 'enforced' or 'legacy_v2_lite'")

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

    raw_receipts = raw_state["receipts"]
    if not isinstance(raw_receipts, list):
        raise ValueError("receipts must be a list")

    active_receipts = {}
    stale_receipts = []
    for raw_receipt in raw_receipts:
        is_active, parsed = classify_receipt(raw_receipt, candidate_id)
        if not is_active:
            stale_receipts.append(parsed)
            continue
        role = parsed["role"]
        if role in active_receipts:
            raise ValueError(f"Duplicate active receipt for role: {role}")
        active_receipts[role] = parsed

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
        "active_receipts": active_receipts,
        "stale_receipts": stale_receipts,
    }


def missing_invariant_prerequisites(state):
    if not state["invariant_driven"]:
        return []
    missing = []
    if state["invariant_spec_sha256"] is None:
        missing.append("invariant_spec_sha256")
    if state["stage"] == "code":
        if state["test_contract_lock_mode"] == "enforced":
            locked = state["locked_test_contract_sha256"]
            observed = state["observed_test_contract_sha256"]
            if locked is None:
                missing.append("locked_test_contract_sha256")
            if observed is None:
                missing.append("observed_test_contract_sha256")
            elif locked is not None and observed != locked:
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


def evaluate_state(state):
    round_num = state["round"]
    max_rounds = state["max_rounds"]
    primary_group = (
        "group2" if round_num >= 2 and state["last_rejecting_group"] == "group2" else "group1"
    )
    confirm_group = "group1" if primary_group == "group2" else "group2"
    review_scope = "full" if round_num == 1 else "delta"

    active = state["active_receipts"]
    deferred_followups = []
    ruled_out_findings = []
    for role in CANONICAL_ROLES:
        if role in active:
            deferred_followups.extend(active[role]["advisory"])
            ruled_out_findings.extend(active[role]["ruled_out"])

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
        "role_statuses": {role: active[role]["status"] for role in CANONICAL_ROLES if role in active},
        "stale_receipts": state["stale_receipts"],
        "deferred_followups": deferred_followups,
        "ruled_out_findings": ruled_out_findings,
    }
    if state["slice_id"] is not None:
        report["slice_id"] = state["slice_id"]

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
            return 1, report

    if state["test_contract_dispute_status"] == "open":
        report.update(
            action="hold_dispute",
            test_contract_dispute_status="open",
            test_contract_dispute_count=state["test_contract_dispute_count"],
            max_test_contract_disputes=state["max_test_contract_disputes"],
        )
        return 1, report

    missing_prereqs = missing_invariant_prerequisites(state)
    if missing_prereqs:
        report.update(
            action="hold_prerequisite",
            missing_prerequisites=missing_prereqs,
        )
        return 1, report

    if state["invariant_driven"]:
        verified = {"invariant_spec_sha256": state["invariant_spec_sha256"]}
        if state["stage"] == "code":
            verified["test_contract_lock_mode"] = state["test_contract_lock_mode"]
            if state["test_contract_lock_mode"] == "enforced":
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
            return 0, report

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
    for label, val, minimum in (
        ("--min-free-mib", min_free_mib, 1),
        ("--max-inline-kb", args.max_inline_kb, 1),
        ("--split-patch-kb", args.split_patch_kb, 1),
        ("--split-files", args.split_files, 1),
        ("--split-lines", args.split_lines, 1),
        ("--split-subsystems", args.split_subsystems, 1),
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
            state = validate_state(raw_state)
            exit_code, report = evaluate_state(state)
        elif args.command == "test-contract-hash":
            exit_code, report = run_test_contract_hash(args)
        else:
            exit_code, report = run_preflight(args)
    except (OSError, ValueError, RecursionError) as error:
        print(f"Convergence check failed: {error}", file=sys.stderr)
        return 2

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
