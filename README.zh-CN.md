[English](README.md) | 中文

# Orca Orchestrator

`orca-redblue` 是给 Orca Main 使用的开发与审查技能。Main 接收需求，按风险选择直接实现、局部复核或完整红蓝审查。

[安装说明](INSTALL.zh-CN.md) · [技能入口 (EN)](.agents/skills/orca-redblue/SKILL.md) · [完整红蓝流程 (EN)](.agents/skills/orca-redblue/references/formal-review.md)

> Skill 内部规范、角色正文与参考文档统一以英文单一版本维护；顶层 `README` 与 `INSTALL` 提供中英文双语导读。

## 使用

在目标仓库的 Orca Codex 会话中调用 `$orca-redblue`，附上原始需求、验收条件和约束。

| 路径 | 适用场景 | 如何推进 |
| --- | --- | --- |
| 直接实现 | 目标清楚、可回退，能从正常入口验收 | 当前 agent 实现、验证并交付。 |
| 局部复核 | 有一个值得独立判断的具体风险 | Main 优先交给 AGY Orchestrator 只读复核，核实结论并完成交付。 |
| 完整红蓝 | 用户或仓库要求完整签审，或关键方案需要独立审查 | 方案四方通过后才能实现，代码完成必要测试和四方签审后才能交付。 |

简单改动由一个 agent 直接完成。需要分阶段交付的功能由 **Astra 6.3 Persistent** 担任 Main，协调相互依赖的工作。审查深度按风险另行选择，多阶段功能也可以直接实现或只做局部复核。只有完整红蓝审查创建 Run。续跑沿用原有模型、顺序和有效回执。

## 何时结束迭代

[功能交付规则](.agents/skills/orca-redblue/references/feature-delivery.md)以用户从正常入口得到的结果为准。约定功能可用、必要测试和审批通过、没有阻塞缺陷或影响验收的证据缺口时，Main 交付并停止。

- **P0/P1** 包括严重损害、核心流程不可用、实质回归和违反明确需求。核实后集中返修。用户明确要求的视觉细节也属于验收范围。
- **P2/P3** 包括可选体验改进和个人偏好。Main 可以直接归档。审查已完成且只有建议时，reviewer 返回 `PASS`。
- **缺少必要证据** 时，在同一候选上定向补验。只补缺失的签审，Main 不能代签。

例如，手动刷新与后台同步重叠时，既要验证发起人看到的结果，也要核对最终保存的数据。复验原触发条件、受同一根因影响的其他入口和原本正常的顺序。同一问题两次修复后仍未解决，第三次修复前先做独立裁决。仅剩可选建议时无需追加一轮审查。

