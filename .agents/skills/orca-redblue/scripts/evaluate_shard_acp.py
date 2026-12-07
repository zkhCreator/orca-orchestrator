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

ORCA = os.environ.get("ORCA_CLI_COMMAND") or shutil.which("orca")
if not ORCA:
    raise RuntimeError("Orca CLI is unavailable")

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("config", type=Path)
parser.add_argument("--managed-dispatch")
arguments = parser.parse_args()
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

def write(name, payload):
    (output / name).write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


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


timing = {"process_started_epoch": time.time()}
write("timing.json", timing)

settings = {
    "allowNonWorkspaceAccess": False,
    "agentMode": "plan",
    "toolPermission": "request-review",
    "useG1Credits": False,
    "trustedWorkspaces": [str(workspace)],
    "permissions": {"deny": ["read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "execute_url(*)"]},
}
write("settings.json", settings)
(profile / "settings.json").write_text(json.dumps(settings))
allowed = {"read_frozen_bundle", "read_frozen_text", "read_frozen_fragment"}
allowed = allowed | {f"review_snapshot/{name}" for name in allowed} | {
    f"mcp__review_snapshot__{name}" for name in allowed
} | {f"Run mcp_review_snapshot_{name}" for name in allowed}

def canonical_uuid(value):
    try:
        return str(uuid.UUID(value)) == value.lower()
    except (ValueError, AttributeError):
        return False


def managed_sender(record, session, terminal):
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
        [ORCA, "agent", "show", sender, "--environment", "local", "--json"],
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


def verified_orca_binding(dispatch, managed_identity=None, preamble=None):
    task = config["task_id"]
    reply = subprocess.run(
        [ORCA, "orchestration", "worker-show",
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
    sender = managed_sender(record, *managed_identity) if managed_identity is not None else assignee
    binding = dict(run_id=config["run_id"], task_id=task, dispatch_id=dispatch,
                   candidate_id=candidate, role=config["role"])
    if config.get("shard_id"):
        binding["shard_id"] = config["shard_id"]
    timing["dispatch_bound_epoch"] = time.time()
    write("timing.json", timing)
    write("dispatch-proof.json", {**binding, "assignee_handle": assignee,
                                  "sender_handle": sender,
                                  "binding_mode": "managed" if managed_identity is not None else "terminal"})
    return binding, sender


def read_orca_binding():
    task = config["task_id"]
    data = bytearray()
    fd = os.open("/dev/tty", os.O_RDWR)
    previous = termios.tcgetattr(fd)
    deadline = time.monotonic() + 70
    try:
        tty.setraw(fd)
        (output / "ready").touch(exist_ok=False)
        write("ready.json", {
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
    return verified_orca_binding(dispatch, preamble=data)


def managed_orca_binding(dispatch):
    if not re.fullmatch(r"ctx_[0-9a-f]+", dispatch):
        raise RuntimeError("Invalid managed dispatch identifier")
    session = os.environ.get("ORCA_AGENT_SESSION_ID", "")
    terminal = os.environ.get("ORCA_TERMINAL_HANDLE", "")
    if not canonical_uuid(session) and not re.fullmatch(r"term_[0-9a-fA-F-]+", terminal):
        raise RuntimeError("Managed worker identity is unavailable")
    return verified_orca_binding(dispatch, managed_identity=(session, terminal))

def relay(binding, body, outcome, assignee=None):
    timing["receipt_ready_epoch"] = time.time()
    timing["outcome"] = outcome
    write("timing.json", timing)
    command = [ORCA, "orchestration", "send", "--environment", "local",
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
    write("delivery.json", {"ok": data.get("ok"), "status": reply.returncode, "id": data.get("id")})
    if reply.returncode or not data.get("ok"):
        raise RuntimeError("Orca receipt delivery was not confirmed")

class Session:
    def __init__(self, process):
        self.process = process
        self.number = 0
        self.phase = "initialize"
        self.started_at = time.monotonic()
        self.answer = []
        self.permission_denials = set()

    def trace(self, **data):
        with (output / "acp-frame-metadata.jsonl").open("a") as log:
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
            deadline_s = config.get("review_deadline_seconds", 1500)
            idle_s = config.get("review_idle_seconds", 300)
        elif self.phase.startswith("audit-") or self.phase == "source-outline":
            deadline_s = config.get("audit_deadline_seconds", 600)
            idle_s = config.get("audit_idle_seconds", 240)
        else:
            deadline_s = config.get("page_deadline_seconds", 180)
            idle_s = config.get("page_idle_seconds", 120)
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
                    permitted = any(tool.get(key) in allowed for key in ("title", "toolName", "toolCallId"))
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


def allow_lookup(tool=None, page=None):
    write("lookup-budget.json", {"tool": tool, "page": page, "remaining": int(tool is not None)})


async def run():
    if arguments.managed_dispatch:
        binding, assignee = await asyncio.to_thread(managed_orca_binding, arguments.managed_dispatch)
    else:
        require_exec_terminal()
        binding, assignee = None, None
    args = [shutil.which("agy"), "acp", "--process-per-session", "--include-default-customizations=false",
            "--sandbox", "--disable-telemetry", "--gemini-dir", str(output.relative_to(Path.home())),
            "--app-data-dir", profile.name, "--log-file", "/dev/null", "--cli_log_file", "/dev/null"]
    proc = None
    relay_attempted = False
    try:
        proc = await asyncio.create_subprocess_exec(*args, cwd=workspace, env=agent_environment(), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                                                    limit=16 * 1024 * 1024)
        client = Session(proc)
        init = await client.call("initialize", protocolVersion=1, clientInfo={"name": "orca-blind-review", "version": "1"},
                                 clientCapabilities={"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False})
        assert init["agentInfo"]["name"] == "Antigravity ACP Server"
        if binding is None:
            binding, _ = await asyncio.to_thread(read_orca_binding)
        binding.update(contract_version=config["contract_version"],
                       contract_sha256=config["contract_sha256"])
        mcp = {"name": "review_snapshot", "command": sys.executable,
               "args": ["-B", str(server_path),
                        str(workspace), candidate, str(audit)], "env": []}
        if config.get("shard_view", False):
            mcp["args"].append("--shard-view")
        initial = await client.call("session/new", cwd=str(workspace), mcpServers=[mcp])
        sid = initial["sessionId"]
        options = initial.get("configOptions", [])
        for key, value in (("model", "gemini-4-neon"), ("thought_level", "xhigh"), ("mode", "plan")):
            if {option["id"]: option.get("currentValue") for option in options}.get(key) != value:
                options = (await client.call("session/set_config_option", sessionId=sid, configId=key, value=value))["configOptions"]
            assert {option["id"]: option.get("currentValue") for option in options}[key] == value

        verified = []
        for page in range(1, snapshot.bundle(1)[2]["pages"] + 1):
            _, _, expected = snapshot.bundle(page)
            allow_lookup("read_frozen_bundle", page)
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
            write("page-progress.json", {"verified": len(verified), "expected": expected["pages"]})
        allow_lookup("read_frozen_text")
        instruction = config["review_instruction"]
        answer = await client.turn("verdict", sid, instruction + "\n\nAll assigned bundle pages are already loaded. "
                                   "In this final turn at most one read_frozen_text lookup of up to 30 lines is available. "
                                   "Use exact filenames shown in the bundle; the manifest is named manifest.json. "
                                   "If required evidence is still missing, report it in unchecked_required_items."
                                   "\n\nUse these exact signed identifiers: "
                                   + json.dumps(binding))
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
        if actual_model != "gemini-4-neon-xhigh":
            raise RuntimeError("Actual planner route could not be verified")
        if (hashlib.sha256(driver_path.read_bytes()).hexdigest() != driver_sha256 or
                hashlib.sha256(server_path.read_bytes()).hexdigest() != server_sha256):
            raise RuntimeError("Evaluation transport changed during the run")
        write("route.json", {"provider": init["agentInfo"]["name"], "model": actual_model,
                             "candidate_id": candidate, "pages": len(verified), "formal_end_turn": True,
                             "answer_sha256": hashlib.sha256(answer.encode()).hexdigest(), "canary": False,
                             "shard_id": config.get("shard_id"), "view_sha256": snapshot.view_sha256,
                             "provider_truncation_hits": truncation_hits, "reported_usage": usage,
                             "driver_sha256": driver_sha256, "server_sha256": server_sha256})
        (output / "receipt.txt").write_text(answer + "\n")
        if "quota reached" in answer.lower() and not answer.lstrip().startswith("{"):
            raise RuntimeError("Official Gemini quota exhausted")
        body = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", answer, flags=re.I)
        receipt = json.loads(body)
        if any(receipt.get(key) != value for key, value in binding.items()):
            raise RuntimeError("Reviewer receipt identity mismatch")
        if type(receipt.get("review_budget_exhausted")) is not bool or not isinstance(receipt.get("unchecked_required_items"), list):
            raise RuntimeError("Review coverage flags missing")
        if receipt.get("verdict") not in {"PASS", "CHANGES_REQUIRED", "BLOCKED"}:
            raise RuntimeError("Reviewer receipt has no canonical verdict")
        if not all(isinstance(receipt.get(key), list) for key in (
            "blocking_findings", "advisory_findings", "pending_runtime_checks"
        )) or not receipt.get("evidence"):
            raise RuntimeError("Reviewer receipt is missing required evidence fields")
        relay_attempted = True
        relay(binding, body, "succeeded", assignee)
    except Exception:
        if binding is not None and not relay_attempted:
            relay(binding, "Official Antigravity could not deliver a verified review receipt. See local coordinator evidence.", "failed", assignee)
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

if __name__ == "__main__":
    try:
        asyncio.run(run())
    except Exception as error:
        frames = [f"{frame.name}:{frame.lineno}" for frame in traceback.extract_tb(error.__traceback__)]
        write("failure.json", {"type": type(error).__name__, "error": str(error) if isinstance(error, RuntimeError) else "ACP or isolation check failed", "frames": frames})
        raise SystemExit(1)
