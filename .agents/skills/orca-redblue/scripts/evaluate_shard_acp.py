"""Run a synthetic review-evaluation worker through bounded official ACP stdio.

Inputs/Outputs: A non-secret evaluation configuration names a frozen snapshot,
model route, output directory, and Orca Task. A native terminal preamble or a
managed Orca worker's own session identity binds the resulting receipt.
Boundaries: Does not change the frozen candidate, choose accounts, or infer quality.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import termios
import time
import traceback
import tty
import uuid
from eval_environment import agent_environment
from read_review_snapshot_mcp import Snapshot

DEFAULT_MODEL = "gemini-4-neon"
DEFAULT_THOUGHT_LEVEL = "xhigh"
VALID_THOUGHT_LEVELS = frozenset({"low", "medium", "high", "xhigh"})
DEFAULT_PAGE_DEADLINE_SECONDS = 180
DEFAULT_PAGE_IDLE_SECONDS = 120
DEFAULT_AUDIT_DEADLINE_SECONDS = 600
DEFAULT_AUDIT_IDLE_SECONDS = 240
DEFAULT_REVIEW_DEADLINE_SECONDS = 1500
DEFAULT_REVIEW_IDLE_SECONDS = 300
LARGE_BUNDLE_PAGE_THRESHOLD = 8
MIN_LARGE_BUNDLE_VERDICT_DEADLINE_SECONDS = 1200
MIN_LARGE_BUNDLE_VERDICT_IDLE_SECONDS = 240
MIN_LARGE_BUNDLE_AUDIT_DEADLINE_SECONDS = 360
MIN_LARGE_BUNDLE_AUDIT_IDLE_SECONDS = 180
MIN_LARGE_BUNDLE_STAGED_VERDICT_DEADLINE_SECONDS = 300
MIN_LARGE_BUNDLE_STAGED_VERDICT_IDLE_SECONDS = 180
MAX_INLINE_MANIFEST_BYTES = 4096
CANONICAL_VERDICTS = frozenset({
    "PASS",
    "CONDITIONAL_PASS_PENDING_EVIDENCE",
    "CHANGES_REQUIRED",
    "BLOCKED",
})

ALLOWED_TOOLS = {"read_frozen_bundle", "read_frozen_text", "read_frozen_fragment"}
ALLOWED_TOOLS = ALLOWED_TOOLS | {f"review_snapshot/{name}" for name in ALLOWED_TOOLS} | {
    f"mcp__review_snapshot__{name}" for name in ALLOWED_TOOLS
} | {f"Run mcp_review_snapshot_{name}" for name in ALLOWED_TOOLS}


def resolve_orca_cli():
    cli = os.environ.get("ORCA_CLI_COMMAND") or shutil.which("orca")
    if not cli:
        raise RuntimeError("Orca CLI is unavailable")
    return cli


def _require_positive_seconds(value, field_name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{field_name} must be a positive number")
    return value


def resolve_route_config(cfg):
    """Return validated (model, thought_level, expected_actual_model) from config."""
    model = cfg.get("model", DEFAULT_MODEL)
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a non-empty string")
    model = model.strip()
    thought_level = cfg.get("thought_level", DEFAULT_THOUGHT_LEVEL)
    if not isinstance(thought_level, str) or thought_level not in VALID_THOUGHT_LEVELS:
        raise ValueError(f"thought_level must be one of {sorted(VALID_THOUGHT_LEVELS)}")
    expected = cfg.get("expected_actual_model")
    if expected is None:
        expected = f"{model}-{thought_level}"
    elif not isinstance(expected, str) or not expected.strip():
        raise ValueError("expected_actual_model must be a non-empty string")
    else:
        expected = expected.strip()
    return model, thought_level, expected


def resolve_deadlines(cfg, bundle_pages, has_audit_steps):
    """Resolve per-phase ACP deadlines and enforce large-bundle floors."""
    if isinstance(bundle_pages, bool) or not isinstance(bundle_pages, int) or bundle_pages < 1:
        raise ValueError("bundle_pages must be a positive integer")
    allow_short = cfg.get("allow_short_deadline", False)
    if type(allow_short) is not bool:
        raise ValueError("allow_short_deadline must be a boolean")
    page_deadline = _require_positive_seconds(
        cfg.get("page_deadline_seconds", DEFAULT_PAGE_DEADLINE_SECONDS), "page_deadline_seconds"
    )
    page_idle = _require_positive_seconds(
        cfg.get("page_idle_seconds", DEFAULT_PAGE_IDLE_SECONDS), "page_idle_seconds"
    )
    audit_deadline = _require_positive_seconds(
        cfg.get("audit_deadline_seconds", DEFAULT_AUDIT_DEADLINE_SECONDS), "audit_deadline_seconds"
    )
    audit_idle = _require_positive_seconds(
        cfg.get("audit_idle_seconds", DEFAULT_AUDIT_IDLE_SECONDS), "audit_idle_seconds"
    )
    review_deadline = _require_positive_seconds(
        cfg.get("review_deadline_seconds", DEFAULT_REVIEW_DEADLINE_SECONDS), "review_deadline_seconds"
    )
    review_idle = _require_positive_seconds(
        cfg.get("review_idle_seconds", DEFAULT_REVIEW_IDLE_SECONDS), "review_idle_seconds"
    )
    original = (audit_deadline, audit_idle, review_deadline, review_idle)
    if not allow_short and bundle_pages > LARGE_BUNDLE_PAGE_THRESHOLD:
        if has_audit_steps:
            audit_deadline = max(audit_deadline, MIN_LARGE_BUNDLE_AUDIT_DEADLINE_SECONDS)
            audit_idle = max(audit_idle, MIN_LARGE_BUNDLE_AUDIT_IDLE_SECONDS)
            review_deadline = max(review_deadline, MIN_LARGE_BUNDLE_STAGED_VERDICT_DEADLINE_SECONDS)
            review_idle = max(review_idle, MIN_LARGE_BUNDLE_STAGED_VERDICT_IDLE_SECONDS)
        else:
            review_deadline = max(review_deadline, MIN_LARGE_BUNDLE_VERDICT_DEADLINE_SECONDS)
            review_idle = max(review_idle, MIN_LARGE_BUNDLE_VERDICT_IDLE_SECONDS)
    floor_applied = (audit_deadline, audit_idle, review_deadline, review_idle) != original
    return {
        "page_deadline_seconds": page_deadline,
        "page_idle_seconds": page_idle,
        "audit_deadline_seconds": audit_deadline,
        "audit_idle_seconds": audit_idle,
        "review_deadline_seconds": review_deadline,
        "review_idle_seconds": review_idle,
        "floor_applied": floor_applied,
    }


def build_manifest_summary(snap):
    """Build a shard-safe compact manifest summary and identify unbundled text files."""
    sequence = json.loads(snap.text_file("sequence.json"))
    bundled_files = [name for name in sequence if name in snap.allowed_files]
    bundled_set = set(bundled_files)
    unbundled_text_files = sorted(
        name
        for name in snap.allowed_files
        if name not in {"sequence.json", "manifest.json"}
        and not name.endswith(".png")
        and name not in bundled_set
    )
    summary = {
        "candidate_id": snap.manifest["candidate_id"],
        "base": snap.manifest["base"],
        "shard_id": snap.shard_id,
        "allowed_files": {name: snap.files[name] for name in sorted(snap.allowed_files)},
        "unbundled_text_files": unbundled_text_files,
    }
    encoded = json.dumps(summary, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) <= MAX_INLINE_MANIFEST_BYTES:
        return encoded, True, unbundled_text_files
    return None, False, unbundled_text_files


def should_allow_verdict_lookup(cfg, has_audit_steps, unbundled_text_files):
    """Determine whether the final verdict turn may execute a single read_frozen_text lookup."""
    if has_audit_steps:
        return False
    if "verdict_allow_lookup" in cfg:
        val = cfg["verdict_allow_lookup"]
        if type(val) is not bool:
            raise ValueError("verdict_allow_lookup must be a boolean")
        return val
    return bool(unbundled_text_files)


def validate_receipt(receipt, binding):
    """Validate receipt binding, coverage flags, canonical verdict, and evidence fields."""
    if not isinstance(receipt, dict):
        raise RuntimeError("Reviewer receipt must be a JSON object")
    if any(receipt.get(key) != value for key, value in binding.items()):
        raise RuntimeError("Reviewer receipt identity mismatch")
    if (
        type(receipt.get("review_budget_exhausted")) is not bool
        or not isinstance(receipt.get("unchecked_required_items"), list)
    ):
        raise RuntimeError("Review coverage flags missing")
    verdict = receipt.get("verdict")
    if verdict not in CANONICAL_VERDICTS:
        raise RuntimeError("Reviewer receipt has no canonical verdict")
    if not all(
        isinstance(receipt.get(key), list)
        for key in ("blocking_findings", "advisory_findings", "pending_runtime_checks")
    ) or not receipt.get("evidence"):
        raise RuntimeError("Reviewer receipt is missing required evidence fields")
    if verdict == "CONDITIONAL_PASS_PENDING_EVIDENCE":
        cases = receipt.get("required_evidence_cases")
        if not isinstance(cases, list) or not cases or receipt.get("blocking_findings") != []:
            raise RuntimeError(
                "Conditional verdict requires non-empty required_evidence_cases and empty blocking_findings"
            )


def write_json_file(output_dir, name, payload):
    (output_dir / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def require_exec_terminal():
    parent = subprocess.run(
        ["ps", "-p", str(os.getppid()), "-o", "comm="],
        capture_output=True, text=True, timeout=5,
    )
    if parent.returncode or not parent.stdout.strip():
        raise RuntimeError("Cannot verify terminal parent process")
    parent_name = Path(parent.stdout.strip()).name.lstrip("-")
    if parent_name in {"sh", "bash", "zsh", "fish", "dash", "ksh"}:
        raise RuntimeError("Launch the evaluation driver with exec so the shell cannot resume")


def canonical_uuid(value):
    try:
        return str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def managed_sender(orca, record, session, terminal):
    registered = record["result"]["dispatch"]
    assignee = registered["assigneeHandle"]
    if re.fullmatch(r"term_[0-9a-fA-F-]+", terminal) and assignee == terminal:
        return terminal
    if not canonical_uuid(session):
        raise RuntimeError("Managed worker identity is unavailable")
    sender = "orca_session_id:" + session
    if assignee == sender:
        return sender
    worker = record["result"].get("worker", {})
    pane = registered.get("assigneePaneKey")
    prefix = "structured-agent-session-" + session + ":"
    if (not assignee.startswith("structworker_") or not canonical_uuid(assignee.removeprefix("structworker_")) or
            worker.get("agentTerminalHandle") != assignee or
            not isinstance(pane, str) or not pane.startswith(prefix) or
            not canonical_uuid(pane[len(prefix):])):
        raise RuntimeError("Native Orca dispatch proof binding mismatch")
    reply = subprocess.run(
        [orca, "agent", "show", sender, "--environment", "local", "--json"],
        text=True, capture_output=True, timeout=35,
    )
    record = json.loads(reply.stdout)
    result = record.get("result", {})
    if (reply.returncode or not record.get("ok") or result.get("orcaSessionId") != session or
            not any(place.get("orcaSessionId") == session and
                    place.get("worktreeId") == worker.get("worktreeId")
                    for place in result.get("places", []))):
        raise RuntimeError("Native Orca session workspace binding mismatch")
    return sender


def verified_orca_binding(orca, config, timing, output, dispatch, managed_identity=None, preamble=None):
    task = config["task_id"]
    candidate = config["candidate_id"]
    reply = subprocess.run(
        [orca, "orchestration", "worker-show",
         "--environment", "local", "--dispatch", dispatch, "--json", "--full"],
        text=True, capture_output=True, timeout=35,
    )
    record = json.loads(reply.stdout)
    registered = record["result"]["dispatch"]
    assignee = registered["assigneeHandle"]
    if (reply.returncode or not record.get("ok") or
            (registered["taskId"], registered["id"], registered["runId"]) != (task, dispatch, config["run_id"]) or
            (preamble is not None and assignee.encode() not in preamble)):
        raise RuntimeError("Native Orca dispatch proof binding mismatch")
    if managed_identity is not None and (
            registered.get("status") != "dispatched" or registered.get("capabilityRevokedAt") is not None):
        raise RuntimeError("Orca dispatch is not active")
    sender = managed_sender(orca, record, *managed_identity) if managed_identity is not None else assignee
    binding = dict(run_id=config["run_id"], task_id=task, dispatch_id=dispatch,
                   candidate_id=candidate, role=config["role"])
    if config.get("shard_id"):
        binding["shard_id"] = config["shard_id"]
    timing["dispatch_bound_epoch"] = time.time()
    write_json_file(output, "timing.json", timing)
    write_json_file(output, "dispatch-proof.json", {**binding, "assignee_handle": assignee,
                                                     "sender_handle": sender,
                                                     "binding_mode": "managed" if managed_identity is not None else "terminal"})
    return binding, sender


def read_orca_binding(orca, config, timing, output):
    task = config["task_id"]
    data = bytearray()
    fd = os.open("/dev/tty", os.O_RDWR)
    previous = termios.tcgetattr(fd)
    deadline = time.monotonic() + 70
    try:
        tty.setraw(fd)
        (output / "ready").touch(exist_ok=False)
        write_json_file(output, "ready.json", {
            "pid": os.getpid(), "parent_pid": os.getppid(), "task_id": task,
            "process_started_epoch": timing["process_started_epoch"], "ready_epoch": time.time(),
            "tty": os.ttyname(sys.stdin.fileno()),
        })
        os.write(fd, b"EVALUATION_READY\n")
        while time.monotonic() < deadline and len(data) < 100000:
            if select.select([fd], [], [], 1)[0]:
                data.extend(os.read(fd, 4096))
            matches = set(re.findall(rb"ctx_[0-9a-f]+", data))
            if task.encode() in data and len(matches) == 1:
                dispatch = matches.pop().decode()
                break
        else:
            raise RuntimeError("Native Orca preamble did not bind the task")
    finally:
        termios.tcflush(fd, termios.TCIFLUSH)
        termios.tcsetattr(fd, termios.TCSANOW, previous)
        os.close(fd)
    return verified_orca_binding(orca, config, timing, output, dispatch, preamble=data)


def managed_orca_binding(orca, config, timing, output, dispatch):
    if not re.fullmatch(r"ctx_[0-9a-f]+", dispatch):
        raise RuntimeError("Invalid managed dispatch identifier")
    session = os.environ.get("ORCA_AGENT_SESSION_ID", "")
    terminal = os.environ.get("ORCA_TERMINAL_HANDLE", "")
    if not canonical_uuid(session) and not re.fullmatch(r"term_[0-9a-fA-F-]+", terminal):
        raise RuntimeError("Managed worker identity is unavailable")
    return verified_orca_binding(orca, config, timing, output, dispatch, managed_identity=(session, terminal))

def relay(orca, timing, output, binding, body, outcome, assignee=None):
    timing["receipt_ready_epoch"] = time.time()
    timing["outcome"] = outcome
    write_json_file(output, "timing.json", timing)
    command = [orca, "orchestration", "send", "--environment", "local",
         "--type", "worker_done", "--outcome", outcome, "--run", binding["run_id"],
         "--task-id", binding["task_id"], "--dispatch-id", binding["dispatch_id"],
         "--subject", binding["role"], "--body-file", "-", "--json"]
    if assignee is not None:
        command.extend(["--from", assignee])
    reply = subprocess.run(
        command,
        input=body, text=True, capture_output=True, timeout=35,
    )
    data = json.loads(reply.stdout)
    write_json_file(output, "delivery.json", {"ok": data.get("ok"), "status": reply.returncode, "id": data.get("id")})
    if reply.returncode or not data.get("ok"):
        raise RuntimeError("Orca receipt delivery was not confirmed")

class Session:
    def __init__(self, process, output, deadlines):
        self.process = process
        self.output = output
        self.deadlines = deadlines
        self.number = 0
        self.phase = "initialize"
        self.started_at = time.monotonic()
        self.answer = []
        self.permission_denials = set()

    def trace(self, **data):
        with (self.output / "acp-frame-metadata.jsonl").open("a") as log:
            log.write(json.dumps({
                "phase": self.phase,
                "request_id": self.number,
                "elapsed_s": round(time.monotonic() - self.started_at, 2),
                **data,
            }) + "\n")

    async def send(self, **message):
        self.process.stdin.write((json.dumps({"jsonrpc": "2.0", **message}) + "\n").encode())
        await self.process.stdin.drain()

    async def call(self, method, **params):
        self.number += 1
        self.trace(direction="send", method=method)
        await self.send(id=self.number, method=method, params=params)
        if self.phase == "verdict":
            deadline_s = self.deadlines["review_deadline_seconds"]
            idle_s = self.deadlines["review_idle_seconds"]
        elif self.phase.startswith("audit-") or self.phase == "source-outline":
            deadline_s = self.deadlines["audit_deadline_seconds"]
            idle_s = self.deadlines["audit_idle_seconds"]
        else:
            deadline_s = self.deadlines["page_deadline_seconds"]
            idle_s = self.deadlines["page_idle_seconds"]
        deadline = time.monotonic() + deadline_s
        while True:
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self.trace(direction="receive", event="reply_timeout", timeout_kind="deadline")
                    raise RuntimeError(f"ACP timeout in {self.phase} (deadline, request ID {self.number})")
                wait_s = min(remaining, idle_s)
                frame = await asyncio.wait_for(self.process.stdout.readline(), wait_s)
            except asyncio.TimeoutError:
                timeout_kind = "deadline" if remaining <= idle_s else "idle"
                self.trace(direction="receive", event="reply_timeout", timeout_kind=timeout_kind)
                raise RuntimeError(f"ACP timeout in {self.phase} ({timeout_kind}, request ID {self.number})") from None
            if not frame:
                raise RuntimeError(f"ACP EOF in {self.phase} (request ID {self.number})")
            message = json.loads(frame)
            matches = type(message.get("id")) is int and message["id"] == self.number
            update = message.get("params", {}).get("update", {})
            result = message.get("result") or {}
            self.trace(direction="receive", bytes=len(frame), id_matches=matches,
                       id_type=type(message.get("id")).__name__, method=message.get("method"),
                       update=update.get("sessionUpdate"), stop=result.get("stopReason"))
            if "method" in message:
                if update.get("sessionUpdate") == "agent_message_chunk":
                    self.answer.append(update.get("content", {}).get("text", ""))
                if "id" in message:
                    if message["method"] != "session/request_permission":
                        await self.send(id=message["id"], error={"code": -32601, "message": "Unavailable"})
                        continue
                    request = message["params"]
                    tool = request.get("toolCall", {})
                    permitted = any(tool.get(key) in ALLOWED_TOOLS for key in ("title", "toolName", "toolCallId"))
                    desired = {"allow_once"} if permitted else {"reject_once", "reject_always"}
                    option = next((item for item in request["options"] if item["kind"] in desired), None)
                    outcome = {"outcome": "selected", "optionId": option["optionId"]} if option else {"outcome": "cancelled"}
                    await self.send(id=message["id"], result={"outcome": outcome})
                    if not permitted:
                        self.permission_denials.add(self.phase)
                        self.trace(direction="send", event="permission_denied")
            elif matches:
                if "error" in message:
                    raise RuntimeError(f"ACP error {message['error'].get('code')} in {self.phase}")
                return result

    async def turn(self, phase, sid, prompt):
        self.phase = phase
        self.answer.clear()
        result = await self.call("session/prompt", sessionId=sid, prompt=[{"type": "text", "text": prompt}])
        if result.get("stopReason") != "end_turn":
            raise RuntimeError(f"ACP turn did not complete in {phase}")
        return "".join(self.answer).strip()


def allow_lookup(output, tool=None, page=None):
    write_json_file(output, "lookup-budget.json", {"tool": tool, "page": page, "remaining": int(tool is not None)})


def validate_preloads(preloads):
    if not isinstance(preloads, list):
        raise ValueError("preloads must be a list")
    normalized = []
    for item in preloads:
        if not isinstance(item, (list, tuple)) or len(item) not in (2, 3):
            raise ValueError("Each preload entry must be [file, start_line] or [file, start_line, max_lines]")
        name, start = item[0], item[1]
        max_lines = item[2] if len(item) == 3 else 30
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Preload file must be a non-empty string")
        if isinstance(start, bool) or not isinstance(start, int) or start < 1:
            raise ValueError("Preload start_line must be a positive integer")
        if isinstance(max_lines, bool) or not isinstance(max_lines, int) or max_lines < 1:
            raise ValueError("Preload max_lines must be a positive integer")
        normalized.append((name, start, min(max_lines, 30)))
    return normalized


def validate_audit_steps(audit_steps):
    if not isinstance(audit_steps, list):
        raise ValueError("audit_steps must be a list")
    for step in audit_steps:
        if type(step) is not str or not step.strip():
            raise ValueError("Each audit_steps entry must be a non-empty string")
    return audit_steps


async def verified_preloads(client, sid, snapshot, output, audit, preloads):
    completed = []
    for name, start, max_lines in preloads:
        request = {"file": name, "start_line": start, "max_lines": max_lines}
        expected = snapshot.read(request)
        if not expected["lines"]:
            raise RuntimeError("Empty preload")
        mark = "PRELOAD-" + hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest()[:15]
        allow_lookup(output, "read_frozen_text")
        answer = await client.turn(
            "preload-" + str(len(completed) + 1),
            sid,
            f"Call read_frozen_text once with {json.dumps(request)}. Keep the content for subsequent review turns. "
            f"Use no other tools. Reply with only the exact marker {mark}.",
        )
        if mark != answer.strip(chr(96)):
            raise RuntimeError("Missing exact preload acknowledgement")
        row = {
            "name": name,
            "sha256": expected["sha256"],
            "requested_start_line": start,
            "returned_count": len(expected["lines"]),
            "next_line": expected["next_line"],
        }
        reads = [
            entry for line in audit.read_text().splitlines() if "requested_start_line" in (entry := json.loads(line))
        ]
        completed.append(row)
        if len(reads) != len(completed) or any(reads[-1].get(field) != value for field, value in row.items()):
            raise RuntimeError("Preload audit mismatch")
    write_json_file(output, "preload-progress.json", {"count": len(completed), "reads": completed})
    return completed


async def run(ctx):
    orca = resolve_orca_cli()
    config = ctx["config"]
    workspace = ctx["workspace"]
    output = ctx["output"]
    profile = ctx["profile"]
    candidate = ctx["candidate"]
    snapshot = ctx["snapshot"]
    driver_path = ctx["driver_path"]
    server_path = ctx["server_path"]
    driver_sha256 = ctx["driver_sha256"]
    server_sha256 = ctx["server_sha256"]
    audit = ctx["audit"]
    timing = ctx["timing"]
    managed_dispatch = ctx["managed_dispatch"]

    model_name, thought_level, expected_actual_model = resolve_route_config(config)
    preloads = validate_preloads(config.get("preloads", []))
    audit_steps = validate_audit_steps(config.get("audit_steps", []))
    audit_allow_lookup = config.get("audit_allow_lookup", False)
    if type(audit_allow_lookup) is not bool:
        raise ValueError("audit_allow_lookup must be a boolean")
    bundle_pages = snapshot.bundle(1)[2]["pages"]
    deadlines = resolve_deadlines(config, bundle_pages, bool(audit_steps))
    manifest_summary, manifest_inlined, unbundled_text_files = build_manifest_summary(snapshot)
    verdict_lookup_enabled = should_allow_verdict_lookup(config, bool(audit_steps), unbundled_text_files)

    if managed_dispatch:
        binding, assignee = await asyncio.to_thread(managed_orca_binding, orca, config, timing, output, managed_dispatch)
    else:
        require_exec_terminal()
        binding, assignee = None, None
    agy_bin = shutil.which("agy")
    if not agy_bin:
        raise RuntimeError("Official AGY CLI is unavailable")
    args = [agy_bin, "acp", "--process-per-session", "--include-default-customizations=false",
            "--sandbox", "--disable-telemetry", "--gemini-dir", str(output.relative_to(Path.home())),
            "--app-data-dir", profile.name, "--log-file", "/dev/null", "--cli_log_file", "/dev/null"]
    proc = None
    relay_attempted = False
    try:
        proc = await asyncio.create_subprocess_exec(*args, cwd=workspace, env=agent_environment(), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                                                    limit=16 * 1024 * 1024)
        client = Session(proc, output, deadlines)
        client.trace(
            event="effective_config",
            bundle_pages=bundle_pages,
            effective_deadlines=deadlines,
            thought_level=thought_level,
            verdict_lookup_enabled=verdict_lookup_enabled,
            audit_steps_count=len(audit_steps),
            manifest_inlined=manifest_inlined,
        )
        init = await client.call("initialize", protocolVersion=1, clientInfo={"name": "orca-blind-review", "version": "1"},
                                 clientCapabilities={"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False})
        assert init["agentInfo"]["name"] == "Antigravity ACP Server"
        if binding is None:
            binding, _ = await asyncio.to_thread(read_orca_binding, orca, config, timing, output)
        binding.update(contract_version=config["contract_version"],
                       contract_sha256=config["contract_sha256"])
        if "source_candidate_id" in config:
            binding["source_candidate_id"] = config["source_candidate_id"]
        mcp = {"name": "review_snapshot", "command": sys.executable,
               "args": ["-B", str(server_path),
                        str(workspace), candidate, str(audit)], "env": []}
        if config.get("shard_view", False):
            mcp["args"].append("--shard-view")
        initial = await client.call("session/new", cwd=str(workspace), mcpServers=[mcp])
        sid = initial["sessionId"]
        options = initial.get("configOptions", [])
        for key, value in (("model", model_name), ("thought_level", thought_level), ("mode", "plan")):
            if {option["id"]: option.get("currentValue") for option in options}.get(key) != value:
                options = (await client.call("session/set_config_option", sessionId=sid, configId=key, value=value))["configOptions"]
            assert {option["id"]: option.get("currentValue") for option in options}[key] == value

        verified = []
        for page in range(1, bundle_pages + 1):
            _, _, expected = snapshot.bundle(page)
            allow_lookup(output, "read_frozen_bundle", page)
            request = (f"Call read_frozen_bundle once with page={page}. Keep the retrieved material for the final turn. "
                       "Use no other tools. Reply with only the exact SNAPSHOT-PAGE marker.")
            answer = await client.turn(f"page-{page}", sid, request)
            tokens = set(answer.replace(chr(96), "").split())
            if expected["marker"] not in tokens:
                raise RuntimeError(f"Missing exact page acknowledgement {page}")
            verified.append(expected)
            actual = [item["bundle_page"] for line in audit.read_text().splitlines() if "bundle_page" in (item := json.loads(line))]
            if actual != verified:
                raise RuntimeError(f"Wrong snapshot read order at page {page}")
            write_json_file(output, "page-progress.json", {"verified": len(verified), "expected": expected["pages"]})

        if preloads or "preloads" in config:
            await verified_preloads(client, sid, snapshot, output, audit, preloads)

        if audit_steps:
            audit_progress = output / "structured-audit-progress.jsonl"
            for index, question in enumerate(audit_steps, 1):
                prompt_parts = []
                if index == 1 and manifest_inlined:
                    prompt_parts.append(
                        "Inline frozen snapshot manifest summary (no read_frozen_text call needed for manifest.json): "
                        + manifest_summary
                    )
                prompt_parts.append(question)
                if audit_allow_lookup and unbundled_text_files:
                    allow_lookup(output, "read_frozen_text")
                    prompt_parts.append(
                        "At most one read_frozen_text lookup of up to 30 lines is available for unbundled files "
                        "listed in unbundled_text_files; do not call read_frozen_text on manifest.json."
                    )
                else:
                    allow_lookup(output)
                    prompt_parts.append("Use no tools in this audit turn.")
                audit_answer = await client.turn(f"audit-{index}", sid, "\n\n".join(prompt_parts))
                with audit_progress.open("a") as stream:
                    stream.write(json.dumps({
                        "audit": index,
                        "sha256": hashlib.sha256(audit_answer.encode("utf-8")).hexdigest(),
                        "bytes": len(audit_answer.encode("utf-8")),
                        "formal_end_turn": True,
                    }) + "\n")

        if verdict_lookup_enabled:
            allow_lookup(output, "read_frozen_text")
        else:
            allow_lookup(output)

        instruction = config["review_instruction"]
        verdict_parts = [instruction]
        if manifest_inlined:
            if audit_steps:
                verdict_parts.append(
                    "The inline frozen snapshot manifest summary was already provided in audit-1; "
                    "do not call read_frozen_text on manifest.json."
                )
            else:
                verdict_parts.append(
                    "Inline frozen snapshot manifest summary (already provided; do not call read_frozen_text on manifest.json): "
                    + manifest_summary
                )
        if verdict_lookup_enabled:
            if manifest_inlined:
                verdict_parts.append(
                    "All assigned bundle pages are already loaded. The snapshot manifest summary is already provided inline; "
                    "do not spend your lookup on manifest.json. In this final turn at most one read_frozen_text lookup of "
                    "up to 30 lines is available for unbundled snapshot text files listed in unbundled_text_files. "
                    "If required evidence is still missing, report it in unchecked_required_items."
                )
            else:
                verdict_parts.append(
                    "All assigned bundle pages are already loaded. In this final turn at most one read_frozen_text lookup "
                    "of up to 30 lines is available. Use exact filenames shown in the bundle; the manifest is named "
                    "manifest.json. If required evidence is still missing, report it in unchecked_required_items."
                )
        else:
            loaded_prefix = (
                "All assigned bundle pages and the manifest summary are already loaded."
                if manifest_inlined
                else "All assigned bundle pages are already loaded."
            )
            verdict_parts.append(
                f"{loaded_prefix} Use no tools in this final "
                "verdict turn. If required evidence is still missing, report it in unchecked_required_items."
            )
        verdict_prompt = "\n\n".join(verdict_parts) + "\n\nUse these exact signed identifiers: " + json.dumps(binding)
        answer = await client.turn("verdict", sid, verdict_prompt)
        provider_log = profile / "brain" / sid / ".system_generated/logs/transcript_full.jsonl"
        actual_model = None
        truncation_hits = 0
        usage = {name: {"sum": 0, "records": 0} for name in
                 ("input_tokens", "output_tokens", "cache_read_tokens")}
        if provider_log.is_file():
            for line in provider_log.read_text().splitlines():
                event = json.loads(line)
                if event.get("type") == "GENERIC" and "The tool's output was truncated" in str(event.get("content", "")):
                    truncation_hits += 1
                if event.get("source") == "MODEL" and event.get("status") == "DONE":
                    actual_model = event.get("model") or actual_model
                    for name in usage:
                        if type(event.get(name)) is int and event[name] >= 0:
                            usage[name]["sum"] += event[name]
                            usage[name]["records"] += 1
        if truncation_hits > 0:
            raise RuntimeError(f"Tool output truncation detected ({truncation_hits} step(s))")
        if actual_model != expected_actual_model:
            raise RuntimeError("Actual planner route could not be verified")
        if (hashlib.sha256(driver_path.read_bytes()).hexdigest() != driver_sha256 or
                hashlib.sha256(server_path.read_bytes()).hexdigest() != server_sha256):
            raise RuntimeError("Evaluation transport changed during the run")
        write_json_file(output, "route.json", {
            "provider": init["agentInfo"]["name"],
            "model": actual_model,
            "thought_level": thought_level,
            "effective_deadlines": deadlines,
            "manifest_inlined": manifest_inlined,
            "verdict_lookup_enabled": verdict_lookup_enabled,
            "audit_steps_count": len(audit_steps),
            "candidate_id": candidate,
            "pages": len(verified),
            "formal_end_turn": True,
            "answer_sha256": hashlib.sha256(answer.encode()).hexdigest(),
            "canary": False,
            "shard_id": config.get("shard_id"),
            "view_sha256": snapshot.view_sha256,
            "provider_truncation_hits": truncation_hits,
            "reported_usage": usage,
            "driver_sha256": driver_sha256,
            "server_sha256": server_sha256,
        })
        (output / "receipt.txt").write_text(answer + "\n")
        if "quota reached" in answer.lower() and not answer.lstrip().startswith("{"):
            raise RuntimeError("Official Gemini quota exhausted")
        body = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", answer, flags=re.I)
        receipt = json.loads(body)
        validate_receipt(receipt, binding)
        relay_attempted = True
        relay(orca, timing, output, binding, body, "succeeded", assignee)
    except Exception:
        if binding is not None and not relay_attempted:
            relay(orca, timing, output, binding, "Official Antigravity could not deliver a verified review receipt. See local coordinator evidence.", "failed", assignee)
        raise
    finally:
        if proc is not None:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 4)
            except TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 2)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument("--managed-dispatch")
    arguments = parser.parse_args(argv)
    output = None
    try:
        config = json.loads(arguments.config.read_text())
        workspace = Path(config["workspace"]).resolve(strict=True)
        output = Path(config["output"]).resolve(strict=True)
        profile = output / "antigravity-cli"
        profile.mkdir(mode=0o700, exist_ok=False)
        candidate = config["candidate_id"]
        snapshot = Snapshot(workspace, candidate, shard_view=config.get("shard_view", False))
        driver_path = Path(__file__).resolve()
        server_path = driver_path.with_name("read_review_snapshot_mcp.py")
        driver_sha256 = hashlib.sha256(driver_path.read_bytes()).hexdigest()
        server_sha256 = hashlib.sha256(server_path.read_bytes()).hexdigest()
        if config.get("shard_view", False) and (
            snapshot.shard_id != config.get("shard_id") or snapshot.view_sha256 != config.get("view_sha256")
        ):
            raise RuntimeError("Shard view does not match its expected identity and digest")
        audit = output / "snapshot-read-audit.jsonl"
        timing = {"process_started_epoch": time.time()}
        write_json_file(output, "timing.json", timing)
        settings = {
            "allowNonWorkspaceAccess": False,
            "agentMode": "plan",
            "toolPermission": "request-review",
            "useG1Credits": False,
            "trustedWorkspaces": [str(workspace)],
            "permissions": {"deny": ["read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "execute_url(*)"]},
        }
        write_json_file(output, "settings.json", settings)
        (profile / "settings.json").write_text(json.dumps(settings))
        ctx = {
            "config": config,
            "workspace": workspace,
            "output": output,
            "profile": profile,
            "candidate": candidate,
            "snapshot": snapshot,
            "driver_path": driver_path,
            "server_path": server_path,
            "driver_sha256": driver_sha256,
            "server_sha256": server_sha256,
            "audit": audit,
            "timing": timing,
            "managed_dispatch": arguments.managed_dispatch,
        }
        asyncio.run(run(ctx))
        return 0
    except Exception as error:
        if output is not None:
            frames = [f"{frame.name}:{frame.lineno}" for frame in traceback.extract_tb(error.__traceback__)]
            write_json_file(output, "failure.json", {
                "type": type(error).__name__,
                "error": str(error) if isinstance(error, RuntimeError) else "ACP or isolation check failed",
                "frames": frames,
            })
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
