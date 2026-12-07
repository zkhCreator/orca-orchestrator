"""Probe official ACP and MCP initialization without submitting a model prompt.

Inputs/Outputs: A synthetic frozen snapshot and unused output directory produce
only bounded MCP frame metadata. Boundaries: Does not read credentials, switch
accounts, dispatch workers, or request a model-generated review.
"""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import sys
from eval_environment import agent_environment


async def call(process, number, method, params):
    process.stdin.write((json.dumps({"jsonrpc": "2.0", "id": number, "method": method,
                                    "params": params}) + "\n").encode())
    await process.stdin.drain()
    while True:
        line = await asyncio.wait_for(process.stdout.readline(), timeout=30)
        if not line:
            raise RuntimeError("ACP exited during handshake")
        message = json.loads(line)
        if "method" not in message and message.get("id") == number:
            if "error" in message:
                raise RuntimeError("ACP rejected handshake")
            return message["result"]
        if "method" in message and "id" in message:
            process.stdin.write((json.dumps({"jsonrpc": "2.0", "id": message["id"],
                                            "error": {"code": -32601, "message": "Unavailable"}}) + "\n").encode())
            await process.stdin.drain()


async def probe(snapshot, candidate, output):
    output.mkdir(parents=True, exist_ok=False)
    profile = output / "antigravity-cli"
    profile.mkdir(mode=0o700)
    settings = {
        "allowNonWorkspaceAccess": False, "agentMode": "plan", "toolPermission": "request-review",
        "useG1Credits": False, "trustedWorkspaces": [str(snapshot)],
        "permissions": {"deny": ["read_file(*)", "write_file(*)", "command(*)", "read_url(*)", "execute_url(*)"]},
    }
    (profile / "settings.json").write_text(json.dumps(settings))
    audit = output / "mcp-audit.jsonl"
    server = Path(__file__).with_name("read_review_snapshot_mcp.py")
    args = [shutil.which("agy"), "acp", "--process-per-session", "--include-default-customizations=false",
            "--sandbox", "--disable-telemetry", "--gemini-dir", str(output.relative_to(Path.home())),
            "--app-data-dir", profile.name, "--log-file", "/dev/null", "--cli_log_file", "/dev/null"]
    if not args[0]:
        raise RuntimeError("Official agy CLI is unavailable")
    process = await asyncio.create_subprocess_exec(
        *args, cwd=snapshot, env=agent_environment(), stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=16 * 1024 * 1024,
    )
    try:
        initial = await call(process, 1, "initialize", {
            "protocolVersion": 1, "clientInfo": {"name": "orca-mcp-handshake-probe", "version": "1"},
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
        })
        if initial.get("agentInfo", {}).get("name") != "Antigravity ACP Server":
            raise RuntimeError("Unexpected ACP provider")
        await call(process, 2, "session/new", {
            "cwd": str(snapshot),
            "mcpServers": [{"name": "review_snapshot", "command": sys.executable,
                            "args": ["-B", str(server), str(snapshot), candidate, str(audit)], "env": []}],
        })
        await asyncio.sleep(2)
    finally:
        process.stdin.close()
        try:
            await asyncio.wait_for(process.wait(), 5)
        except asyncio.TimeoutError:
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
    entries = [json.loads(line) for line in audit.read_text().splitlines()] if audit.is_file() else []
    frames = [entry for entry in entries if "rpc_frame_bytes" in entry]
    return {"provider": initial["agentInfo"]["name"], "model_prompts": 0, "frames": frames}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--candidate-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = asyncio.run(probe(args.snapshot.resolve(strict=True), args.candidate_id, args.output.resolve()))
    except (OSError, ValueError, RuntimeError, asyncio.TimeoutError):
        print(json.dumps({"ok": False, "reason": "ACP or MCP handshake failed"}))
        return 1
    print(json.dumps({"ok": True, **report}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
