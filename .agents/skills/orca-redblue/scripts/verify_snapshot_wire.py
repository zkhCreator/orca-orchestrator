"""Verify a frozen snapshot through the actual local MCP stdio boundary.

Inputs/Outputs: A sealed snapshot, candidate ID, and optional text filenames
produce byte-count and reconstruction evidence. Boundaries: Read-only inputs,
no model calls, no credentials, and no source contents in output.
"""
import argparse
import json
from pathlib import Path
import select
import subprocess
import sys
import tempfile

from read_review_snapshot_mcp import MAX_RESPONSE_BYTES, Snapshot


def verify(snapshot_path, candidate_id, filenames):
    snapshot = Snapshot(snapshot_path, candidate_id)
    frames = []
    request_id = "x" * 126
    with tempfile.TemporaryDirectory() as temporary:
        audit = Path(temporary) / "audit.jsonl"
        server = Path(__file__).with_name("read_review_snapshot_mcp.py")
        process = subprocess.Popen(
            [sys.executable, "-B", str(server), str(snapshot_path), candidate_id, str(audit)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )

        def call(method, params):
            message = {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}
            process.stdin.write((json.dumps(message) + "\n").encode())
            process.stdin.flush()
            readable, _, _ = select.select([process.stdout], [], [], 10)
            if not readable:
                raise RuntimeError("MCP response timed out")
            frame = process.stdout.readline()
            if not frame or len(frame) > MAX_RESPONSE_BYTES:
                raise RuntimeError("MCP returned a missing or oversized frame")
            frames.append(len(frame))
            response = json.loads(frame)
            if response.get("id") != request_id:
                raise RuntimeError("MCP response ID mismatch")
            return response

        try:
            if "result" not in call("initialize", {}):
                raise RuntimeError("MCP initialization failed")
            if "result" not in call("tools/list", {}):
                raise RuntimeError("MCP tool discovery failed")
            _, sections, progress = snapshot.bundle(1)
            expected_bundle = "\n\n".join(
                f"{row['name']} | SHA-256 {row['sha256']} | selection: {row['selection']}\n{row['text']}"
                for row in sections
            )
            pieces = []
            for page in range(1, progress["pages"] + 1):
                _, _, expected = snapshot.bundle(page)
                response = call("tools/call", {"name": "read_frozen_bundle", "arguments": {"page": page}})
                if "result" not in response:
                    raise RuntimeError("Bundle read failed")
                text = response["result"]["content"][0]["text"]
                marker = expected["marker"]
                if not text.startswith(marker + "\n") or not text.endswith("\n" + marker):
                    raise RuntimeError("Bundle marker mismatch")
                pieces.append(text[len(marker) + 1:-len(marker) - 1])
            if "".join(pieces) != expected_bundle:
                raise RuntimeError("Bundle reconstruction mismatch")
            text_chunks = 0
            fragment_chunks = 0
            for name in filenames:
                source = snapshot.text_file(name).decode("utf-8")
                expected_lines = source.splitlines()
                recovered = []
                start = 1
                fallback = False
                while start is not None:
                    response = call("tools/call", {"name": "read_frozen_text",
                                                  "arguments": {"file": name, "start_line": start, "max_lines": 240}})
                    if "error" in response:
                        if "read_frozen_fragment" not in response["error"].get("message", ""):
                            raise RuntimeError("Text read failed")
                        fallback = True
                        break
                    data = json.loads(response["result"]["content"][0]["text"])
                    for index, value in enumerate(data["lines"], start):
                        prefix = f"{index}: "
                        if not value.startswith(prefix):
                            raise RuntimeError("Numbered text mismatch")
                        recovered.append(value[len(prefix):])
                    start = data["next_line"]
                    text_chunks += 1
                if fallback:
                    offset = 0
                    parts = []
                    while offset is not None:
                        response = call("tools/call", {"name": "read_frozen_fragment",
                                                      "arguments": {"file": name, "offset": offset}})
                        if "result" not in response:
                            raise RuntimeError("Fragment read failed")
                        data = json.loads(response["result"]["content"][0]["text"])
                        parts.append(data["text"])
                        offset = data["next_offset"]
                        fragment_chunks += 1
                    if "".join(parts) != source:
                        raise RuntimeError("Fragment reconstruction mismatch")
                elif recovered != expected_lines:
                    raise RuntimeError("Text reconstruction mismatch")
        finally:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            process.stdout.close()
        if process.returncode:
            raise RuntimeError("MCP server exited unsuccessfully")
        records = [json.loads(line) for line in audit.read_text().splitlines()]
        logged = [record["rpc_frame_bytes"] for record in records if "rpc_frame_bytes" in record]
        if logged != frames:
            raise RuntimeError("MCP audit did not match the actual wire frames")
    return {"candidate_id": candidate_id, "bundle_pages": progress["pages"],
            "files_verified": len(filenames), "text_chunks": text_chunks,
            "fragment_chunks": fragment_chunks, "frames": len(frames),
            "max_frame_bytes": max(frames), "oversized_frames": sum(size > MAX_RESPONSE_BYTES for size in frames),
            "bundle_reconstructed": True, "files_reconstructed": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--file", action="append", default=[])
    args = parser.parse_args()
    try:
        report = verify(args.snapshot.resolve(strict=True), args.candidate_id, args.file)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({"ok": False, "error_type": type(error).__name__}))
        return 1
    print(json.dumps({"ok": True, **report}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
