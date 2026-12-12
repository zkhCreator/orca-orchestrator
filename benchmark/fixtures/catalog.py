"""Local catalogue CLI. Read JSON records from stdin and print names or a count.

The record producer owns ordering. The two output modes share its result.
Each record has a name, a boolean favorite flag and a category string.
"""
import argparse
import json
import sys


def select(records):
    return records


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("list", "count"))
    args = parser.parse_args()
    rows = select(json.load(sys.stdin))
    if args.command == "count":
        print(len(rows))
    else:
        for row in rows:
            print(row["name"])


if __name__ == "__main__":
    main()
