#!/usr/bin/env python3
"""Purpose: Deterministically validate decision contracts across G0/G1/G2/G4 gates,
diff contract versions for invalidation, and render Markdown views from JSON.

Inputs/Outputs: Read local JSON decision contracts (`check`, `diff`, `render-md`)
and emit deterministic JSON gate reports or Markdown to stdout.
Boundaries: Read-only and local-only. Never executes dynamic code, touches network,
or treats agent consensus / passing tests as semantic business authority.
"""
import argparse
from decimal import Decimal, InvalidOperation
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys
import time

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from check_acceptance import read_json


EVIDENCE_TYPES = frozenset({
    "USER_EXPLICIT",
    "APPROVED_SPEC",
    "EXISTING_BEHAVIOR",
    "DERIVED",
    "ASSUMPTION",
    "NONE",
})
EVIDENCE_REFS_REQUIRED_TYPES = frozenset({
    "USER_EXPLICIT",
    "APPROVED_SPEC",
    "EXISTING_BEHAVIOR",
    "DERIVED",
})
DECISION_STATUSES = frozenset({
    "PROPOSED",
    "CONFIRMED",
    "DELEGATED",
    "UNRESOLVED",
    "REJECTED",
})
VERIFICATION_STATUSES = frozenset({"NOT_RUN", "PASS", "FAIL", "UNKNOWN"})
RISK_LEVELS = frozenset({"HIGH", "MEDIUM", "LOW"})
EXPECTED_STATUSES = frozenset({"DEFINED", "UNKNOWN"})
HUMAN_AUTHORITIES = frozenset({"user", "product_owner", "approved_spec", "repo_policy"})
ALL_AUTHORITIES = HUMAN_AUTHORITIES | {"agent_delegated"}
CONFLICT_STATUSES = frozenset({"OPEN", "RESOLVED"})
COMBINE_MODES = frozenset({"exclusive", "merge_effects"})
ASSERT_OPS = frozenset({"equals", "not_equals", "in", "not_in"})
METAMORPHIC_RELATIONS = frozenset({"equal_expected", "equal_defined_value"})
VERIFICATION_MODES = frozenset({"automated", "manual"})
APPLICABILITY_MODES = frozenset({"structured_contract", "lightweight"})

TOP_REQUIRED = frozenset({
    "contract_id",
    "contract_version",
    "frozen",
    "requirements",
})
TOP_OPTIONAL = frozenset({
    "axes",
    "rules",
    "exclusions",
    "invariants",
    "metamorphic_relations",
    "tables",
    "conflicts",
    "verification_plan",
    "change_log",
    "applicability",
})
TABLE_REQUIRED = frozenset({"id", "axes", "rules"})
TABLE_OPTIONAL = frozenset({
    "name",
    "description",
    "exclusions",
    "invariants",
    "metamorphic_relations",
})

MAX_UNCACHED_EXAMPLES = 50
NAMED_EFFECT_TARGET_KEYS = ("target", "field", "key")

COMPLEXITY_MIN_DOMAIN_FOR_EXCLUSION_WARN = 64
COMPLEXITY_MAX_EXCLUSION_RATIO = 0.70
COMPLEXITY_MAX_CONTRACT_BYTES = 24576
COMPLEXITY_MAX_ACTIVE_RULES = 30
COMPLEXITY_MAX_TABLE_DOMAIN = 2000


def format_json_value(value, *, compact=False, level=0, sort_keys=False):
    if value is None:
        return "null"
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    if isinstance(value, Decimal):
        if not value.is_finite() or abs(value.adjusted()) > 1000:
            raise ValueError("JSON decimal out of supported precision bounds")
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Non-finite float cannot be serialized")
        return json.dumps(value, allow_nan=False)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        if not value:
            return "[]"
        if compact:
            items = [format_json_value(item, compact=True, sort_keys=sort_keys) for item in value]
            return "[" + ",".join(items) + "]"
        pad = "  " * (level + 1)
        end_pad = "  " * level
        items = [pad + format_json_value(item, compact=False, level=level + 1, sort_keys=sort_keys) for item in value]
        return "[\n" + ",\n".join(items) + "\n" + end_pad + "]"
    if isinstance(value, dict):
        if not value:
            return "{}"
        keys = sorted(value.keys()) if sort_keys else list(value.keys())
        if compact:
            pairs = []
            for k in keys:
                if not isinstance(k, str):
                    raise ValueError("JSON object keys must be strings")
                pairs.append(
                    json.dumps(k, ensure_ascii=False)
                    + ":"
                    + format_json_value(value[k], compact=True, sort_keys=sort_keys)
                )
            return "{" + ",".join(pairs) + "}"
        pad = "  " * (level + 1)
        end_pad = "  " * level
        pairs = []
        for k in keys:
            if not isinstance(k, str):
                raise ValueError("JSON object keys must be strings")
            pairs.append(
                pad
                + json.dumps(k, ensure_ascii=False)
                + ": "
                + format_json_value(value[k], compact=False, level=level + 1, sort_keys=sort_keys)
            )
        return "{\n" + ",\n".join(pairs) + "\n" + end_pad + "}"
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def dumps_json(payload, *, compact=False, sort_keys=False):
    return format_json_value(payload, compact=compact, level=0, sort_keys=sort_keys)


def require_timeout_seconds(value, field="timeout_seconds"):
    if type(value) is bool or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{field} must be a finite number >= 0")
    return float(value)


