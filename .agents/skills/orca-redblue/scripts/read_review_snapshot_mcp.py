"""Expose only authorized frozen UTF-8 review artifacts through a local, read-only MCP process.

Inputs are the sealed directory, expected content identifier, an optional read-only shard
view, and line-oriented MCP calls.
The server has bounded read tools with a closed file allowlist. It does not run commands, follow
links, traverse directories, query network services, or consult model state. An optional
coordinator-only audit records file names, digests and offsets without content.
"""
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path

MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_RESPONSE_BYTES = 7000
MAX_BUNDLE_BYTES = 1024 * 1024
MAX_ID_JSON_BYTES = 128
WORST_CASE_ID = "x" * (MAX_ID_JSON_BYTES - 2)
MARKER_RESERVATION = "SNAPSHOT-PAGE-9999999999-OF-9999999999-0000000000"
KNOWN_RPC_METHODS = frozenset({
    "initialize", "ping", "tools/list", "tools/call", "resources/list",
    "resources/templates/list", "prompts/list", "logging/setLevel",
    "notifications/initialized", "roots/list", "server/discover",
})

NAME = re.compile(r"[0-9a-zA-Z][0-9a-zA-Z._-]{0,127}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode_frame(message):
    return (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")


def response_size(result):
    return len(encode_frame({"jsonrpc": "2.0", "id": WORST_CASE_ID, "result": result}))


def text_result(value):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}]}


def bundle_result(marker, chunk):
    return {"content": [{"type": "text", "text": f"{marker}\n{chunk}\n{marker}"}]}


def valid_request_id(request_id):
    if request_id is not None and type(request_id) not in (int, str):
        return False
    try:
        return len(json.dumps(request_id, ensure_ascii=False).encode("utf-8")) <= MAX_ID_JSON_BYTES
    except (UnicodeEncodeError, ValueError):
        return False


def bounded_frame(message):
    frame = encode_frame(message)
    if len(frame) <= MAX_RESPONSE_BYTES:
        return frame
    error = {
        "jsonrpc": "2.0",
        "id": message.get("id"),
        "error": {"code": -32000, "message": "Response exceeds the 7000-byte limit"},
    }
    frame = encode_frame(error)
    if len(frame) > MAX_RESPONSE_BYTES:
        error["id"] = None
        frame = encode_frame(error)
    return frame


def emit_frame(message, audit, method, request=None, snapshot=None):
    frame = bounded_frame(message)
    if audit is not None:
        decoded = json.loads(frame)
        error = decoded.get("error")
        unknown_method = isinstance(method, str) and method not in KNOWN_RPC_METHODS
        params = request.get("params", {}) if isinstance(request, dict) else {}
        params = params if isinstance(params, dict) else {}
        tool = params.get("name") if method == "tools/call" else None
        tool = tool if isinstance(tool, str) and tool in {
            "read_frozen_bundle", "read_frozen_text", "read_frozen_fragment"
        } else ("other" if tool is not None else None)
        arguments = params.get("arguments", {})
        arguments = arguments if isinstance(arguments, dict) else {}
        artifact = arguments.get("file")
        artifact_status = None
        if tool in {"read_frozen_text", "read_frozen_fragment"}:
            if artifact == "manifest.json":
                artifact_status = "manifest"
            elif isinstance(artifact, str) and snapshot is not None and artifact in snapshot.allowed_files:
                artifact_status = "allowed"
            else:
                artifact_status = "not_allowlisted" if isinstance(artifact, str) else "missing_or_invalid"
        with audit.open("a") as stream:
            stream.write(json.dumps({
                "rpc_frame_bytes": len(frame),
                "rpc_method": method if isinstance(method, str) and method in KNOWN_RPC_METHODS else
                              ("missing" if method is None else "other"),
                "rpc_unknown_method_sha256": sha(method.encode("utf-8", errors="surrogatepass"))
                                             if unknown_method else None,
                "rpc_error": error is not None,
                "rpc_error_code": error.get("code") if isinstance(error, dict) else None,
                "rpc_tool": tool,
                "rpc_artifact_status": artifact_status,
                "rpc_expected_fallback": (
                    method == "server/discover" and isinstance(error, dict) and error.get("code") == -32601
                ),
            }) + "\n")
    sys.stdout.buffer.write(frame)
    sys.stdout.buffer.flush()


