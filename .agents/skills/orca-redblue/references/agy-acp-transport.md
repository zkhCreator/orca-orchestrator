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

- When adopting a custom evaluation driver in an Orca terminal, launch it with `exec` so the shell cannot resume and execute a delayed worker preamble after the driver exits. Before `worker-start --terminal`, verify the fresh `ready.json`, expected Task ID, live driver PID, terminal ancestry, and safe parent with `check_eval_ready.py`; a retained terminal or an old readiness marker alone is not proof that the driver is alive.
- Driver readiness does not establish that Orca recognizes the terminal as an agent. If `worker-start` returns `agent_unconfigured`, record the rejection and follow Orca's recovery guidance; do not bypass it by injecting a preamble or treating a raw process as a supervised worker.
- For a synthetic evaluation, Orca may instead supervise a supported worker that invokes `evaluate_shard_acp.py <config> --managed-dispatch <dispatch>`. Before spawning AGY, the driver must verify the active Run, Task, Dispatch, and assignee against `worker-show` and the worker's native session identity. The supervised worker is a transport operator; the independent AGY process remains the reviewer. Retain the worker until the driver has completed receipt delivery and child cleanup, and never resend an uncertain receipt automatically. Validate this topology before relying on it for a real review.
- A structured worker can have distinct `structworker_...` and `orca_session_id:...` addresses. Corroborate the Dispatch pane's session identity, the worker handle, and the session's workspace through Orca; do not assume the two addresses are identical. Send the receipt from the verified session address.
- Official `agy` sessions can silently truncate or fold large single MCP tool responses around `~8–10 KB` without raising an error.
- For read-only snapshot MCP delivery of candidates `> 64 KB` or multi-file bundles, keep **both** bundle pages (`read_frozen_bundle`) **and** targeted line-range reads (`read_frozen_text`) strictly bounded to **`<= 7 KB` (`7000` UTF-8 bytes of serialized JSON response)**, accounting for JSON escaping and envelope metadata.
- Use the executable [bounded snapshot MCP server](../scripts/read_review_snapshot_mcp.py), or verify an equivalent implementation at the actual stdio boundary. The bound includes the complete JSON-RPC response, request ID, nested JSON escaping, markers, and terminating newline. Oversized or invalid request IDs and unexpected oversize results return bounded errors; they never silently truncate content.
- The server accepts a read-only snapshot directory, its canonical candidate ID, and an optional coordinator-only audit path. Its manifest hashes every allowed UTF-8 file and `sequence.json` lists bundle files. Use `read_frozen_fragment` with its returned character offset to reconstruct a single line too large for `read_frozen_text`, rather than omitting that line or exceeding the frame limit.
- A shard may use a read-only `.review-view.json` with `candidate_id`, `shard_id`, and `allowed_files` (including `sequence.json`), enabled by passing the audit path followed by `--shard-view`. Keep the full canonical manifest and candidate ID while exposing only the shared skeleton and that shard's assigned files; record and verify the view's SHA-256 alongside the dispatch and receipt. A manifest or view is not a substitute for independently verified filesystem and tool isolation.
- Deliver bundle pages and preloaded source chunks sequentially — **one read per `session/prompt` turn, with no parallel tool calls** — wrapped in deterministic content-hashed markers (for example, `SNAPSHOT-PAGE-<i>-OF-<N>-<sha256-prefix>`) or exact preload acknowledgement tokens.
- **Manifest allowlist clarity, deduplication & sequential preloading**: Deduplicate redundant artifacts before sealing the bundle (never duplicate an identical full contract in both JSON and JSONL inside `sequence.json`), list closed snapshot filenames and line counts in prompt framing and MCP allowlist-denial errors (without exposing host paths), and preload non-bundled core source files sequentially at `<= 7 KB` per chunk before the verdict turn so blind reviewers do not waste verdict time guessing paths or tripping truncations.
- Before advancing to the next page or accepting a final verdict, verify **both**:
  1. Formal JSON-RPC completion (`stopReason == "end_turn"`) with the exact page marker or preload acknowledgment in the turn reply.
  2. The coordinator-side read-audit log (`snapshot-read-audit.jsonl`) recording the exact ordered page/chunk sequence and digests.

