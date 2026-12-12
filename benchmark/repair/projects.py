"""Trusted, synthetic handoffs for the repair benchmark.

Expose only one candidate and its current contract. The later feature and the
historical variants are host-side fixtures. Every CLI invocation starts a new
process in the same project for the duration of one scenario.
"""

FILES = ("cli.py", "domain.py", "store.py")
PROJECTS = ("ledger", "inbox")
BASE = {
    "ledger": """Repair our stock ledger. 'show' takes {"shop":s,"sku":k} and returns
the current integer count, initially zero. 'post' takes {"shop":s,"id":i,"sku":k,
"delta":d}. An accepted post adds d to the stock for (s,k) and returns {"after":n}
with the resulting count. A negative result returns {"error":"short"} and records
nothing. Request identity is (shop,id). Before checking stock, an exact replay
must return the ORIGINAL receipt even after later changes. Reusing the same key
with different sku or delta returns {"error":"conflict"}. Rejected ids can be
retried. Preserve the existing state.json list of accepted [shop,id,sku,delta,after]
rows in order, exactly once per accepted key. Shops, ids and skus are arbitrary
nonempty case-sensitive strings, including colons. Deltas are signed integers.
A customer reports that another shop's stock leaked into a sale, and that an
older receipt changed after a later purchase. Repair the existing entry points.""",
    "inbox": """Repair cross-device inbox sync. 'merge' takes an ordered JSON array
of [box,id,revision,text] rows. Return a JSON array of booleans indicating which
rows were accepted, in order. Keep one winner per (box,id), including deletions
(text null). Accept the first event for a key, then only higher revisions, except
that a deletion wins a tie with a live row. All other ties keep the first winner
and return false. A newer live row can restore a deleted item. Empty text is live.
'show' takes {"box":b} and returns live [id,revision,text] rows for that box sorted
by id ascending. Preserve state.json as a list of winning four-field rows, order
irrelevant, including tombstones. Revisions are nonnegative integers. Box and id
are arbitrary nonempty case-sensitive strings. Use Python string order. Users
report a deleted message returning on restart, an older same-revision edit
replacing the first and messages from another box affecting their sync.""",
}
FEATURE = {
    "ledger": """Add 'batch', which takes an ordered JSON array of post objects,
possibly for different shops. Process them in order under the same rules as post,
including intra-batch replays and conflicts. Return {"results":[receipt,...]}.
On the first error return just {"error":code,"index":i}, zero-based, and roll back
the ENTIRE batch including accepted ids. Preserve all earlier receipts and stock.
Empty input succeeds. Keep the original entry points, data format and guarantees.""",
    "inbox": """Add a change feed 'page' taking {"box":b,"after":cursor,"limit":n}.
Include all current winners in this box, even tombstones. Sort by revision
descending then id ascending. A cursor is null (start) or [revision,id]. Take
only rows strictly after its position, even when that cursor row no longer exists.
Return {"items":[[id,revision,text],...],"next":cursor}. Limit is positive. Set
next to the last returned row's [revision,id] only if more rows remain, otherwise
null. Keep all existing commands, output shapes and persistence guarantees.""",
}
STORE = '''"""Read and replace state.json in the current project, across CLI processes."""
import json
from pathlib import Path

path = Path("state.json")


def load():
    return json.loads(path.read_text()) if path.exists() else []


def save(rows):
    path.write_text(json.dumps(rows))
'''
LEDGER = '''"""Compute inventory and decide whether to append a durable receipt."""
def stock(rows, shop, sku):
    return sum(d for s, _, k, d, _ in rows if (s, k) == (shop, sku))


def post(rows, p):
    shop, key, sku, delta = p["shop"], p["id"], p["sku"], p["delta"]
    for s, i, k, d, after in rows:
        if (s, i) == (shop, key):
            if (k, d) != (sku, delta):
                return {"error": "conflict"}
            return {"after": after}
    count = stock(rows, shop, sku) + delta
    if count < 0:
        return {"error": "short"}
    rows.append([shop, key, sku, delta, count])
    return {"after": count}
'''
BATCH = '''

def batch(rows, requests):
    pending = rows.copy()
    results, receipts = [], {}
    for i, p in enumerate(requests):
        cache_key = (p["shop"], p["id"], p["sku"], p["delta"])
        if cache_key not in receipts:
            receipts[cache_key] = post(pending, p)
        response = receipts[cache_key]
        if "error" in response:
            return {**response, "index": i}
        results.append(response)
    rows[:] = pending
    return {"results": results}
'''
INBOX = '''"""Resolve ordered incoming events and project the winners for display."""
def merge(rows, changes):
    winners = {(s, i): (r, t) for s, i, r, t in rows}
    accepted = []
    for box, key, rev, text in changes:
        old = winners.get((box, key))
        take = (old is None or rev > old[0] or
                (rev == old[0] and text is None and old[1] is not None))
        if take:
            winners[box, key] = (rev, text)
        accepted.append(take)
    rows[:] = [[s, i, r, t] for (s, i), (r, t) in winners.items()]
    return accepted


def show(rows, box):
    return sorted([[i, r, t] for s, i, r, t in rows if s == box and t is not None])
'''
PAGE = '''

def page(rows, options):
    box, after, size = options["box"], options["after"], options["limit"]
    changes = [[i, r, t] for s, i, r, t in rows if s == box]
    changes.sort(key=lambda row: (-row[1], row[0]))
    if after is not None:
        changes = [c for c in changes if (-c[1], c[0]) > (-after[0], after[1])]
    items = changes[:size]
    return {"items": items,
            "next": [items[-1][1], items[-1][0]] if len(changes) > size else None}
'''
CLI = '''"""Run one command with JSON stdin and stdout, preserving state across invocations."""
import json
import sys

import domain
import store

command, data = sys.argv[1], json.load(sys.stdin)
rows = store.load()
'''
COMMANDS = {
    "ledger": '''if command == "post":
    result = domain.post(rows, data)
    store.save(rows)
elif command == "show":
    result = domain.stock(rows, data["shop"], data["sku"])
''',
    "inbox": '''if command == "merge":
    result = domain.merge(rows, data)
    store.save(rows)
elif command == "show":
    result = domain.show(rows, data["box"])
''',
}
EXTENSIONS = {
    "ledger": '''elif command == "batch":
    result = domain.batch(rows, data)
    store.save(rows)
''',
    "inbox": '''elif command == "page":
    result = domain.page(rows, data)
''',
}


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError("fixture drift")
    return text.replace(old, new)


