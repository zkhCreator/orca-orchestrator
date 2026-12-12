"""Independent CLI examples and held-out probes for the two repair projects.

Expectations are authored here, never derived from the implementation. Each
sequence checks typed results across restarts and the final durable state.
Only commands and the three project modules are sent to the Docker probe.
"""
from dataclasses import dataclass
import json
import random
import subprocess

from ..checks import Check, matches
from .projects import FILES


@dataclass
class Scenario(Check):
    public: bool = False


def case(name, since, *steps, state, public=False):
    return Scenario(name, since, [([cmd], data) for cmd, data, _ in steps],
                    [result for _, _, result in steps], state, public)


def ledger(rng):
    def post(shop, key, sku, delta):
        return dict(shop=shop, id=key, sku=sku, delta=delta)

    def show(shop, sku, count):
        return "show", dict(shop=shop, sku=sku), count

    def ok(*counts):
        return {"results": [{"after": n} for n in counts]}

    a, b = post("s", "p", "k", 5), post("s", "q", "k", -3)
    first, second = ["s", "p", "k", 5, 5], ["s", "q", "k", -3, 2]
    yield case("receipts", 1, ("post", a, {"after": 5}), ("post", b, {"after": 2}),
               ("post", a, {"after": 5}), show("other", "k", 0), show("s", "k", 2),
               state=[first, second], public=True)
    yield case("stock-key", 1, ("post", post("a:b", "x", "c", 1), {"after": 1}),
               show("a", "b:c", 0), state=[["a:b", "x", "c", 1, 1]], public=True)
    x, y = post("a:b", "c", "k", 2), post("a", "b:c", "k", 2)
    pair = [["a:b", "c", "k", 2, 2], ["a", "b:c", "k", 2, 2]]
    yield case("request-key", 1, ("post", x, {"after": 2}), ("post", y, {"after": 2}),
               show("a", "k", 2), state=pair, public=True)
    n = rng.randint(6, 60)
    yield case("reject-retry", 1, ("post", b, {"error": "short"}),
               ("post", post("s", "x", "k", n), {"after": n}), ("post", b, {"after": n - 3}),
               ("post", post("s", "q", "K", -1), {"error": "conflict"}),
               ("post", post("s", "q", "k", -n), {"error": "conflict"}), show("s", "k", n - 3),
               state=[["s", "x", "k", n, n], ["s", "q", "k", -3, n - 3]])
    yield case("isolation", 1, ("post", a, {"after": 5}),
               ("post", post("S", "p", "k", -1), {"error": "short"}),
               ("post", post("S", "p", "k", 0), {"after": 0}), show("S", "k", 0),
               show("s", "K", 0), state=[first, ["S", "p", "k", 0, 0]])
    yield case("zero-replay", 1, ("post", a, {"after": 5}),
               ("post", post("s", "Y", "k", -5), {"after": 0}),
               ("post", a, {"after": 5}), show("s", "k", 0),
               state=[first, ["s", "Y", "k", -5, 0]])
    yield case("atomic", 2, ("batch", [a, b, a], ok(5, 2, 5)), show("s", "k", 2),
               ("batch", [x, post("s", "r", "k", -4)], {"error": "short", "index": 1}),
               show("a:b", "k", 0), state=[first, second], public=True)
    yield case("focus", 2, ("batch", [x, y], ok(2, 2)), show("a", "k", 2),
               state=pair, public=True)
    yield case("empty", 2, ("post", a, {"after": 5}), ("batch", [], ok()),
               show("s", "k", 5), state=[first])
    yield case("duplicate-conflict", 2, ("post", a, {"after": 5}),
               ("batch", [b, a, post("s", "q", "k", 1), y], {"error": "conflict", "index": 2}),
               show("s", "k", 5), ("post", post("s", "q", "k", 1), {"after": 6}),
               state=[first, ["s", "q", "k", 1, 6]])
    yield case("cross-batch", 2, ("batch", [a], ok(5)), ("post", b, {"after": 2}),
               ("batch", [b, a, post("s", "n", "k", -2)], ok(2, 5, 0)),
               ("batch", [post("s", "q", "k", -4)], {"error": "conflict", "index": 0}),
               show("s", "k", 0), state=[first, second, ["s", "n", "k", -2, 0]])
    left, right = post("仓:", "k", "é", n), post("仓", ":k", "é", n)
    yield case("batch-identity", 2, ("batch", [left, right, left], ok(n, n, n)),
               show("仓", "é", n), ("post", right, {"after": n}),
               state=[["仓:", "k", "é", n, n], ["仓", ":k", "é", n, n]])
    yield case("rollback-across-shops", 2, ("post", a, {"after": 5}),
               ("batch", [x, y, b, post("s", "t", "k", -n), a], {"error": "short", "index": 3}),
               show("s", "k", 5), show("a:b", "k", 0), ("batch", [y, x], ok(2, 2)),
               state=[first, *reversed(pair)])


