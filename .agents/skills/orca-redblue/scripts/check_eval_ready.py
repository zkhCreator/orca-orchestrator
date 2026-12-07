"""Verify a local evaluation driver is alive before adopting its terminal.

Inputs/Outputs: A non-secret readiness record, expected Task, and terminal root
PID produce a bounded JSON decision. Boundaries: Read-only; sends no signals or
worker input and does not read credentials or modify the terminal.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


SHELLS = frozenset({"sh", "bash", "zsh", "fish", "dash", "ksh"})


def ps_field(pid, field):
    env = dict(os.environ)
    env["LC_ALL"] = "C"
    result = subprocess.run(["ps", "-p", str(pid), "-o", field + "="],
                            capture_output=True, text=True, timeout=5, env=env)
    if result.returncode or not result.stdout.strip():
        raise ValueError("Process is no longer available")
    return result.stdout.strip()


def verify(ready_file, task_id, terminal_pid, max_age=60):
    ready = json.loads(Path(ready_file).read_text())
    pid = ready.get("pid")
    parent_pid = ready.get("parent_pid")
    started = ready.get("process_started_epoch")
    ready_epoch = ready.get("ready_epoch")
    if (type(pid) is not int or pid <= 1 or type(parent_pid) is not int or parent_pid <= 0
            or type(terminal_pid) is not int or terminal_pid <= 1
            or type(started) not in (int, float) or type(ready_epoch) not in (int, float)
            or type(max_age) not in (int, float) or max_age <= 0 or ready.get("task_id") != task_id):
        raise ValueError("Invalid readiness identity")
    age = time.time() - ready_epoch
    if age < 0 or age >= max_age:
        raise ValueError("Readiness record is stale")
    os.kill(pid, 0)
    if "Z" in ps_field(pid, "stat"):
        raise ValueError("Driver has exited")
    if int(ps_field(pid, "ppid")) != parent_pid:
        raise ValueError("Driver parent changed")
    if not Path(ps_field(pid, "comm")).name.lower().startswith("python"):
        raise ValueError("Readiness PID is not the evaluation driver")
    if Path(ps_field(parent_pid, "comm")).name.lstrip("-") in SHELLS:
        raise ValueError("Driver was not launched with exec")
    process_start = time.mktime(time.strptime(ps_field(pid, "lstart"), "%a %b %d %H:%M:%S %Y"))
    if abs(process_start - started) > 15:
        raise ValueError("Readiness PID was reused")
    tty = ready.get("tty", "")
    process_tty = ps_field(pid, "tty")
    if not isinstance(tty, str) or not tty.startswith("/dev/") or tty[5:] != process_tty:
        raise ValueError(f"Driver terminal changed ({tty!r}, {process_tty!r})")
    ancestor = pid
    seen = set()
    while ancestor != terminal_pid:
        if ancestor <= 1 or ancestor in seen or len(seen) >= 32:
            raise ValueError("Driver is not a descendant of the selected terminal")
        seen.add(ancestor)
        ancestor = int(ps_field(ancestor, "ppid"))
    return {"ready": True, "task_id": task_id, "age_seconds": round(age, 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ready", type=Path, required=True)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--terminal-pid", type=int, required=True)
    parser.add_argument("--max-age-seconds", type=float, default=60)
    args = parser.parse_args()
    try:
        result = verify(args.ready, args.task_id, args.terminal_pid, args.max_age_seconds)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"ready": False, "error": str(error)}))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