def require_nonempty_str(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def require_bool(value, field):
    if type(value) is not bool:
        raise ValueError(f"{field} must be a boolean")
    return value


def require_int(value, field, minimum=None):
    if type(value) is not int:
        raise ValueError(f"{field} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{field} must be >= {minimum}")
    return value


def require_str_list(value, field, *, nonempty=False):
    if not isinstance(value, list):
        raise ValueError(f"{field} must be a list")
    if nonempty and not value:
        raise ValueError(f"{field} must be a non-empty list")
    return [require_nonempty_str(item, f"{field}[]") for item in value]


def require_allowed_keys(obj, required, optional, label):
    if not isinstance(obj, dict):
        raise ValueError(f"{label} must be an object")
    keys = set(obj.keys())
    missing = required - keys
    extra = keys - (required | optional)
    if missing or extra:
        parts = []
        if missing:
            parts.append(f"missing {sorted(missing)}")
        if extra:
            parts.append(f"unsupported {sorted(extra)}")
        raise ValueError(f"{label} schema error ({'; '.join(parts)})")


def is_scalar(value):
    if value is None:
        return True
    if type(value) in (bool, int, str):
        return True
    if isinstance(value, Decimal):
        return value.is_finite()
    return False


def scalar_key(value):
    if value is None:
        return ("null", None)
    if type(value) is bool:
        return ("bool", value)
    if type(value) is int:
        return ("number", Decimal(value))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("Non-finite Decimal value")
        return ("number", value)
    if isinstance(value, str):
        return ("str", value)
    raise ValueError(f"Expected scalar value, got {type(value).__name__}")


def canonical_key(value):
    if is_scalar(value):
        return scalar_key(value)
    if isinstance(value, list):
        return ("list", tuple(canonical_key(item) for item in value))
    if isinstance(value, dict):
        return (
            "dict",
            tuple(sorted((str(k), canonical_key(v)) for k, v in value.items())),
        )
    raise ValueError(f"Unsupported value type: {type(value).__name__}")


def parse_condition_clause(raw_val, axis_info, label):
    valid_keys = axis_info["value_keys"]
    has_literal_star = ("str", "*") in valid_keys

    if isinstance(raw_val, list):
        if not raw_val:
            raise ValueError(f"{label} value list must not be empty")
        allowed_keys = []
        seen = set()
        for item in raw_val:
            if not is_scalar(item):
                raise ValueError(f"{label} list entries must be scalars")
            key = scalar_key(item)
            if key not in valid_keys:
                raise ValueError(f"{label} contains undeclared axis value: {item!r}")
            if key in seen:
                raise ValueError(f"{label} contains duplicate axis value: {item!r}")
            seen.add(key)
            allowed_keys.append(key)
        return ("set", frozenset(allowed_keys))

    if not is_scalar(raw_val):
        raise ValueError(f"{label} must be a scalar or non-empty scalar list")
    key = scalar_key(raw_val)
    if key == ("str", "*") and not has_literal_star:
        return ("wildcard", None)
    if key not in valid_keys:
        raise ValueError(f"{label} references undeclared axis value: {raw_val!r}")
    return ("set", frozenset((key,)))


def parse_condition_dict(raw_cond, axes_by_id, *, require_all_axes, allow_empty, label):
    if not isinstance(raw_cond, dict):
        raise ValueError(f"{label} must be an object")
    if not allow_empty and not raw_cond:
        raise ValueError(f"{label} must not be empty")
    extra_axes = set(raw_cond.keys()) - set(axes_by_id.keys())
    if extra_axes:
        raise ValueError(f"{label} references undeclared axes: {sorted(extra_axes)}")
    if require_all_axes:
        missing_axes = set(axes_by_id.keys()) - set(raw_cond.keys())
        if missing_axes:
            raise ValueError(f"{label} must specify all declared axes (missing {sorted(missing_axes)})")

    parsed = {}
    for axis_id, clause in raw_cond.items():
        parsed[axis_id] = parse_condition_clause(clause, axes_by_id[axis_id], f"{label}.{axis_id}")
    return parsed


def condition_matches(parsed_cond, combo_keys):
    for axis_id, (kind, allowed) in parsed_cond.items():
        if kind == "wildcard":
            continue
        if combo_keys[axis_id] not in allowed:
            return False
    return True


def parse_evidence(raw_evidence, label):
    require_allowed_keys(raw_evidence, {"type", "refs"}, {"notes", "summary"}, label)
    ev_type = require_nonempty_str(raw_evidence["type"], f"{label}.type").upper()
    if ev_type not in EVIDENCE_TYPES:
        raise ValueError(f"{label}.type unsupported: {raw_evidence['type']!r}")
    refs = require_str_list(raw_evidence["refs"], f"{label}.refs", nonempty=False)
    out = {"type": ev_type, "refs": refs}
    for opt in ("notes", "summary"):
        if opt in raw_evidence and raw_evidence[opt] is not None:
            if not isinstance(raw_evidence[opt], str):
                raise ValueError(f"{label}.{opt} must be a string")
            out[opt] = raw_evidence[opt]
    return out


def parse_decision(raw_decision, conflict_ids, label):
    require_allowed_keys(
        raw_decision,
        {"status"},
        {"authority", "reason", "authorization_ref", "delegation_scope", "confirmed_by", "conflict_refs"},
        label,
    )
    status = require_nonempty_str(raw_decision["status"], f"{label}.status").upper()
    if status not in DECISION_STATUSES:
        raise ValueError(f"{label}.status unsupported: {raw_decision['status']!r}")

    authority = raw_decision.get("authority")
    if authority is not None:
        authority = require_nonempty_str(authority, f"{label}.authority")
        if authority not in ALL_AUTHORITIES:
            raise ValueError(f"{label}.authority unsupported: {authority!r}")

    out = {"status": status, "authority": authority}
    for opt in ("reason", "authorization_ref", "delegation_scope", "confirmed_by"):
        if opt in raw_decision and raw_decision[opt] is not None:
            out[opt] = require_nonempty_str(raw_decision[opt], f"{label}.{opt}")

    if "conflict_refs" in raw_decision and raw_decision["conflict_refs"] is not None:
        c_refs = require_str_list(raw_decision["conflict_refs"], f"{label}.conflict_refs")
        unknown_c = [c for c in c_refs if c not in conflict_ids]
        if unknown_c:
            raise ValueError(f"{label}.conflict_refs references unknown conflict(s): {unknown_c}")
        out["conflict_refs"] = c_refs
    return out


def parse_verification(raw_verif, label):
    require_allowed_keys(raw_verif, {"status", "test_refs"}, {"notes"}, label)
    status = require_nonempty_str(raw_verif["status"], f"{label}.status").upper()
    if status not in VERIFICATION_STATUSES:
        raise ValueError(f"{label}.status unsupported: {raw_verif['status']!r}")
    test_refs = require_str_list(raw_verif["test_refs"], f"{label}.test_refs", nonempty=False)
    out = {"status": status, "test_refs": test_refs}
    if "notes" in raw_verif and raw_verif["notes"] is not None:
        if not isinstance(raw_verif["notes"], str):
            raise ValueError(f"{label}.notes must be a string")
        out["notes"] = raw_verif["notes"]
    return out


def parse_axes(raw_axes, *, label_prefix="axes"):
    if not isinstance(raw_axes, list) or not raw_axes:
        raise ValueError(f"{label_prefix} must be a non-empty list")
    axes = []
    axes_by_id = {}
    for idx, axis in enumerate(raw_axes):
        label = f"{label_prefix}[{idx}]"
        require_allowed_keys(
            axis,
            {"id", "values"},
            {"name", "type", "equivalence_classes", "boundaries", "dependencies", "evidence_refs"},
            label,
        )
        aid = require_nonempty_str(axis["id"], f"{label}.id")
        if aid in axes_by_id:
            raise ValueError(f"Duplicate axis id: {aid!r}")
        raw_vals = axis["values"]
        if not isinstance(raw_vals, list) or not raw_vals:
            raise ValueError(f"{label}.values must be a non-empty list")
        value_keys = []
        value_key_set = set()
        for v in raw_vals:
            if not is_scalar(v):
                raise ValueError(f"{label}.values entries must be scalars")
            k = scalar_key(v)
            if k in value_key_set:
                raise ValueError(f"{label}.values contains duplicate value: {v!r}")
            value_key_set.add(k)
            value_keys.append(k)
        parsed_axis = {
            "id": aid,
            "values": list(raw_vals),
            "value_keys": value_keys,
            "value_key_set": value_key_set,
        }
        for opt_str in ("name", "type"):
            if opt_str in axis and axis[opt_str] is not None:
                parsed_axis[opt_str] = require_nonempty_str(axis[opt_str], f"{label}.{opt_str}")
        if "evidence_refs" in axis and axis["evidence_refs"] is not None:
            parsed_axis["evidence_refs"] = require_str_list(axis["evidence_refs"], f"{label}.evidence_refs")
        if "boundaries" in axis and axis["boundaries"] is not None:
            if not isinstance(axis["boundaries"], list):
                raise ValueError(f"{label}.boundaries must be a list")
            parsed_axis["boundaries"] = axis["boundaries"]
        if "equivalence_classes" in axis and axis["equivalence_classes"] is not None:
            if not isinstance(axis["equivalence_classes"], (dict, list)):
                raise ValueError(f"{label}.equivalence_classes must be an object or list")
            parsed_axis["equivalence_classes"] = axis["equivalence_classes"]
        if "dependencies" in axis and axis["dependencies"] is not None:
            if not isinstance(axis["dependencies"], (str, list)):
                raise ValueError(f"{label}.dependencies must be a string or list")
            parsed_axis["dependencies"] = axis["dependencies"]
        axes.append(parsed_axis)
        axes_by_id[aid] = parsed_axis
    return axes, axes_by_id


def parse_exclusions(raw_exclusions, axes_by_id, seen_excl_ids, *, label_prefix="exclusions"):
    if not isinstance(raw_exclusions, list):
        raise ValueError(f"{label_prefix} must be a list")
    exclusions = []
    for idx, exc in enumerate(raw_exclusions):
        label = f"{label_prefix}[{idx}]"
        require_allowed_keys(exc, {"id", "when", "reason", "evidence_refs"}, set(), label)
        eid = require_nonempty_str(exc["id"], f"{label}.id")
        if eid in seen_excl_ids:
            raise ValueError(f"Duplicate exclusion id: {eid!r}")
        seen_excl_ids.add(eid)
        parsed_when = parse_condition_dict(
            exc["when"], axes_by_id, require_all_axes=False, allow_empty=False, label=f"{label}.when"
        )
        exclusions.append({
            "id": eid,
            "when_raw": exc["when"],
            "when_parsed": parsed_when,
            "reason": require_nonempty_str(exc["reason"], f"{label}.reason"),
            "evidence_refs": require_str_list(exc["evidence_refs"], f"{label}.evidence_refs", nonempty=True),
        })
    return exclusions


def parse_rules(
    raw_rules,
    axes_by_id,
    req_ids,
    conflict_ids,
    contract_version,
    seen_rule_ids,
    all_target_ids,
    *,
    table_id=None,
    label_prefix="rules",
):
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError(f"{label_prefix} must be a non-empty list")
    rules = []
    for idx, rule in enumerate(raw_rules):
        label = f"{label_prefix}[{idx}]"
        require_allowed_keys(
            rule,
            {"id", "requirement_refs", "when", "expected", "evidence", "decision", "risk", "verification"},
            {"priority", "effects", "combine_mode", "contract_version"},
            label,
        )
        rid = require_nonempty_str(rule["id"], f"{label}.id")
        if rid in seen_rule_ids or rid in all_target_ids:
            raise ValueError(f"Duplicate target/rule id: {rid!r}")
        seen_rule_ids.add(rid)
        all_target_ids.add(rid)

        req_refs = require_str_list(rule["requirement_refs"], f"{label}.requirement_refs", nonempty=True)
        unknown_reqs = [r for r in req_refs if r not in req_ids]
        if unknown_reqs:
            raise ValueError(f"{label}.requirement_refs references unknown requirement(s): {unknown_reqs}")

        when_parsed = parse_condition_dict(
            rule["when"], axes_by_id, require_all_axes=True, allow_empty=False, label=f"{label}.when"
        )

        raw_exp = rule["expected"]
        require_allowed_keys(raw_exp, {"status"}, {"value"}, f"{label}.expected")
        exp_status = require_nonempty_str(raw_exp["status"], f"{label}.expected.status").upper()
        if exp_status not in EXPECTED_STATUSES:
            raise ValueError(f"{label}.expected.status unsupported: {raw_exp['status']!r}")
        if exp_status == "DEFINED":
            if "value" not in raw_exp:
                raise ValueError(f"{label}.expected.value is required when expected.status is DEFINED")
            exp_value = raw_exp["value"]
            canonical_key(exp_value)
        else:
            exp_value = raw_exp.get("value")
            if exp_value is not None:
                raise ValueError(f"{label}.expected.value must be null or omitted when expected.status is UNKNOWN")
        expected = {"status": exp_status, "value": exp_value}

        risk = require_nonempty_str(rule["risk"], f"{label}.risk").upper()
        if risk not in RISK_LEVELS:
            raise ValueError(f"{label}.risk unsupported: {rule['risk']!r}")

        priority = require_int(rule.get("priority", 0), f"{label}.priority")
        combine_mode = require_nonempty_str(rule.get("combine_mode", "exclusive"), f"{label}.combine_mode")
        if combine_mode not in COMBINE_MODES:
            raise ValueError(f"{label}.combine_mode unsupported: {combine_mode!r}")

        raw_effects = rule.get("effects", [])
        if not isinstance(raw_effects, list):
            raise ValueError(f"{label}.effects must be a list")
        effects = []
        for ef in raw_effects:
            if isinstance(ef, str):
                effects.append(require_nonempty_str(ef, f"{label}.effects[]"))
            elif isinstance(ef, dict):
                canonical_key(ef)
                effects.append(ef)
            else:
                raise ValueError(f"{label}.effects entries must be non-empty strings or objects")

        rule_cv = rule.get("contract_version")
        if rule_cv is not None:
            rule_cv = require_nonempty_str(rule_cv, f"{label}.contract_version")
            if rule_cv != contract_version:
                raise ValueError(
                    f"{label}.contract_version ({rule_cv!r}) does not match top-level contract_version ({contract_version!r})"
                )

        rules.append({
            "id": rid,
            "table_id": table_id,
            "requirement_refs": req_refs,
            "when_raw": rule["when"],
            "when_parsed": when_parsed,
            "expected": expected,
            "evidence": parse_evidence(rule["evidence"], f"{label}.evidence"),
            "decision": parse_decision(rule["decision"], conflict_ids, f"{label}.decision"),
            "risk": risk,
            "verification": parse_verification(rule["verification"], f"{label}.verification"),
            "priority": priority,
            "effects": effects,
            "combine_mode": combine_mode,
        })
    return rules


def parse_invariants(
    raw_invs,
    axes_by_id,
    req_ids,
    conflict_ids,
    all_target_ids,
    *,
    table_id=None,
    allow_formal=True,
    label_prefix="invariants",
):
    if not isinstance(raw_invs, list):
        raise ValueError(f"{label_prefix} must be a list")
    invariants = []
    for idx, inv in enumerate(raw_invs):
        label = f"{label_prefix}[{idx}]"
        require_allowed_keys(
            inv,
            {"id", "requirement_refs", "description", "evidence", "decision", "risk", "verification"},
            {"scope", "exception_when", "assert_expected"},
            label,
        )
        iid = require_nonempty_str(inv["id"], f"{label}.id")
        if iid in all_target_ids:
            raise ValueError(f"Duplicate target/invariant id: {iid!r}")
        all_target_ids.add(iid)

        req_refs = require_str_list(inv["requirement_refs"], f"{label}.requirement_refs", nonempty=True)
        unknown_reqs = [r for r in req_refs if r not in req_ids]
        if unknown_reqs:
            raise ValueError(f"{label}.requirement_refs references unknown requirement(s): {unknown_reqs}")

        scope_raw = inv.get("scope", {})
        scope_parsed = parse_condition_dict(
            scope_raw, axes_by_id, require_all_axes=False, allow_empty=True, label=f"{label}.scope"
        )
        raw_excs = inv.get("exception_when", [])
        if not isinstance(raw_excs, list):
            raise ValueError(f"{label}.exception_when must be a list")
        exc_parsed = [
            parse_condition_dict(
                item, axes_by_id, require_all_axes=False, allow_empty=False, label=f"{label}.exception_when[{i}]"
            )
            for i, item in enumerate(raw_excs)
        ]

        assert_exp = None
        assert_exp_raw = None
        if inv.get("assert_expected") is not None:
            if not allow_formal:
                raise ValueError(
                    f"{label}.assert_expected must be placed inside its owning table in tables[] for factored contracts"
                )
            raw_ae = inv["assert_expected"]
            require_allowed_keys(raw_ae, {"op"}, {"value", "values"}, f"{label}.assert_expected")
            op = require_nonempty_str(raw_ae["op"], f"{label}.assert_expected.op")
            if op not in ASSERT_OPS:
                raise ValueError(f"{label}.assert_expected.op unsupported: {op!r}")
            if op in ("equals", "not_equals"):
                if "value" not in raw_ae:
                    raise ValueError(f"{label}.assert_expected.value is required for op={op!r}")
                assert_exp = {"op": op, "value_key": canonical_key(raw_ae["value"]), "value": raw_ae["value"]}
                assert_exp_raw = {"op": op, "value": raw_ae["value"]}
            else:
                vals = raw_ae.get("values")
                if not isinstance(vals, list) or not vals:
                    raise ValueError(f"{label}.assert_expected.values must be a non-empty list for op={op!r}")
                assert_exp = {"op": op, "value_keys": frozenset(canonical_key(v) for v in vals), "values": vals}
                assert_exp_raw = {"op": op, "values": vals}

        risk = require_nonempty_str(inv["risk"], f"{label}.risk").upper()
        if risk not in RISK_LEVELS:
            raise ValueError(f"{label}.risk unsupported: {inv['risk']!r}")

        invariants.append({
            "id": iid,
            "table_id": table_id,
            "requirement_refs": req_refs,
            "description": require_nonempty_str(inv["description"], f"{label}.description"),
            "scope_raw": scope_raw,
            "scope_parsed": scope_parsed,
            "exception_when_raw": raw_excs,
            "exception_when_parsed": exc_parsed,
            "assert_expected_raw": assert_exp_raw,
            "assert_expected": assert_exp,
            "evidence": parse_evidence(inv["evidence"], f"{label}.evidence"),
            "decision": parse_decision(inv["decision"], conflict_ids, f"{label}.decision"),
            "risk": risk,
            "verification": parse_verification(inv["verification"], f"{label}.verification"),
        })
    return invariants


def parse_metamorphic_relations(
    raw_mrs,
    axes_by_id,
    req_ids,
    conflict_ids,
    all_target_ids,
    *,
    table_id=None,
    allow_formal=True,
    label_prefix="metamorphic_relations",
):
    if not isinstance(raw_mrs, list):
        raise ValueError(f"{label_prefix} must be a list")
    metamorphic_relations = []
    for idx, mr in enumerate(raw_mrs):
        label = f"{label_prefix}[{idx}]"
        require_allowed_keys(
            mr,
            {"id", "requirement_refs", "description", "evidence", "decision", "risk", "verification"},
            {"scope", "exception_when", "transform", "relation"},
            label,
        )
        mid = require_nonempty_str(mr["id"], f"{label}.id")
        if mid in all_target_ids:
            raise ValueError(f"Duplicate target/metamorphic id: {mid!r}")
        all_target_ids.add(mid)

        req_refs = require_str_list(mr["requirement_refs"], f"{label}.requirement_refs", nonempty=True)
        unknown_reqs = [r for r in req_refs if r not in req_ids]
        if unknown_reqs:
            raise ValueError(f"{label}.requirement_refs references unknown requirement(s): {unknown_reqs}")

        scope_raw_mr = mr.get("scope", {})
        scope_parsed = parse_condition_dict(
            scope_raw_mr, axes_by_id, require_all_axes=False, allow_empty=True, label=f"{label}.scope"
        )
        raw_excs = mr.get("exception_when", [])
        if not isinstance(raw_excs, list):
            raise ValueError(f"{label}.exception_when must be a list")
        exc_parsed = [
            parse_condition_dict(
                item, axes_by_id, require_all_axes=False, allow_empty=False, label=f"{label}.exception_when[{i}]"
            )
            for i, item in enumerate(raw_excs)
        ]

        transform = None
        transform_raw = None
        relation = None
        if mr.get("transform") is not None or mr.get("relation") is not None:
            if not allow_formal:
                raise ValueError(
                    f"{label} formal transform/relation must be placed inside its owning table in tables[] for factored contracts"
                )
            if mr.get("transform") is None or mr.get("relation") is None:
                raise ValueError(f"{label} transform and relation must be provided together")
            raw_t = mr["transform"]
            require_allowed_keys(raw_t, {"axis", "from", "to"}, set(), f"{label}.transform")
            t_axis = require_nonempty_str(raw_t["axis"], f"{label}.transform.axis")
            if t_axis not in axes_by_id:
                raise ValueError(f"{label}.transform.axis undeclared: {t_axis!r}")
            t_from = raw_t["from"]
            t_to = raw_t["to"]
            if not is_scalar(t_from) or not is_scalar(t_to):
                raise ValueError(f"{label}.transform from/to must be scalars")
            k_from = scalar_key(t_from)
            k_to = scalar_key(t_to)
            valid_keys = axes_by_id[t_axis]["value_key_set"]
            if k_from not in valid_keys or k_to not in valid_keys:
                raise ValueError(f"{label}.transform from/to must belong to axis {t_axis!r} values")
            relation = require_nonempty_str(mr["relation"], f"{label}.relation")
            if relation not in METAMORPHIC_RELATIONS:
                raise ValueError(f"{label}.relation unsupported: {relation!r}")
            transform_raw = {"axis": t_axis, "from": t_from, "to": t_to}
            transform = {"axis": t_axis, "from": t_from, "to": t_to, "from_key": k_from, "to_key": k_to}

        risk = require_nonempty_str(mr["risk"], f"{label}.risk").upper()
        if risk not in RISK_LEVELS:
            raise ValueError(f"{label}.risk unsupported: {mr['risk']!r}")

        metamorphic_relations.append({
            "id": mid,
            "table_id": table_id,
            "requirement_refs": req_refs,
            "description": require_nonempty_str(mr["description"], f"{label}.description"),
            "scope_raw": scope_raw_mr,
            "scope_parsed": scope_parsed,
            "exception_when_raw": raw_excs,
            "exception_when_parsed": exc_parsed,
            "transform_raw": transform_raw,
            "transform": transform,
            "relation": relation,
            "evidence": parse_evidence(mr["evidence"], f"{label}.evidence"),
            "decision": parse_decision(mr["decision"], conflict_ids, f"{label}.decision"),
            "risk": risk,
            "verification": parse_verification(mr["verification"], f"{label}.verification"),
        })
    return metamorphic_relations


def parse_conflicts(raw_conflicts, rule_ids):
    conflicts = []
    for idx, c in enumerate(raw_conflicts):
        label = f"conflicts[{idx}]"
        require_allowed_keys(
            c,
            {"id", "status", "sources", "description"},
            {"rule_ids", "chosen_authority", "resolution", "resolution_evidence_refs", "risk"},
            label,
        )
        c_status = require_nonempty_str(c["status"], f"{label}.status").upper()
        if c_status not in CONFLICT_STATUSES:
            raise ValueError(f"{label}.status unsupported: {c['status']!r}")
        c_risk = require_nonempty_str(c.get("risk", "HIGH"), f"{label}.risk").upper()
        if c_risk not in RISK_LEVELS:
            raise ValueError(f"{label}.risk unsupported: {c.get('risk')!r}")
        c_rule_ids = []
        if "rule_ids" in c and c["rule_ids"] is not None:
            c_rule_ids = require_str_list(c["rule_ids"], f"{label}.rule_ids")
            unknown_r = [r for r in c_rule_ids if r not in rule_ids]
            if unknown_r:
                raise ValueError(f"{label}.rule_ids references unknown rule(s): {unknown_r}")
        chosen_auth = c.get("chosen_authority")
        if chosen_auth is not None:
            chosen_auth = require_nonempty_str(chosen_auth, f"{label}.chosen_authority")
            if chosen_auth not in ALL_AUTHORITIES:
                raise ValueError(f"{label}.chosen_authority unsupported: {chosen_auth!r}")
        res_text = None
        if c.get("resolution") is not None:
            res_text = require_nonempty_str(c["resolution"], f"{label}.resolution")
        res_refs = []
        if c.get("resolution_evidence_refs") is not None:
            res_refs = require_str_list(c["resolution_evidence_refs"], f"{label}.resolution_evidence_refs")
        conflicts.append({
            "id": require_nonempty_str(c["id"], f"{label}.id"),
            "status": c_status,
            "sources": require_str_list(c["sources"], f"{label}.sources", nonempty=True),
            "description": require_nonempty_str(c["description"], f"{label}.description"),
            "rule_ids": c_rule_ids,
            "chosen_authority": chosen_auth,
            "resolution": res_text,
            "resolution_evidence_refs": res_refs,
            "risk": c_risk,
        })
    return conflicts


def parse_and_validate_contract(raw_bytes):
    raw_obj = read_json(raw_bytes)
    require_allowed_keys(raw_obj, TOP_REQUIRED, TOP_OPTIONAL, "contract")

    contract_id = require_nonempty_str(raw_obj["contract_id"], "contract_id")
    contract_version = require_nonempty_str(raw_obj["contract_version"], "contract_version")
    frozen = require_bool(raw_obj["frozen"], "frozen")

    applicability = None
    if raw_obj.get("applicability") is not None:
        raw_app = raw_obj["applicability"]
        require_allowed_keys(
            raw_app,
            {"mode", "high_risk", "reason"},
            {"criteria_matched"},
            "applicability",
        )
        mode = require_nonempty_str(raw_app["mode"], "applicability.mode")
        if mode not in APPLICABILITY_MODES:
            raise ValueError(f"applicability.mode unsupported: {mode!r}")
        applicability = {
            "mode": mode,
            "high_risk": require_bool(raw_app["high_risk"], "applicability.high_risk"),
            "reason": require_nonempty_str(raw_app["reason"], "applicability.reason"),
        }
        if "criteria_matched" in raw_app and raw_app["criteria_matched"] is not None:
            applicability["criteria_matched"] = require_str_list(
                raw_app["criteria_matched"], "applicability.criteria_matched"
            )

    # Requirements
    raw_reqs = raw_obj["requirements"]
    if not isinstance(raw_reqs, list) or not raw_reqs:
        raise ValueError("requirements must be a non-empty list")
    requirements = []
    req_ids = set()
    for idx, req in enumerate(raw_reqs):
        label = f"requirements[{idx}]"
        require_allowed_keys(req, {"id", "source", "text"}, {"version", "scope", "authority"}, label)
        rid = require_nonempty_str(req["id"], f"{label}.id")
        if rid in req_ids:
            raise ValueError(f"Duplicate requirement id: {rid!r}")
        req_ids.add(rid)
        item = {
            "id": rid,
            "source": require_nonempty_str(req["source"], f"{label}.source"),
            "text": require_nonempty_str(req["text"], f"{label}.text"),
        }
        for opt in ("version", "scope", "authority"):
            if opt in req and req[opt] is not None:
                item[opt] = require_nonempty_str(req[opt], f"{label}.{opt}")
        requirements.append(item)

    # Pre-scan conflict IDs (rules/invariants can reference conflict_refs, conflicts can reference rule_ids)
    raw_conflicts = raw_obj.get("conflicts", [])
    if not isinstance(raw_conflicts, list):
        raise ValueError("conflicts must be a list")
    conflict_ids = set()
    for idx, c in enumerate(raw_conflicts):
        if not isinstance(c, dict) or "id" not in c:
            raise ValueError(f"conflicts[{idx}] must be an object with id")
        cid = require_nonempty_str(c["id"], f"conflicts[{idx}].id")
        if cid in conflict_ids:
            raise ValueError(f"Duplicate conflict id: {cid!r}")
        conflict_ids.add(cid)

    seen_excl_ids = set()
    seen_rule_ids = set()
    all_target_ids = set()

    if raw_obj.get("tables") is not None:
        if any(raw_obj.get(k) is not None for k in ("axes", "rules", "exclusions")):
            raise ValueError("Cannot combine top-level axes/rules/exclusions with tables")
        raw_tables = raw_obj["tables"]
        if not isinstance(raw_tables, list) or not raw_tables:
            raise ValueError("tables must be a non-empty list")

        factored = True
        parsed_tables = []
        seen_table_ids = set()
        axes = []
        axes_by_id = {}
        exclusions = []
        rules = []
        invariants = []
        metamorphic_relations = []

        for idx, raw_table in enumerate(raw_tables):
            t_label = f"tables[{idx}]"
            require_allowed_keys(raw_table, TABLE_REQUIRED, TABLE_OPTIONAL, t_label)
            tid = require_nonempty_str(raw_table["id"], f"{t_label}.id")
            if tid in seen_table_ids:
                raise ValueError(f"Duplicate table id: {tid!r}")
            seen_table_ids.add(tid)

            t_axes, t_axes_by_id = parse_axes(raw_table["axes"], label_prefix=f"{t_label}.axes")
            t_excls = parse_exclusions(
                raw_table.get("exclusions", []),
                t_axes_by_id,
                seen_excl_ids,
                label_prefix=f"{t_label}.exclusions",
            )
            t_rules = parse_rules(
                raw_table["rules"],
                t_axes_by_id,
                req_ids,
                conflict_ids,
                contract_version,
                seen_rule_ids,
                all_target_ids,
                table_id=tid,
                label_prefix=f"{t_label}.rules",
            )
            t_invs = parse_invariants(
                raw_table.get("invariants", []),
                t_axes_by_id,
                req_ids,
                conflict_ids,
                all_target_ids,
                table_id=tid,
                allow_formal=True,
                label_prefix=f"{t_label}.invariants",
            )
            t_mrs = parse_metamorphic_relations(
                raw_table.get("metamorphic_relations", []),
                t_axes_by_id,
                req_ids,
                conflict_ids,
                all_target_ids,
                table_id=tid,
                allow_formal=True,
                label_prefix=f"{t_label}.metamorphic_relations",
            )
            table_obj = {
                "id": tid,
                "axes": t_axes,
                "axes_by_id": t_axes_by_id,
                "exclusions": t_excls,
                "rules": t_rules,
                "invariants": t_invs,
                "metamorphic_relations": t_mrs,
            }
            for opt in ("name", "description"):
                if opt in raw_table and raw_table[opt] is not None:
                    table_obj[opt] = require_nonempty_str(raw_table[opt], f"{t_label}.{opt}")
            parsed_tables.append(table_obj)
            rules.extend(t_rules)
            invariants.extend(t_invs)
            metamorphic_relations.extend(t_mrs)

        conflicts = parse_conflicts(raw_conflicts, seen_rule_ids)
        top_invariants = parse_invariants(
            raw_obj.get("invariants", []),
            {},
            req_ids,
            conflict_ids,
            all_target_ids,
            table_id=None,
            allow_formal=False,
            label_prefix="invariants",
        )
        top_mrs = parse_metamorphic_relations(
            raw_obj.get("metamorphic_relations", []),
            {},
            req_ids,
            conflict_ids,
            all_target_ids,
            table_id=None,
            allow_formal=False,
            label_prefix="metamorphic_relations",
        )
        invariants.extend(top_invariants)
        metamorphic_relations.extend(top_mrs)
    else:
        if raw_obj.get("axes") is None or raw_obj.get("rules") is None:
            raise ValueError("Contract must specify 'tables' or both 'axes' and 'rules'")
        factored = False
        axes, axes_by_id = parse_axes(raw_obj["axes"], label_prefix="axes")
        exclusions = parse_exclusions(
            raw_obj.get("exclusions", []),
            axes_by_id,
            seen_excl_ids,
            label_prefix="exclusions",
        )
        rules = parse_rules(
            raw_obj["rules"],
            axes_by_id,
            req_ids,
            conflict_ids,
            contract_version,
            seen_rule_ids,
            all_target_ids,
            table_id=None,
            label_prefix="rules",
        )
        conflicts = parse_conflicts(raw_conflicts, seen_rule_ids)
        invariants = parse_invariants(
            raw_obj.get("invariants", []),
            axes_by_id,
            req_ids,
            conflict_ids,
            all_target_ids,
            table_id=None,
            allow_formal=True,
            label_prefix="invariants",
        )
        metamorphic_relations = parse_metamorphic_relations(
            raw_obj.get("metamorphic_relations", []),
            axes_by_id,
            req_ids,
            conflict_ids,
            all_target_ids,
            table_id=None,
            allow_formal=True,
            label_prefix="metamorphic_relations",
        )
        top_invariants = []
        top_mrs = []
        parsed_tables = [{
            "id": "__default__",
            "axes": axes,
            "axes_by_id": axes_by_id,
            "exclusions": exclusions,
            "rules": rules,
            "invariants": invariants,
            "metamorphic_relations": metamorphic_relations,
        }]

    # Verification plan
    raw_vp = raw_obj.get("verification_plan", [])
    if not isinstance(raw_vp, list):
        raise ValueError("verification_plan must be a list")
    verification_plan = []
    vp_ids = set()
    for idx, vp in enumerate(raw_vp):
        label = f"verification_plan[{idx}]"
        require_allowed_keys(
            vp,
            {"id", "targets", "mode"},
            {"test_refs", "manual_acceptance", "reason", "scope_notes", "limitations"},
            label,
        )
        vid = require_nonempty_str(vp["id"], f"{label}.id")
        if vid in vp_ids:
            raise ValueError(f"Duplicate verification_plan id: {vid!r}")
        vp_ids.add(vid)
        targets = require_str_list(vp["targets"], f"{label}.targets", nonempty=True)
        unknown_t = [t for t in targets if t not in all_target_ids]
        if unknown_t:
            raise ValueError(f"{label}.targets references unknown id(s): {unknown_t}")
        mode = require_nonempty_str(vp["mode"], f"{label}.mode")
        if mode not in VERIFICATION_MODES:
            raise ValueError(f"{label}.mode unsupported: {mode!r}")

        item = {"id": vid, "targets": targets, "mode": mode}
        if mode == "automated":
            item["test_refs"] = require_str_list(vp.get("test_refs"), f"{label}.test_refs", nonempty=True)
        else:
            item["manual_acceptance"] = require_nonempty_str(vp.get("manual_acceptance"), f"{label}.manual_acceptance")
            item["reason"] = require_nonempty_str(vp.get("reason"), f"{label}.reason")
            if vp.get("test_refs") is not None:
                item["test_refs"] = require_str_list(vp["test_refs"], f"{label}.test_refs")
        for opt in ("scope_notes", "limitations"):
            if vp.get(opt) is not None:
                item[opt] = require_nonempty_str(vp[opt], f"{label}.{opt}")
        verification_plan.append(item)

    # Change log
    raw_cl = raw_obj.get("change_log", [])
    if not isinstance(raw_cl, list):
        raise ValueError("change_log must be a list")
    change_log = []
    for idx, cl in enumerate(raw_cl):
        label = f"change_log[{idx}]"
        require_allowed_keys(
            cl,
            {"version", "reason", "author"},
            {"authority", "requirement_refs", "affected_rule_ids"},
            label,
        )
        entry = {
            "version": require_nonempty_str(cl["version"], f"{label}.version"),
            "reason": require_nonempty_str(cl["reason"], f"{label}.reason"),
            "author": require_nonempty_str(cl["author"], f"{label}.author"),
        }
        if cl.get("authority") is not None:
            auth = require_nonempty_str(cl["authority"], f"{label}.authority")
            if auth not in ALL_AUTHORITIES:
                raise ValueError(f"{label}.authority unsupported: {auth!r}")
            entry["authority"] = auth
        if cl.get("requirement_refs") is not None:
            entry["requirement_refs"] = require_str_list(cl["requirement_refs"], f"{label}.requirement_refs")
        if cl.get("affected_rule_ids") is not None:
            entry["affected_rule_ids"] = require_str_list(cl["affected_rule_ids"], f"{label}.affected_rule_ids")
        change_log.append(entry)

    return {
        "contract_id": contract_id,
        "contract_version": contract_version,
        "frozen": frozen,
        "factored": factored,
        "applicability": applicability,
        "requirements": requirements,
        "axes": axes,
        "axes_by_id": axes_by_id,
        "exclusions": exclusions,
        "rules": rules,
        "conflicts": conflicts,
        "invariants": invariants,
        "metamorphic_relations": metamorphic_relations,
        "tables": parsed_tables,
        "top_invariants": top_invariants,
        "top_metamorphic_relations": top_mrs,
        "verification_plan": verification_plan,
        "change_log": change_log,
        "raw_obj": raw_obj,
    }


def make_grill_question(issue_type, target_id, rule_ids, missing_point, scenario, risk, required_authority):
    return {
        "question_id": f"GM-{target_id}-{issue_type}",
        "issue_type": issue_type,
        "target_id": target_id,
        "rule_ids": rule_ids,
        "missing_decision_point": missing_point,
        "concrete_scenario": scenario,
        "risk": risk,
        "required_authority": required_authority,
        "default_suggestion_policy": "Never apply without explicit user confirmation",
        "on_unanswered": "block_implementation" if risk in ("HIGH", "MEDIUM") else "defer_or_delegate",
    }


def conflict_linked_targets(contract):
    linked = {c["id"]: set(c["rule_ids"]) for c in contract["conflicts"]}
    for group in (contract["rules"], contract["invariants"], contract["metamorphic_relations"]):
        for item in group:
            for cid in item["decision"].get("conflict_refs", []):
                linked.setdefault(cid, set()).add(item["id"])
    return linked


def evaluate_g0_and_g1(contract):
    g0_failures = []
    g1_failures = []
    grill_me_questions = []
    verification_pass_without_authority = []
    linked_by_conflict = conflict_linked_targets(contract)
    bad_conflict_ids = set()
    has_global_bad_conflict = False

    for conflict in contract["conflicts"]:
        if conflict["status"] == "RESOLVED":
            conflict_bad = False
            if conflict["chosen_authority"] not in HUMAN_AUTHORITIES:
                conflict_bad = True
                g0_failures.append({
                    "id": conflict["id"],
                    "kind": "conflict",
                    "reason": "resolved_conflict_missing_human_authority",
                })
            if not conflict["resolution_evidence_refs"]:
                conflict_bad = True
                g0_failures.append({
                    "id": conflict["id"],
                    "kind": "conflict",
                    "reason": "resolved_conflict_missing_evidence_refs",
                })
            if not conflict["resolution"]:
                conflict_bad = True
                g0_failures.append({
                    "id": conflict["id"],
                    "kind": "conflict",
                    "reason": "resolved_conflict_missing_resolution",
                })
            if not conflict["rule_ids"]:
                conflict_bad = True
                g0_failures.append({
                    "id": conflict["id"],
                    "kind": "conflict",
                    "reason": "resolved_conflict_missing_rule_ids",
                })
            if conflict_bad:
                bad_conflict_ids.add(conflict["id"])
                if not conflict["rule_ids"]:
                    has_global_bad_conflict = True
        else:
            bad_conflict_ids.add(conflict["id"])
            if not conflict["rule_ids"]:
                has_global_bad_conflict = True
            g1_failures.append({
                "id": conflict["id"],
                "kind": "conflict",
                "reason": "unresolved_conflict",
                "risk": conflict["risk"],
            })
            grill_me_questions.append(
                make_grill_question(
                    "unresolved_conflict",
                    conflict["id"],
                    sorted(linked_by_conflict.get(conflict["id"], ())),
                    f"Resolve conflict between sources: {', '.join(conflict['sources'])}",
                    conflict["description"],
                    conflict["risk"],
                    "product_owner",
                )
            )

    active_items = (
        [("rule", r) for r in contract["rules"] if r["decision"]["status"] != "REJECTED"]
        + [("invariant", inv) for inv in contract["invariants"] if inv["decision"]["status"] != "REJECTED"]
        + [("metamorphic", mr) for mr in contract["metamorphic_relations"] if mr["decision"]["status"] != "REJECTED"]
    )

    for kind, item in active_items:
        tid = item["id"]
        ev = item["evidence"]
        dec = item["decision"]
        risk = item["risk"]
        verif = item["verification"]
        r_refs = [tid] if kind == "rule" else []
        scenario = item.get("when_raw") if kind == "rule" else item.get("description")

        if ev["type"] in EVIDENCE_REFS_REQUIRED_TYPES and not ev["refs"]:
            g0_failures.append({
                "id": tid,
                "kind": kind,
                "reason": f"evidence_refs_required_for_{ev['type']}",
            })

        item_g1_failed = False

        if kind == "rule" and item["expected"]["status"] == "UNKNOWN":
            item_g1_failed = True
            g1_failures.append({
                "id": tid,
                "kind": kind,
                "reason": "unknown_expected_behavior",
                "risk": risk,
            })
            grill_me_questions.append(
                make_grill_question(
                    "unknown_expected_behavior",
                    tid,
                    r_refs,
                    dec.get("reason") or "Expected output is UNKNOWN",
                    scenario,
                    risk,
                    dec["authority"] or "product_owner",
                )
            )

        d_status = dec["status"]
        if d_status in ("UNRESOLVED", "PROPOSED"):
            item_g1_failed = True
            g1_failures.append({
                "id": tid,
                "kind": kind,
                "reason": f"decision_status_{d_status.lower()}",
                "risk": risk,
            })
            if not (kind == "rule" and item["expected"]["status"] == "UNKNOWN"):
                grill_me_questions.append(
                    make_grill_question(
                        f"decision_{d_status.lower()}",
                        tid,
                        r_refs,
                        dec.get("reason") or f"Decision status is {d_status}",
                        scenario,
                        risk,
                        dec["authority"] or "product_owner",
                    )
                )
        elif d_status == "CONFIRMED":
            if ev["type"] in ("ASSUMPTION", "NONE"):
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "unbacked_confirmation",
                    "evidence_type": ev["type"],
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "unbacked_confirmation",
                        tid,
                        r_refs,
                        f"CONFIRMED rule cannot rely on evidence.type={ev['type']}",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )
            if dec["authority"] not in HUMAN_AUTHORITIES:
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "invalid_confirmation_authority",
                    "authority": dec["authority"],
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "invalid_confirmation_authority",
                        tid,
                        r_refs,
                        f"CONFIRMED item requires human authority, got {dec['authority']!r}",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )
            if risk == "HIGH" and ev["type"] in ("EXISTING_BEHAVIOR", "DERIVED") and not dec.get("authorization_ref"):
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "missing_compatibility_authorization",
                    "evidence_type": ev["type"],
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "missing_compatibility_authorization",
                        tid,
                        r_refs,
                        f"HIGH-risk {ev['type']} rule requires explicit decision.authorization_ref",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )
            elif risk == "MEDIUM" and ev["type"] == "EXISTING_BEHAVIOR" and not dec.get("authorization_ref"):
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "missing_compatibility_authorization",
                    "evidence_type": ev["type"],
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "missing_compatibility_authorization",
                        tid,
                        r_refs,
                        "MEDIUM-risk EXISTING_BEHAVIOR rule requires explicit decision.authorization_ref",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )
        elif d_status == "DELEGATED":
            if risk == "HIGH":
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "high_risk_cannot_be_delegated",
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "high_risk_cannot_be_delegated",
                        tid,
                        r_refs,
                        "HIGH-risk business rule cannot be DELEGATED to an agent",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )
            elif (
                dec["authority"] != "agent_delegated"
                or not dec.get("delegation_scope")
                or not dec.get("reason")
                or not dec.get("authorization_ref")
            ):
                item_g1_failed = True
                g1_failures.append({
                    "id": tid,
                    "kind": kind,
                    "reason": "incomplete_delegation_record",
                    "risk": risk,
                })
                grill_me_questions.append(
                    make_grill_question(
                        "incomplete_delegation_record",
                        tid,
                        r_refs,
                        "DELEGATED item requires authority='agent_delegated', delegation_scope, reason, and authorization_ref",
                        scenario,
                        risk,
                        "product_owner",
                    )
                )

        if has_global_bad_conflict:
            item_g1_failed = True
        if any(cid in bad_conflict_ids for cid in dec.get("conflict_refs", [])):
            item_g1_failed = True
        if any(tid in linked_by_conflict.get(cid, ()) for cid in bad_conflict_ids):
            item_g1_failed = True

        if item_g1_failed and verif["status"] == "PASS":
            verification_pass_without_authority.append(tid)

    return {
        "g0_failures": g0_failures,
        "g1_failures": g1_failures,
        "grill_me_questions": grill_me_questions,
        "verification_pass_without_authority": verification_pass_without_authority,
    }


