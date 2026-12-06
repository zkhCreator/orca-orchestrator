# AGY ACP Transport and Snapshot Delivery

Self-managed or programmatic Antigravity (`agy acp`) review sessions must keep the ACP JSON-RPC transport direct, bounded, and verifiable end to end. Interposing shell pipelines or named FIFOs, sending oversized unpaginated MCP outputs, running mismatched pre-dispatch canaries, or dropping protocol frame metadata causes silent truncations and unrecoverable turn-completion timeouts.

## Direct Stdio Subprocess Attachment

- Always spawn `agy acp` directly as a child subprocess from the driver script using direct stdio pipes (`stdin=PIPE`, `stdout=PIPE`, `stderr=DEVNULL` or a separate non-JSON-RPC log file).
- **Never** interpose shell pipelines (`driver | agy acp > fifo`), named FIFOs (`mkfifo`), or PTY wrappers on `agy acp`'s JSON-RPC `stdin` or `stdout` stream.
- When running under Orca terminal supervision (`orca terminal create` followed by `orca orchestration worker-start --terminal <handle>`), run the driver script itself as the foreground command inside the Orca pane and have that driver spawn `agy acp` directly. Keep launcher-to-driver readiness and binding handshakes on separate out-of-band control channels, completely detached from the ACP JSON-RPC stream.
- Set an explicit stream line-buffer limit of at least `16 MiB` (overriding defaults such as Python `asyncio.StreamReader`'s 64 KiB cap) so multi-kilobyte `session/new` or `tool_call_update` JSON-RPC frames never fail or stall framing.
- Preserve isolated launch flags (`--process-per-session`, `--include-default-customizations=false`, `--sandbox`, `--disable-telemetry`, verified-empty per-role `--gemini-dir` and `--app-data-dir`, and disabled client `fs`/`terminal` capabilities). Clean up child `agy acp` processes in `finally` blocks by closing `stdin`, awaiting exit, terminating, and killing if needed.

## Strict ACP JSON-RPC Framing and Turn Completion

- Parse each JSON-RPC line by distinguishing notifications (`session/update` with no `id`), server-initiated requests (both `"method"` and `"id"` present, such as `session/request_permission` carrying string IDs), and client request responses (`"method" not in msg` with an exact type-and-value match such as `type(msg.get("id")) is int and msg["id"] == rid`).
- Handle `session/request_permission` explicitly: select `allow_once` strictly for allowlisted read-only snapshot MCP tool names, and select `reject_once`/`reject_always` (or `cancelled`) for every other tool or path. Respond with JSON-RPC error `-32601` to unsupported client-side methods.
- A `session/prompt` turn completes **only** upon receiving the matching JSON-RPC response carrying `result.stopReason == "end_turn"` (or an explicit JSON-RPC error). Never advance multi-turn paging or treat an interrupted turn as complete solely from `agent_message_chunk` text or post-timeout transcript scraping; missing completion replies are transport failures that must be diagnosed and fixed before proceeding.

## Bounded Paged Snapshot Delivery

- Official `agy` sessions can silently truncate large single MCP tool responses without raising an error.
- For read-only snapshot MCP delivery of candidates `> 64 KB` or multi-file bundles, keep bundle pages strictly bounded (`<= 7–8 KB` per page) and targeted line-range reads bounded (`<= 16 KB`).
- Deliver pages sequentially — **one page per `session/prompt` turn, with no parallel tool calls** — wrapped in deterministic content-hashed markers (for example, `SNAPSHOT-PAGE-<i>-OF-<N>-<sha256-prefix>`).
- Before advancing to the next page or accepting a final verdict, verify **both**:
  1. Formal JSON-RPC completion (`stopReason == "end_turn"`) with the exact page marker acknowledgment in the turn reply.
  2. The coordinator-side read-audit log (`snapshot-read-audit.jsonl`) recording the exact ordered page sequence and digests.

## Sanitized ACP Frame-Metadata Tracing

- Emit a per-dispatch sanitized JSONL trace (for example, `acp-frame-metadata.jsonl`) in local coordinator evidence (invisible to blind reviewers) capturing only non-content protocol metadata: `phase`, `direction`, `request_id`, `bytes`, `id_matches`, `id_type`, `method`, `update` (`sessionUpdate`), `stop` (`stopReason`), and `event` (`reply_timeout`, `invalid_json`).
- Never record raw prompts, candidate source code, tool output bodies, account IDs, or credentials in frame traces.
- Report transport and timeout failures with the active `phase` and `request_id` (for example, `ACP reply timed out in page-1 (request_id=5)`) rather than a bare `TimeoutError`.

## Same-Topology Pre-Dispatch Transport Canary

- Any pre-dispatch `agy acp` transport or snapshot canary (during trial runs, driver changes, or post-timeout recovery) must run against synthetic, non-sensitive fixtures using the **exact same transport topology** (direct stdio), launch flags, sandbox/profile isolation, read-only MCP server, and **comparable multi-page and frame-size scale** as production dispatch.
- Confirm exact page-marker acknowledgments across all pages, every synthetic end-of-file marker, final post-paging turn completion, and out-of-bounds traversal denial before dispatching real candidates.

## Summary: Required vs. Forbidden

| Aspect | Required | Forbidden |
| --- | --- | --- |
| ACP process attachment | Direct child-process stdio pipes (`stdin`/`stdout` `PIPE`, `>= 16 MiB` reader limit) | Shell pipelines (`driver \| agy acp > fifo`), named FIFOs, or PTY wrappers on ACP JSON-RPC |
| Orca pane supervision | Foreground driver in Orca pane spawns `agy acp` directly; control pipes stay out-of-band | Routing `agy acp` JSON-RPC output through FIFOs or mixing control handshakes into ACP stdio |
| Turn completion check | Strict JSON-RPC ID + `stopReason == "end_turn"` match | Advancing pages from streamed message text or transcript scraping after timeout |
| Large snapshot reads | Sequential bounded pages (`<= 7–8 KB`/page, 1 per turn) + exact marker & audit check | Returning multi-file `> 64 KB` payloads in one unpaginated MCP response or parallel calls |
| Diagnostics & canaries | Sanitized JSONL frame metadata (`phase`, `request_id`) + same-topology multi-page canary | Bare `TimeoutError` with no frame trace, or testing a different topology/trivial scale |