## Explicit Per-Phase Deadlines and Sanitized ACP Frame-Metadata Tracing

- Configure explicit, independent wall-clock and idle timeouts per ACP phase (`page`/`preload`, `audit`/reasoning turns, and `verdict`) — never let reasoning or staged-audit turns silently fall back to short default page timeouts (such as `150s`).
- Emit a per-dispatch sanitized JSONL trace (for example, `acp-frame-metadata.jsonl`) in local coordinator evidence (invisible to blind reviewers) capturing only non-content protocol metadata: `phase`, `request_id`, `elapsed_s`, `direction`, `bytes`, `id_matches`, `id_type`, `method`, `update` (`sessionUpdate`), `stop` (`stopReason`), and `event` / `timeout_kind` (`"deadline"` vs `"idle"`, `reply_timeout`, `invalid_json`).
- For legacy stateful MCP, `server/discover` returning JSON-RPC `-32601` before a successful `initialize` is a compatibility fallback; record it separately from unexpected handshake or tool-call errors. Do not silently ignore unclassified errors.
- Never record raw prompts, candidate source code, tool output bodies, account IDs, or credentials in frame traces.
- Report transport and timeout failures with the active `phase`, `timeout_kind`, and `request_id` (for example, `ACP timeout in verdict (deadline, request_id=29)`) rather than a bare `TimeoutError`.

## Same-Topology Pre-Dispatch Transport Canary

- Any pre-dispatch `agy acp` transport or snapshot canary (during trial runs, driver changes, or post-timeout recovery) must run against synthetic, non-sensitive fixtures using the **exact same transport topology** (direct stdio), launch flags, sandbox/profile isolation, read-only MCP server, and **comparable multi-page, preload-chunk, and frame-size scale** as production dispatch. Measure every complete serialized MCP response, including escaped Unicode, quotes, backslashes, and envelope overhead; a lack of provider truncation alone does not establish the limit.
- Confirm exact page-marker and preload acknowledgments across all pages/chunks, every synthetic end-of-file marker, final post-paging turn completion, **zero tool-output truncations** in provider logs under the `7000`-byte cap, and out-of-bounds / allowlist-denial behavior before dispatching real candidates.

## Summary: Required vs. Forbidden

| Aspect | Required | Forbidden |
| --- | --- | --- |
| ACP process attachment | Direct child-process stdio pipes (`stdin`/`stdout` `PIPE`, `>= 16 MiB` reader limit) | Shell pipelines (`driver \| agy acp > fifo`), named FIFOs, or PTY wrappers on ACP JSON-RPC |
| Orca pane supervision | Foreground driver in Orca pane spawns `agy acp` directly; control pipes stay out-of-band | Routing `agy acp` JSON-RPC output through FIFOs or mixing control handshakes into ACP stdio |
| Turn completion check | Strict JSON-RPC ID + `stopReason == "end_turn"` match | Advancing pages from streamed message text or transcript scraping after timeout |
| Large snapshot reads | Sequential bounded pages & targeted reads (`<= 7 KB` / `7000` serialized JSON bytes, 1 per turn), deduplicated bundles, sequential source preloading + exact marker & audit check | Returning `> 7 KB` payloads in one MCP response, duplicate contract dumps in bundles, or parallel tool calls |
| Diagnostics & canaries | Explicit per-phase deadlines, sanitized JSONL frame metadata (`phase`, `request_id`, `elapsed_s`, `timeout_kind`), and same-topology zero-truncation multi-page canary | Reusing short page deadlines on reasoning phases, bare `TimeoutError`, or testing a different topology/trivial scale |