正式流程的方案和代码阶段都先并行派 **Gemini 红蓝**。同一候选双通过且阻塞疑点结清后，再并行派 **Astra 6.3 红蓝**。候选变化后按原顺序重新签审，重点检查改动及其影响。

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
    Resume --> ResumeGate(["保留原路由，仅推进未完成的步骤"])

    EntryType -->|"新开发需求"| Scope["确认用户结果与必要约束"]
    Scope --> MainRoute{"需要协调多个交付阶段？"}
    MainRoute -->|"是"| FeatureMain["Main · Astra 6.3 persistent"]
    MainRoute -->|"否"| Single["当前 agent · 可选时用 Sol medium"]
    FeatureMain --> RouteChoice{"风险或明确要求需要哪种审查？"}
    Single --> RouteChoice

    RouteChoice -->|"直接实现"| DirectWork["在当前任务完成实现与自测"]
    DirectWork --> DirectVerify["从正常入口验收"]
    DirectVerify --> DirectDone(["按授权提交、推送并交付"])

    RouteChoice -->|"局部复核"| LocalRev["新建独立只读会话 · 首选 AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main 核实实际影响，修复阻塞缺陷并验证集成结果"]
    MainVerifyLocal --> LocalDone(["按授权提交、推送并交付"])

    RouteChoice -->|"完整红蓝"| RunCreate["Main · Astra 6.3 persistent · 创建 Run 并记录路由、基线与授权"]
    RunCreate --> PlanGate

    subgraph PlanGate["方案阶段（Plan Gate）"]
        PlanAuthor["方案作者 · Astra 6.3 max 产出方案"] --> FreezePlan["Main 冻结方案 candidate_id 与隔离只读快照"]
        FreezePlan --> PlanGroup1["第一组并行盲审 · Gemini 红方 & Gemini 蓝方 (agy)"]
        PlanGroup1 --> PlanG1Check{"双份回执绑定同 ID 且均为 PASS？"}
        PlanG1Check -->|"AGY 限额"| PlanG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        PlanG1Check -->|"缺证据"| PlanEvidence["派发针对性验证 · 暂停当前门禁"]
        PlanG1Check -->|"复杂冲突"| PlanAdjudication["另开 Astra 6.3 max 会话裁决 · 暂停当前门禁"]
        PlanG1Check -->|"其他阻塞"| PlanG2Blocked
        PlanG1Recover --> PlanG1Wait(["阻断等待恢复"])
        PlanG1Check -->|"已确认 P0 或 P1"| PlanRework["方案作者返修并生成新 candidate_id"]
        PlanRework --> FreezePlan
        PlanG1Check -->|"是 · 双 PASS"| PlanGroup2["第二组并行盲审 · Astra 6.3 红蓝 (max)"]
        PlanGroup2 --> PlanG2Check{"双份回执均为 PASS 且无阻塞项？"}
        PlanG2Check -->|"缺证据"| PlanEvidence
        PlanG2Check -->|"复杂冲突"| PlanAdjudication
        PlanG2Check -->|"其他阻塞"| PlanG2Blocked(["保留现场与已核实回执 · BLOCKED"])
        PlanG2Check -->|"已确认 P0 或 P1"| PlanRework
        PlanG2Check -->|"是 · 方案四方通过"| PlanApproved["锁定已批准方案 ID"]
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["代码阶段（Code Gate）"]
        CodeImpl["实现者 · Sol 6.2 high 或 xhigh · 隔离工作树中实现并验证"] --> CodeRisk["代码补丁风险复检 · check_review_risk.py --stage code"]
        CodeRisk --> FreezeCode["Main 冻结代码 candidate_id、补丁与脱敏测试证据"]
        FreezeCode --> CodeGroup1["第一组并行盲审 · Gemini 红方 & Gemini 蓝方 (agy)"]
        CodeGroup1 --> CodeG1Check{"双份回执绑定同 ID 且均为 PASS？"}
        CodeG1Check -->|"AGY 限额"| CodeG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        CodeG1Check -->|"缺证据"| CodeEvidence["派发针对性验证 · 暂停当前门禁"]
        CodeG1Check -->|"复杂冲突"| CodeAdjudication["另开 Astra 6.3 max 会话裁决 · 暂停当前门禁"]
        CodeG1Check -->|"其他阻塞"| CodeG2Blocked
        CodeG1Recover --> CodeG1Wait(["阻断等待恢复"])
        CodeG1Check -->|"已确认 P0 或 P1"| ScopeChanged1{"方案或验收有变？"}
        ScopeChanged1 -->|"是"| PlanRework
        ScopeChanged1 -->|"否"| CodeRework["实现者返修并重跑必要测试"]
        CodeRework --> CodeRisk
        CodeG1Check -->|"是 · 双 PASS"| CodeGroup2["第二组并行盲审 · Astra 6.3 红蓝 (max)"]
        CodeGroup2 --> CodeG2Check{"双份回执均为 PASS 且无阻塞项？"}
        CodeG2Check -->|"缺证据"| CodeEvidence
        CodeG2Check -->|"复杂冲突"| CodeAdjudication
        CodeG2Check -->|"其他阻塞"| CodeG2Blocked(["保留现场与已核实回执 · BLOCKED"])
        CodeG2Check -->|"已确认 P0 或 P1"| ScopeChanged2{"方案或验收有变？"}
        ScopeChanged2 -->|"是"| PlanRework
        ScopeChanged2 -->|"否"| CodeRework
        CodeG2Check -->|"是 · 代码四方通过"| CodeApproved["代码签审通过"]
    end

    CodeApproved --> Delivery

    subgraph Delivery["交付与收尾（Delivery）"]
        Collect8["核对方案 + 代码共 8 份匹配 PASS 回执及必要测试"] --> Publish["归档可选建议，仅在获授权时发布"]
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
    participant Main as Orca Main (Astra 6.3 persistent)
    participant Author as 方案作者 / 实现者 (Codex)
    participant GRed as Gemini 红方 (agy)
    participant GBlue as Gemini 蓝方 (agy)
    participant ARed as Astra 红方 (Astra 6.3 max)
    participant ABlue as Astra 蓝方 (Astra 6.3 max)
    participant Judge as 复杂裁决 (Astra 6.3 max)
    participant Repo as 业务仓库 / 远端 / 通知

    User->>Main: 提交需求、验收条件与约束 ($orca-redblue)
    Main->>Main: 风险预检 (check_review_risk.py) & orca run-create

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: 方案阶段（Plan Gate）
        Main->>Author: 派发方案任务 (Astra 6.3 max)
        Author-->>Main: 返回完整方案草稿
        Main->>Main: 冻结方案 candidate_id 与只读盲审快照

        par 第一组并行盲审（方案）
            Main->>GRed: 只读快照 + Gemini 红方职责
            Main->>GBlue: 只读快照 + Gemini 蓝方职责
        end
        GRed-->>Main: 方案回执（反例 / 失效路径 / 结论）
        GBlue-->>Main: 方案回执（逐项验收核对 / 结论）

        alt AGY 限额
            Main->>Main: 按 AGY 规则恢复受影响的任务
        else 确认违反验收条件
            Main->>Author: 返修方案并对新候选重审
        else 缺证据或其他阻塞
            Main->>Main: 暂停门禁，按需派发针对性验证
        else 复杂证据冲突待裁决
            Main->>Judge: 为当前方案候选另开只读裁决任务
            Judge-->>Main: 返回对应疑点的裁决和原始证据
        else 双 Gemini 均对同一候选给出 PASS 且阻塞已结清
            par 第二组并行盲审（方案）
                Main->>ARed: 同一只读快照 + Astra 红方职责
                Main->>ABlue: 同一只读快照 + Astra 蓝方职责
            end
            ARed-->>Main: 方案独立复核回执
            ABlue-->>Main: 方案独立复核回执
            Note over Main: Astra 的疑点和缺陷按同样流程处理。四方回执匹配且阻塞结清后锁定方案 ID。
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: 代码与交付阶段（Code Gate & Delivery）
        Main->>Author: 派发实现任务 (Sol 6.2 high 或 xhigh · 隔离 child worktree)
        Author-->>Main: 交回按模块分组的代码改动与测试证据
        Main->>Main: 代码风险复检 (--stage code)、核对入口并冻结代码 candidate_id

        par 第一组并行盲审（代码）
            Main->>GRed: 冻结补丁 + 测试证据 + Gemini 红方职责
            Main->>GBlue: 冻结补丁 + 测试证据 + Gemini 蓝方职责
        end
        GRed-->>Main: 代码回执（反例 / 回归 / 结论）
        GBlue-->>Main: 代码回执（入口 / 证据核对 / 结论）

        alt AGY 限额
            Main->>Main: 按 AGY 规则恢复受影响的任务
        else 确认违反验收条件
            Main->>Author: 返修代码，范围变化时回到方案门
        else 缺证据或其他阻塞
            Main->>Main: 暂停门禁，按需派发针对性验证
        else 复杂证据冲突待裁决
            Main->>Judge: 为当前代码候选另开只读裁决任务
            Judge-->>Main: 返回对应疑点的裁决和原始证据
        else 双 Gemini 均对同一候选给出 PASS 且阻塞已结清
            par 第二组并行盲审（代码）
                Main->>ARed: 同一冻结代码包 + Astra 红方职责
                Main->>ABlue: 同一冻结代码包 + Astra 蓝方职责
            end
            ARed-->>Main: 代码独立复核回执
            ABlue-->>Main: 代码独立复核回执
            Note over Main: Astra 的疑点和缺陷按同样流程处理。
        end

        opt 方案与代码均通过，且必要测试匹配最终候选
            Main->>Main: 核对方案与代码共 8 份匹配 PASS 及最终测试结果
            Main->>Repo: 按模块核对改动，仅在获授权时发布
            Main->>Main: 停止阶段后台命令、worker-release、清理临时项目
            Main->>Repo: 按 run_id 去重发送授权通知（或仅 Main 预览）
            Main-->>User: 交付最终候选、提交记录、验证结果与通知状态
        end
    end
