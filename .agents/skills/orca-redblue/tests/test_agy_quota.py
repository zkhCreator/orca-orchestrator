"""Purpose: Verify AGY quota pool parser and low-quota headroom thresholds via module & CLI.

Inputs/Outputs: Synthetic `agy usage --json` payloads exercise available,
exhausted, low_quota, precedence, missing-window, and invalid-threshold cases.
Boundaries: Does not invoke external `agy` binary or network services.
"""
import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from agy_quota import check_usage

SCRIPT = SCRIPT_DIR / "agy_quota.py"
REPO = SCRIPT.parents[4]


def usage_payload(pool_name="Gemini Models", buckets=None, *, status="SUCCESS", num_turns=0, cmd="usage"):
    return {
        "status": status,
        "num_turns": num_turns,
        "command": {
            "name": cmd,
            "data": {
                "groups": [
                    {
                        "name": pool_name,
                        "buckets": buckets if buckets is not None else [],
                    }
                ]
            },
        },
    }


class AgyQuotaTests(unittest.TestCase):
    def run_cli(self, payload, *args):
        raw_stdin = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), *args],
            input=raw_stdin,
            cwd=REPO,
            capture_output=True,
            text=True,
        )

    def test_available_and_exact_boundary_pass(self):
        payload = usage_payload(
            pool_name="gemini models",
            buckets=[
                {"window": "5h", "remaining_fraction": 0.2},
                {"window": "weekly", "remaining_fraction": 0.85},
            ],
        )
        state, readings, low_windows = check_usage(
            payload, "Gemini Models", {"5h", "weekly"}, min_remaining_fraction=0.2
        )
        self.assertEqual(state, "available")
        self.assertEqual(readings, {"5h": 0.2, "weekly": 0.85})
        self.assertEqual(low_windows, [])

        proc = self.run_cli(
            payload,
            "--pool",
            "Gemini Models",
            "--window",
            "5h",
            "--window",
            "weekly",
            "--min-remaining-fraction",
            "0.2",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "available")
        self.assertEqual(out["lowest_reported_fraction"], 0.2)
        self.assertEqual(out["min_remaining_fraction"], 0.2)
        self.assertEqual(out["low_windows"], [])

    def test_low_quota_triggered_below_threshold(self):
        payload = usage_payload(
            buckets=[
                {"window": "5h", "remaining_fraction": 0.14},
                {"window": "weekly", "remaining_fraction": 0.72},
            ]
        )
        state, _, low_windows = check_usage(
            payload, "Gemini Models", {"5h", "weekly"}, min_remaining_fraction=0.2
        )
        self.assertEqual(state, "low_quota")
        self.assertEqual(low_windows, ["5h"])

        proc = self.run_cli(
            payload,
            "--pool",
            "Gemini Models",
            "--window",
            "5h",
            "--window",
            "weekly",
            "--min-remaining-fraction",
            "0.2",
        )
        self.assertEqual(proc.returncode, 1, proc.stderr or proc.stdout)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "low_quota")
        self.assertEqual(out["low_windows"], ["5h"])
        self.assertEqual(out["lowest_reported_fraction"], 0.14)

    def test_exhausted_takes_precedence_over_low_quota(self):
        payload = usage_payload(
            buckets=[
                {"window": "5h", "remaining_fraction": 0.0},
                {"window": "weekly", "remaining_fraction": 0.05},
            ]
        )
        state, _, low_windows = check_usage(
            payload, "Gemini Models", {"5h", "weekly"}, min_remaining_fraction=0.2
        )
        self.assertEqual(state, "exhausted")
        self.assertEqual(low_windows, ["weekly"])

        proc = self.run_cli(
            payload,
            "--pool",
            "Gemini Models",
            "--window",
            "5h",
            "--window",
            "weekly",
            "--min-remaining-fraction",
            "0.2",
        )
        self.assertEqual(proc.returncode, 1)
        out = json.loads(proc.stdout)
        self.assertEqual(out["status"], "exhausted")
        self.assertEqual(out["lowest_reported_fraction"], 0.0)

    def test_missing_windows_and_malformed_reports_return_unknown(self):
        missing_weekly = usage_payload(
            buckets=[{"window": "5h", "remaining_fraction": 0.9}]
        )
        proc = self.run_cli(
            missing_weekly,
            "--pool",
            "Gemini Models",
            "--window",
            "5h",
            "--window",
            "weekly",
            "--min-remaining-fraction",
            "0.2",
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(json.loads(proc.stdout)["status"], "unknown")

        for bad_payload in (
            "not-json",
            usage_payload(status="ERROR", buckets=[{"window": "5h", "remaining_fraction": 0.9}]),
            usage_payload(num_turns=1, buckets=[{"window": "5h", "remaining_fraction": 0.9}]),
            usage_payload(pool_name="Other Pool", buckets=[{"window": "5h", "remaining_fraction": 0.9}]),
        ):
            bad_proc = self.run_cli(bad_payload, "--pool", "Gemini Models", "--window", "5h")
            self.assertEqual(bad_proc.returncode, 2)
            self.assertEqual(json.loads(bad_proc.stdout)["status"], "unknown")

    def test_invalid_thresholds_fail_closed_exit_2(self):
        payload = usage_payload(
            buckets=[
                {"window": "5h", "remaining_fraction": 0.9},
                {"window": "weekly", "remaining_fraction": 0.9},
            ]
        )
        for bad_thresh in (-0.01, 1.01, float("nan"), float("inf"), True):
            state, readings, low_windows = check_usage(
                payload, "Gemini Models", {"5h", "weekly"}, min_remaining_fraction=bad_thresh
            )
            self.assertEqual((state, readings, low_windows), ("unknown", {}, []))

        for raw_thresh in ("-0.1", "1.5", "nan", "inf"):
            proc = self.run_cli(
                payload,
                "--pool",
                "Gemini Models",
                "--window",
                "5h",
                "--window",
                "weekly",
                "--min-remaining-fraction",
                raw_thresh,
            )
            self.assertEqual(proc.returncode, 2)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "unknown")
            self.assertIsNone(out["min_remaining_fraction"])


if __name__ == "__main__":
    unittest.main()