class Snapshot:
    def __init__(self, root, expected, shard_view=False):
        self.directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        if os.fstat(self.directory).st_mode & 0o222:
            raise ValueError("Snapshot directory is writable")
        manifest = json.loads(self.open_file("manifest.json"))
        canonical = {name: manifest[name] for name in ("base", "files")}
        candidate = "sha256:" + sha(json.dumps(canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode())
        if candidate != expected or manifest["candidate_id"] != candidate:
            raise ValueError("Snapshot identity does not match")
        if any(not NAME.fullmatch(name) for name in manifest["files"]):
            raise ValueError("Snapshot has an unsupported artifact name")
        self.files = manifest["files"]
        self.manifest = manifest
        self.allowed_files = set(self.files)
        self.view_sha256 = None
        self.shard_id = None
        if shard_view:
            view_data = self.open_file(".review-view.json")
            view = json.loads(view_data)
            if not isinstance(view, dict):
                raise ValueError("Invalid shard view")
            allowed = view.get("allowed_files")
            shard_id = view.get("shard_id")
            if (view.get("candidate_id") != candidate or not isinstance(shard_id, str)
                    or not NAME.fullmatch(shard_id) or not isinstance(allowed, list)
                    or not allowed or any(type(name) is not str for name in allowed)
                    or len(allowed) != len(set(allowed)) or "sequence.json" not in allowed
                    or not set(allowed) <= self.files.keys()):
                raise ValueError("Invalid shard view")
            self.allowed_files = set(allowed)
            self.view_sha256 = sha(view_data)
            self.shard_id = shard_id

    def open_file(self, name):
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.directory)
        with os.fdopen(fd, "rb") as stream:
            metadata = os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_mode & 0o222 or metadata.st_size > MAX_FILE_BYTES:
                raise ValueError("Snapshot file is not a bounded read-only regular file")
            return stream.read(MAX_FILE_BYTES + 1)

    def text_file(self, name):
        if name == "manifest.json":
            return self.open_file(name)
        if type(name) is not str or name not in self.allowed_files or name.endswith(".png"):
            available = ", ".join(sorted({"manifest.json"} | {
                k for k in self.allowed_files if not k.endswith(".png")
            }))
            raise ValueError(f"Artifact is outside the text allowlist. Available files: {available}")
        content = self.open_file(name)
        if sha(content) != self.files[name]:
            raise ValueError("Frozen file has changed")
        return content

    def bundle(self, page):
        """Collect the cumulative patch, ledger, and selected exact source evidence."""
        sequence = json.loads(self.text_file("sequence.json"))
        if not isinstance(sequence, list) or len(sequence) != len(set(sequence)):
            raise ValueError("Invalid snapshot sequence")
        if not set(sequence) <= self.files.keys() or "sequence.json" in sequence:
            raise ValueError("Sequence escapes the snapshot allowlist")
        sequence = [name for name in sequence if name in self.allowed_files]
        if not sequence:
            raise ValueError("Shard view contains no bundle material")
        sections = []
        for name in sequence:
            data = self.text_file(name)
            text = data.decode("utf-8")
            sections.append({"name": name, "sha256": sha(data), "returned_count": len(text.splitlines()),
                             "selection": "full", "text": text})
        text = "\n\n".join(
            f"{row['name']} | SHA-256 {row['sha256']} | selection: {row['selection']}\n"+row["text"]
            for row in sections
        )
        if len(text.encode("utf-8")) > MAX_BUNDLE_BYTES:
            raise ValueError("Total bundle exceeds the transport limit")
        pages = []
        offset = 0
        while offset < len(text):
            low, high = 1, min(len(text) - offset, MAX_RESPONSE_BYTES)
            fit = 0
            while low <= high:
                middle = (low + high) // 2
                chunk = text[offset:offset + middle]
                if response_size(bundle_result(MARKER_RESERVATION, chunk)) <= MAX_RESPONSE_BYTES:
                    fit = middle
                    low = middle + 1
                else:
                    high = middle - 1
            if not fit:
                raise ValueError("Bundle content exceeds the response limit")
            part = text[offset:offset + fit]
            if offset + fit < len(text):
                end = part.rfind("\n")
                if end >= len(part) // 2:
                    part = part[:end + 1]
            pages.append(part)
            offset += len(part)
        if type(page) is not int or not 1 <= page <= len(pages):
            raise ValueError("Page outside the sealed bundle")
        chunk=pages[page-1]
        mark=f"SNAPSHOT-PAGE-{page}-OF-{len(pages)}-{sha(chunk.encode())[:10]}"
        result = bundle_result(mark, chunk)
        return result, sections, {"page":page,"pages":len(pages),"marker":mark,"bytes":len(chunk.encode())}

    def read(self, args):
        name = args.get("file")
        line = args.get("start_line", 1)
        count = args.get("max_lines", 120)
        if type(line) is not int or type(count) is not int or not 1 <= line or count < 1:
            raise ValueError("Invalid line range")
        count = min(count, 240)
        data = self.text_file(name)
        file_sha = sha(data)
        lines = data.decode("utf-8").splitlines()
        out = []
        for value in lines[line - 1:line - 1 + count]:
            numbered = f"{line + len(out)}: {value}"
            candidate_lines = out + [numbered]
            following = line + len(candidate_lines)
            candidate_result = {
                "name": name,
                "sha256": file_sha,
                "lines": candidate_lines,
                "line_count": len(lines),
                "next_line": following if following <= len(lines) else None,
            }
            if response_size(text_result(candidate_result)) > MAX_RESPONSE_BYTES:
                if not out:
                    raise ValueError("Requested line exceeds the read limit; use read_frozen_fragment")
                break
            out = candidate_lines
        following = line + len(out)
        result = {
            "name": name,
            "sha256": file_sha,
            "lines": out,
            "line_count": len(lines),
            "next_line": following if following <= len(lines) else None,
        }
        if response_size(text_result(result)) > MAX_RESPONSE_BYTES:
            raise ValueError("Requested line exceeds the read limit; use read_frozen_fragment")
        return result

    def read_fragment(self, args):
        name = args.get("file")
        offset = args.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise ValueError("Invalid character offset")
        data = self.text_file(name)
        text = data.decode("utf-8")
        if offset > len(text):
            raise ValueError("Character offset is outside the file")
        digest = sha(data)
        low, high = 0, min(len(text) - offset, MAX_RESPONSE_BYTES)
        fit = -1
        while low <= high:
            middle = (low + high) // 2
            end = offset + middle
            candidate = {
                "name": name, "sha256": digest, "offset": offset,
                "text": text[offset:end], "character_count": len(text),
                "next_offset": end if end < len(text) else None,
            }
            if response_size(text_result(candidate)) <= MAX_RESPONSE_BYTES:
                fit = middle
                low = middle + 1
            else:
                high = middle - 1
        if fit < 0 or (fit == 0 and offset < len(text)):
            raise ValueError("File fragment exceeds the response limit")
        end = offset + fit
        return {
            "name": name, "sha256": digest, "offset": offset,
            "text": text[offset:end], "character_count": len(text),
            "next_offset": end if end < len(text) else None,
        }


