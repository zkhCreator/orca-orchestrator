[English](README.md) | 中文

# Orca Orchestrator

`orca-redblue` 是给 Orca Main 使用的开发与审查技能。Main 接收需求，按风险选择直接实现、局部复核或完整红蓝审查。

[安装说明](INSTALL.zh-CN.md) · [技能入口](.agents/skills/orca-redblue/SKILL.zh-CN.md) · [完整红蓝流程](.agents/skills/orca-redblue/references/formal-review.zh-CN.md)

## 使用

在目标仓库的 Orca Codex 会话中调用 `$orca-redblue`，附上原始需求、验收条件和约束。

| 路径 | 适用场景 | 如何推进 |
| --- | --- | --- |
| 直接实现 | 目标清楚、可回退，能从正常入口验收 | 当前 agent 实现、验证并交付。 |
| 局部复核 | 有一个值得独立判断的具体风险 | Main 优先交给 AGY Orchestrator 只读复核，核实结论并完成交付。 |
| 完整红蓝 | 用户或仓库要求完整签审，或关键方案需要独立审查 | 方案四方通过后才能实现，代码完成必要测试和四方签审后才能交付。 |

完整红蓝的方案和代码阶段各自先并行派 Gemini 红、蓝方，两份回执均对同一候选明确给出 `PASS` 后，再并行派 Astra 红、蓝方。Main 核实证据并裁定是否放行。返修产生新候选时，从 Gemini 红、蓝方重新签审。

## 全链路 UML

### 端到端主流程（UML 活动图）

