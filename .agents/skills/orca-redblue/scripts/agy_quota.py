"""Check the chosen pool in official `agy usage --json` output on stdin.

Exit 0 for sufficient positive quota, 1 for an exhausted or below-threshold
window, or 2 for unknown/invalid arguments. Only quota JSON goes to stdout.
Account selection and model-to-pool mapping belong to the caller running in the
reviewer's actual authentication context.
"""
import argparse
import json
import math
import sys


def _valid_threshold(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0.0 <= value <= 1.0
    )


def check_usage(report, pool, expected_windows, *, min_remaining_fraction=0.0):
    if not _valid_threshold(min_remaining_fraction):
        return "unknown", {}, []
    if not isinstance(report, dict) or report.get("status") != "SUCCESS":
        return "unknown", {}, []
    if type(report.get("num_turns")) is not int or report["num_turns"] != 0:
        return "unknown", {}, []
    command = report.get("command")
    if not isinstance(command, dict) or command.get("name") != "usage":
        return "unknown", {}, []
    data = command.get("data")
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        return "unknown", {}, []

    matches = [group for group in groups if isinstance(group, dict)
               and isinstance(group.get("name"), str) and group["name"].casefold() == pool.casefold()]
    if len(matches) != 1 or not isinstance(matches[0].get("buckets"), list):
        return "unknown", {}, []

    readings = {}
    low_windows = []
    complete = True
    exhausted = False
    for bucket in matches[0]["buckets"]:
        if not isinstance(bucket, dict):
            complete = False
            continue
        window = bucket.get("window")
        fraction = bucket.get("remaining_fraction")
        if (
            not isinstance(window, str)
            or not window
            or type(fraction) not in (int, float)
            or not math.isfinite(fraction)
            or not 0 <= fraction <= 1
        ):
            complete = False
            continue
        if window in readings:
            return "unknown", {}, []
        readings[window] = fraction
        if fraction == 0:
            exhausted = True
        elif fraction < min_remaining_fraction:
            low_windows.append(window)

    if exhausted:
        return "exhausted", readings, low_windows
    if low_windows:
        return "low_quota", readings, low_windows
    if not readings or not complete or not expected_windows.issubset(readings):
        return "unknown", readings, low_windows
    return "available", readings, low_windows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pool", required=True, help="Exact official quota group name")
    parser.add_argument("--window", action="append", default=[], help="An expected window, e.g. 5h or weekly")
    parser.add_argument(
        "--min-remaining-fraction",
        type=float,
        default=0.0,
        help="Minimum remaining fraction in [0.0, 1.0] required across windows (exclusive floor below which status is low_quota)",
    )
    args = parser.parse_args()
    try:
        report = json.load(sys.stdin)
    except ValueError:
        report = None
    threshold_ok = _valid_threshold(args.min_remaining_fraction)
    state, windows, low_windows = check_usage(
        report,
        args.pool.strip(),
        set(args.window),
        min_remaining_fraction=args.min_remaining_fraction,
    )
    named = {window: windows[window] for window in args.window if window in windows}
    print(json.dumps({
        "status": state,
        "remaining_fraction": named,
        "lowest_reported_fraction": min(windows.values(), default=None),
        "min_remaining_fraction": args.min_remaining_fraction if threshold_ok else None,
        "low_windows": low_windows,
    }, allow_nan=False))
    return {"available": 0, "exhausted": 1, "low_quota": 1, "unknown": 2}[state]


if __name__ == "__main__":
    sys.exit(main())
