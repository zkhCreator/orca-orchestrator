"""Verify sealed snapshot MCP responses against the complete serialized frame limit.

Inputs/Outputs: Synthetic frozen snapshots and JSON-RPC requests exercise paging,
numbered reads, request IDs, and errors through both direct calls and stdio.
Boundaries: Uses temporary non-sensitive fixtures and does not invoke an agent.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import read_review_snapshot_mcp as mcp
import verify_snapshot_wire


class SnapshotMCPTests(unittest.TestCase):
    def make_snapshot(self, content, extra=None, shard_files=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name) / "snapshot"
        directory.mkdir()
        extra = extra or {}
        sequence = ["source.txt", *sorted(extra)]
        files = {
            "sequence.json": json.dumps(sequence).encode("utf-8"),
            "source.txt": content.encode("utf-8"),
            **{name: text.encode("utf-8") for name, text in extra.items()},
        }
        digests = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        canonical = {"base": "synthetic-base", "files": digests}
        candidate = "sha256:" + hashlib.sha256(
            json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        ).hexdigest()
        for name, data in files.items():
            path = directory / name
            path.write_bytes(data)
            path.chmod(0o444)
        manifest = directory / "manifest.json"
        manifest.write_text(json.dumps({**canonical, "candidate_id": candidate}), encoding="utf-8")
        manifest.chmod(0o444)
        if shard_files is not None:
            view = directory / ".review-view.json"
            view.write_text(json.dumps({
                "candidate_id": candidate, "shard_id": "shard-one",
                "allowed_files": shard_files,
            }), encoding="utf-8")
            view.chmod(0o444)
        directory.chmod(0o555)
        self.addCleanup(os.chmod, directory, 0o700)
        return directory, candidate

    def assert_frame_fits(self, result, request_id):
        frame = mcp.encode_frame({"jsonrpc": "2.0", "id": request_id, "result": result})
        self.assertLessEqual(len(frame), mcp.MAX_RESPONSE_BYTES)
        self.assertEqual(json.loads(frame)["result"], result)

    def test_bundle_accounts_for_json_escaping_and_preserves_text(self):
        content = ('中文🚀 "\\\\ tab\t and newline\n' * 1800) + "尾"
        directory, candidate = self.make_snapshot(content)
        snapshot = mcp.Snapshot(directory, candidate)
        first, sections, metadata = snapshot.bundle(1)
        expected = "\n\n".join(
            f"{row['name']} | SHA-256 {row['sha256']} | selection: {row['selection']}\n{row['text']}"
            for row in sections
        )
        recovered = []
        for page in range(1, metadata["pages"] + 1):
            result, _, progress = snapshot.bundle(page)
            self.assert_frame_fits(result, 1)
            self.assert_frame_fits(result, '"' * 63)
            marker = progress["marker"]
            payload = result["content"][0]["text"]
            self.assertTrue(payload.startswith(marker + "\n"))
            self.assertTrue(payload.endswith("\n" + marker))
            chunk = payload[len(marker) + 1:-len(marker) - 1]
            self.assertTrue(marker.endswith(hashlib.sha256(chunk.encode()).hexdigest()[:10]))
            recovered.append(chunk)
        self.assertEqual("".join(recovered), expected)
        self.assertGreater(metadata["pages"], 1)
        self.assertEqual(first, snapshot.bundle(1)[0])

    def test_text_pagination_accounts_for_double_json_encoding(self):
        lines = [f'{index}: 中文🚀 "\\\\"\t' * 18 for index in range(300)]
        directory, candidate = self.make_snapshot("\n".join(lines))
        snapshot = mcp.Snapshot(directory, candidate)
        start_line = 1
        recovered = []
        chunks = 0
        while start_line is not None:
            data = snapshot.read({"file": "source.txt", "start_line": start_line, "max_lines": 240})
            self.assert_frame_fits(mcp.text_result(data), '"' * 63)
            recovered.extend(value.split(": ", 1)[1] for value in data["lines"])
            start_line = data["next_line"]
            chunks += 1
            self.assertLess(chunks, len(lines))
        self.assertEqual(recovered, lines)
        self.assertGreater(chunks, 1)

    def test_stdio_caps_frames_and_rejects_unrepresentable_requests(self):
        directory, candidate = self.make_snapshot("中文\n" * 4000)
        requests = [
            {"jsonrpc": "2.0", "id": '"' * 63, "method": "tools/call",
             "params": {"name": "read_frozen_bundle", "arguments": {"page": 1}}},
            {"jsonrpc": "2.0", "id": "x" * 127, "method": "ping"},
            {"jsonrpc": "2.0", "id": True, "method": "ping"},
        ]
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate],
            input="".join(json.dumps(request, ensure_ascii=False) + "\n" for request in requests).encode(),
            capture_output=True,
            check=True,
        )
        frames = process.stdout.splitlines(keepends=True)
        self.assertEqual(len(frames), len(requests))
        self.assertTrue(all(len(frame) <= mcp.MAX_RESPONSE_BYTES for frame in frames))
        self.assertIn("result", json.loads(frames[0]))
        for frame in frames[1:]:
            response = json.loads(frame)
            self.assertIsNone(response["id"])
            self.assertEqual(response["error"]["code"], -32600)

    def test_long_line_fails_explicitly_instead_of_truncating(self):
        directory, candidate = self.make_snapshot('中"\\\\' * 5000)
        snapshot = mcp.Snapshot(directory, candidate)
        with self.assertRaisesRegex(ValueError, "read_frozen_fragment"):
            snapshot.read({"file": "source.txt", "start_line": 1})

    def test_long_line_fragments_reassemble_exactly_with_bounded_frames(self):
        content = '中🚀"\\\\\t' * 5000
        directory, candidate = self.make_snapshot(content)
        snapshot = mcp.Snapshot(directory, candidate)
        offset = 0
        fragments = []
        while offset is not None:
            data = snapshot.read_fragment({"file": "source.txt", "offset": offset})
            self.assert_frame_fits(mcp.text_result(data), '"' * 63)
            fragments.append(data["text"])
            next_offset = data["next_offset"]
            if next_offset is not None:
                self.assertGreater(next_offset, offset)
            offset = next_offset
        self.assertGreater(len(fragments), 1)
        self.assertEqual("".join(fragments), content)
        with self.assertRaisesRegex(ValueError, "outside the file"):
            snapshot.read_fragment({"file": "source.txt", "offset": len(content) + 1})

    def test_wire_verifier_reconstructs_long_lines_after_explicit_fallback(self):
        content = "normal line\n" + '中🚀"\\\\\t' * 5000 + "\nend\n"
        directory, candidate = self.make_snapshot(content)
        report = verify_snapshot_wire.verify(directory, candidate, ["source.txt"])
        self.assertTrue(report["bundle_reconstructed"])
        self.assertTrue(report["files_reconstructed"])
        self.assertGreater(report["fragment_chunks"], 1)
        self.assertLessEqual(report["max_frame_bytes"], mcp.MAX_RESPONSE_BYTES)
        self.assertEqual(report["oversized_frames"], 0)

    def test_stdio_fragment_tool_preserves_long_lines_at_the_wire_boundary(self):
        content = '🌐"\\\\\t' * 2500
        directory, candidate = self.make_snapshot(content)
        offset = 0
        fragments = []
        while offset is not None:
            request = {
                "jsonrpc": "2.0", "id": '"' * 63, "method": "tools/call",
                "params": {"name": "read_frozen_fragment",
                           "arguments": {"file": "source.txt", "offset": offset}},
            }
            process = subprocess.run(
                [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
                 str(directory), candidate],
                input=(json.dumps(request, ensure_ascii=False) + "\n").encode(),
                capture_output=True, check=True, timeout=5,
            )
            self.assertLessEqual(len(process.stdout), mcp.MAX_RESPONSE_BYTES)
            response = json.loads(process.stdout)
            data = json.loads(response["result"]["content"][0]["text"])
            fragments.append(data["text"])
            offset = data["next_offset"]
        self.assertGreater(len(fragments), 1)
        self.assertEqual("".join(fragments), content)

    def test_final_frame_guard_caps_unexpected_large_results(self):
        result = {"content": [{"type": "text", "text": "x" * 10000}]}
        frame = mcp.bounded_frame({"jsonrpc": "2.0", "id": 9, "result": result})
        self.assertLessEqual(len(frame), mcp.MAX_RESPONSE_BYTES)
        response = json.loads(frame)
        self.assertEqual(response["id"], 9)
        self.assertEqual(response["error"]["code"], -32000)
        self.assertNotIn("result", response)

    def test_audit_records_actual_wire_sizes_without_response_content(self):
        directory, candidate = self.make_snapshot('中"\\\\' * 2000)
        audit = directory.parent / "audit.jsonl"
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "read_frozen_bundle", "arguments": {"page": 1}}},
        ]
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate, str(audit)],
            input="".join(json.dumps(request) + "\n" for request in requests).encode(),
            capture_output=True, check=True, timeout=5,
        )
        frames = process.stdout.splitlines(keepends=True)
        entries = [json.loads(line) for line in audit.read_text().splitlines()]
        wire_entries = [entry for entry in entries if "rpc_frame_bytes" in entry]
        self.assertEqual([entry["rpc_frame_bytes"] for entry in wire_entries],
                         [len(frame) for frame in frames])
        self.assertTrue(all(entry["rpc_frame_bytes"] <= 7000 for entry in wire_entries))
        self.assertNotIn('中', audit.read_text())

    def test_manifest_exact_filename_is_discoverable_and_error_audit_is_sanitized(self):
        directory, candidate = self.make_snapshot("synthetic content")
        audit = directory.parent / "manifest-audit.jsonl"
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
             "params": {"name": "read_frozen_text", "arguments": {"file": "synthetic-unknown"}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "read_frozen_text", "arguments": {"file": "manifest.json"}}},
        ]
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate, str(audit)],
            input="".join(json.dumps(request) + "\n" for request in requests).encode(),
            capture_output=True, check=True, timeout=5,
        )
        frames = process.stdout.splitlines(keepends=True)
        self.assertTrue(all(len(frame) <= mcp.MAX_RESPONSE_BYTES for frame in frames))
        tools = json.loads(frames[0])["result"]["tools"]
        text_tool = next(tool for tool in tools if tool["name"] == "read_frozen_text")
        self.assertIn("manifest.json", text_tool["description"])
        self.assertIn("manifest.json", json.loads(frames[1])["error"]["message"])
        self.assertEqual(json.loads(json.loads(frames[2])["result"]["content"][0]["text"])["name"], "manifest.json")
        records = [json.loads(line) for line in audit.read_text().splitlines() if '"rpc_frame_bytes"' in line]
        self.assertEqual(records[1]["rpc_tool"], "read_frozen_text")
        self.assertEqual(records[1]["rpc_artifact_status"], "not_allowlisted")
        self.assertEqual(records[2]["rpc_artifact_status"], "manifest")
        self.assertNotIn("synthetic-unknown", audit.read_text())

    def test_optional_mcp_lists_are_empty_and_unknown_methods_are_sanitized(self):
        directory, candidate = self.make_snapshot("synthetic")
        audit = directory.parent / "optional-audit.jsonl"
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 2, "method": "resources/templates/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "prompts/list"},
            {"jsonrpc": "2.0", "id": 4, "method": {"private": "synthetic-value"}},
        ]
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate, str(audit)],
            input="".join(json.dumps(request) + "\n" for request in requests).encode(),
            capture_output=True, check=True, timeout=5,
        )
        frames = [json.loads(line) for line in process.stdout.splitlines()]
        self.assertEqual(frames[0]["result"], {"resources": []})
        self.assertEqual(frames[1]["result"], {"resourceTemplates": []})
        self.assertEqual(frames[2]["result"], {"prompts": []})
        self.assertEqual(frames[3]["error"]["code"], -32601)
        records = [json.loads(line) for line in audit.read_text().splitlines()]
        self.assertEqual(records[-1]["rpc_method"], "other")
        self.assertNotIn("synthetic-value", audit.read_text())

    def test_discover_requests_receive_standard_legacy_fallback(self):
        directory, candidate = self.make_snapshot("synthetic")
        audit = directory.parent / "discover-audit.jsonl"
        requests = [
            {"jsonrpc": "2.0", "id": 0, "method": "server/discover", "params": {}},
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ]
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate, str(audit)],
            input="".join(json.dumps(request) + "\n" for request in requests).encode(),
            capture_output=True, check=True, timeout=5,
        )
        frames = process.stdout.splitlines(keepends=True)
        self.assertTrue(all(len(frame) <= 7000 for frame in frames))
        self.assertEqual(json.loads(frames[0])["error"]["code"], -32601)
        self.assertIn("protocolVersion", json.loads(frames[1])["result"])
        self.assertIn("tools", json.loads(frames[2])["result"])
        records = [json.loads(line) for line in audit.read_text().splitlines()]
        self.assertEqual(records[0]["rpc_method"], "server/discover")
        self.assertTrue(records[0]["rpc_expected_fallback"])
        self.assertFalse(records[1]["rpc_error"])
        self.assertFalse(records[2]["rpc_error"])

    def test_shard_view_keeps_candidate_identity_and_denies_other_material(self):
        directory, candidate = self.make_snapshot(
            "allowed content", extra={"other.txt": "unrelated private fixture"},
            shard_files=["sequence.json", "source.txt"],
        )
        snapshot = mcp.Snapshot(directory, candidate, shard_view=True)
        self.assertEqual(snapshot.manifest["candidate_id"], candidate)
        self.assertEqual(len(snapshot.view_sha256), 64)
        with self.assertRaisesRegex(ValueError, "outside the text allowlist"):
            snapshot.text_file("other.txt")
        result, sections, _ = snapshot.bundle(1)
        self.assertEqual([section["name"] for section in sections], ["source.txt"])
        self.assertNotIn("unrelated private fixture", result["content"][0]["text"])
        self.assert_frame_fits(result, '"' * 63)

    def test_stdio_shard_view_enforces_the_allowlist(self):
        directory, candidate = self.make_snapshot(
            "allowed content", extra={"other.txt": "hidden synthetic content"},
            shard_files=["sequence.json", "source.txt"],
        )
        audit = directory.parent / "shard-audit.jsonl"
        request = {
            "jsonrpc": "2.0", "id": 5, "method": "tools/call",
            "params": {"name": "read_frozen_text", "arguments": {"file": "other.txt"}},
        }
        process = subprocess.run(
            [sys.executable, "-B", str(SCRIPTS / "read_review_snapshot_mcp.py"),
             str(directory), candidate, str(audit), "--shard-view"],
            input=(json.dumps(request) + "\n").encode(), capture_output=True, check=True, timeout=5,
        )
        self.assertLessEqual(len(process.stdout), mcp.MAX_RESPONSE_BYTES)
        response = json.loads(process.stdout)
        self.assertEqual(response["error"]["code"], -32602)
        self.assertNotIn("hidden synthetic content", process.stdout.decode())


if __name__ == "__main__":
    unittest.main()