```mermaid
flowchart TD
    Start(["收到请求 · $orca-redblue"]) --> EntryType{"入口类型"}

    EntryType -->|"首次部署 / 预检"| Preflight["核对仓库规则、orca/codex/agy 状态、模型目录与隔离能力"]
    Preflight --> PreflightReport(["只读汇报预检结果 · 不创建 Run 或 Task"])

    EntryType -->|"临时项目清理"| CleanupOnly["运行 cleanup_projects.py 预览与归属核对"]
    CleanupOnly --> CleanupEnd(["注销或隐藏临时项目并复核状态"])

    EntryType -->|"原 Run 续跑"| Resume["用 run_id 对账 Task、Worker 与已有回执"]
    Resume --> ResumeGate{"未完成门禁"}
    ResumeGate -->|"方案门未完"| PlanGroup1
    ResumeGate -->|"代码门未完"| CodeGroup1
    ResumeGate -->|"仅待交付收尾"| Collect8

    EntryType -->|"新开发需求"| RiskAssess["风险分级 · check_review_risk.py 与 6 项业务事实"]
    RiskAssess --> RouteChoice{"选择执行路径"}

    RouteChoice -->|"直接实现"| DirectWork["当前 agent 按复杂度选 Sol medium / high / xhigh 修改并自测"]
    DirectWork --> DirectVerify["从正常入口验收"]
    DirectVerify --> DirectDone(["按授权提交、推送并交付"])

    RouteChoice -->|"局部复核"| LocalRev["新建独立只读会话 · 首选 AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main 核实复核结论、修复并从入口验证"]
    MainVerifyLocal --> LocalDone(["按授权提交、推送并交付"])

    RouteChoice -->|"完整红蓝"| RunCreate["新建独立 Run · 登记检查点、基线与通知授权"]
    RunCreate --> PlanGate

    subgraph PlanGate["方案阶段（Plan Gate）"]
        PlanAuthor["方案作者 · Codex 审查模型 max 产出方案"] --> FreezePlan["Main 冻结方案 candidate_id 与隔离只读快照"]
        FreezePlan --> PlanGroup1["第一组并行盲审 · Gemini 红方 & Gemini 蓝方 (agy)"]
        PlanGroup1 --> PlanG1Check{"双份回执绑定同 ID 且均为 PASS？"}
        PlanG1Check -->|"AGY 限额 / BLOCKED"| PlanG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        PlanG1Recover --> PlanG1Wait(["阻断等待恢复"])
        PlanG1Check -->|"经 Main 核实的 CHANGES_REQUIRED"| PlanRework["方案作者返修并生成新 candidate_id"]
        PlanRework --> FreezePlan
        PlanG1Check -->|"是 · 双 PASS"| PlanGroup2["第二组并行盲审 · Astra 红方 & Astra 蓝方 (Codex max)"]
        PlanGroup2 --> PlanG2Check{"双份回执均为 PASS 且无未解决发现？"}
        PlanG2Check -->|"BLOCKED / 缺证据"| PlanG2Blocked(["保留现场与已核实回执 · BLOCKED"])
        PlanG2Check -->|"经 Main 核实的 CHANGES_REQUIRED"| PlanRework
        PlanG2Check -->|"是 · 方案四方通过"| PlanApproved["锁定已批准方案 ID"]
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["代码阶段（Code Gate）"]
        CodeImpl["实现者 · Codex 实现模型 max 在子 worktree 开发、测试并按模块分组"] --> CodeRisk["代码补丁风险复检 · check_review_risk.py --stage code"]
        CodeRisk --> FreezeCode["Main 冻结代码 candidate_id、补丁与脱敏测试证据"]
        FreezeCode --> CodeGroup1["第一组并行盲审 · Gemini 红方 & Gemini 蓝方 (agy)"]
        CodeGroup1 --> CodeG1Check{"双份回执绑定同 ID 且均为 PASS？"}
        CodeG1Check -->|"AGY 限额 / BLOCKED"| CodeG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        CodeG1Recover --> CodeG1Wait(["阻断等待恢复"])
        CodeG1Check -->|"经 Main 核实的 CHANGES_REQUIRED"| ScopeChanged1{"方案或验收有变？"}
        ScopeChanged1 -->|"是"| PlanRework
        ScopeChanged1 -->|"否"| CodeRework["实现者返修并重跑必要测试"]
        CodeRework --> CodeRisk
        CodeG1Check -->|"是 · 双 PASS"| CodeGroup2["第二组并行盲审 · Astra 红方 & Astra 蓝方 (Codex max)"]
        CodeGroup2 --> CodeG2Check{"双份回执均为 PASS 且无未解决发现？"}
        CodeG2Check -->|"BLOCKED / 缺证据"| CodeG2Blocked(["保留现场与已核实回执 · BLOCKED"])
        CodeG2Check -->|"经 Main 核实的 CHANGES_REQUIRED"| ScopeChanged2{"方案或验收有变？"}
        ScopeChanged2 -->|"是"| PlanRework
        ScopeChanged2 -->|"否"| CodeRework
        CodeG2Check -->|"是 · 代码四方通过"| CodeApproved["代码签审通过"]
    end

    CodeApproved --> Delivery

    subgraph Delivery["交付与收尾（Delivery）"]
        Collect8["核对方案 + 代码共 8 份匹配 PASS 回执及必要测试"] --> Publish["逐笔核对按模块提交 · publish_round.py 合入并推送业务分支"]
        Publish --> StopCmds["停止阶段后台命令、释放可回收 Worker"]
        StopCmds --> Notify["按 run_id 去重发送完成通知（无授权仅 Main 预览）"]
        Notify --> CleanTemp["按需清理不再复用的临时 Orca 项目"]
    end

    CleanTemp --> Delivered(["结案交付"])
```

### 完整红蓝多 Agent 交互（UML 时序图）