def authorized_target_ids(contract, *, g0_g1=None):
    """Return active rule/invariant/MR IDs that satisfy canonical G0/G1 provenance and authority."""
    if g0_g1 is None:
        g0_g1 = evaluate_g0_and_g1(contract)
    failed_conflict_g0_ids = {
        item["id"] for item in g0_g1["g0_failures"] if item.get("kind") == "conflict"
    }
    linked_by_conflict = conflict_linked_targets(contract)
    disqualified = set()
    for item in g0_g1["g0_failures"]:
        if item.get("kind") in ("rule", "invariant", "metamorphic"):
            disqualified.add(item["id"])
    for item in g0_g1["g1_failures"]:
        if item.get("kind") in ("rule", "invariant", "metamorphic"):
            disqualified.add(item["id"])
    for conflict in contract["conflicts"]:
        if conflict["status"] == "OPEN" or conflict["id"] in failed_conflict_g0_ids:
            if not conflict["rule_ids"]:
                return set()
            disqualified.update(linked_by_conflict.get(conflict["id"], ()))

    authorized = set()
    for r in contract["rules"]:
        if (
            r["decision"]["status"] in ("CONFIRMED", "DELEGATED")
            and r["expected"]["status"] == "DEFINED"
            and r["id"] not in disqualified
        ):
            authorized.add(r["id"])
    for item in contract["invariants"] + contract["metamorphic_relations"]:
        if item["decision"]["status"] in ("CONFIRMED", "DELEGATED") and item["id"] not in disqualified:
            authorized.add(item["id"])
    return authorized


