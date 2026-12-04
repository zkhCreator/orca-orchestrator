# Orca Orchestrator

`orca-redblue` 是给 Orca Main 使用的开发与审查技能。Main 接收需求，按风险选择直接实现、局部复核或完整红蓝审查。

[安装说明](INSTALL.md) · [技能入口](.agents/skills/orca-redblue/SKILL.md) · [完整红蓝流程](.agents/skills/orca-redblue/references/formal-review.md)

## 使用

在目标仓库的 Orca Codex 会话中调用 `$orca-redblue`，附上原始需求、验收条件和约束。

| 路径 | 适用场景 | 如何推进 |
| --- | --- | --- |
| 直接实现 | 目标清楚、可回退，能从正常入口验收 | 当前 agent 实现、验证并交付。 |
| 局部复核 | 有一个值得独立判断的具体风险 | Main 优先交给 AGY Orchestrator 只读复核，核实结论并完成交付。 |
| 完整红蓝 | 用户或仓库要求完整签审，或关键方案需要独立审查 | 方案四方通过后才能实现，代码完成必要测试和四方签审后才能交付。 |

完整红蓝的方案和代码阶段各自先并行派 Gemini 红、蓝方，两份回执均对同一候选明确给出 `PASS` 后，再并行派 Astra 红、蓝方。Main 核实证据并裁定是否放行。返修产生新候选时，从 Gemini 红、蓝方重新签审。

## Agent 一览

根目录的 `agents/` 指向 Skill 内随包安装的角色目录。派工时，Main 将对应角色的 Markdown 正文与本次输入、验收条件一起写进 Task 规格。正式 reviewer 各自收到同一冻结候选的独立只读快照和自己的角色说明。

| 角色 | 接手时机 | 交回结果 |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.md) | 收到开发需求或续跑交接 | 风险决策、证据裁定和交付记录。 |
| [方案作者](.agents/skills/orca-redblue/references/agents/planner.md) | 完整红蓝的方案阶段与方案返修 | 可冻结、可验收的方案。 |
| [实现者](.agents/skills/orca-redblue/references/agents/implementer.md) | 方案签审通过后与代码返修 | 改动、模块分组和对应的验证结果。 |
| [局部复核 reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.md) | 一个具体风险需要独立判断 | 针对该问题的可核实发现。 |
| [Gemini 红方](.agents/skills/orca-redblue/references/agents/gemini-red.md) | 方案或代码候选进入第一组签审 | 反例、失效路径、回归及带证据的结论。 |
| [Gemini 蓝方](.agents/skills/orca-redblue/references/agents/gemini-blue.md) | 与 Gemini 红方并行 | 验收条件和证据的逐项核对及结论。 |
| [Astra 红方](.agents/skills/orca-redblue/references/agents/astra-red.md) | 同一候选的两份 Gemini 回执通过后 | 独立复核反例、失效路径和回归。 |
| [Astra 蓝方](.agents/skills/orca-redblue/references/agents/astra-blue.md) | 与 Astra 红方并行 | 独立复核验收条件、实际入口和证据。 |
| [简单执行](.agents/skills/orca-redblue/references/agents/simple-execution.md) | 有可用脚本或范围明确的机械子任务 | 摘要、字段核对或计数及其来源。 |

各角色的 provider、模型与档位按实际部署和 Run 约定核对。[正式角色与路由](.agents/skills/orca-redblue/references/formal-review.md#角色与路由)

## 参考

- 路由选择和本地风险检查。[风险分级](.agents/skills/orca-redblue/references/risk-routing.md)
- 正式 Gemini 审查的额度核对和任务重启。[AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)
- 缺陷核实、返修派工与逐轮归档。[迭代记录](.agents/skills/orca-redblue/references/iteration-history.md)
- 在同一候选上对比审查配置。[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)