TOOL = {
    "name": "read_frozen_text",
    "description": "Read manifest.json or a numbered UTF-8 line range from an authorized frozen candidate artifact. Use the exact filename shown by the bundle or allowlist.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "file": {"type": "string", "description": "Exact authorized filename; use manifest.json for the snapshot manifest."},
            "start_line": {"type": "integer", "minimum": 1},
            "max_lines": {"type": "integer", "minimum": 1, "description": "Positive count requested; the reader clamps to 240 and returns next_line."},
        },
        "required": ["file"],
        "additionalProperties": False,
    },
}


BUNDLE_TOOL = {
    "name": "read_frozen_bundle",
    "description": "Read one bounded page of the frozen cumulative patch, ledger, headers and verification evidence.",
    "inputSchema": {"type":"object","properties":{"page":{"type":"integer","minimum":1}},
                    "required":["page"],"additionalProperties":False},
}

FRAGMENT_TOOL = {
    "name": "read_frozen_fragment",
    "description": "Read an exact UTF-8 file in bounded character-offset fragments, including long lines.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "file": {"type": "string"},
            "offset": {"type": "integer", "minimum": 0},
        },
        "required": ["file"],
        "additionalProperties": False,
    },
}


class MethodNotFound(ValueError):
    pass


def rpc(snapshot, request, audit=None):
    method = request.get("method")
    if method == "initialize":
        return {
            "protocolVersion": request.get("params", {}).get("protocolVersion", "2024-11-05"),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "review-snapshot", "version": "1"},
        }
    if method == "ping":
        return {}
    if method == "resources/list":
        return {"resources": []}
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "prompts/list":
        return {"prompts": []}
    if method == "notifications/initialized":
        return {}
    if method == "tools/list":
        return {"tools": [BUNDLE_TOOL, TOOL, FRAGMENT_TOOL]}
    if method == "tools/call":
        params = request["params"]
        budget_path = audit.with_name("lookup-budget.json") if audit is not None else None
        if budget_path is not None and budget_path.is_file():
            budget = json.loads(budget_path.read_text())
            if budget["remaining"] != 1 or params["name"] != budget["tool"]:
                raise ValueError("This turn's bounded lookup has already been used or is unavailable")
            if budget["tool"] == "read_frozen_bundle" and params["arguments"]["page"] != budget["page"]:
                raise ValueError("This turn is bound to one snapshot page")
            budget["remaining"] = 0
            budget_path.write_text(json.dumps(budget) + "\n")
            if budget["tool"] == "read_frozen_text":
                arguments = dict(params["arguments"])
                requested = arguments.get("max_lines", 30)
                if type(requested) is not int or requested < 1:
                    raise ValueError("Invalid targeted line range")
                arguments["max_lines"] = min(requested, 30)
                params = {**params, "arguments": arguments}
        if params["name"] == BUNDLE_TOOL["name"]:
            page = params["arguments"]["page"]
            result, sections, progress = snapshot.bundle(page)
            if audit is not None:
                with audit.open("a") as stream:
                    stream.write(json.dumps({"bundle_page":progress})+"\n")
                    if page == progress["pages"]:
                        for row in sections:
                            fields=("name", "sha256", "returned_count", "selection")
                            stream.write(json.dumps({k:row[k] for k in fields})+"\n")
            return result
        if params["name"] == TOOL["name"]:
            data = snapshot.read(params["arguments"])
            if audit is not None:
                with audit.open("a") as stream:
                    record = {name: data[name] for name in ("name", "sha256", "line_count", "next_line")}
                    record["requested_start_line"] = params["arguments"].get("start_line", 1)
                    record["returned_count"] = len(data["lines"])
                    stream.write(json.dumps(record) + "\n")
            return text_result(data)
        if params["name"] == FRAGMENT_TOOL["name"]:
            data = snapshot.read_fragment(params["arguments"])
            if audit is not None:
                with audit.open("a") as stream:
                    record = {name: data[name] for name in ("name", "sha256", "offset", "next_offset")}
                    record["returned_char_count"] = len(data["text"])
                    stream.write(json.dumps(record) + "\n")
            return text_result(data)
        raise ValueError("Unsupported operation")
    raise MethodNotFound("Unsupported method")


