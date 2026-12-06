---
name: agy-cockpit-accounts
description: Optional local extension for checking and selecting authorized Antigravity (AGY) accounts via Cockpit Tools or cockpit-cli when using orca-redblue locally. Not included in the default orca-redblue skill.
---

# AGY Cockpit Tools Account Extension

> [!NOTE]
> This is an **optional local-only extension** stored outside `.agents/skills/` and is **not** included in the default `orca-redblue` skill. Install it locally only if your machine uses **Cockpit Tools** or `cockpit-cli` to inspect and switch Antigravity (AGY) accounts alongside [AGY Account Selection & Task Restart](../../.agents/skills/orca-redblue/references/agy-accounts.md).

## Checking & Refreshing Quotas

1. On the machine running the Worker, open **Cockpit Tools → Antigravity → Account Overview**. Check the target Gemini model quota on each authorized account row, clicking **Refresh Quota** on that row when needed.
2. When a matching `cockpit-cli` version is available (use `cockpit-cli` on `PATH`, or on macOS the bundled `/Applications/Cockpit Tools.app/Contents/MacOS/cockpit-cli-bundled` when `cockpit-cli` is not on `PATH`), you can query accounts, refresh quota, and switch accounts via CLI:
   - Confirm platform ID: `cockpit-cli account platforms --json`
   - List accounts: `cockpit-cli account list <platform-id> --json` (e.g., `antigravity`)
   - Refresh and query account quota: `cockpit-cli account quota <platform-id> <account-id> --refresh --json`
   - Switch to an authorized account: `cockpit-cli account switch <platform-id> <account-id> --json`
3. Reference: [Cockpit Tools Account CLI](https://github.com/jlcodes99/cockpit-tools/blob/v1.5.5/README.md#全平台账号自动化).
4. Handle all account identities locally on the host only, and store sanitized identifiers in Run records.

## Account Selection & Switching via cockpit-cli

1. **Do not use `orca account` (`orca account list` / `orca account select`) for Antigravity account switching**, to avoid breakage from Orca internal implementation changes. Use `cockpit-cli` directly for Antigravity account listing, quota refresh, and switching.
2. First check the currently active official `agy` account's quota (`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py ...`). If it is in the deployer's authorized list and every applicable Gemini window (e.g., `5h` and `weekly`) is `> 0`, reuse it without switching.
3. Otherwise, inspect the Cockpit account list (`cockpit-cli account list antigravity --json` and `cockpit-cli account quota antigravity <account-id> --refresh --json`) and pick the next deployer-authorized account whose applicable Gemini windows (e.g., `5h` and `weekly`) are all `> 0`.
4. Switch directly via `cockpit-cli account switch antigravity <account-id> --json` (or Cockpit Tools' **Switch to this account** button if using the GUI). Do **not** pause to ask the user for manual switching or re-authorization while any eligible authorized account remains; stop and mark `BLOCKED` only when all authorized accounts are exhausted or fail verification.
5. If switching updates only the IDE (or a freshly started `agy` still shows an older identity), select or approve the same already-logged-in authorized identity inside the official `agy` CLI account picker (or `agy acp --login` when provided by the ACP build). If binding still fails, record the attempt and continue to the next eligible authorized account.

## Mandatory Verification & Safety Boundaries

- **Always verify in a fresh Worker launch context**: After switching via `cockpit-cli` or Cockpit Tools, always launch a **fresh** official `agy` process/session in the Worker's exact launcher context (never reuse an `agy` process started before the switch) and confirm the active login header, target model (`agy models`), and remaining quota (`agy usage --json` piped to `agy_quota.py`, or `/usage` in TUI) before dispatching any review candidate.
- **No manual credential manipulation (tool-mediated switch permitted)**: Never manually read, export, copy, move, edit, or rewrite raw token, session, or keychain files yourself to switch accounts. Invoking Cockpit Tools' built-in `cockpit-cli account switch <platform-id> <account-id> --json` to switch among deployer-authorized accounts is **explicitly pre-authorized and does not violate this rule**, even though Cockpit Tools updates client auth state internally.
- **Authorization boundary**: Selecting, switching via `cockpit-cli account switch`, and continuing with deployer-authorized accounts are pre-authorized by default (do not ask the user to switch manually unless all authorized accounts are exhausted or unverifiable). Purchasing credits, adding new accounts, or entering passwords/captchas remains prohibited.
