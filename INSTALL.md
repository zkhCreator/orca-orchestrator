English | [中文](INSTALL.zh-CN.md) · [Back to README](README.md)

# Installing Orca RedBlue

Install `orca-redblue` into any Git repository where you want to use it. Codex discovers project skills from `.agents/skills/` inside the target repository. [Codex Skill Discovery](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

## Prerequisites

- Install Orca and the local `orca` CLI on the execution host, and confirm with `orca --version`.
- Install Native Codex and verify the CLI with `codex --version`. [Codex CLI Installation](https://learn.chatgpt.com/docs/codex/cli)
- Ensure Git and Python 3 are available. The skill's local verification scripts rely solely on the Python standard library.
- Formal Gemini reviews require the official Antigravity CLI `agy` and authorized accounts with remaining quota for the target Gemini model. Local reviews prefer `agy` Orchestrator. Verify with `agy --version`. [Antigravity CLI Installation](https://antigravity.google/docs/getting-started)

## Install into a Target Repository

This repository already includes the project-level skill. If using it directly inside this repository, jump to [Verify Installation](#verify-installation).

First, clone this repository (or use an existing checkout):

```sh
git clone https://github.com/zkhCreator/orca-orchestrator.git
```

Run the commands below from the root of your target repository, replacing `/path/to/orca-orchestrator` with your checkout path. Copying the directory installs the role definitions, reference guides, and helper scripts together with the skill.

```sh
redblue_source="/path/to/orca-orchestrator/.agents/skills/orca-redblue"
redblue_target=".agents/skills/orca-redblue"

test -f "$redblue_source/SKILL.md" &&
  test ! -e "$redblue_target" &&
  test ! -L "$redblue_target" &&
  mkdir -p .agents/skills &&
  cp -R "$redblue_source" "$redblue_target"
```

If a skill with the same name already exists at the target path, inspect versions first, move the old directory outside `.agents/skills/` for backup, then run the copy and verification steps below.

## Verify Installation

From the root of the target repository, verify the skill entry, helper script, local Orca daemon, and built-in `orchestration` skill:

```sh
test -f .agents/skills/orca-redblue/SKILL.md
python3 -B .agents/skills/orca-redblue/scripts/check_review_risk.py --help
orca status --environment local --json
orca agent models --agent codex --environment local --json
orca skills get orchestration
orca orchestration worker-start --help
```

For new multi-stage features and formal Runs, confirm `gpt-6.3-astra` offers `persistent` for Main and `max` for the planning, review and adjudication roles. Confirm `gpt-6.2-sol` offers `medium`, `high` and `xhigh`. Choose the intended model and effort when opening the session. Installing this skill does not change the active model or migrate existing Runs. [Role defaults](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing) apply to new work.

Open an Orca Codex session in the target repository and select `orca-redblue` from the `$` skill picker. If a newly installed skill does not appear immediately, reopen the Codex session in that repository and check again. For first-time setup, send the following preflight request:

```text
$orca-redblue Please run a first-time deployment preflight in the current repository and report the skill path, tool/model configuration, and pending verification items.
```

Preflight verifies local CLI commands, role routing, and workspace isolation capabilities. Before formal production use, validate dispatch, blind review, tests, and receipts on a small change inside a temporary repository: [Preflight & Trial Run](.agents/skills/orca-redblue/references/formal-review.md#intake-and-preflight).

## Optional Local Extensions

`extensions/agy-cockpit-accounts/` is excluded from `.agents/skills/orca-redblue` by default so third-party account tools are not bundled into target repositories. If your local workstation uses Cockpit Tools or `cockpit-cli` for Antigravity quota checks and account switching, install it separately to your personal user skills directory:

```sh
mkdir -p ~/.codex/skills
cp -R /path/to/orca-orchestrator/extensions/agy-cockpit-accounts ~/.codex/skills/agy-cockpit-accounts
```

See [extensions/agy-cockpit-accounts/SKILL.md](extensions/agy-cockpit-accounts/SKILL.md) for usage and verification rules.
