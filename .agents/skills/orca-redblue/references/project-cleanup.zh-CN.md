[English](project-cleanup.md) | 中文

# Orca 临时项目清理

清理本机 Orca 中由探针、试跑或审查 Run 创建的项目登记。保护已有项目、工作目录和 Git 数据，常规清理保留工作区会话。仅盘点时用预览，用户明确要求清理时可执行已核实范围。

## 核对归属

- 创建项目时，在 Run 的本地记录里登记临时根目录、Orca repo ID 和阶段。比较登记前后的项目列表，区分本轮新建与复用的条目。后续阶段仍需复用时，延后清理该项目。
- 补清历史条目时，用 Run 记录或同等创建证据确认到具体的临时根目录。以 `orca repo list --environment local --json` 的路径和 ID 对照 `orca project setups --environment local --json` 的 host、setup 和来源。名称、目录是否存在、`legacy-repo` 都无法单独证明归属。
- 脚本只处理已证实临时根下、独立登记在本机的项目。按根目录筛选时只纳入 `legacy-repo` 的普通文件夹。如果 Run 已记下它实际创建的 repo ID，可用重复的 `--created-repo-id` 精确选取，涵盖用其他方式登记的临时项目。同一个 durable project 被多个 repo 或 host 共用时保留。用户手动引入或归属不清的条目保留。

## 执行和复核

在 skill 目录下执行。给每个已核实的临时根各传一次 `--run-root`，它可以是已消失的目录。核对预览中项目 ID、路径和已隐藏状态，再给同一范围加 `--apply`。

```sh
python3 scripts/cleanup_projects.py --run-root /absolute/path/to/recorded-run-root
python3 scripts/cleanup_projects.py --run-root /absolute/path/to/recorded-run-root --apply
```

脚本用 `orca project setup-delete` 注销普通文件夹项目，沿用 Orca 对打开终端和已保存工作区的检查。受这项检查保护的文件夹和已确认由本轮创建的 Git 项目用 `orca repo hide` 隐藏，保留现有会话与工作树。恢复显示可执行 `orca repo unhide --environment local --host local --repo id:<repo-id>`。

脚本从 Orca 重新读取 repo 和 setup，核对实际注销或隐藏结果。复核侧栏时以 `hiddenAt` 为空的 repo 为准，`orca project list` 仍会列出已隐藏的 durable project。报告实际注销、隐藏和待处理的数量，以及手动引入的项目是否仍可见。遇到其他错误先读回状态，再决定是否重试。

## 永久注销

Orca 的强制注销会移除已保存的工作区记录，并让关联的打开终端脱离 Orca。用户明确确认永久注销后，对预览中获准处理的本机普通文件夹项目，逐个使用其 setup ID 执行 `orca project setup-delete --environment local --host local --setup <setup-id> --force --json`。读回 `orca repo list`、`orca project setups` 和 `orca project list`，确认三处均已移除对应登记。
