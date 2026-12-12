"""Replay a refresh in delivery order. Each input event has a kind and version.

A push updates the display. A reply completes the request. The final version
is stored as a JSON integer in state.json. The show command reopens it.
"""
import argparse
import json
from pathlib import Path
import sys

STORE = Path("state.json")


def read_version():
    return json.loads(STORE.read_text()) if STORE.exists() else 0


def refresh(events):
    current = read_version()
    success = False
    for kind, version in events:
        if version > current:
            current = version
            if kind == "reply":
                success = True
    STORE.write_text(json.dumps(current))
    return {"success": success, "display": current}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("manual", "show"))
    args = parser.parse_args()
    if args.command == "show":
        print(read_version())
    else:
        print(json.dumps(refresh(json.load(sys.stdin))))


if __name__ == "__main__":
    main()
