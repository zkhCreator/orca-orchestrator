"""Minimal Codex app-server client for opt-in, isolated skill trials.

Use an ephemeral thread with no environment and a fixed set of dynamic tools.
Read only protocol metadata, counters and benchmark calls. Never persist a raw
stream. A server-confirmed route is local evidence, not a provider invoice.
"""
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
import time

from .session import tools


DISABLED = ("apps", "plugins", "shell_tool", "unified_exec", "memories",
            "multi_agent", "hooks", "image_generation", "goals", "code_mode")


class ProtocolError(RuntimeError):
    """A session cannot be bound to the configured route and tools."""


def validate_route(reply, route, folder):
    thread = reply["thread"]
    observed = (reply["model"], reply.get("reasoningEffort"))
    if (observed != tuple(route) or reply["modelProvider"] != "openai"
            or thread.get("model") != observed[0] or thread.get("reasoningEffort") != observed[1]):
        raise ProtocolError("route mismatch")
    home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).resolve()
    allowed = {home / "AGENTS.md", home / "AGENTS.override.md"}
    sources = reply.get("instructionSources", [])
    if (thread.get("environments") != [] or not thread.get("ephemeral")
            or reply["approvalPolicy"] != "never" or reply["sandbox"]["type"] != "readOnly"
            or reply["sandbox"].get("networkAccess") or any(Path(p) not in allowed for p in sources)
            or Path(reply["cwd"]).resolve() != Path(folder).resolve()):
        raise ProtocolError("unexpected thread environment")
    return {"model": observed[0], "effort": observed[1], "provider": reply["modelProvider"],
            "client": thread.get("cliVersion"), "source": "thread/start", "user_rules": bool(sources)}


def usage_delta(previous, total):
    """App-server counters are cumulative across a thread. Cache and reasoning are subsets."""
    if total is None or previous is None:
        return None
    keys = ("inputTokens", "cachedInputTokens", "outputTokens",
            "reasoningOutputTokens", "totalTokens")
    if any(type(total.get(k)) is not int or total[k] < previous.get(k, 0) for k in keys):
        return None
    return {k: total[k] - previous.get(k, 0) for k in keys}


class Native:
    def __init__(self, job, timeout, max_calls):
        self.job, self.timeout, self.max_calls = job, timeout, max_calls
        self.serial = 0
        self.inbox = queue.Queue()
        self.total = {}
        self.route = None
        self.thread = None
        self.calls = 0

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="orca-episode-")
        cmd = ["codex", "app-server", "--listen", "stdio://", "-c", 'web_search="disabled"']
        for feature in DISABLED:
            cmd.extend(["--disable", feature])
        try:
            self.proc = subprocess.Popen(cmd, cwd=self.tmp.name, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except OSError:
            self.tmp.cleanup()
            raise
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        return self

    def __exit__(self, *_):
        self.proc.stdin.close()
        try:
            self.proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.reader.join(timeout=2)
        self.proc.stdout.close()
        self.tmp.cleanup()

    def _read(self):
        try:
            for line in self.proc.stdout:
                self.inbox.put(json.loads(line))
        except (OSError, ValueError):
            pass
        finally:
            self.inbox.put(None)

    def send(self, message):
        self.proc.stdin.write(json.dumps(message).encode() + b"\n")
        self.proc.stdin.flush()

    def receive(self):
        try:
            remaining = self.deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            message = self.inbox.get(timeout=remaining)
        except queue.Empty as exc:
            raise TimeoutError from exc
        if message is None:
            raise ProtocolError("server disconnected")
        if message.get("method") in ("model/rerouted", "thread/modelRerouted"):
            raise ProtocolError("model rerouted")
        return message

    def request(self, method, params):
        self.serial += 1
        self.send({"method": method, "params": params, "id": self.serial})
        while True:
            reply = self.receive()
            if "id" not in reply:
                continue
            if reply["id"] != self.serial or "result" not in reply:
                raise ProtocolError("request rejected: " + method)
            return reply["result"]

    def start(self):
        self.deadline = time.monotonic() + min(self.timeout, 60)
        self.request("initialize", {"clientInfo": {"name": "orca_benchmark", "version": "1"},
                                    "capabilities": {"experimentalApi": True}})
        self.send({"method": "initialized"})
        model, effort = self.job.route
        # Runtime-only overrides. Disabled registrations can still appear in the inventory.
        config = {"model_reasoning_effort": effort, "web_search": "disabled"}
        inventory = self.request("mcpServerStatus/list", {"detail": "toolsAndAuthOnly"})
        if inventory.get("nextCursor"):
            raise ProtocolError("incomplete MCP inventory")
        for server in inventory["data"]:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", server["name"]):
                raise ProtocolError("unsupported server identifier")
            config["mcp_servers." + server["name"] + ".enabled"] = False
        reply = self.request("thread/start", {
            "cwd": self.tmp.name, "ephemeral": True, "model": model, "modelProvider": "openai",
            "allowProviderModelFallback": False, "environments": [], "selectedCapabilityRoots": [],
            "sandbox": "read-only", "approvalPolicy": "never", "dynamicTools": tools(self.job.decision),
            "config": config,
        })
        self.route = validate_route(reply, self.job.route, self.tmp.name)
        self.thread = reply["thread"]["id"]
        inventory = self.request("mcpServerStatus/list", {"threadId": self.thread})
        if inventory.get("nextCursor") or any(
                server.get("runtimeStatus") != "disabled" or server.get("tools")
                or server.get("resources") or server.get("resourceTemplates")
                for server in inventory["data"]):
            raise ProtocolError("extra MCP servers")

    def turn(self, trial, prompt):
        self.deadline = time.monotonic() + self.timeout
        self.calls = 0
        model, effort = self.job.route
        reply = self.request("turn/start", {
            "threadId": self.thread, "environments": [], "model": model, "effort": effort,
            "input": [{"type": "text", "text": prompt}],
        })
        turn_id = reply["turn"]["id"]
        previous, self.total = self.total, None
        trial.current["retries"] = 0
        while True:
            response = self.receive()
            method = response.get("method")
            info = response.get("params", {})
            if info.get("threadId", self.thread) != self.thread:
                raise ProtocolError("wrong thread")
            if method == "item/tool/call":
                if info["turnId"] != turn_id or info["tool"] not in {
                        t["name"] for t in tools(self.job.decision)}:
                    raise ProtocolError("unexpected tool")
                self.calls += 1
                if self.calls > self.max_calls:
                    raise ProtocolError("tool budget exhausted")
                text = trial.call(info["tool"], info["arguments"])
                self.send({"id": response["id"], "result": {
                    "success": True, "contentItems": [{"type": "inputText", "text": text}]}})
            elif "id" in response:
                raise ProtocolError("unexpected server request")
            elif method == "thread/tokenUsage/updated" and info["turnId"] == turn_id:
                self.total = info["tokenUsage"]["total"]
                trial.current["observed_usage"] = usage_delta(previous, self.total)
            elif method == "error" and info.get("willRetry"):
                trial.current["retries"] += 1
            elif method == "item/started" and info["item"]["type"] in {
                    "commandExecution", "mcpToolCall", "fileChange", "webSearch",
                    "collabAgentToolCall", "imageGeneration"}:
                raise ProtocolError("unexpected environment access")
            elif method == "turn/completed":
                if info["turn"]["id"] != turn_id or info["turn"]["status"] != "completed":
                    raise ProtocolError("turn failed")
                return usage_delta(previous, self.total)
