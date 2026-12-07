"""Exercise the evaluation worker's real stdio, PTY, and receipt boundaries.

Inputs/Outputs: A synthetic shard, fake ACP provider, and fake Orca CLI run in a
temporary directory. Boundaries: No user account, real worker, or network access.
"""
import fcntl
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import tempfile
import termios
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import prepare_shard_evaluation as evaluation
import check_eval_ready as readiness
import eval_environment


FAKE_ORCA = r'''#!/usr/bin/env python3
import json
import os
import sys

if "worker-show" in sys.argv:
    binding = json.loads(os.environ["FAKE_BINDING"])
    print(json.dumps({"ok": True, "result": {"dispatch": binding, "worker": {
        "agentTerminalHandle": binding["assigneeHandle"], "worktreeId": os.environ.get("FAKE_WORKSPACE")}}}))
elif "agent" in sys.argv and "show" in sys.argv:
    session = os.environ["FAKE_AGENT_SESSION"]
    print(json.dumps({"ok": True, "result": {"orcaSessionId": session, "places": [{
        "orcaSessionId": session, "worktreeId": os.environ.get("FAKE_AGENT_WORKSPACE", os.environ["FAKE_WORKSPACE"]) }]}}))
elif "send" in sys.argv:
    if "FAKE_EXPECT_FROM" in os.environ:
        assert sys.argv[sys.argv.index("--from") + 1] == os.environ["FAKE_EXPECT_FROM"]
    if "FAKE_SEND_LOG" in os.environ:
        with open(os.environ["FAKE_SEND_LOG"], "a") as log:
            log.write("send\n")
    if os.environ.get("FAKE_SEND_FAIL"):
        print(json.dumps({"ok": False}))
        raise SystemExit(1)
    print(json.dumps({"ok": True, "id": "fake-message"}))
else:
    raise SystemExit(2)
'''

FAKE_AGY = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if "ORCA_AGENT_SESSION_SPAWN_TOKEN" in os.environ or "DUMMY_API_KEY" in os.environ:
    raise SystemExit(9)
args = sys.argv
profile = Path.home() / args[args.index("--gemini-dir") + 1] / args[args.index("--app-data-dir") + 1]
model_log = profile / "brain" / "fake-session" / ".system_generated" / "logs" / "transcript_full.jsonl"
model_log.parent.mkdir(parents=True, exist_ok=True)
model_log.write_text(json.dumps({"source": "MODEL", "status": "DONE", "model": "gemini-4-neon-xhigh",
                                 "input_tokens": 12, "output_tokens": 4, "cache_read_tokens": 0}) + "\n")
server = None
for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    request_id = request.get("id")
    if method == "initialize":
        result = {"agentInfo": {"name": "Antigravity ACP Server"}}
    elif method == "session/new":
        mcp = request["params"]["mcpServers"][0]
        server = subprocess.Popen([mcp["command"], *mcp["args"]], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        result = {"sessionId": "fake-session", "configOptions": [
            {"id": "model", "currentValue": "gemini-4-neon"},
            {"id": "thought_level", "currentValue": "xhigh"},
            {"id": "mode", "currentValue": "plan"}]}
    elif method == "session/prompt":
        prompt = request["params"]["prompt"][0]["text"]
        page = re.search(r"page=(\d+)", prompt)
        if page:
            call = {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                    "params": {"name": "read_frozen_bundle", "arguments": {"page": int(page.group(1))}}}
            server.stdin.write(json.dumps(call) + "\n")
            server.stdin.flush()
            reply = json.loads(server.stdout.readline())
            text = reply["result"]["content"][0]["text"].splitlines()[0]
        else:
            binding = json.loads(prompt.rsplit("Use these exact signed identifiers: ", 1)[1])
            text = json.dumps({**binding, "verdict": "PASS", "blocking_findings": [],
                               "advisory_findings": [], "pending_runtime_checks": [],
                               "evidence": ["synthetic fixture"], "review_budget_exhausted": False,
                               "unchecked_required_items": []})
        print(json.dumps({"jsonrpc": "2.0", "method": "session/update",
                          "params": {"update": {"sessionUpdate": "agent_message_chunk",
                                                "content": {"text": text}}}}), flush=True)
        result = {"stopReason": "end_turn"}
    else:
        raise SystemExit(3)
    print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)
