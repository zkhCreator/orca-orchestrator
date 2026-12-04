[English](SKILL.md) | 中文

# AGY Cockpit Tools 选号辅助扩展

> [!NOTE]
> 这是放置在 `.agents/skills/` 之外的**可选本机扩展**，**不包含**在默认的 `orca-redblue` Skill 中。仅当你的本机环境需要配合 **Cockpit Tools** 或 `cockpit-cli` 管理 Antigravity (AGY) 账号时，才在本机单独安装此扩展作为 [AGY 选号与任务重启](../../.agents/skills/orca-redblue/references/agy-accounts.zh-CN.md) 的补充。

## 查看与刷新 AGY 账号额度

1. 在执行 Worker 的机器上打开 **Cockpit Tools → Antigravity → 账号总览**，查看已授权账号行的目标 Gemini 模型额度，必要时点击该行的「刷新配额」。
2. 有匹配版本的 `cockpit-cli` 时，也可通过以下命令查询并刷新配额：
   - 确认平台 ID：`account platforms --json`
   - 列出现有账号：`account list <平台ID> --json`
   - 刷新并查询账号额度：`account quota <平台ID> <账号ID> --refresh --json`
3. 参考命令说明：[Cockpit Tools 账号命令](https://github.com/jlcodes99/cockpit-tools/blob/v1.5.5/README.md#全平台账号自动化)。
4. 仅在本机处理账号身份信息，Run 运行记录中只保留脱敏标识。

## Orca 托管列表为空时的备选切换

1. 存在 Orca 托管账号时，仍优先使用 `orca account list --agent antigravity --json` 与 `orca account select --agent antigravity --account <账号ID> --json`。
2. 当 Orca 托管列表为空时，可继续从 Cockpit 列表中按顺序筛选目标 Gemini 池所有适用窗口（如 `5h` 与 `weekly`）均 `> 0` 的已授权账号。
3. 若 Cockpit 的「切换到此账号」可直接作用于官方 `agy` CLI，就选该行并确认。
4. 若桌面切换仅作用于 IDE（或切换后 CLI 仍显示旧身份），仍在官方 `agy` CLI 的账号选择器中批准或选用同一已登录身份（ACP 版本提供 `agy acp --login` 时可从同一启动环境进入授权流程）。

## 核验与安全边界

- **必须在实际 Worker 启动上下文中二次核验**：通过 Cockpit Tools 或 `cockpit-cli` 切号后，在 Worker 实际启动环境中开启新官方 `agy` 会话，确认 TUI 登录头、目标模型（`agy models`）和额度（`agy usage --json` 配合 `agy_quota.py` 或 `/usage`）均匹配后，才发送审查候选。
- **严禁搬运凭据**：不得通过导出、复制、搬运或改写凭据文件来完成切号。
- **授权边界**：默认授权仅限于选用列表中已授权账号并继续使用 AGY；购买积分、新增账号、输入密码或验证码均不在此授权范围内。