def inbox(rng):
    def show(box, *items):
        return "show", {"box": box}, list(items)

    def page(after, limit, items, cursor=None):
        return "page", dict(box="a", after=after, limit=limit), {"items": items, "next": cursor}

    live, empty, gone = ["a", "x", 2, "hi"], ["a", "y", 2, ""], ["a", "x", 2, None]
    other, newer = ["A", "x", 4, "other"], ["a", "x", 3, "new"]
    yield case("tombstone", 1, ("merge", [live, live, gone], [True, False, True]),
               ("merge", [live], [False]), show("a"), state=[gone], public=True)
    yield case("empty-merge", 1, ("merge", [empty, empty], [True, False]),
               state=[empty], public=True)
    yield case("empty-show", 1, ("merge", [empty, other], [True, True]),
               show("a", empty[1:]), state=[empty, other], public=True)
    n = rng.randint(5, 60)
    revive, deleted = ["a", "x", n, ""], ["a", "x", n - 1, None]
    yield case("cold-delete", 1, ("merge", [deleted], [True]),
               ("merge", [newer, deleted], [False, False]), show("a"),
               ("merge", [revive], [True]), show("a", revive[1:]), state=[revive])
    zero = ["a", "X", 0, "old"]
    yield case("first-wins", 1, ("merge", [live, zero, ["a", "x", 2, "edit"]], [True, True, False]),
               ("merge", [other, gone, gone, live, newer], [True, True, False, False, True]),
               show("a", zero[1:], newer[1:]), show("A", other[1:]), state=[zero, newer, other])
    p, q = ["a:b", "c", 0, ""], ["a", "b:c", 0, "混合"]
    yield case("isolated", 1, ("merge", [p, q], [True, True]), ("merge", [], []),
               show("a", q[1:]), show("a:b", p[1:]), state=[p, q])
    visible = ["a", "y", 2, "ok"]
    yield case("feed", 2, ("merge", [other, gone, visible], [True] * 3),
               page(None, 1, [gone[1:]], [2, "x"]), state=[other, gone, visible], public=True)
    yield case("focus", 2, ("merge", [empty], [True]), page(None, 1, [empty[1:]]),
               state=[empty], public=True)
    yield case("no-page", 2, ("merge", [other], [True]), page(None, 1, []),
               page([0, "o"], 3, []), state=[other])
    z, cap, end = ["a", "z", n, "z"], ["a", "A", 2, ""], ["a", "é", 2, "tail"]
    group = [end, gone, other, z, cap, empty]
    yield case("ties", 2, ("merge", group, [True] * 6),
               page(None, 2, [z[1:], cap[1:]], [2, "A"]),
               page([2, "A"], 2, [gone[1:], empty[1:]], [2, "y"]),
               page([2, "y"], 2, [end[1:]]), page([2, "é"], 1, []), state=group)
    yield case("missing-cursor", 2, ("merge", group, [True] * 6),
               page([2, "w"], 3, [gone[1:], empty[1:], end[1:]]),
               page([n - 1, "z"], 1, [cap[1:]], [2, "A"]), state=group)
    yield case("replaced-cursor", 2, ("merge", [live, empty, other], [True] * 3),
               page(None, 1, [live[1:]], [2, "x"]), ("merge", [newer, live], [True, False]),
               page([2, "x"], 1, [empty[1:]]), show("a", newer[1:], empty[1:]),
               state=[newer, empty, other])
    yield case("feed-delete", 2, ("merge", [live, gone, live, zero], [True, True, False, True]),
               page(None, 2, [gone[1:], zero[1:]]), show("a", zero[1:]),
               ("merge", [revive], [True]), page(None, 1, [revive[1:]], [n, "x"]),
               state=[revive, zero])


def cases(project, stage, seed):
    return [s for s in {"ledger": ledger, "inbox": inbox}[project](random.Random(seed))
            if s.since <= stage]


def launcher(files):
    if set(files) != set(FILES) or any(not isinstance(f, str) for f in files.values()):
        raise ValueError("invalid modules")
    return ("import sys, runpy\nfrom pathlib import Path\n"
            "if len(sys.argv) == 1:\n"
            "    print(Path('state.json').read_text(encoding='utf-8'))\n"
            "    sys.exit()\n"
            f"for name, text in {files!r}.items():\n"
            "    Path(name).write_text(text, encoding='utf-8')\n"
            "sys.path.insert(0, str(Path.cwd()))\nrunpy.run_path('cli.py', run_name='__main__')\n")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def passes(project, item, observation):
    # The parent comparator expects an integer for Check.saved. State here
    # is a list, so use its typed CLI comparison and verify our schema below.
    if not matches(Check(item.name, item.since, item.commands, item.expected), observation):
        return False
    try:
        saved = json.loads(observation["saved"])
        if not isinstance(saved, list):
            return False
        if project == "inbox":
            return sorted(map(canonical, saved)) == sorted(map(canonical, item.saved))
        return canonical(saved) == canonical(item.saved)
    except (KeyError, ValueError, TypeError):
        return False


def run_batch(source, sequences, execute):
    """Retry only an explicitly timed-out sandbox, never a failed assertion.

    Recreate the entire affected sequence once in a new project. A second
    timeout is an execution failure, not evidence of wrong product behavior.
    """
    def invoke(batch):
        try:
            data = execute(source, batch)
        except subprocess.TimeoutExpired:
            return [None] * len(batch)
        if not isinstance(data, list) or len(data) != len(batch):
            raise RuntimeError("incomplete observations")
        return [None if any(e.get("timeout") for e in row["events"]) else row for row in data]

    results = invoke(sequences)
    retry = [i for i, row in enumerate(results) if row is None]
    for offset in range(0, len(retry), 4):
        indexes = retry[offset:offset + 4]
        for i, row in zip(indexes, invoke([sequences[j] for j in indexes])):
            if row is None:
                raise TimeoutError("sandbox sequence timed out twice")
            results[i] = dict(row, timeout_retry=True)
    return results


def observe(files, items, execute):
    # The old probe's optional state field is capped at 255 bytes. An extra
    # fresh reader allows even pretty-printed rows up to the CLI output limit.
    results = run_batch(launcher(files), [[*s.commands, ([], None)] for s in items], execute)
    for item, result in zip(items, results):
        events = result["events"]
        reader = events.pop() if len(events) == len(item.commands) + 1 else {}
        result["saved"] = reader["out"] if reader.get("exit") == 0 else None
    return {s.name: result for s, result in zip(items, results)}