```mermaid
sequenceDiagram
    autonumber
    actor User as 用户
    participant Main as Orca Main (Codex)
    participant Author as 方案作者 / 实现者 (Codex)
    participant GRed as Gemini 红方 (agy)
    participant GBlue as Gemini 蓝方 (agy)
    participant ARed as Astra 红方 (Codex max)
    participant ABlue as Astra 蓝方 (Codex max)
    participant Repo as 业务仓库 / 远端 / 通知

    User->>Main: 提交需求、验收条件与约束 ($orca-redblue)
    Main->>Main: 风险预检 (check_review_risk.py) & orca run-create

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: 方案阶段（Plan Gate）
        Main->>Author: 派发方案任务 (审查模型 max)
        Author-->>Main: 返回完整方案草稿
        Main->>Main: 冻结方案 candidate_id 与只读盲审快照

        par 第一组并行盲审（方案）
            Main->>GRed: 只读快照 + Gemini 红方职责
            Main->>GBlue: 只读快照 + Gemini 蓝方职责
        end
        GRed-->>Main: 方案回执（反例 / 失效路径 / 结论）
        GBlue-->>Main: 方案回执（逐项验收核对 / 结论）

        alt 出现 AGY 限额或未全 PASS
            Main->>Main: 限额时按授权列表换号重启受影响侧；已核实缺陷交方案作者返修并从第一组重审
        else 双 Gemini 均对同 ID 给出 PASS
            par 第二组并行盲审（方案）
                Main->>ARed: 同一只读快照 + Astra 红方职责
                Main->>ABlue: 同一只读快照 + Astra 蓝方职责
            end
            ARed-->>Main: 方案独立复核回执
            ABlue-->>Main: 方案独立复核回执
            Note over Main: 四方均 PASS 后锁定已批准方案 ID；任一核实缺陷均退回返修并重启全四方签审
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: 代码与交付阶段（Code Gate & Delivery）
        Main->>Author: 派发实现任务 (实现模型 max · 隔离 child worktree)
        Author-->>Main: 交回按模块分组的代码改动与测试证据
        Main->>Main: 代码风险复检 (--stage code)、核对入口并冻结代码 candidate_id

        par 第一组并行盲审（代码）
            Main->>GRed: 冻结补丁 + 测试证据 + Gemini 红方职责
            Main->>GBlue: 冻结补丁 + 测试证据 + Gemini 蓝方职责
        end
        GRed-->>Main: 代码回执（反例 / 回归 / 结论）
        GBlue-->>Main: 代码回执（入口 / 证据核对 / 结论）

        alt 未全 PASS（限额或已核实缺陷）
            Main->>Main: 限额按 AGY 规则重启；缺陷未改方案交实现者返修，改动方案则退回方案门；新候选从 Gemini 重审
        else 双 Gemini 均对同 ID 给出 PASS
            par 第二组并行盲审（代码）
                Main->>ARed: 同一冻结代码包 + Astra 红方职责
                Main->>ABlue: 同一冻结代码包 + Astra 蓝方职责
            end
            ARed-->>Main: 代码独立复核回执
            ABlue-->>Main: 代码独立复核回执
        end

        Main->>Main: 核对方案与代码共 8 份匹配 PASS 及最终测试结果
        Main->>Repo: 按模块提交核对并经 publish_round.py 合入推送
        Main->>Main: 停止阶段后台命令、worker-release、清理临时项目
        Main->>Repo: 按 run_id 去重发送授权通知（或仅 Main 预览）
        Main-->>User: 交付最终候选、提交记录、验证结果与通知状态
    end
```

## 模型选择优先级顺序

### 全局优先级（从高到低）

1. **P1 · 既有 Run 约定与用户 / 仓库显式指定**：续跑原 Run 时严格沿用该 Run 建单时锁定的角色、顺序、provider、模型与推理档位，不得中途私自降档或改路由。新需求若用户或目标仓库规则明确指定了流程、reviewer 或模型路由，优先遵守指定要求。
2. **P2 · 风险分级与失败保守升档**：派工前（`plan`）与冻结代码时（`code`）均须核对 6 项业务风险事实并运行 `check_review_risk.py`。命中任一敏感信号、同问题实测返修达 2 轮、资料缺失/未知，或脚本返回退出码 `2` 时，一律按 `elevated` 处理（只升不降）。
3. **P3 · 按执行路径与角色的基线优先级**：遵循下表定义的默认模型、档位与降级顺序。
4. **P4 · 路由硬核验与禁止静默替换**：派工前静态核对（`codex debug models --bundled`、`agy models`、API 目录、非敏感配置）与实际请求回执须与预期路由一致（会话标题、模型自述及 `--model` 入参均不足以作证）。出现不符或无法核实时，受影响门禁标记为 `BLOCKED`，**禁止静默跨模型或跨模型族替换**。
5. **P5 · 降档仅限离线盲测验证**：正式流程的降档或减少席位必须先在[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.zh-CN.md)中以同候选数据验证无质量退化，且调整仅对明确采纳的新 Run 生效。

