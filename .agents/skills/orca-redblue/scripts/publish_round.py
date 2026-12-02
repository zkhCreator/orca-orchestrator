#!/usr/bin/env python3
"""Publish prepared commits to task-owned branches and read back the remote refs.

The caller supplies the previous verified remote tips and owns the content review.
This helper uses ordinary fast-forward Git pushes. Receipts contain only refs and
object IDs. It does not stage files or create commits.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


def git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True
    )


def read_remote(repo, remote, names):
    result = git(repo, "ls-remote", "--refs", remote, *names)
    if result.returncode:
        raise ValueError("Could not read the remote. Reconcile the same request before retrying.")
    refs = {}
    for row in result.stdout.splitlines():
        oid, ref = row.split("\t")
        if ref in names:
            refs[ref] = oid
    return refs


def publish(repo, remote, entries):
    if remote not in git(repo, "remote").stdout.splitlines() or remote.startswith("-"):
        raise ValueError("Use a configured Git remote name.")
    targets = {}
    previous = {}
    for branch, commit, old in entries:
        ref = "refs/heads/" + branch
        if branch.startswith("-") or git(repo, "check-ref-format", ref).returncode:
            raise ValueError("Invalid destination branch.")
        if ref in targets:
            raise ValueError("A destination was supplied twice.")
        resolved = git(repo, "rev-parse", "--verify", ref + "^{commit}")
        if resolved.returncode:
            raise ValueError("Create the dedicated local task branch before publishing.")
        size = len(resolved.stdout.strip())
        if not re.fullmatch(r"[0-9a-f]{%d}" % size, commit):
            raise ValueError("Supply a full immutable commit ID.")
        if git(repo, "merge-base", "--is-ancestor", commit, resolved.stdout.strip()).returncode:
            raise ValueError("The selected commit is outside the local task branch.")
        if old != "absent":
            if not re.fullmatch(r"[0-9a-f]{%d}" % size, old):
                raise ValueError("Supply the full previous remote tip or absent.")
            if git(repo, "merge-base", "--is-ancestor", old, commit).returncode:
                raise ValueError("The requested update does not extend the verified history.")
        targets[ref] = commit
        previous[ref] = None if old == "absent" else old

    before = read_remote(repo, remote, targets)
    pending = []
    for ref, target in targets.items():
        actual = before.get(ref)
        if actual == target:
            continue
        if actual != previous[ref]:
            raise ValueError("Remote tip differs from the recorded predecessor for " + ref)
        pending.append(target + ":" + ref)
    if pending:
        flags = ["--atomic"] if len(pending) > 1 else []
        push = git(repo, "push", "--porcelain", *flags, remote, *pending)
    after = read_remote(repo, remote, targets)
    if after != targets:
        if pending and push.returncode:
            raise ValueError("Push was rejected or interrupted. Remote readback did not confirm all requested commits.")
        raise ValueError("Remote refs changed during publication. Inspect and preserve both histories.")
    return {"remote": remote, "verified_refs": after}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--ref", action="append", nargs=3, required=True,
                        metavar=("TASK_BRANCH", "COMMIT", "PREVIOUS_OR_ABSENT"))
    args = parser.parse_args()
    try:
        receipt = publish(args.repo, args.remote, args.ref)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