def main():
    if len(sys.argv) not in (3, 4, 5) or (len(sys.argv) == 5 and sys.argv[4] != "--shard-view"):
        raise SystemExit("Expected snapshot, candidate, optional audit, and optional --shard-view")
    snapshot = Snapshot(Path(sys.argv[1]), sys.argv[2], shard_view=len(sys.argv) == 5)
    audit = Path(sys.argv[3]) if len(sys.argv) >= 4 else None
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict) or "id" not in request:
            continue
        if not valid_request_id(request["id"]):
            emit_frame({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32600, "message": "Invalid request id"},
            }, audit, request.get("method"), request, snapshot)
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        try:
            response["result"] = rpc(snapshot, request, audit)
        except MethodNotFound:
            response["error"] = {"code": -32601, "message": "Method not found"}
        except (OSError, ValueError, KeyError, TypeError) as err:
            err_msg = str(err) if isinstance(err, ValueError) else ""
            if (err_msg.startswith("Artifact is outside the text allowlist.") or
                    err_msg == "Requested line exceeds the read limit; use read_frozen_fragment"):
                response["error"] = {"code": -32602, "message": err_msg}
            else:
                response["error"] = {"code": -32602, "message": "Requested operation is not available in the sealed snapshot"}
        emit_frame(response, audit, request.get("method"), request, snapshot)


if __name__ == "__main__":
    main()