### 按执行路径与角色的模型及档位优先级

| 路径 / 角色 | 优先级顺序与模型档位 | 适用条件与降级边界 |
| --- | --- | --- |
| 直接实现（Codex / Sol） | 1. 局部样式、文案或单点修复 → `Sol medium`<br>2. 常规方案与实现 → `Sol high`<br>3. 已识别的复杂实现或高风险改动 → `Sol xhigh` | 按改动复杂度与风险选择档位；发现超出当前档位驾驭范围时升级至 `xhigh` 或转入局部复核 / 完整红蓝。 |
| 局部复核（Local Reviewer） | 1. **首选**：Google 官方 `agy` 的 **Orchestrator**（独立只读会话；规划模型可选时从 `Neon Medium` 起步，推演复杂状态升至 `Neon High`，用 `agy models` 核对）<br>2. **次选兜底**：新的独立只读会话（允许与实现者同模型） | 仅在 AGY Orchestrator 不可用且无指定 reviewer 时使用次选；交付时须注明实际 reviewer 与核实结果。正式红蓝中的 Gemini 席位**不得**用本条兜底。 |
| 完整红蓝 · Main 与方案作者 / 返修 | 原生 Codex · `<审查模型>` · `max` | 由部署环境核定审查模型并锁入 Run 检查点，全程不降档。 |
| 完整红蓝 · 第一组（Gemini 红 / 蓝） | Google 官方 `agy` → 授权账号下实际可用的 **Gemini**（两位并行盲审） | 必须先取得两份绑定同 `candidate_id` 的 `PASS` 才放行第二组；遇限额仅按 AGY 选号规则换号重试，禁止静默切至非 Gemini 模型。 |
| 完整红蓝 · 第二组（Astra 红 / 蓝） | 原生 Codex · 部署指定的 **Astra** 型号 · `max` | 仅在第一组双 `PASS` 后启动，独立复核冻结原始材料，不读第一组报告。 |
| 完整红蓝 · 实现与代码返修 | 原生 Codex · `<实现模型>` · `max` | 仅消费已批准方案 ID；实现者不得签审自己的代码。 |
| 简单执行（机械子任务） | 1. **确定性本地脚本优先**（`check_review_risk.py`、`check_acceptance.py`、`agy_quota.py`、`publish_round.py`、`cleanup_projects.py`）<br>2. **限定文本理解** → 部署可用 `Sol low`（有工具分流时常规摘要才用 `Sol medium`）<br>3. **授权 API 执行** → 部署选定的 OpenAI API provider 与实际模型选择器 | 优先不消耗 LLM；API 通道异常时按下方故障恢复顺序回退原生 Codex。 |

### AGY 账号选择与 OpenAI API 异常回退优先级

- **AGY 账号选择优先级**（见 [AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.zh-CN.md)）：
  1. 当前官方 `agy` 已登录账号若在部署者授权列表中，且目标 Gemini 池的**所有适用窗口**（如 `5h` 与 `weekly`）剩余额度均 `> 0` → **优先沿用**。
  2. 否则按授权列表顺序选择下一个所有适用窗口均 `> 0` 的账号，并在实际启动器上下文重新核对账号与模型额度（`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py ...`）。
  3. 若列表中所有授权账号均无可用额度 → 保留现场与未完成门禁，标记 `BLOCKED` 等待恢复。