def check_assert_expected(assert_exp, expected):
    if expected["status"] != "DEFINED":
        return True
    exp_val_key = canonical_key(expected["value"])
    op = assert_exp["op"]
    if op == "equals":
        return exp_val_key == assert_exp["value_key"]
    if op == "not_equals":
        return exp_val_key != assert_exp["value_key"]
    if op == "in":
        return exp_val_key in assert_exp["value_keys"]
    if op == "not_in":
        return exp_val_key not in assert_exp["value_keys"]
    raise ValueError(f"Unsupported assert op: {op!r}")


def parse_string_effect(text):
    eq_idx = text.find("=")
    colon_idx = text.find(":")
    indices = [idx for idx in (eq_idx, colon_idx) if idx != -1]
    if not indices:
        return None
    sep_idx = min(indices)
    return text[:sep_idx].strip(), text[sep_idx + 1:].strip()


def canonical_effect_target_id(raw_id):
    if isinstance(raw_id, str):
        cleaned = raw_id.strip()
        return ("str", cleaned) if cleaned else None
    if type(raw_id) is int:
        return ("number", Decimal(raw_id))
    if isinstance(raw_id, Decimal) and raw_id.is_finite():
        return ("number", raw_id)
    return None


def normalize_effects(effects_list):
    seen_targets = {}
    normalized = set()

    def record_assignment(tkey, val_sig):
        prev = seen_targets.get(tkey)
        if prev is not None and prev != val_sig:
            return False
        seen_targets[tkey] = val_sig
        normalized.add(("assign", tkey, val_sig))
        return True

    for ef in effects_list:
        if isinstance(ef, dict):
            if not ef:
                normalized.add(("opaque", canonical_key(ef)))
                continue
            alias_keys = [k for k in NAMED_EFFECT_TARGET_KEYS if k in ef]
            if len(ef) == 2 and "value" in ef and len(alias_keys) == 1:
                tkey = canonical_effect_target_id(ef[alias_keys[0]])
                if tkey is None:
                    return False, None
                val_sig = ("val", canonical_key(ef["value"]))
                if not record_assignment(tkey, val_sig):
                    return False, None
            elif len(ef) >= 2 and alias_keys:
                return False, None
            else:
                for k, v in ef.items():
                    if not isinstance(k, str) or not k.strip():
                        return False, None
                    tkey = ("str", k.strip())
                    val_sig = ("val", canonical_key(v))
                    if not record_assignment(tkey, val_sig):
                        return False, None
        elif isinstance(ef, str):
            parsed = parse_string_effect(ef)
            if parsed is None:
                normalized.add(("opaque", canonical_key(ef)))
            else:
                lhs_clean, rhs_clean = parsed
                if not lhs_clean:
                    return False, None
                tkey = ("str", lhs_clean)
                val_sig = ("val", canonical_key(rhs_clean))
                if not record_assignment(tkey, val_sig):
                    return False, None
        else:
            normalized.add(("opaque", canonical_key(ef)))
    return True, frozenset(normalized)


def effects_are_compatible(effects_list):
    ok, _ = normalize_effects(effects_list)
    return ok


