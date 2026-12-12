"""Protocol tests without authentication, a model, external services or Docker."""
import copy
from pathlib import Path
import tempfile
import time
import unittest

from benchmark.cases import ASTRA, Job
from benchmark.native import Native, ProtocolError, usage_delta, validate_route
from benchmark.session import Trial


class NativeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.job = Job("current", "evidence", 0)
        self.client = Native(self.job, 30, 3)
        self.client.thread = "thread"
        self.client.tmp = temp
        self.sent = []
        self.client.send = self.sent.append
        self.reply = {
            "thread": {"id": "thread", "environments": [], "ephemeral": True,
                       "model": ASTRA[0], "reasoningEffort": ASTRA[1]},
            "model": ASTRA[0], "reasoningEffort": ASTRA[1], "modelProvider": "openai",
            "approvalPolicy": "never", "sandbox": {"type": "readOnly"}, "cwd": temp.name,
        }

    def test_route_and_instruction_isolation(self):
        self.assertEqual(validate_route(self.reply, ASTRA, self.root)["effort"], "persistent")
        for key, value in (("model", "other"), ("modelProvider", "other"),
                           ("reasoningEffort", "max"), ("sandbox", {"type": "workspaceWrite"}),
                           ("instructionSources", [str(self.root / "answers.md")])):
            with self.assertRaises(ProtocolError):
                validate_route({**self.reply, key: value}, ASTRA, self.root)
        reply = copy.deepcopy(self.reply)
        reply["thread"]["environments"] = ["untrusted"]
        with self.assertRaises(ProtocolError):
            validate_route(reply, ASTRA, self.root)

    def test_preflight_rejects_active_tools_without_sending_turn(self):
        for i, data in enumerate([{}, {"data": [{"name": "plugin"}]}, self.reply,
                                  {"data": [{"runtimeStatus": "ready", "tools": {"write": {}}}]}], 1):
            self.client.inbox.put({"id": i, "result": data})
        with self.assertRaisesRegex(ProtocolError, "extra MCP"):
            self.client.start()
        request = next(m for m in self.sent if m["method"] == "thread/start")
        self.assertFalse(request["params"]["config"]["mcp_servers.plugin.enabled"])
        self.assertEqual(request["params"]["environments"], [])
        self.assertNotIn("turn/start", {m["method"] for m in self.sent})

    def test_event_binding_and_per_turn_usage(self):
        counts = dict(inputTokens=110, cachedInputTokens=70, outputTokens=30,
                      reasoningOutputTokens=6, totalTokens=140)
        self.client.total = {k: v // 2 for k, v in counts.items()}
        trial = Trial(self.job, {"SKILL.md": "fixture"}, None, 1, "sample")
        for message in [
            {"id": 1, "result": {"turn": {"id": "t"}}},
            {"method": "error", "params": {"willRetry": True}},
            {"method": "item/tool/call", "id": 9, "params": {
                "threadId": "thread", "turnId": "t", "tool": "decide", "arguments": {
                    "candidate": "sample", "action": "verify",
                    "target": "initiator", "reason": "missing result"}}},
            {"method": "thread/tokenUsage/updated", "params": {
                "threadId": "thread", "turnId": "t", "tokenUsage": {"total": counts}}},
            {"method": "turn/completed", "params": {"turn": {"id": "t", "status": "completed"}}},
        ]:
            self.client.inbox.put(message)
        usage = self.client.turn(trial, trial.prompt())
        self.assertEqual(usage["totalTokens"], 70)
        self.assertEqual(usage["cachedInputTokens"], 35)
        self.assertEqual(trial.current["retries"], 1)
        self.assertEqual(trial.current["grade"], "correct")
        self.assertEqual(self.sent[-1]["id"], 9)
        self.assertIsNone(usage_delta(counts, None))
        self.assertIsNone(usage_delta(counts, {**counts, "totalTokens": 0}))

    def test_reroutes_and_stale_calls_fail_closed(self):
        self.client.deadline = time.monotonic() + 5
        self.client.inbox.put({"method": "model/rerouted"})
        with self.assertRaises(ProtocolError):
            self.client.receive()
        trial = Trial(self.job, {"SKILL.md": "fixture"}, None, 1, "sample")
        self.client.inbox.put({"id": 1, "result": {"turn": {"id": "t"}}})
        self.client.inbox.put({"method": "item/tool/call", "id": 9, "params": {
            "threadId": "thread", "turnId": "old", "tool": "decide", "arguments": {}}})
        with self.assertRaises(ProtocolError):
            self.client.turn(trial, trial.prompt())
        self.assertNotIn("grade", trial.current)
