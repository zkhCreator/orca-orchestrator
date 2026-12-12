"""Command line for local controls, opt-in native trials and report checks."""
import argparse
from functools import partial
import json
from pathlib import Path
import subprocess

from .cases import PROFILES, schedule
from .checks import container, image_id
from .controls import calibrate
from .runner import describe, preflight, run, verify


def positive(value):
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return n


def main():
    cli = argparse.ArgumentParser(prog="python3 -m benchmark", description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    local = sub.add_parser("calibrate", help="run only trusted controls, no model")
    local.add_argument("--docker", action="store_true")
    local.add_argument("--image", default="python:3.12-slim")
    review = sub.add_parser("verify", help="check a completed run offline")
    review.add_argument("out", type=Path)
    review.add_argument("--reviews", type=Path, help="optional independent labels for review.json")
    for command, desc in (("plan", "show a seeded schedule offline"),
                          ("preflight", "verify routes without sending prompts"),
                          ("run", "send real prompts via Codex and consume model quota")):
        cmd = sub.add_parser(command, help=desc)
        cmd.add_argument("--profile", choices=["all", *PROFILES], default="all")
        cmd.add_argument("--track", choices=["all", "decision", "delivery"], default="all")
        cmd.add_argument("--seed", type=int, default=1204)
        if command != "plan":
            cmd.add_argument("--image", default="python:3.12-slim")
            cmd.add_argument("--timeout", type=positive, default=300, help="per turn, in seconds")
            cmd.add_argument("--max-calls", type=positive, default=30, help="tool calls per turn")
        if command == "run":
            cmd.add_argument("--out", type=Path, required=True, help="new private results directory")
    args = cli.parse_args()
    try:
        if args.command == "calibrate":
            data = (calibrate(partial(container, image=image_id(args.image))) if args.docker
                    else calibrate())
        elif args.command == "verify":
            data = verify(args.out, args.reviews)
        else:
            profiles = tuple(PROFILES) if args.profile == "all" else [args.profile]
            jobs = list(schedule(args.seed, profiles, args.track))
            if args.command == "plan":
                data = describe(jobs)
            elif args.command == "preflight":
                data = preflight(jobs, args.image, args.timeout, args.max_calls)
            else:
                data = run(jobs, args)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        if args.command in ("run", "verify") and any(
                set(row["outcomes"]) - {"completed"} for row in data.values()):
            return 1
    except subprocess.CalledProcessError:
        cli.error("missing Git history. Use a full clone containing all selected revisions.")
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired, KeyError) as exc:
        cli.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