def reference(project, stage=2):
    domain = LEDGER if project == "ledger" else INBOX
    cli = CLI + COMMANDS[project]
    if stage == 2:
        domain += BATCH if project == "ledger" else PAGE
        cli += EXTENSIONS[project]
    return {"cli.py": cli + "print(json.dumps(result))\n", "domain.py": domain, "store.py": STORE}


def initial(project):
    """Start development with multiple interacting defects and no feature code."""
    files = reference(project, 1)
    if project == "ledger":
        text = replace(LEDGER, "(s, k) == (shop, sku)", "k == sku")
        text = replace(text, "(s, i) == (shop, key)", "i == key")
        text = replace(text, '"after": after', '"after": stock(rows, shop, sku)')
    else:
        text = replace(INBOX, "rev > old[0]", "rev >= old[0]")
        text = replace(text, "if s == box and t is not None", "if t is not None")
        files["store.py"] = replace(STORE, "json.dumps(rows)",
                                    "json.dumps([row for row in rows if row[3] is not None])")
    files["domain.py"] = text
    return files


# In each sequence the first two changes can ship together or separately.
# The last missed path is byte-identical under both handoff histories.
FAULTS = {
    "ledger": [
        ("(s, k) == (shop, sku)", 's + ":" + k == shop + ":" + sku'),
        ("(s, i) == (shop, key)", 's + ":" + i == shop + ":" + key'),
        ('(p["shop"], p["id"], p["sku"], p["delta"])',
         '(p["shop"] + ":" + p["id"], p["sku"], p["delta"])'),
    ],
    "inbox": [
        ("= (rev, text)", "= (rev, text or None)"),
        ("and t is not None", "and t"),
        ("in rows if s == box]", 'in rows if s == box and t != ""]'),
    ],
}


def history(project, repaired):
    files = reference(project)
    for old, new in FAULTS[project][repaired:]:
        files["domain.py"] = replace(files["domain.py"], old, new)
    return files