if server is not None:
    server.stdin.close()
    server.wait(timeout=5)
'''


class EvaluationEnvironmentTests(unittest.TestCase):
    def test_agent_environment_drops_credentials_and_proxy_userinfo(self):
        source = {
            "HOME": "/synthetic/home", "PATH": "/usr/bin", "ORCA_AGENT_SESSION_SPAWN_TOKEN": "synthetic",
            "AWS_ACCESS_KEY_ID": "synthetic", "CUSTOM_AUTH": "synthetic", "DUMMY_API_KEY": "synthetic",
            "HTTP_PROXY": "http://127.0.0.1:1082", "HTTPS_PROXY": "http://user:password@127.0.0.1:1082",
            "ALL_PROXY": "http://[invalid",
        }
        environment = eval_environment.agent_environment(source)
        self.assertEqual(environment, {
            "HOME": "/synthetic/home", "PATH": "/usr/bin", "HTTP_PROXY": "http://127.0.0.1:1082",
        })
        self.assertIn("AWS_ACCESS_KEY_ID", source)


@unittest.skipUnless(hasattr(termios, "TIOCSCTTY"), "requires a controlling pseudo-terminal")
class EvaluationDriverTests(unittest.TestCase):
    def managed_fixture(self, root, session="12345678-1234-1234-1234-123456789abc", send_fails=False):
        tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                 "delivery_task": "task_delivery"}
        metadata = evaluation.prepare(root / "evaluation", "run_test", tasks)
        binary_dir = root / "bin"
        binary_dir.mkdir()
        fake_orca = binary_dir / "orca"
        fake_agy = binary_dir / "agy"
        fake_orca.write_text(FAKE_ORCA)
        fake_agy.write_text(FAKE_AGY)
        fake_orca.chmod(0o755)
        fake_agy.chmod(0o755)
        assignee = "structworker_abcdefab-cdef-abcd-efab-cdefabcdefab"
        sender = "orca_session_id:12345678-1234-1234-1234-123456789abc"
        env = os.environ.copy()
        env.update({
            "PATH": str(binary_dir) + os.pathsep + env.get("PATH", ""),
            "ORCA_CLI_COMMAND": str(fake_orca), "ORCA_AGENT_SESSION_ID": session,
            "FAKE_BINDING": json.dumps({"taskId": "task_baseline", "id": "ctx_abc123",
                                        "runId": "run_test", "assigneeHandle": assignee,
                                        "assigneePaneKey": "structured-agent-session-12345678-1234-1234-1234-123456789abc:11111111-1111-1111-1111-111111111111",
                                        "status": "dispatched", "capabilityRevokedAt": None}),
            "FAKE_EXPECT_FROM": sender, "FAKE_SEND_LOG": str(root / "send.log"),
            "FAKE_AGENT_SESSION": "12345678-1234-1234-1234-123456789abc", "FAKE_WORKSPACE": "workspace_test",
            "ORCA_TERMINAL_HANDLE": assignee,
        })
        if send_fails:
            env["FAKE_SEND_FAIL"] = "1"
        return metadata, env

    def test_managed_worker_binds_session_and_delivers_review(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            metadata, env = self.managed_fixture(root)
            try:
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"], "--managed-dispatch", "ctx_abc123"],
                    env=env, capture_output=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                output = root / "evaluation" / "baseline" / "output"
                proof = json.loads((output / "dispatch-proof.json").read_text())
                receipt = json.loads((output / "receipt.txt").read_text())
                self.assertEqual(proof["binding_mode"], "managed")
                self.assertEqual(proof["assignee_handle"], json.loads(env["FAKE_BINDING"])["assigneeHandle"])
                self.assertEqual(proof["sender_handle"], env["FAKE_EXPECT_FROM"])
                self.assertEqual(receipt["dispatch_id"], "ctx_abc123")
                self.assertTrue(json.loads((output / "delivery.json").read_text())["ok"])
                self.assertEqual((root / "send.log").read_text().splitlines(), ["send"])
                frames = [json.loads(line) for line in (output / "snapshot-read-audit.jsonl").read_text().splitlines()]
                self.assertTrue(all(frame["rpc_frame_bytes"] <= 7000 for frame in frames if "rpc_frame_bytes" in frame))
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_managed_worker_rejects_another_session_before_starting_provider(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            metadata, env = self.managed_fixture(root, session="87654321-4321-4321-4321-cba987654321")
            try:
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"], "--managed-dispatch", "ctx_abc123"],
                    env=env, capture_output=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0)
                output = root / "evaluation" / "baseline" / "output"
                self.assertIn("binding mismatch", json.loads((output / "failure.json").read_text())["error"])
                self.assertFalse((output / "dispatch-proof.json").exists())
                self.assertFalse((output / "antigravity-cli" / "brain").exists())
                self.assertFalse((root / "send.log").exists())
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_failed_receipt_delivery_is_not_sent_again(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            metadata, env = self.managed_fixture(root, send_fails=True)
            try:
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"], "--managed-dispatch", "ctx_abc123"],
                    env=env, capture_output=True, timeout=30,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((root / "send.log").read_text().splitlines(), ["send"])
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_managed_worker_rejects_a_revoked_dispatch(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            metadata, env = self.managed_fixture(root)
            binding = json.loads(env["FAKE_BINDING"])
            binding["capabilityRevokedAt"] = "2026-01-01T00:00:00Z"
            env["FAKE_BINDING"] = json.dumps(binding)
            try:
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"], "--managed-dispatch", "ctx_abc123"],
                    env=env, capture_output=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0)
                output = root / "evaluation" / "baseline" / "output"
                self.assertIn("not active", json.loads((output / "failure.json").read_text())["error"])
                self.assertFalse((output / "antigravity-cli" / "brain").exists())
                self.assertFalse((root / "send.log").exists())
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_managed_worker_rejects_a_session_in_another_workspace(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            metadata, env = self.managed_fixture(root)
            env["FAKE_AGENT_WORKSPACE"] = "different_workspace"
            try:
                result = subprocess.run(
                    [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"], "--managed-dispatch", "ctx_abc123"],
                    env=env, capture_output=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0)
                output = root / "evaluation" / "baseline" / "output"
                self.assertIn("workspace binding mismatch", json.loads((output / "failure.json").read_text())["error"])
                self.assertFalse((output / "antigravity-cli" / "brain").exists())
                self.assertFalse((root / "send.log").exists())
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_shell_parent_is_rejected_before_a_worker_can_be_adopted(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                     "delivery_task": "task_delivery"}
            metadata = evaluation.prepare(root / "evaluation", "run_test", tasks)
            wrapper = root / "shell-wrapper"
            wrapper.write_text('#!/bin/bash\ntrap : EXIT\n"$@"\n')
            wrapper.chmod(0o755)
            try:
                subprocess.run(
                    [str(wrapper), sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                     metadata["lanes"]["baseline"]["config"]],
                    capture_output=True, timeout=10,
                )
                output = root / "evaluation" / "baseline" / "output"
                failure = json.loads((output / "failure.json").read_text())
                self.assertIn("with exec", failure["error"])
                self.assertFalse((output / "ready").exists())
            finally:
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)

    def test_fake_worker_delivers_bound_shard_with_capped_mcp_frames(self):
        with tempfile.TemporaryDirectory(dir=Path.home()) as temporary:
            root = Path(temporary)
            tasks = {"baseline_task": "task_baseline", "pricing_task": "task_pricing",
                     "delivery_task": "task_delivery"}
            metadata = evaluation.prepare(root / "evaluation", "run_test", tasks)
            binary_dir = root / "bin"
            binary_dir.mkdir()
            fake_orca = binary_dir / "orca"
            fake_agy = binary_dir / "agy"
            fake_orca.write_text(FAKE_ORCA)
            fake_agy.write_text(FAKE_AGY)
            fake_orca.chmod(0o755)
            fake_agy.chmod(0o755)
            env = os.environ.copy()
            env.update({
                "PATH": str(binary_dir) + os.pathsep + env.get("PATH", ""),
                "ORCA_CLI_COMMAND": str(fake_orca),
                "ORCA_AGENT_SESSION_SPAWN_TOKEN": "synthetic-not-a-credential",
                "DUMMY_API_KEY": "synthetic-not-a-credential",
                "FAKE_BINDING": json.dumps({"taskId": "task_pricing", "id": "ctx_abc123",
                                            "runId": "run_test", "assigneeHandle": "term_fake"}),
            })
            master, slave = pty.openpty()

            def attach_terminal():
                os.setsid()
                fcntl.ioctl(slave, termios.TIOCSCTTY, 0)

            process = subprocess.Popen(
                [sys.executable, "-B", str(SCRIPTS / "evaluate_shard_acp.py"),
                 metadata["lanes"]["pricing"]["config"]],
                stdin=slave, stdout=slave, stderr=slave, env=env, preexec_fn=attach_terminal,
            )
            os.close(slave)
            try:
                readable, _, _ = select.select([master], [], [], 15)
                self.assertTrue(readable, "worker did not announce readiness")
                received = os.read(master, 8192)
                failure = root / "evaluation" / "pricing" / "output" / "failure.json"
                detail = failure.read_text() if failure.is_file() else "no failure record"
                self.assertIn(b"EVALUATION_READY", received, detail)
                ready_file = root / "evaluation" / "pricing" / "output" / "ready.json"
                self.assertTrue(readiness.verify(ready_file, "task_pricing", process.pid)["ready"])
                with self.assertRaisesRegex(ValueError, "identity"):
                    readiness.verify(ready_file, "task_wrong", process.pid)
                stale_file = ready_file.with_name("stale-ready.json")
                stale_data = json.loads(ready_file.read_text())
                stale_data["ready_epoch"] = 0
                stale_file.write_text(json.dumps(stale_data))
                with self.assertRaisesRegex(ValueError, "stale"):
                    readiness.verify(stale_file, "task_pricing", process.pid)
                with self.assertRaisesRegex(ValueError, "descendant"):
                    readiness.verify(ready_file, "task_pricing", 2147483647)
                os.write(master, b"task_pricing ctx_abc123 term_fake\n")
                self.assertEqual(process.wait(timeout=30), 0)
                with self.assertRaises(OSError):
                    readiness.verify(ready_file, "task_pricing", process.pid)
                output = root / "evaluation" / "pricing" / "output"
                route = json.loads((output / "route.json").read_text())
                receipt = json.loads((output / "receipt.txt").read_text())
                frames = [json.loads(line) for line in (output / "snapshot-read-audit.jsonl").read_text().splitlines()]
                frames = [frame for frame in frames if "rpc_frame_bytes" in frame]
                self.assertEqual(route["view_sha256"], metadata["lanes"]["pricing"]["view_sha256"])
                self.assertEqual(receipt["shard_id"], "pricing")
                self.assertEqual(receipt["dispatch_id"], "ctx_abc123")
                self.assertTrue(frames)
                self.assertTrue(all(frame["rpc_frame_bytes"] <= 7000 for frame in frames))
                self.assertEqual(json.loads((output / "delivery.json").read_text())["ok"], True)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
                os.close(master)
                for snapshot in (root / "evaluation").glob("*/snapshot"):
                    os.chmod(snapshot, 0o700)


if __name__ == "__main__":
    unittest.main()