def evaluate_g2_table(table, *, deadline, table_id=None):
    axes = table["axes"]
    total_domain_size = 1
    for axis in axes:
        total_domain_size *= len(axis["values"])

    base_metrics = {
        "total_domain_size": total_domain_size,
        "excluded_combinations": 0,
        "legal_domain_size": 0,
        "covered_combinations": 0,
        "rule_coverage_rate": None,
    }

    def unknown_table_result(reason, unformalized=()):
        return {
            "status": "UNKNOWN",
            "indeterminate_reason": reason,
            "metrics": base_metrics,
            "uncovered_count": 0,
            "uncovered_combinations": [],
            "uncovered_axes_summary": {},
            "rule_conflicts": [],
            "invariant_violations": [],
            "metamorphic_violations": [],
            "dead_or_shadowed_rules": [],
            "dead_exclusions": [],
            "unformalized_invariants": list(unformalized),
            "formal_check_counts": {"invariants": {}, "metamorphic_relations": {}},
            "vacuous_checks": [],
            "empty_legal_domain": False,
        }

    axis_ids = [axis["id"] for axis in axes]
    axis_pairs = [list(zip(axis["values"], axis["value_keys"])) for axis in axes]

    active_rules = [r for r in table["rules"] if r["decision"]["status"] != "REJECTED"]
    rule_matched_legal = {r["id"]: 0 for r in active_rules}
    rule_effective = {r["id"]: 0 for r in active_rules}
    exclusion_hits = {exc["id"]: 0 for exc in table["exclusions"]}

    formal_invariants = [
        inv for inv in table["invariants"]
        if inv["decision"]["status"] != "REJECTED" and inv["assert_expected"] is not None
    ]
    formal_mrs = [
        mr for mr in table["metamorphic_relations"]
        if mr["decision"]["status"] != "REJECTED" and mr["transform"] is not None
    ]
    unformalized_invariants = [
        inv["id"] for inv in table["invariants"]
        if inv["decision"]["status"] != "REJECTED" and inv["assert_expected"] is None
    ] + [
        mr["id"] for mr in table["metamorphic_relations"]
        if mr["decision"]["status"] != "REJECTED" and mr["transform"] is None
    ]
    inv_checked = {inv["id"]: 0 for inv in formal_invariants}
    mr_checked = {mr["id"]: 0 for mr in formal_mrs}

    excluded_count = 0
    legal_count = 0
    covered_count = 0
    uncovered_count = 0
    uncovered_examples = []
    uncovered_axes_summary = {}
    rule_conflicts = []
    invariant_violations = []
    legal_winners = {}

    for idx, combo in enumerate(itertools.product(*axis_pairs)):
        if (idx & 15) == 0 and time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)

        combo_raw = {aid: pair[0] for aid, pair in zip(axis_ids, combo)}
        combo_keys = {aid: pair[1] for aid, pair in zip(axis_ids, combo)}

        excluded = False
        for exc in table["exclusions"]:
            if condition_matches(exc["when_parsed"], combo_keys):
                exclusion_hits[exc["id"]] += 1
                excluded = True
        if excluded:
            excluded_count += 1
            continue

        legal_count += 1
        matched = []
        for rule in active_rules:
            if condition_matches(rule["when_parsed"], combo_keys):
                rule_matched_legal[rule["id"]] += 1
                matched.append(rule)

        if not matched:
            uncovered_count += 1
            if len(uncovered_examples) < MAX_UNCACHED_EXAMPLES:
                uncovered_examples.append(
                    {"table_id": table_id, "input": combo_raw} if table_id is not None else combo_raw
                )
            for aid, val in combo_raw.items():
                axis_key = f"{table_id}.{aid}" if table_id is not None else aid
                axis_bucket = uncovered_axes_summary.setdefault(axis_key, {})
                vk = dumps_json(val, compact=True) if not isinstance(val, str) else val
                axis_bucket[vk] = axis_bucket.get(vk, 0) + 1
            continue

        covered_count += 1
        max_prio = max(r["priority"] for r in matched)
        winners = [r for r in matched if r["priority"] == max_prio]
        for w in winners:
            rule_effective[w["id"]] += 1

        norm_effects = frozenset()
        conflict_reason = None
        if len(winners) == 1:
            ok_eff, norm_effects = normalize_effects(winners[0]["effects"])
            if not ok_eff:
                conflict_reason = (
                    "incompatible_merge_effects"
                    if winners[0]["combine_mode"] == "merge_effects"
                    else "incompatible_effects"
                )
        else:
            exp_keys = {
                (w["expected"]["status"], canonical_key(w["expected"]["value"]))
                for w in winners
            }
            all_merge = all(w["combine_mode"] == "merge_effects" for w in winners)
            if len(exp_keys) > 1:
                conflict_reason = "mutually_exclusive_expected"
            elif not all_merge:
                winner_norms = []
                any_invalid = False
                for w in winners:
                    ok_w, norm_w = normalize_effects(w["effects"])
                    if not ok_w:
                        any_invalid = True
                        break
                    winner_norms.append(norm_w)
                if any_invalid:
                    conflict_reason = "incompatible_effects"
                elif len(set(winner_norms)) > 1:
                    conflict_reason = "mutually_exclusive_effects"
                else:
                    norm_effects = winner_norms[0]
            else:
                all_winner_effects = [ef for w in winners for ef in w["effects"]]
                ok_all, norm_all = normalize_effects(all_winner_effects)
                if not ok_all:
                    conflict_reason = "incompatible_merge_effects"
                else:
                    norm_effects = norm_all

        if conflict_reason is not None:
            if len(rule_conflicts) < MAX_UNCACHED_EXAMPLES:
                entry = {
                    "rule_ids": [w["id"] for w in winners],
                    "priority": max_prio,
                    "conflict_reason": conflict_reason,
                    "counterexample": combo_raw,
                }
                if table_id is not None:
                    entry["table_id"] = table_id
                rule_conflicts.append(entry)
            continue

        winner = winners[0]

        if formal_mrs:
            full_key = tuple(combo_keys[aid] for aid in axis_ids)
            legal_winners[full_key] = {
                "raw": combo_raw,
                "keys": combo_keys,
                "expected": winner["expected"],
                "effects_key": norm_effects,
            }

        for inv_idx, inv in enumerate(formal_invariants):
            if (inv_idx & 15) == 0 and time.monotonic() > deadline:
                return unknown_table_result("verification_timeout", unformalized_invariants)
            if not condition_matches(inv["scope_parsed"], combo_keys):
                continue
            if any(condition_matches(ex, combo_keys) for ex in inv["exception_when_parsed"]):
                continue
            inv_checked[inv["id"]] += 1
            if not check_assert_expected(inv["assert_expected"], winner["expected"]):
                if len(invariant_violations) < MAX_UNCACHED_EXAMPLES:
                    entry = {
                        "invariant_id": inv["id"],
                        "rule_id": winner["id"],
                        "input": combo_raw,
                        "expected_value": winner["expected"]["value"],
                    }
                    if table_id is not None:
                        entry["table_id"] = table_id
                    invariant_violations.append(entry)

    metamorphic_violations = []
    for mr in formal_mrs:
        if time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)
        t = mr["transform"]
        t_idx = axis_ids.index(t["axis"])
        for mr_idx, (full_key, src) in enumerate(legal_winners.items()):
            if (mr_idx & 15) == 0 and time.monotonic() > deadline:
                return unknown_table_result("verification_timeout", unformalized_invariants)
            if src["keys"][t["axis"]] != t["from_key"]:
                continue
            if not condition_matches(mr["scope_parsed"], src["keys"]):
                continue
            if any(condition_matches(ex, src["keys"]) for ex in mr["exception_when_parsed"]):
                continue

            dst_key = list(full_key)
            dst_key[t_idx] = t["to_key"]
            dst = legal_winners.get(tuple(dst_key))
            if dst is None:
                continue
            if any(condition_matches(ex, dst["keys"]) for ex in mr["exception_when_parsed"]):
                continue

            mr_checked[mr["id"]] += 1
            src_exp = src["expected"]
            dst_exp = dst["expected"]
            violated = False
            if mr["relation"] == "equal_defined_value":
                if (
                    src_exp["status"] != "DEFINED"
                    or dst_exp["status"] != "DEFINED"
                    or canonical_key(src_exp["value"]) != canonical_key(dst_exp["value"])
                ):
                    violated = True
            else:  # equal_expected
                if (
                    src_exp["status"] != dst_exp["status"]
                    or canonical_key(src_exp["value"]) != canonical_key(dst_exp["value"])
                    or src["effects_key"] != dst["effects_key"]
                ):
                    violated = True
            if violated and len(metamorphic_violations) < MAX_UNCACHED_EXAMPLES:
                entry = {
                    "metamorphic_id": mr["id"],
                    "source_input": src["raw"],
                    "transformed_input": dst["raw"],
                    "source_expected": src_exp,
                    "transformed_expected": dst_exp,
                }
                if table_id is not None:
                    entry["table_id"] = table_id
                metamorphic_violations.append(entry)

    dead_rules = []
    for r_idx, r in enumerate(active_rules):
        if (r_idx & 15) == 0 and time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)
        if rule_effective[r["id"]] == 0:
            entry = {
                "rule_id": r["id"],
                "matched_legal_count": rule_matched_legal[r["id"]],
                "effective_matches": rule_effective[r["id"]],
            }
            if table_id is not None:
                entry["table_id"] = table_id
            dead_rules.append(entry)

    dead_exclusions = []
    for e_idx, (eid, cnt) in enumerate(exclusion_hits.items()):
        if (e_idx & 15) == 0 and time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)
        if cnt == 0:
            dead_exclusions.append(eid)

    vacuous_checks = []
    for v_idx, (iid, cnt) in enumerate(inv_checked.items()):
        if (v_idx & 15) == 0 and time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)
        if cnt == 0:
            entry = {
                "id": iid,
                "kind": "invariant",
                "checked_count": 0,
                "disposition": "not_exercised_zero_applicable_inputs",
            }
            if table_id is not None:
                entry["table_id"] = table_id
            vacuous_checks.append(entry)
    for v_idx, (mid, cnt) in enumerate(mr_checked.items()):
        if (v_idx & 15) == 0 and time.monotonic() > deadline:
            return unknown_table_result("verification_timeout", unformalized_invariants)
        if cnt == 0:
            entry = {
                "id": mid,
                "kind": "metamorphic_relation",
                "checked_count": 0,
                "disposition": "not_exercised_zero_applicable_inputs",
            }
            if table_id is not None:
                entry["table_id"] = table_id
            vacuous_checks.append(entry)

    empty_legal = legal_count == 0
    coverage_rate = round(covered_count / legal_count, 4) if legal_count > 0 else 0.0

    g2_failed = (
        empty_legal
        or uncovered_count > 0
        or len(rule_conflicts) > 0
        or len(invariant_violations) > 0
        or len(metamorphic_violations) > 0
        or len(dead_rules) > 0
    )

    result = {
        "status": "FAIL" if g2_failed else "PASS",
        "indeterminate_reason": None,
        "metrics": {
            "total_domain_size": total_domain_size,
            "excluded_combinations": excluded_count,
            "legal_domain_size": legal_count,
            "covered_combinations": covered_count,
            "rule_coverage_rate": coverage_rate,
        },
        "uncovered_count": uncovered_count,
        "uncovered_combinations": uncovered_examples,
        "uncovered_axes_summary": uncovered_axes_summary,
        "rule_conflicts": rule_conflicts,
        "invariant_violations": invariant_violations,
        "metamorphic_violations": metamorphic_violations,
        "dead_or_shadowed_rules": dead_rules,
        "dead_exclusions": dead_exclusions,
        "unformalized_invariants": unformalized_invariants,
        "formal_check_counts": {
            "invariants": inv_checked,
            "metamorphic_relations": mr_checked,
        },
        "vacuous_checks": vacuous_checks,
        "empty_legal_domain": empty_legal,
    }
    if time.monotonic() > deadline:
        return unknown_table_result("verification_timeout", unformalized_invariants)
    return result


