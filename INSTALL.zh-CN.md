[English](INSTALL.md) | 中文 · [返回 README](README.zh-CN.md)

# 安装 Orca RedBlue

将 `orca-redblue` 安装到需要使用它的 Git 仓库。Codex 会从目标仓库的 `.agents/skills/` 发现技能。[Codex 技能发现说明](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills)

## 准备环境

- 在执行机器上准备 Orca 和本机 `orca` CLI，用 `orca --version` 确认可用。
- 准备原生 Codex，并用 `codex --version` 确认 CLI 可用。[Codex CLI 安装](https://learn.chatgpt.com/docs/codex/cli)
- 准备 Git 和 Python 3。技能的本地检查脚本使用 Python 标准库。
- 正式 Gemini 签审需要官方 Antigravity CLI `agy` 和对目标模型有额度的已授权账号。局部复核优先使用 `agy` 的 Orchestrator。用 `agy --version` 确认 CLI 可用。[Antigravity CLI 安装](https://antigravity.google/docs/getting-started)

## 安装到目标仓库

本仓库自带项目级 Skill。在本仓库使用时可从[验证安装](#验证安装)开始。

先获取本仓库源码。已有检出可直接使用。

```sh
git clone https://github.com/zkhCreator/orca-orchestrator.git
```

在目标仓库的根目录执行下面的命令，将 `/path/to/orca-orchestrator` 改为源码检出位置。整目录复制后，角色说明、参考文档和脚本会随 Skill 一起安装。

```sh
redblue_source="/path/to/orca-orchestrator/.agents/skills/orca-redblue"
redblue_target=".agents/skills/orca-redblue"

test -f "$redblue_source/SKILL.md" &&
  test ! -e "$redblue_target" &&
  test ! -L "$redblue_target" &&
  mkdir -p .agents/skills &&
  cp -R "$redblue_source" "$redblue_target"
```

目标路径已有同名 Skill 时，先对照所需版本，将旧目录移到 `.agents/skills/` 之外保留，再执行复制和下方验证。

## 验证安装

在目标仓库根目录检查入口和脚本，然后核对本机 Orca 应用及其自带的 `orchestration` 指南。

```sh
test -f .agents/skills/orca-redblue/SKILL.md
python3 -B .agents/skills/orca-redblue/scripts/check_review_risk.py --help
orca status --environment local --json
orca agent models --agent codex --environment local --json
orca skills get orchestration
orca orchestration worker-start --help
```

新建多阶段功能任务或正式 Run 前，核对 `gpt-6.3-astra` 是否提供 Main 用的 `persistent` 和方案、审查、裁决用的 `max`，并核对 `gpt-6.2-sol` 的 `medium`、`high` 和 `xhigh`。新开会话时选择对应模型和档位。安装 Skill 不会切换当前会话模型或迁移已有 Run。[角色默认配置](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing)适用于新任务。

在目标仓库打开 Orca Codex 会话，从 `$` 技能选择器选中 `orca-redblue`。若刚安装的技能未出现，重开该仓库的 Codex 会话再检查。首次使用可发送以下预检请求。

```text
$orca-redblue 请在当前仓库做首次部署预检，报告 Skill 路径、工具与模型配置以及待验证项。
```

预检核对本机命令、角色路由及隔离能力。正式使用前，可在临时仓库用一项小改动验证派工、盲审、测试与回执。[预检与试跑 (EN)](.agents/skills/orca-redblue/references/formal-review.md#intake-and-preflight)

## 可选本机扩展

`extensions/agy-cockpit-accounts/` 默认不包含在 `.agents/skills/orca-redblue` 中，避免将第三方账号工具随默认 Skill 复制到目标仓库。如果仅你本机需要通过 Cockpit Tools 或 `cockpit-cli` 查看配额并切换 Antigravity 账号，可单独安装到本机个人技能目录：

```sh
mkdir -p ~/.codex/skills
cp -R /path/to/orca-orchestrator/extensions/agy-cockpit-accounts ~/.codex/skills/agy-cockpit-accounts
```

具体说明与核验规则见 [extensions/agy-cockpit-accounts/SKILL.md](extensions/agy-cockpit-accounts/SKILL.md)（英文单一版本）。
