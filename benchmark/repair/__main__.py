"""Command-line entry point. Only the explicit run command starts model turns."""
import argparse
from functools import partial
import json
import os
from pathlib import Path
import subprocess
import sys

from ..checks import container, image_id
from ..probe import replay
from .calibrate import calibrate
from .runner import IMAGE, plan, preflight, run, verify


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "preflight", "calibrate", "run"):
        command = commands.add_parser(name)
        command.add_argument("--seed", type=int, default=1204)
        if name == "calibrate":
            command.add_argument("--docker", action="store_true")
        if name == "run":
            command.add_argument("--out", type=Path, required=True)
    commands.add_parser("verify").add_argument("root", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        result = run(args.out, args.seed)
    elif args.command == "verify":
        result = verify(args.root)
    elif args.command == "calibrate":
        execute = partial(container, image=image_id(IMAGE)) if args.docker else replay
        result = calibrate(args.seed, execute)
    else:
        result = {"plan": plan, "preflight": preflight}[args.command](args.seed)
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.command in ("run", "verify"):
        return int(any(v["all"]["completed"] != v["all"]["scheduled"] for v in result.values()))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, RuntimeError, OSError, ValueError, TypeError, subprocess.SubprocessError) as exc:
        print("Repair benchmark error:", type(exc).__name__, file=sys.stderr)
        sys.exit(2)