def evaluate_g2(contract, *, max_combinations, timeout_seconds):
    require_int(max_combinations, "max_combinations", minimum=1)
    timeout_seconds = require_timeout_seconds(timeout_seconds, "timeout_seconds")

    per_table_domains = []
    for table in contract["tables"]:
        dom_size = 1
        for axis in table["axes"]:
            dom_size *= len(axis["values"])
        per_table_domains.append({"table_id": table["id"], "total_domain_size": dom_size})
    total_domain_size = sum(d["total_domain_size"] for d in per_table_domains)

    base_metrics = {
        "total_domain_size": total_domain_size,
        "excluded_combinations": 0,
        "legal_domain_size": 0,
        "covered_combinations": 0,
        "rule_coverage_rate": None,
    }

    def unknown_result(reason, unformalized=()):
        return {
            "status": "UNKNOWN",
            "indeterminate_reason": reason,
            "metrics": base_metrics,
            "per_table_domains": per_table_domains,
            "uncovered_count": 0,
            "uncovered_combinations": [],
            "uncovered_axes_summary": {},
            "rule_conflicts": [],
            "invariant_violations": [],
            "metamorphic_violations": [],
            "dead_or_shadowed_rules": [],
            "dead_exclusions": [],
            "unformalized_invariants": list(unformalized),
            "formal_check_counts": {"invariants": {}, "metamorphic_relations": {}},
            "vacuous_checks": [],
            "empty_legal_domain": False,
        }

    if total_domain_size > max_combinations:
        return unknown_result("domain_exceeds_max_combinations")

    if timeout_seconds <= 0:
        return unknown_result("verification_timeout")

    deadline = time.monotonic() + timeout_seconds
    if not contract["factored"]:
        result = evaluate_g2_table(contract["tables"][0], deadline=deadline, table_id=None)
        result["per_table_domains"] = per_table_domains
        return result

    top_unformalized = [
        inv["id"] for inv in contract["top_invariants"]
        if inv["decision"]["status"] != "REJECTED"
    ] + [
        mr["id"] for mr in contract["top_metamorphic_relations"]
        if mr["decision"]["status"] != "REJECTED"
    ]
    all_unformalized = [
        inv["id"] for inv in contract["invariants"]
        if inv["decision"]["status"] != "REJECTED" and inv["assert_expected"] is None
    ] + [
        mr["id"] for mr in contract["metamorphic_relations"]
        if mr["decision"]["status"] != "REJECTED" and mr["transform"] is None
    ]

    excluded_count = 0
    legal_count = 0
    covered_count = 0
    uncovered_count = 0
    uncovered_examples = []
    uncovered_axes_summary = {}
    rule_conflicts = []
    invariant_violations = []
    metamorphic_violations = []
    dead_rules = []
    dead_exclusions = []
    unformalized_invariants = []
    inv_checked = {}
    mr_checked = {}
    vacuous_checks = []
    empty_legal = False
    any_failed = False
    table_summaries = []

    for table in contract["tables"]:
        tr = evaluate_g2_table(table, deadline=deadline, table_id=table["id"])
        if tr["status"] == "UNKNOWN":
            return unknown_result(tr["indeterminate_reason"], all_unformalized)

        tm = tr["metrics"]
        excluded_count += tm["excluded_combinations"]
        legal_count += tm["legal_domain_size"]
        covered_count += tm["covered_combinations"]
        uncovered_count += tr["uncovered_count"]
        uncovered_examples = (uncovered_examples + tr["uncovered_combinations"])[:MAX_UNCACHED_EXAMPLES]
        uncovered_axes_summary.update(tr["uncovered_axes_summary"])
        rule_conflicts = (rule_conflicts + tr["rule_conflicts"])[:MAX_UNCACHED_EXAMPLES]
        invariant_violations = (invariant_violations + tr["invariant_violations"])[:MAX_UNCACHED_EXAMPLES]
        metamorphic_violations = (metamorphic_violations + tr["metamorphic_violations"])[:MAX_UNCACHED_EXAMPLES]
        dead_rules.extend(tr["dead_or_shadowed_rules"])
        dead_exclusions.extend(tr["dead_exclusions"])
        unformalized_invariants.extend(tr["unformalized_invariants"])
        inv_checked.update(tr["formal_check_counts"]["invariants"])
        mr_checked.update(tr["formal_check_counts"]["metamorphic_relations"])
        vacuous_checks.extend(tr["vacuous_checks"])
        empty_legal = empty_legal or tr["empty_legal_domain"]
        any_failed = any_failed or (tr["status"] == "FAIL")

        active_table_rules = sum(1 for r in table["rules"] if r["decision"]["status"] != "REJECTED")
        table_summaries.append({
            "table_id": table["id"],
            "status": tr["status"],
            "total_domain_size": tm["total_domain_size"],
            "excluded_combinations": tm["excluded_combinations"],
            "legal_domain_size": tm["legal_domain_size"],
            "covered_combinations": tm["covered_combinations"],
            "rule_coverage_rate": tm["rule_coverage_rate"],
            "active_rule_count": active_table_rules,
            "uncovered_count": tr["uncovered_count"],
            "rule_conflict_count": len(tr["rule_conflicts"]),
            "invariant_violation_count": len(tr["invariant_violations"]),
            "metamorphic_violation_count": len(tr["metamorphic_violations"]),
            "dead_or_shadowed_rule_count": len(tr["dead_or_shadowed_rules"]),
        })

    unformalized_invariants.extend(top_unformalized)
    if time.monotonic() > deadline:
        return unknown_result("verification_timeout", all_unformalized)

    coverage_rate = round(covered_count / legal_count, 4) if legal_count > 0 else 0.0
    return {
        "status": "FAIL" if any_failed else "PASS",
        "indeterminate_reason": None,
        "metrics": {
            "total_domain_size": total_domain_size,
            "excluded_combinations": excluded_count,
            "legal_domain_size": legal_count,
            "covered_combinations": covered_count,
            "rule_coverage_rate": coverage_rate,
        },
        "per_table_domains": per_table_domains,
        "table_summaries": table_summaries,
        "uncovered_count": uncovered_count,
        "uncovered_combinations": uncovered_examples,
        "uncovered_axes_summary": uncovered_axes_summary,
        "rule_conflicts": rule_conflicts,
        "invariant_violations": invariant_violations,
        "metamorphic_violations": metamorphic_violations,
        "dead_or_shadowed_rules": dead_rules,
        "dead_exclusions": dead_exclusions,
        "unformalized_invariants": unformalized_invariants,
        "formal_check_counts": {
            "invariants": inv_checked,
            "metamorphic_relations": mr_checked,
        },
        "vacuous_checks": vacuous_checks,
        "empty_legal_domain": empty_legal,
    }


def evaluate_g4(contract, *, require_frozen, prerequisite_gates_pass):
    covered_targets = set()
    for vp in contract["verification_plan"]:
        covered_targets.update(vp["targets"])

    missing_targets = []
    for rule in contract["rules"]:
        if rule["decision"]["status"] != "REJECTED" and rule["risk"] in ("HIGH", "MEDIUM"):
            if rule["id"] not in covered_targets and not rule["verification"]["test_refs"]:
                missing_targets.append(rule["id"])
    for inv in contract["invariants"]:
        if inv["decision"]["status"] != "REJECTED":
            if inv["id"] not in covered_targets and not inv["verification"]["test_refs"]:
                missing_targets.append(inv["id"])
    for mr in contract["metamorphic_relations"]:
        if mr["decision"]["status"] != "REJECTED":
            if mr["id"] not in covered_targets and not mr["verification"]["test_refs"]:
                missing_targets.append(mr["id"])

    freeze_errors = []
    if require_frozen and not contract["frozen"]:
        freeze_errors.append("contract_not_frozen")
    if contract["frozen"] and not prerequisite_gates_pass:
        freeze_errors.append("prerequisite_gates_unmet")

    if missing_targets or freeze_errors:
        status = "FAIL"
    elif contract["frozen"]:
        status = "PASS"
    else:
        status = "UNFROZEN"

    return {
        "status": status,
        "missing_verification_targets": missing_targets,
        "freeze_errors": freeze_errors,
    }


def evaluate_contract(
    raw_bytes,
    *,
    require_frozen=False,
    max_combinations=100000,
    timeout_seconds=10.0,
    strict_complexity=False,
):
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    contract = parse_and_validate_contract(raw_bytes)

    g0_g1 = evaluate_g0_and_g1(contract)
    g2 = evaluate_g2(contract, max_combinations=max_combinations, timeout_seconds=timeout_seconds)

    g0_status = "FAIL" if g0_g1["g0_failures"] else "PASS"
    g1_status = "FAIL" if g0_g1["g1_failures"] else "PASS"
    g2_status = g2["status"]
    prerequisite_gates_pass = (g0_status == "PASS" and g1_status == "PASS" and g2_status == "PASS")

    g4 = evaluate_g4(
        contract,
        require_frozen=require_frozen,
        prerequisite_gates_pass=prerequisite_gates_pass,
    )
    g4_status = g4["status"]

    active_items = (
        [r for r in contract["rules"] if r["decision"]["status"] != "REJECTED"]
        + [inv for inv in contract["invariants"] if inv["decision"]["status"] != "REJECTED"]
        + [mr for mr in contract["metamorphic_relations"] if mr["decision"]["status"] != "REJECTED"]
    )
    failed_verification_targets = [
        item["id"] for item in active_items if item["verification"]["status"] == "FAIL"
    ]
    unknown_verification_targets = [
        item["id"] for item in active_items if item["verification"]["status"] == "UNKNOWN"
    ]

    if g2_status == "UNKNOWN":
        overall_status = "UNKNOWN"
        recommended_action = "hold_indeterminate"
        exit_code = 1
    elif g0_status == "FAIL" or g2_status == "FAIL":
        overall_status = "FAIL"
        recommended_action = "revise_contract"
        exit_code = 1
    elif g1_status == "FAIL":
        overall_status = "FAIL"
        recommended_action = "targeted_grill_me"
        exit_code = 1
    elif g4_status == "FAIL":
        overall_status = "FAIL"
        recommended_action = "complete_freeze_artifacts"
        exit_code = 1
    elif failed_verification_targets:
        overall_status = "FAIL"
        recommended_action = "rework_implementation"
        exit_code = 1
    elif require_frozen and unknown_verification_targets:
        overall_status = "UNKNOWN"
        recommended_action = "hold_indeterminate"
        exit_code = 1
    else:
        overall_status = "PASS"
        recommended_action = "ready_for_implementation" if contract["frozen"] else "proceed_to_review"
        exit_code = 0

    active_rules = [r for r in contract["rules"] if r["decision"]["status"] != "REJECTED"]
    verif_counts = {s: 0 for s in VERIFICATION_STATUSES}
    confirmed_count = 0
    delegated_count = 0
    unresolved_count = 0
    unauth_high = 0
    authorized_ids = authorized_target_ids(contract, g0_g1=g0_g1)

    for r in active_rules:
        verif_counts[r["verification"]["status"]] += 1
        ds = r["decision"]["status"]
        if ds == "CONFIRMED":
            confirmed_count += 1
        elif ds == "DELEGATED":
            delegated_count += 1
        elif ds in ("UNRESOLVED", "PROPOSED"):
            unresolved_count += 1
        if r["risk"] == "HIGH" and r["id"] not in authorized_ids:
            unauth_high += 1

    contract_bytes = len(raw_bytes)
    total_dom = g2["metrics"]["total_domain_size"]
    excl_dom = g2["metrics"]["excluded_combinations"]
    exclusion_ratio = round(excl_dom / total_dom, 4) if total_dom > 0 else 0.0

    metrics = {
        **g2["metrics"],
        "contract_bytes": contract_bytes,
        "exclusion_ratio": exclusion_ratio,
        "active_rule_count": len(active_rules),
        "rejected_rule_count": len(contract["rules"]) - len(active_rules),
        "confirmed_rule_count": confirmed_count,
        "delegated_rule_count": delegated_count,
        "unresolved_rule_count": unresolved_count,
        "unauthorized_high_risk_count": unauth_high,
        "verification_counts": verif_counts,
    }
    if contract["factored"]:
        metrics["table_count"] = len(contract["tables"])

    warnings = []
    if g2["dead_exclusions"]:
        warnings.append({"dead_exclusions": g2["dead_exclusions"]})
    if g2["unformalized_invariants"]:
        warnings.append({"unformalized_invariants": g2["unformalized_invariants"]})
    if g2["vacuous_checks"]:
        warnings.append({"vacuous_checks": g2["vacuous_checks"]})

    complexity_warnings = []
    if (
        g2_status != "UNKNOWN"
        and total_dom >= COMPLEXITY_MIN_DOMAIN_FOR_EXCLUSION_WARN
        and exclusion_ratio > COMPLEXITY_MAX_EXCLUSION_RATIO
    ):
        complexity_warnings.append({
            "complexity_warning": "high_exclusion_ratio",
            "exclusion_ratio": exclusion_ratio,
            "total_domain_size": total_dom,
            "legal_domain_size": g2["metrics"]["legal_domain_size"],
            "recommendation": (
                "Contract excludes >70% of its Cartesian domain; factor disjoint sub-decisions "
                "into tables[] to eliminate cross-node state explosion."
            ),
        })
    if contract_bytes > COMPLEXITY_MAX_CONTRACT_BYTES:
        complexity_warnings.append({
            "complexity_warning": "oversized_contract_bytes",
            "contract_bytes": contract_bytes,
            "limit_bytes": COMPLEXITY_MAX_CONTRACT_BYTES,
            "recommendation": (
                "Contract exceeds 24 KB; factor into tables[], limit contract rules to semantic "
                "decision points (Delta Contract), and use executable oracle/PBT for numeric/combinatorial verification."
            ),
        })
    if len(active_rules) > COMPLEXITY_MAX_ACTIVE_RULES:
        complexity_warnings.append({
            "complexity_warning": "high_rule_count",
            "active_rule_count": len(active_rules),
            "recommended_max": COMPLEXITY_MAX_ACTIVE_RULES,
            "recommendation": (
                "More than 30 active rules in one contract; split into focused tables[] or scope "
                "to high-risk/ambiguous semantic decisions only."
            ),
        })
    oversized_tables = [
        d for d in g2.get("per_table_domains", [])
        if d["total_domain_size"] > COMPLEXITY_MAX_TABLE_DOMAIN
    ]
    if oversized_tables:
        complexity_warnings.append({
            "complexity_warning": "large_table_domain",
            "tables": oversized_tables,
            "recommended_max": COMPLEXITY_MAX_TABLE_DOMAIN,
            "recommendation": (
                "Single decision table domain exceeds 2,000 combinations; split orthogonal "
                "sub-decisions into tables[] or keep semantic contract thin with executable oracle/PBT."
            ),
        })
    warnings.extend(complexity_warnings)

    if strict_complexity and complexity_warnings and overall_status == "PASS":
        overall_status = "FAIL"
        recommended_action = "factor_contract"
        exit_code = 1

    planned_targets = {tid for vp in contract["verification_plan"] for tid in vp["targets"]}
    required_targets = sorted(
        {
            r["id"]
            for r in contract["rules"]
            if r["decision"]["status"] != "REJECTED"
            and (
                r["risk"] in ("HIGH", "MEDIUM")
                or r["id"] in planned_targets
                or bool(r["verification"]["test_refs"])
            )
        }
        | {inv["id"] for inv in contract["invariants"] if inv["decision"]["status"] != "REJECTED"}
        | {mr["id"] for mr in contract["metamorphic_relations"] if mr["decision"]["status"] != "REJECTED"}
    )

    g2_findings = {
        "indeterminate_reason": g2["indeterminate_reason"],
        "empty_legal_domain": g2["empty_legal_domain"],
        "uncovered_count": g2["uncovered_count"],
        "uncovered_combinations": g2["uncovered_combinations"],
        "uncovered_axes_summary": g2["uncovered_axes_summary"],
        "rule_conflicts": g2["rule_conflicts"],
        "invariant_violations": g2["invariant_violations"],
        "metamorphic_violations": g2["metamorphic_violations"],
        "dead_or_shadowed_rules": g2["dead_or_shadowed_rules"],
        "formal_check_counts": g2["formal_check_counts"],
        "vacuous_checks": g2["vacuous_checks"],
    }
    if contract["factored"] and "table_summaries" in g2:
        g2_findings["tables"] = g2["table_summaries"]

    report = {
        "contract_id": contract["contract_id"],
        "contract_version": contract["contract_version"],
        "frozen": contract["frozen"],
        "decision_contract_sha256": sha256,
        "overall_status": overall_status,
        "recommended_action": recommended_action,
        "gates": {
            "G0": g0_status,
            "G1": g1_status,
            "G2": g2_status,
            "G4": g4_status,
        },
        "metrics": metrics,
        "g0_failures": g0_g1["g0_failures"],
        "g1_failures": g0_g1["g1_failures"],
        "grill_me_questions": g0_g1["grill_me_questions"],
        "verification_pass_without_authority": g0_g1["verification_pass_without_authority"],
        "g2_findings": g2_findings,
        "g4_findings": {
            "missing_verification_targets": g4["missing_verification_targets"],
            "freeze_errors": g4["freeze_errors"],
        },
        "verification_findings": {
            "active_targets": sorted(item["id"] for item in active_items),
            "required_targets": required_targets,
            "failed_targets": failed_verification_targets,
            "unknown_targets": unknown_verification_targets,
        },
        "warnings": warnings,
    }
    if contract["applicability"] is not None:
        report["applicability"] = contract["applicability"]
    return exit_code, report


