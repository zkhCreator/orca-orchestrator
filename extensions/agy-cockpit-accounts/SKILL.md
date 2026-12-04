---
name: agy-cockpit-accounts
description: Optional local extension for checking and selecting authorized Antigravity (AGY) accounts via Cockpit Tools or cockpit-cli when using orca-redblue locally. Not included in the default orca-redblue skill.
---

English | [中文](SKILL.zh-CN.md)

# AGY Cockpit Tools Account Extension

> [!NOTE]
> This is an **optional local-only extension** stored outside `.agents/skills/` and is **not** included in the default `orca-redblue` skill. Install it locally only if your machine uses **Cockpit Tools** or `cockpit-cli` to inspect and switch Antigravity (AGY) accounts alongside [AGY Account Selection & Task Restart](../../.agents/skills/orca-redblue/references/agy-accounts.md).

## Checking & Refreshing Quotas

1. On the machine running the Worker, open **Cockpit Tools → Antigravity → Account Overview**. Check the target Gemini model quota on each authorized account row, clicking **Refresh Quota** on that row when needed.
2. When a matching `cockpit-cli` version is available, you can query accounts and refresh quota via CLI:
   - Confirm platform ID: `account platforms --json`
   - List accounts: `account list <platform-id> --json`
   - Refresh and query account quota: `account quota <platform-id> <account-id> --refresh --json`
3. Reference: [Cockpit Tools Account CLI](https://github.com/jlcodes99/cockpit-tools/blob/v1.5.5/README.md#全平台账号自动化).
4. Handle all account identities locally on the host only, and store sanitized identifiers in Run records.

## Fallback Selection When Orca-Managed Accounts Are Empty

1. Prefer Orca-managed accounts (`orca account list --agent antigravity --json` and `orca account select --agent antigravity --account <account-id> --json`) first whenever available.
2. When the Orca-managed list is empty, use the Cockpit account list to pick the next authorized account whose applicable windows (e.g., `5h` and `weekly`) are all `> 0`.
3. If Cockpit's **Switch to this account** affects the official `agy` CLI directly, select and confirm that row.
4. If desktop switching affects only the IDE (or the CLI still shows an older identity), approve or select the same already-logged-in identity inside the official `agy` CLI account picker (or `agy acp --login` when provided by the ACP build).

## Mandatory Verification & Safety Boundaries

- **Always verify in the actual Worker launch context**: After switching via Cockpit Tools or `cockpit-cli`, launch a fresh official `agy` session in the Worker's exact launcher context and confirm the active login header, target model (`agy models`), and remaining quota (`agy usage --json` piped to `agy_quota.py`, or `/usage` in TUI) before dispatching any review candidate.
- **No credential manipulation**: Never export, copy, move, or rewrite credential files to switch accounts.
- **Authorization boundary**: Auto-confirmation applies only to selecting and continuing with deployer-authorized accounts; purchasing credits, adding new accounts, or entering passwords/captchas remains prohibited.
