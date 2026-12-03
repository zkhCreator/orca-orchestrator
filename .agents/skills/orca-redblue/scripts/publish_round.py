#!/usr/bin/env python3
"""Publish round archives and integrate prepared commits into the recorded business branch.

The caller selects the authorized destination, prepares any merge and verifies its content.
Use ordinary fast-forward pushes and read the remote back. A receipt identifies both the
observed tip and the round it contains. The caller's checkout and index stay untouched.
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


def contains(repo, ancestor, tip):
    return git(repo, "merge-base", "--is-ancestor", ancestor, tip).returncode == 0


def publish(repo, remote, entries, integrations=()):
    if remote not in git(repo, "remote").stdout.splitlines() or remote.startswith("-"):
        raise ValueError("Use a configured Git remote name.")
    targets = {}
    previous = {}
    integrated = {}
    updates = [(branch, branch, commit, old, False) for branch, commit, old in entries]
    updates.extend((source, dest, commit, old, True) for source, dest, commit, old in integrations)
    if not updates:
        raise ValueError("Supply at least one archive or integration target.")
    for source, branch, commit, old, is_integration in updates:
        source_ref = "refs/heads/" + source
        ref = "refs/heads/" + branch
        if any(name.startswith("-") or git(repo, "check-ref-format", "refs/heads/" + name).returncode
               for name in (source, branch)):
            raise ValueError("Invalid source or destination branch.")
        if ref in targets:
            raise ValueError("A destination was supplied twice.")
        resolved = git(repo, "rev-parse", "--verify", source_ref + "^{commit}")
        if resolved.returncode:
            raise ValueError("The named local source branch must exist.")
        size = len(resolved.stdout.strip())
        if not re.fullmatch(r"[0-9a-f]{%d}" % size, commit):
            raise ValueError("Supply a full immutable commit ID.")
        if not contains(repo, commit, resolved.stdout.strip()):
            raise ValueError("The selected commit is outside the local task branch.")
        if old != "absent":
            if not re.fullmatch(r"[0-9a-f]{%d}" % size, old):
                raise ValueError("Supply the full previous remote tip or absent.")
            if not contains(repo, old, commit) and not (is_integration and contains(repo, commit, old)):
                raise ValueError("Prepare and verify a merge with the previous remote tip before publishing.")
        if is_integration:
            integrated[ref] = commit
        targets[ref] = commit
        previous[ref] = None if old == "absent" else old

    def satisfied(ref, observed):
        if ref not in integrated:
            return observed == targets[ref]
        if observed is None:
            return False
        if git(repo, "cat-file", "-e", observed + "^{commit}").returncode:
            fetched = git(repo, "fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                          "--no-write-fetch-head", "--refmap=", remote, ref)
            if fetched.returncode:
                return False
        prior = previous[ref]
        return contains(repo, integrated[ref], observed) and (prior is None or contains(repo, prior, observed))

    before = read_remote(repo, remote, targets)
    pending = []
    for ref, target in targets.items():
        actual = before.get(ref)
        if satisfied(ref, actual):
            continue
        if actual != previous[ref]:
            raise ValueError("Remote tip differs from the recorded predecessor for " + ref)
        pending.append(target + ":" + ref)
    if pending:
        flags = ["--atomic"] if len(pending) > 1 else []
        push = git(repo, "push", "--porcelain", *flags, remote, *pending)
    after = read_remote(repo, remote, targets)
    if not all(satisfied(ref, after.get(ref)) for ref in targets):
        if pending and push.returncode:
            raise ValueError("Push was rejected or interrupted. Remote readback did not confirm all requested commits.")
        raise ValueError("Remote refs changed during publication. Inspect and preserve both histories.")
    receipt = {"remote": remote, "verified_refs": after}
    if integrated:
        receipt["integrated_commits"] = integrated
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--remote", required=True)
    parser.add_argument("--ref", action="append", nargs=3, default=[],
                        metavar=("TASK_BRANCH", "COMMIT", "PREVIOUS_OR_ABSENT"))
    parser.add_argument("--into", action="append", nargs=4, default=[],
                        metavar=("PREPARED_BRANCH", "BUSINESS_BRANCH", "COMMIT", "PREVIOUS_OR_ABSENT"))
    args = parser.parse_args()
    try:
        receipt = publish(args.repo, args.remote, args.ref, args.into)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(receipt, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