def semantic_rule_snapshot(rule):
    snap = {
        "requirement_refs": rule["requirement_refs"],
        "when": rule["when_raw"],
        "expected": rule["expected"],
        "evidence": rule["evidence"],
        "decision": rule["decision"],
        "risk": rule["risk"],
        "priority": rule["priority"],
        "effects": rule["effects"],
        "combine_mode": rule["combine_mode"],
        "verification_test_refs": rule["verification"]["test_refs"],
    }
    if rule.get("table_id") is not None:
        snap["table_id"] = rule["table_id"]
    return snap


def semantic_item_snapshot(item, *, include_inv=False, include_mr=False):
    snap = {
        "requirement_refs": item["requirement_refs"],
        "description": item["description"],
        "evidence": item["evidence"],
        "decision": item["decision"],
        "risk": item["risk"],
        "verification_test_refs": item["verification"]["test_refs"],
    }
    if item.get("table_id") is not None:
        snap["table_id"] = item["table_id"]
    if include_inv:
        snap["scope"] = item["scope_raw"]
        snap["exception_when"] = item["exception_when_raw"]
        snap["assert_expected"] = item["assert_expected_raw"]
    if include_mr:
        snap["scope"] = item["scope_raw"]
        snap["exception_when"] = item["exception_when_raw"]
        snap["transform"] = item["transform_raw"]
        snap["relation"] = item["relation"]
    return snap


def axis_metadata_snapshot(axis):
    return {
        "name": axis.get("name"),
        "type": axis.get("type"),
        "evidence_refs": axis.get("evidence_refs"),
        "boundaries": axis.get("boundaries"),
        "equivalence_classes": axis.get("equivalence_classes"),
        "dependencies": axis.get("dependencies"),
    }


def conditions_overlap(cond_a, cond_b):
    for aid in set(cond_a.keys()) & set(cond_b.keys()):
        ka, va = cond_a[aid]
        kb, vb = cond_b[aid]
        if ka != "wildcard" and kb != "wildcard" and not (va & vb):
            return False
    return True


def mr_overlaps_condition(rule_cond, mr):
    scope_cond = mr["scope_parsed"]
    transform = mr["transform"]
    if transform is None:
        return conditions_overlap(rule_cond, scope_cond)
    t_axis = transform["axis"]
    if t_axis in scope_cond and scope_cond[t_axis][0] != "wildcard":
        if transform["from_key"] not in scope_cond[t_axis][1]:
            return False
    src_cond = dict(scope_cond)
    src_cond[t_axis] = ("eq", {transform["from_key"]})
    dst_cond = dict(scope_cond)
    dst_cond[t_axis] = ("eq", {transform["to_key"]})
    return conditions_overlap(rule_cond, src_cond) or conditions_overlap(rule_cond, dst_cond)


def diff_contracts(old_bytes, new_bytes):
    old_sha = hashlib.sha256(old_bytes).hexdigest()
    new_sha = hashlib.sha256(new_bytes).hexdigest()
    old = parse_and_validate_contract(old_bytes)
    new = parse_and_validate_contract(new_bytes)

    frozen_version_violation = (
        old["frozen"]
        and old_sha != new_sha
        and old["contract_version"] == new["contract_version"]
    )

    either_factored = old["factored"] or new["factored"]
    structure_changed = old["factored"] != new["factored"]
    old_table_ids = [t["id"] for t in old["tables"]] if old["factored"] else []
    new_table_ids = [t["id"] for t in new["tables"]] if new["factored"] else []
    tables_added = sorted(set(new_table_ids) - set(old_table_ids))
    tables_removed = sorted(set(old_table_ids) - set(new_table_ids))

    if either_factored:
        old_axes_obj = {
            (t["id"] if old["factored"] else None, a["id"]): a
            for t in old["tables"]
            for a in t["axes"]
        }
        new_axes_obj = {
            (t["id"] if new["factored"] else None, a["id"]): a
            for t in new["tables"]
            for a in t["axes"]
        }
        fmt_axis_key = lambda k: f"{k[0]}.{k[1]}" if k[0] is not None else k[1]
    else:
        old_axes_obj = {a["id"]: a for a in old["axes"]}
        new_axes_obj = {a["id"]: a for a in new["axes"]}
        fmt_axis_key = lambda k: k

    old_axes = {aid: [canonical_key(v) for v in ax["values"]] for aid, ax in old_axes_obj.items()}
    new_axes = {aid: [canonical_key(v) for v in ax["values"]] for aid, ax in new_axes_obj.items()}

    axes_added_keys = set(new_axes) - set(old_axes)
    axes_removed_keys = set(old_axes) - set(new_axes)
    axes_domain_changed_keys = {
        aid for aid in (set(old_axes) & set(new_axes))
        if old_axes[aid] != new_axes[aid]
    }
    axes_metadata_changed_keys = {
        aid for aid in (set(old_axes_obj) & set(new_axes_obj))
        if canonical_key(axis_metadata_snapshot(old_axes_obj[aid]))
        != canonical_key(axis_metadata_snapshot(new_axes_obj[aid]))
    }
    axes_added = sorted(fmt_axis_key(k) for k in axes_added_keys)
    axes_removed = sorted(fmt_axis_key(k) for k in axes_removed_keys)
    axes_domain_changed = sorted(fmt_axis_key(k) for k in axes_domain_changed_keys)
    axes_metadata_changed = sorted(fmt_axis_key(k) for k in axes_metadata_changed_keys)

    if either_factored:
        old_excls = {
            (t["id"] if old["factored"] else None, e["id"]): (
                canonical_key(e["when_raw"]),
                e["reason"],
                e["evidence_refs"],
            )
            for t in old["tables"]
            for e in t["exclusions"]
        }
        new_excls = {
            (t["id"] if new["factored"] else None, e["id"]): (
                canonical_key(e["when_raw"]),
                e["reason"],
                e["evidence_refs"],
            )
            for t in new["tables"]
            for e in t["exclusions"]
        }
    else:
        old_excls = {
            e["id"]: (canonical_key(e["when_raw"]), e["reason"], e["evidence_refs"])
            for e in old["exclusions"]
        }
        new_excls = {
            e["id"]: (canonical_key(e["when_raw"]), e["reason"], e["evidence_refs"])
            for e in new["exclusions"]
        }
    exclusions_changed = old_excls != new_excls

    old_reqs = {r["id"]: canonical_key(r) for r in old["requirements"]}
    new_reqs = {r["id"]: canonical_key(r) for r in new["requirements"]}
    requirements_changed = old_reqs != new_reqs

    old_rules = {r["id"]: r for r in old["rules"]}
    new_rules = {r["id"]: r for r in new["rules"]}
    rules_added = sorted(set(new_rules) - set(old_rules))
    rules_removed = sorted(set(old_rules) - set(new_rules))
    rules_modified = sorted(
        rid for rid in (set(old_rules) & set(new_rules))
        if canonical_key(semantic_rule_snapshot(old_rules[rid]))
        != canonical_key(semantic_rule_snapshot(new_rules[rid]))
    )

    old_invs = {i["id"]: canonical_key(semantic_item_snapshot(i, include_inv=True)) for i in old["invariants"]}
    new_invs = {i["id"]: canonical_key(semantic_item_snapshot(i, include_inv=True)) for i in new["invariants"]}
    invariants_changed = old_invs != new_invs

    old_mrs = {m["id"]: canonical_key(semantic_item_snapshot(m, include_mr=True)) for m in old["metamorphic_relations"]}
    new_mrs = {m["id"]: canonical_key(semantic_item_snapshot(m, include_mr=True)) for m in new["metamorphic_relations"]}
    mrs_changed = old_mrs != new_mrs

    old_conflicts = {c["id"]: c for c in old["conflicts"]}
    new_conflicts = {c["id"]: c for c in new["conflicts"]}
    old_conflict_links = conflict_linked_targets(old)
    new_conflict_links = conflict_linked_targets(new)
    conflicts_changed = canonical_key(old_conflicts) != canonical_key(new_conflicts)
    conflict_requires_full = False
    conflict_affected_targets = set()
    for cid in set(old_conflicts) | set(new_conflicts):
        if (
            cid not in old_conflicts
            or cid not in new_conflicts
            or canonical_key(old_conflicts[cid]) != canonical_key(new_conflicts[cid])
        ):
            old_c = old_conflicts.get(cid)
            new_c = new_conflicts.get(cid)
            if (old_c is not None and not old_c["rule_ids"]) or (
                new_c is not None and not new_c["rule_ids"]
            ):
                conflict_requires_full = True
            else:
                if old_c is not None:
                    conflict_affected_targets.update(old_conflict_links.get(cid, ()))
                if new_c is not None:
                    conflict_affected_targets.update(new_conflict_links.get(cid, ()))

    old_vp = {v["id"]: v for v in old["verification_plan"]}
    new_vp = {v["id"]: v for v in new["verification_plan"]}
    vp_changed = canonical_key(old_vp) != canonical_key(new_vp)
    vp_affected_targets = set()
    vp_invalidated_tests = set()
    for vid in set(old_vp) | set(new_vp):
        if (
            vid not in old_vp
            or vid not in new_vp
            or canonical_key(old_vp[vid]) != canonical_key(new_vp[vid])
        ):
            for vp_obj in (old_vp.get(vid), new_vp.get(vid)):
                if vp_obj is not None:
                    vp_affected_targets.update(vp_obj["targets"])
                    vp_invalidated_tests.update(vp_obj.get("test_refs", []))

    full_triggers = bool(
        structure_changed
        or tables_added
        or tables_removed
        or axes_added
        or axes_removed
        or axes_domain_changed
        or axes_metadata_changed
        or exclusions_changed
        or requirements_changed
        or invariants_changed
        or mrs_changed
        or conflict_requires_full
    )

    all_rule_ids = set(old_rules) | set(new_rules)
    conflict_affected_rules = conflict_affected_targets & all_rule_ids
    seed_rule_ids = (
        set(rules_added)
        | set(rules_removed)
        | set(rules_modified)
        | conflict_affected_rules
        | (vp_affected_targets & all_rule_ids)
    )
    overlapping_rule_ids = set()
    if not full_triggers and seed_rule_ids:
        seed_rules = [old_rules[rid] for rid in seed_rule_ids if rid in old_rules] + [
            new_rules[rid] for rid in seed_rule_ids if rid in new_rules
        ]
        for sr in seed_rules:
            for cand in old["rules"] + new["rules"]:
                if cand["table_id"] != sr["table_id"]:
                    continue
                if cand["id"] not in seed_rule_ids and conditions_overlap(sr["when_parsed"], cand["when_parsed"]):
                    overlapping_rule_ids.add(cand["id"])

    affected_rule_ids = sorted(seed_rule_ids | overlapping_rule_ids)
    affected_targets = set(affected_rule_ids) | vp_affected_targets | conflict_affected_targets
    if not full_triggers and seed_rule_ids:
        seed_rules = [old_rules[rid] for rid in seed_rule_ids if rid in old_rules] + [
            new_rules[rid] for rid in seed_rule_ids if rid in new_rules
        ]
        for inv in old["invariants"] + new["invariants"]:
            if any(
                sr["table_id"] == inv["table_id"] and conditions_overlap(sr["when_parsed"], inv["scope_parsed"])
                for sr in seed_rules
            ):
                affected_targets.add(inv["id"])
        for mr in old["metamorphic_relations"] + new["metamorphic_relations"]:
            if any(
                sr["table_id"] == mr["table_id"] and mr_overlaps_condition(sr["when_parsed"], mr)
                for sr in seed_rules
            ):
                affected_targets.add(mr["id"])

    if full_triggers:
        reverification_scope = "full"
    elif affected_targets or conflicts_changed or vp_changed:
        reverification_scope = "targeted"
    else:
        reverification_scope = "none"

    invalidated_tests = set()
    if reverification_scope == "full":
        for src in (old, new):
            for vp in src["verification_plan"]:
                invalidated_tests.update(vp.get("test_refs", []))
            for group in (src["rules"], src["invariants"], src["metamorphic_relations"]):
                for item in group:
                    invalidated_tests.update(item["verification"]["test_refs"])
    elif reverification_scope == "targeted":
        invalidated_tests.update(vp_invalidated_tests)
        for src in (old, new):
            for group in (src["rules"], src["invariants"], src["metamorphic_relations"]):
                for item in group:
                    if item["id"] in affected_targets:
                        invalidated_tests.update(item["verification"]["test_refs"])
            for vp in src["verification_plan"]:
                if affected_targets & set(vp["targets"]):
                    invalidated_tests.update(vp.get("test_refs", []))

    report = {
        "old_contract_id": old["contract_id"],
        "new_contract_id": new["contract_id"],
        "old_version": old["contract_version"],
        "new_version": new["contract_version"],
        "old_sha256": old_sha,
        "new_sha256": new_sha,
        "content_changed": old_sha != new_sha,
        "frozen_version_violation": frozen_version_violation,
        "axes_added": axes_added,
        "axes_removed": axes_removed,
        "axes_domain_changed": axes_domain_changed,
        "axes_metadata_changed": axes_metadata_changed,
        "exclusions_changed": exclusions_changed,
        "requirements_changed": requirements_changed,
        "conflicts_changed": conflicts_changed,
        "verification_plan_changed": vp_changed,
        "rules_added": rules_added,
        "rules_removed": rules_removed,
        "rules_modified": rules_modified,
        "overlapping_rule_ids": sorted(overlapping_rule_ids),
        "invariants_changed": invariants_changed,
        "metamorphic_relations_changed": mrs_changed,
        "affected_rule_ids": affected_rule_ids,
        "affected_target_ids": sorted(affected_targets),
        "invalidated_test_refs": sorted(invalidated_tests),
        "reverification_scope": reverification_scope,
    }
    if either_factored:
        affected_table_ids = set(tables_added) | set(tables_removed)
        if structure_changed:
            affected_table_ids.update(old_table_ids)
            affected_table_ids.update(new_table_ids)
        for k in (
            axes_added_keys | axes_removed_keys | axes_domain_changed_keys | axes_metadata_changed_keys
        ):
            if k[0] is not None:
                affected_table_ids.add(k[0])
        for k in (set(old_excls) ^ set(new_excls)) | {
            ek for ek in (set(old_excls) & set(new_excls)) if old_excls[ek] != new_excls[ek]
        }:
            if k[0] is not None:
                affected_table_ids.add(k[0])
        target_tables = {}
        for src in (old, new):
            for group in (src["rules"], src["invariants"], src["metamorphic_relations"]):
                for item in group:
                    if item.get("table_id") is not None:
                        target_tables.setdefault(item["id"], set()).add(item["table_id"])
        for tid in affected_targets:
            affected_table_ids.update(target_tables.get(tid, ()))
        if requirements_changed or conflict_requires_full:
            affected_table_ids.update(old_table_ids)
            affected_table_ids.update(new_table_ids)
        report.update({
            "tables_added": tables_added,
            "tables_removed": tables_removed,
            "affected_table_ids": sorted(affected_table_ids),
        })
    return (1 if frozen_version_violation else 0), report


