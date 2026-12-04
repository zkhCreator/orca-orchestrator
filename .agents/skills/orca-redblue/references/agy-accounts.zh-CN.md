[English](agy-accounts.md) | 中文

# AGY 选号与任务重启

Main 在派出方案或代码的官方 Gemini 审查前执行本页。运行中收到明确的账号或模型限额错误时，也从这里恢复。在部署者已授权的账号列表内，Main 默认直接确认账号选择和“继续以此账号使用 AGY”的常规授权。审查工具权限仍按只读盲审配置，购买积分、新增账号、输入密码或验证码不属于这项授权。

## 从账号列表选可用账号

1. 在执行 Worker 的机器上打开 Cockpit Tools → Antigravity → 账号总览。使用账号行的目标模型额度，必要时点该行的「刷新配额」。有匹配版本的 `cockpit-cli` 时，也可用 `account platforms --json` 确认平台 ID，用 `account list <平台ID> --json` 列出现有账号，再用 `account quota <平台ID> <账号ID> --refresh --json` 查询该账号。只在本机处理身份，运行记录使用脱敏标识。[Cockpit Tools 账号命令](https://github.com/jlcodes99/cockpit-tools/blob/v1.5.5/README.md#全平台账号自动化)
2. 以任务指定的 Gemini 模型或官方确认的共享额度池为准。该账号适用的每个窗口都须有剩余量。例如列表同时显示 Gemini 的 5 小时和周额度时，两项都要大于零。其他模型有余额、套餐名称或显示「—」均不能证明可用。额度过期或缺失先刷新。当前官方 CLI 登录账号若在列表中且符合条件，直接沿用。否则按列表顺序选一个符合条件的账号。
3. 使用与 Worker 实际启动方式相连的账号选择器。Orca 托管账号可在目标主机用 `orca account list --agent antigravity --json` 匹配账号，再用 `orca account select --agent antigravity --account <账号ID> --json` 选择。此设置对后续启动生效。Orca 托管列表为空，仍可使用 Cockpit 列表。若 Cockpit 的「切换到此账号」可作用于官方 CLI，就选该行并确认。若它只作用于 IDE，则在官方 CLI 的账号选择器中直接批准列表中的同一已登录身份。ACP 版本提供 `agy acp --login` 时，可从同一启动环境进入官方授权流程，授权助手退出后另起审查进程。
4. 在与实际 Worker 相同的启动器和账号上下文中，从新启动的官方 `agy` 核对账号标识、目标模型和额度，再发送候选。账号可由官方 TUI 登录头核对，模型可由 `agy models` 或新 ACP 会话的实际模型选择核对。额度用 `agy usage --json` 或 TUI 的 `/usage`。如果桌面切换后 CLI 仍是旧身份，使用官方 CLI 已有身份的选择或授权入口再核对。无法绑定该身份时，记录结果并检查其余合格账号。不得导出、搬运或改写凭据来完成切换。
5. 同一轮里记录已尝试账号及失败原因。遇到刚耗尽的账号，重新读取列表后选下一个。只有新的授权或额度数据表明失败原因已消失，才重试同一账号。所有候选都不可用时，在原 Run 保存候选、未完成门禁及可核实的恢复时间，标记 `BLOCKED`。网络失败、审查发现和隔离失败按各自原因处理。

Main 可用随 Skill 附带的检查器读取当前官方额度。以下示例适用于列表显示 Gemini 的两种窗口。将脚本路径解析到 Main 的 Skill 目录，不需要给 reviewer 增加文件权限。

```sh
set -o pipefail
agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py --pool 'Gemini Models' --window 5h --window weekly
```

在 `agy` 成功返回时，检查器退出码 `0` 表示目标池的适用窗口都有余额，`1` 表示发现已耗尽的窗口，`2` 表示读数不足以判定。`agy` 查询失败统一按未知处理。旧版只有文本面板时，在 `/usage` 核对同样的窗口。账号身份要另行核对。[Google 官方额度说明](https://antigravity.google/docs/cli/commands/usage)

## 重启未完成的 Gemini 审查

| 现场 | Main 的动作 |
| --- | --- |
| 首次派工前换号 | 核对新身份与额度后，向原 Run 中该角色的审查 Task 派一次新 AGY 会话。此时没有前次 Dispatch 可重试。 |
| 已派工并明确因额度或授权中断 | 记录 Run、Task、当前 Dispatch、门禁、模型和候选摘要。用 `orca orchestration worker-show --environment local --dispatch <旧Dispatch>` 对账。若该 AGY 仍在运行且确需换号，用 `worker-stop` 精确停止此 Dispatch 并核实退出。旧尝试已结算且确认退出后，换到可用账号，重启同一个 Task。 |
| 启动响应丢失、停机未确认，或 Main 自身重启 | 查原请求回执、`worker-show` 和 `worker-list`，先确定当前有效 Dispatch。只有旧尝试仍有效且尚未有替代派工，才能采纳它的完整回执。仅有超时、`stop_unknown`、`unverifiable` 或窗口关闭时，保持该门禁待核实。 |
| 替代 Dispatch 已启动，此时旧 Dispatch 才交回 `PASS` | 将迟到回执归档，继续等待新 Dispatch。即便账号、角色和候选全部相同，旧回执也不能放行、取消新尝试或触发通知。 |
| 历史 Dispatch 是 `succeeded`，但完整报告的结论是 `BLOCKED` | 保留报告。阻塞原因消失、旧进程已退出且门禁仍未完成时，按下文重开同一 Task。同一候选、同一角色已核实的 `PASS` 仍然有效。 |

派工前在本地检查点保存原 Run、Task、候选摘要、待替代的 Dispatch 和下一步。取得派工回执后立即登记新 Dispatch 为唯一有效尝试。若回执未知，先对账，不重复发起。只有最新已失败或已停止的 Dispatch 可以传给 `--retry-of`。重新指定原只读快照工作区和同一 Gemini 模型。自建隔离 ACP 时，在选定账号下创建**新进程、新会话和新 handle**，再采用第二种形式。两种形式择一执行。

```sh
orca orchestration worker-start --environment local --run <原Run> --task <原Task> --retry-of <旧Dispatch> --worktree <只读快照工作区> --agent antigravity --model <原Gemini模型>
orca orchestration worker-start --environment local --run <原Run> --task <原Task> --retry-of <旧Dispatch> --terminal <新handle>
```

若额度错误阻止产生完整审查结论，Worker 按运行失败回报。对于表中的 `succeeded` 加 `BLOCKED`，先确认没有活动尝试且未熔断，再用 `orca orchestration task-update --environment local --run <原Run> --id <原Task> --status ready` 重开。收到 `ready` 后，在同一 Task 新派一次，省略 `--retry-of`，并在检查点关联旧 Dispatch。若 Orca 拒绝状态转换、返回熔断或结果不明，按 CLI 的 `next` 及恢复指引处理，保留原有失败记录。见 `orca skills get orchestration --reference references/recovery-and-cleanup.md`。

新 Dispatch 从头读取同一冻结候选。不要使用 `--continue`、`--resume` 或旧 ACP session，也不要将旧输出放进盲审输入。同一候选仅一位 Gemini reviewer 中断时，只重启该角色的 Task。另一位已核实的 `PASS` 和同版测试证据仍有效。Main 记录新旧 Dispatch 的替代关系，只接受当前有效尝试与候选及该 Gemini 角色匹配的审查回执。若候选本身已改动，走新版候选的完整审查流程。