```

## 模型选择优先级顺序

### 全局优先级（从高到低）

续跑遵循原 Run 约定。新工作优先遵守用户和仓库的显式要求。在执行环境核实实际 provider、模型和推理档位。模型目录和启动参数只能证明可选配置。正式路由不符时，暂停受影响的签审。参见[正式角色与路由](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing)。

| 工作 | 默认配置 | 适用范围 |
| --- | --- | --- |
| 简单改动或限定文本任务 | `gpt-6.2-sol` · `medium` | 简单需求由一个 agent 完成。机械工作优先用脚本。 |
| 多阶段 Main，含正式 Run | `gpt-6.3-astra` · `persistent` | 持续协调到验收完成。只有 Main 使用此档位。 |
| 方案作者与返修 | `gpt-6.3-astra` · `max` | 提供可独立签审的方案。 |
| 实现与代码返修 | `gpt-6.2-sol` · `high` 或 `xhigh` | 复杂工作用 `xhigh`。实现者不能签审自己的改动。 |
| 局部复核 | 官方 AGY Orchestrator | 独立核实一个问题。优先 Neon Medium，复杂状态用 High。不可用且无指定 reviewer 时才换独立会话。 |
| 正式第一组 | 官方 `agy` · 可用 Gemini | 红蓝独立审查，同一候选双通过后再启动第二组。 |
| 正式第二组 | `gpt-6.3-astra` · `max` | 红蓝独立审查，仅接触各自的隔离材料。 |
| 复杂裁决 | `gpt-6.3-astra` · `max` | 另开只读会话处理实质争议或同因重复返修。 |

正式流程在方案派工前和冻结代码时检查[六项风险事实](.agents/skills/orca-redblue/references/risk-routing.md)。资料未知、敏感信号和同因多次返修会提高核验力度。缺陷是否阻塞取决于实际影响和证据。

### AGY 账号选择与 OpenAI API 异常回退优先级

- **AGY 账号选择优先级**（见 [AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)）：
  1. 当前官方 `agy` 已登录账号若在部署者授权列表中，且目标 Gemini 池的**所有适用窗口**（如 `5h` 与 `weekly`）剩余额度均 `> 0` → **优先沿用**。
  2. 否则按授权列表顺序选择下一个所有适用窗口均 `> 0` 的账号，并在实际启动器上下文重新核对账号与模型额度（`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py ...`）。
  3. 若列表中所有授权账号均无可用额度 → 保留现场与未完成门禁，标记 `BLOCKED` 等待恢复。
- **OpenAI API 异常恢复优先级**（见 [OpenAI API 异常恢复](.agents/skills/orca-redblue/references/formal-review.md#openai-api-exception-recovery)）：
  1. 任务使用 OpenAI API 遇额度耗尽、限流、连接中断或服务错误时，先对账已有回执与远端状态，确认原尝试已结束或隔离。
  2. 默认切回**原生 Codex**，在同一 Run、同一 Task 下通过新 Dispatch 接续，严格保持原有模型与推理档位。
  3. 若原生 Codex 无法执行所要求模型/档位，或通道持续不可用 → 保留已完成工作并标记 `BLOCKED`。

### 离线盲测中的降档探索顺序

只有在明确开展[同候选路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)时，才允许按以下顺序依次对比，未证实等效前不得用于正式基线：

1. 仅从 `risk = standard` 候选抽取脱敏包，先对比将 Codex 蓝方从 `Astra 6.3 max` 调整为 `Sol high`。
2. 仅当常规实现的 `Sol high` 配置已单独验证通过后，再进一步评估用 `Sol xhigh` 担任常规代码红方。
3. 当实现本身使用了 `Sol xhigh` 或 `max` 时，**保留 Astra 6.3 `max` 红审**。

## Agent 一览

根目录的 `agents/` 指向 Skill 内随包安装的角色目录。派工时，Main 将对应角色的 Markdown 正文与本次输入、验收条件一起写进 Task 规格。正式 reviewer 各自收到同一冻结候选的独立只读快照和自己的角色说明。

| 角色 | 接手时机 | 交回结果 |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.md) | 收到开发需求或续跑交接 | 派工、回执核对、门禁决定和交付记录。 |
| [复杂裁决](.agents/skills/orca-redblue/references/agents/adjudicator.md) | 需要解决影响验收的争议或同因多次返修 | 对应候选和疑点的裁决、原始证据及待验证条件。 |
| [方案作者](.agents/skills/orca-redblue/references/agents/planner.md) | 完整红蓝的方案阶段与方案返修 | 可冻结、可验收的方案。 |
| [实现者](.agents/skills/orca-redblue/references/agents/implementer.md) | 方案签审通过后与代码返修 | 改动、模块分组和对应的验证结果。 |
| [局部复核 reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.md) | 一个具体风险需要独立判断 | 针对该问题的可核实发现。 |
| [Gemini 红方](.agents/skills/orca-redblue/references/agents/gemini-red.md) | 方案或代码候选进入第一组签审 | 反例、失效路径、回归及带证据的结论。 |
| [Gemini 蓝方](.agents/skills/orca-redblue/references/agents/gemini-blue.md) | 与 Gemini 红方并行 | 验收条件和证据的逐项核对及结论。 |
| [Astra 红方](.agents/skills/orca-redblue/references/agents/astra-red.md) | 同一候选的两份 Gemini 回执通过后 | 独立复核反例、失效路径和回归。 |
| [Astra 蓝方](.agents/skills/orca-redblue/references/agents/astra-blue.md) | 与 Astra 红方并行 | 独立复核验收条件、实际入口和证据。 |
| [简单执行](.agents/skills/orca-redblue/references/agents/simple-execution.md) | 有可用脚本或范围明确的机械子任务 | 摘要、字段核对或计数及其来源。 |

各角色的 provider、模型与档位按实际部署和 Run 约定核对。[正式角色与路由](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing)

## Benchmark 与 12 月 4 日版本

[功能交付评测](benchmark/README.md)对比 12 月 4 日、7 日和 12 日的 Skill。每个项目连续交付两次需求，另有四对独立判断题。在仓库根目录运行 `python3 -B -m benchmark calibrate` 可离线校准。只有显式执行 `run` 才会发送模型请求。

[多模块返修评测](benchmark/repair/README.md)统一使用 Astra 6.3 Persistent 作为 Main，检查修复后追加功能、矛盾审查意见、证据缺失和两次返修后同根问题复发。运行 `python3 -B -m benchmark.repair calibrate` 可离线校准。

带说明的发布标签 [orca-redblue-2026-12-04](https://github.com/zkhCreator/orca-orchestrator/tree/orca-redblue-2026-12-04) 指向 12 月 4 日原始提交 `77b7839`。无需切换分支即可通过 `git show orca-redblue-2026-12-04:.agents/skills/orca-redblue/SKILL.md` 查看当时的入口。

## 参考（以下 Skill 规范以英文单一版本维护）

- [功能交付回放](docs/iterations/orca-redblue/feature-review-replay.md)用于检验返修、补验、签审与停止时机。
- 路由选择和本地风险检查。[风险分级](.agents/skills/orca-redblue/references/risk-routing.md)
- 正式 Gemini 审查的额度核对和任务重启。[AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)
- 缺陷核实、返修派工与逐轮归档。[迭代记录](.agents/skills/orca-redblue/references/iteration-history.md)
- 在同一候选上对比审查配置。[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)
- 试跑与审查 Run 生成的临时项目盘点、隐藏与注销。[临时项目清理](.agents/skills/orca-redblue/references/project-cleanup.md)