def md_escape(value):
    if isinstance(value, str):
        text = value
    else:
        text = dumps_json(value, compact=True, sort_keys=True)
    return text.replace("|", "\\|").replace("\n", " ")


def render_table_markdown(lines, table, *, h_axes, h_exclusions, h_rules, h_invariants, h_mrs):
    lines.extend([
        "",
        h_axes,
        "",
        "| Axis ID | Values | Dependencies | Evidence Refs |",
        "| --- | --- | --- | --- |",
    ])
    for axis in table["axes"]:
        vals = ", ".join(f"`{md_escape(v)}`" for v in axis["values"])
        deps = md_escape(axis.get("dependencies", "-"))
        refs = ", ".join(axis.get("evidence_refs", [])) or "-"
        lines.append(f"| `{md_escape(axis['id'])}` | {vals} | {deps} | {md_escape(refs)} |")

    if table["exclusions"]:
        lines.extend([
            "",
            h_exclusions,
            "",
            "| Exclusion ID | When | Reason | Evidence Refs |",
            "| --- | --- | --- | --- |",
        ])
        for exc in table["exclusions"]:
            lines.append(
                f"| `{md_escape(exc['id'])}` | `{md_escape(exc['when_raw'])}` | "
                f"{md_escape(exc['reason'])} | {md_escape(', '.join(exc['evidence_refs']))} |"
            )

    axis_ids = [a["id"] for a in table["axes"]]
    header_cols = ["Rule ID", "Prio", *axis_ids, "Expected", "Effects", "Evidence", "Decision", "Risk", "Verification"]
    lines.extend([
        "",
        h_rules,
        "",
        "| " + " | ".join(header_cols) + " |",
        "| " + " | ".join(["---"] * len(header_cols)) + " |",
    ])
    for rule in table["rules"]:
        exp_str = (
            "UNKNOWN"
            if rule["expected"]["status"] == "UNKNOWN"
            else dumps_json(rule["expected"]["value"], compact=True, sort_keys=True)
        )
        eff_str = md_escape(rule["effects"]) if rule["effects"] else "-"
        axis_cells = [md_escape(rule["when_raw"][aid]) for aid in axis_ids]
        ev_str = f"{rule['evidence']['type']} ({', '.join(rule['evidence']['refs']) or 'none'})"
        dec_str = f"{rule['decision']['status']} ({rule['decision'].get('authority') or '-'})"
        ver_str = f"{rule['verification']['status']} ({', '.join(rule['verification']['test_refs']) or 'none'})"
        row = [
            f"`{md_escape(rule['id'])}`",
            str(rule["priority"]),
            *axis_cells,
            f"`{md_escape(exp_str)}`",
            eff_str,
            md_escape(ev_str),
            md_escape(dec_str),
            rule["risk"],
            md_escape(ver_str),
        ]
        lines.append("| " + " | ".join(row) + " |")

    if table["invariants"]:
        lines.extend([
            "",
            h_invariants,
            "",
            "| ID | Description | Decision | Risk |",
            "| --- | --- | --- | --- |",
        ])
        for inv in table["invariants"]:
            lines.append(
                f"| `{md_escape(inv['id'])}` | {md_escape(inv['description'])} | "
                f"{inv['decision']['status']} | {inv['risk']} |"
            )

    if table["metamorphic_relations"]:
        lines.extend([
            "",
            h_mrs,
            "",
            "| ID | Description | Relation | Decision | Risk |",
            "| --- | --- | --- | --- | --- |",
        ])
        for mr in table["metamorphic_relations"]:
            lines.append(
                f"| `{md_escape(mr['id'])}` | {md_escape(mr['description'])} | "
                f"{md_escape(mr.get('relation') or 'informal')} | {mr['decision']['status']} | {mr['risk']} |"
            )


def render_markdown(raw_bytes):
    exit_code, report = evaluate_contract(raw_bytes)
    contract = parse_and_validate_contract(raw_bytes)

    lines = [
        f"# Decision Contract: {contract['contract_id']} (`{contract['contract_version']}`)",
        "",
        f"- **Frozen**: `{contract['frozen']}`",
        f"- **SHA-256**: `{report['decision_contract_sha256']}`",
    ]
    if contract["factored"]:
        lines.append(f"- **Tables**: {len(contract['tables'])}")
    lines.extend([
        f"- **Gate Summary**: `G0={report['gates']['G0']}`, `G1={report['gates']['G1']}`, "
        f"`G2={report['gates']['G2']}`, `G4={report['gates']['G4']}` (`{report['overall_status']}`)",
        f"- **Complexity**: domain={report['metrics']['total_domain_size']}, "
        f"legal={report['metrics']['legal_domain_size']}, "
        f"exclusion_ratio={report['metrics']['exclusion_ratio']}, "
        f"bytes={report['metrics']['contract_bytes']}",
        "",
        "## Requirement Register",
        "",
        "| ID | Source | Authority | Version | Scope | Text |",
        "| --- | --- | --- | --- | --- | --- |",
    ])
    for req in contract["requirements"]:
        lines.append(
            f"| `{md_escape(req['id'])}` | {md_escape(req['source'])} | "
            f"{md_escape(req.get('authority', '-'))} | {md_escape(req.get('version', '-'))} | "
            f"{md_escape(req.get('scope', '-'))} | {md_escape(req['text'])} |"
        )

    if contract["factored"]:
        for table in contract["tables"]:
            title = f"## Table: `{md_escape(table['id'])}`"
            if table.get("name"):
                title += f" ({md_escape(table['name'])})"
            lines.extend(["", title])
            if table.get("description"):
                lines.extend(["", md_escape(table["description"])])
            render_table_markdown(
                lines,
                table,
                h_axes="### Axes",
                h_exclusions="### Excluded / Unreachable Combinations",
                h_rules="### Decision Table",
                h_invariants="### Invariants",
                h_mrs="### Metamorphic Relations",
            )
        if contract["top_invariants"]:
            lines.extend([
                "",
                "## Cross-Table Invariants",
                "",
                "| ID | Description | Decision | Risk |",
                "| --- | --- | --- | --- |",
            ])
            for inv in contract["top_invariants"]:
                lines.append(
                    f"| `{md_escape(inv['id'])}` | {md_escape(inv['description'])} | "
                    f"{inv['decision']['status']} | {inv['risk']} |"
                )
        if contract["top_metamorphic_relations"]:
            lines.extend([
                "",
                "## Cross-Table Metamorphic Relations",
                "",
                "| ID | Description | Relation | Decision | Risk |",
                "| --- | --- | --- | --- | --- |",
            ])
            for mr in contract["top_metamorphic_relations"]:
                lines.append(
                    f"| `{md_escape(mr['id'])}` | {md_escape(mr['description'])} | "
                    f"{md_escape(mr.get('relation') or 'informal')} | {mr['decision']['status']} | {mr['risk']} |"
                )
    else:
        render_table_markdown(
            lines,
            contract["tables"][0],
            h_axes="## Decision Axes",
            h_exclusions="## Excluded / Unreachable Combinations",
            h_rules="## Decision Table",
            h_invariants="## Invariant Table",
            h_mrs="## Metamorphic Relations",
        )

    if contract["conflicts"]:
        lines.extend([
            "",
            "## Evidence Conflicts",
            "",
            "| ID | Status | Rule IDs | Chosen Authority | Sources | Resolution |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for c in contract["conflicts"]:
            lines.append(
                f"| `{md_escape(c['id'])}` | {c['status']} | "
                f"{md_escape(', '.join(c['rule_ids']) or '-')} | "
                f"{md_escape(c.get('chosen_authority') or '-')} | "
                f"{md_escape(', '.join(c['sources']))} | "
                f"{md_escape(c.get('resolution') or c['description'])} |"
            )

    if contract["verification_plan"]:
        lines.extend([
            "",
            "## Verification Plan",
            "",
            "| ID | Mode | Targets | References / Acceptance |",
            "| --- | --- | --- | --- |",
        ])
        for vp in contract["verification_plan"]:
            ref_val = (
                ", ".join(vp.get("test_refs", []))
                if vp["mode"] == "automated"
                else f"{vp.get('manual_acceptance', '')} ({vp.get('reason', '')})"
            )
            lines.append(
                f"| `{md_escape(vp['id'])}` | {vp['mode']} | "
                f"{md_escape(', '.join(vp['targets']))} | {md_escape(ref_val)} |"
            )

    if report["grill_me_questions"]:
        lines.extend([
            "",
            "## Open Questions (Targeted Grill-me)",
            "",
            "| Question ID | Target | Risk | Missing Decision Point |",
            "| --- | --- | --- | --- |",
        ])
        for q in report["grill_me_questions"]:
            lines.append(
                f"| `{md_escape(q['question_id'])}` | `{md_escape(q['target_id'])}` | "
                f"{q['risk']} | {md_escape(q['missing_decision_point'])} |"
            )

    lines.append("")
    return "\n".join(lines), exit_code


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    check_p = subparsers.add_parser("check", help="Validate decision contract gates (G0/G1/G2/G4)")
    check_p.add_argument("--contract", required=True, type=Path, help="Path to decision contract JSON")
    check_p.add_argument("--require-frozen", action="store_true", help="Require frozen=true for G4 PASS")
    check_p.add_argument("--max-combinations", type=int, default=100000)
    check_p.add_argument("--timeout-seconds", type=float, default=10.0)
    check_p.add_argument(
        "--strict-complexity",
        action="store_true",
        help="Fail PASS contracts that emit structural complexity warnings",
    )

    diff_p = subparsers.add_parser("diff", help="Compare two decision contracts and compute re-verification scope")
    diff_p.add_argument("--old", required=True, type=Path, help="Path to prior decision contract JSON")
    diff_p.add_argument("--new", required=True, type=Path, help="Path to updated decision contract JSON")

    render_p = subparsers.add_parser("render-md", help="Render human-readable Markdown from canonical contract JSON")
    render_p.add_argument("--contract", required=True, type=Path, help="Path to decision contract JSON")
    return parser


def main():
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.command == "check":
            if args.max_combinations < 1:
                raise ValueError("--max-combinations must be >= 1")
            require_timeout_seconds(args.timeout_seconds, "--timeout-seconds")
            exit_code, report = evaluate_contract(
                args.contract.read_bytes(),
                require_frozen=args.require_frozen,
                max_combinations=args.max_combinations,
                timeout_seconds=args.timeout_seconds,
                strict_complexity=args.strict_complexity,
            )
            output = dumps_json(report)
            print(output)
            return exit_code

        if args.command == "diff":
            exit_code, report = diff_contracts(args.old.read_bytes(), args.new.read_bytes())
            output = dumps_json(report)
            print(output)
            return exit_code

        markdown, _ = render_markdown(args.contract.read_bytes())
        print(markdown)
        return 0
    except (OSError, ValueError, TypeError, RecursionError, InvalidOperation) as error:
        print(f"Decision contract check failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