- **OpenAI API 异常恢复优先级**（见 [OpenAI API 异常恢复](.agents/skills/orca-redblue/references/formal-review.zh-CN.md#openai-api-异常恢复)）：
  1. 任务使用 OpenAI API 遇额度耗尽、限流、连接中断或服务错误时，先对账已有回执与远端状态，确认原尝试已结束或隔离。
  2. 默认切回**原生 Codex**，在同一 Run、同一 Task 下通过新 Dispatch 接续，严格保持原有模型与推理档位。
  3. 若原生 Codex 无法执行所要求模型/档位，或通道持续不可用 → 保留已完成工作并标记 `BLOCKED`。

### 离线盲测中的降档探索顺序

只有在明确开展[同候选路由盲测](.agents/skills/orca-redblue/references/route-evaluation.zh-CN.md)时，才允许按以下顺序依次对比，未证实等效前不得用于正式基线：

1. 仅从 `risk = standard` 候选抽取脱敏包，先对比将 Codex 蓝方从 `Astra max` 调整为 `Sol high`。
2. 仅当常规实现的 `Sol high` 配置已单独验证通过后，再进一步评估用 `Sol xhigh` 担任常规代码红方。
3. 当实现本身使用了 `Sol xhigh` 或 `max` 时，**保留 `Astra` 强红审**。

## Agent 一览

根目录的 `agents/` 指向 Skill 内随包安装的角色目录。派工时，Main 将对应角色的 Markdown 正文与本次输入、验收条件一起写进 Task 规格。正式 reviewer 各自收到同一冻结候选的独立只读快照和自己的角色说明。

| 角色 | 接手时机 | 交回结果 |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.zh-CN.md) | 收到开发需求或续跑交接 | 风险决策、证据裁定和交付记录。 |
| [方案作者](.agents/skills/orca-redblue/references/agents/planner.zh-CN.md) | 完整红蓝的方案阶段与方案返修 | 可冻结、可验收的方案。 |
| [实现者](.agents/skills/orca-redblue/references/agents/implementer.zh-CN.md) | 方案签审通过后与代码返修 | 改动、模块分组和对应的验证结果。 |
| [局部复核 reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.zh-CN.md) | 一个具体风险需要独立判断 | 针对该问题的可核实发现。 |
| [Gemini 红方](.agents/skills/orca-redblue/references/agents/gemini-red.zh-CN.md) | 方案或代码候选进入第一组签审 | 反例、失效路径、回归及带证据的结论。 |
| [Gemini 蓝方](.agents/skills/orca-redblue/references/agents/gemini-blue.zh-CN.md) | 与 Gemini 红方并行 | 验收条件和证据的逐项核对及结论。 |
| [Astra 红方](.agents/skills/orca-redblue/references/agents/astra-red.zh-CN.md) | 同一候选的两份 Gemini 回执通过后 | 独立复核反例、失效路径和回归。 |
| [Astra 蓝方](.agents/skills/orca-redblue/references/agents/astra-blue.zh-CN.md) | 与 Astra 红方并行 | 独立复核验收条件、实际入口和证据。 |
| [简单执行](.agents/skills/orca-redblue/references/agents/simple-execution.zh-CN.md) | 有可用脚本或范围明确的机械子任务 | 摘要、字段核对或计数及其来源。 |

各角色的 provider、模型与档位按实际部署和 Run 约定核对。[正式角色与路由](.agents/skills/orca-redblue/references/formal-review.zh-CN.md#角色与路由)

## 参考

- 路由选择和本地风险检查。[风险分级](.agents/skills/orca-redblue/references/risk-routing.zh-CN.md)
- 正式 Gemini 审查的额度核对和任务重启。[AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.zh-CN.md)
- 缺陷核实、返修派工与逐轮归档。[迭代记录](.agents/skills/orca-redblue/references/iteration-history.zh-CN.md)
- 在同一候选上对比审查配置。[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.zh-CN.md)
- 试跑与审查 Run 生成的临时项目盘点、隐藏与注销。[临时项目清理](.agents/skills/orca-redblue/references/project-cleanup.zh-CN.md)
- 可选本机扩展（不包含在默认 Skill 中）：[Cockpit Tools AGY 选号辅助](extensions/agy-cockpit-accounts/SKILL.zh-CN.md)
