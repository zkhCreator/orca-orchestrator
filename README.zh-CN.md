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

新的完整红蓝 Run 默认由 **Sol `medium`** 担任 Main，负责派工、收回执与门禁推进，并按[收敛控制与放行门禁](.agents/skills/orca-redblue/references/convergence.md)执行防发散约束。建单前先运行 7 项风险分级检查（`check_review_risk.py`，输出 `"profile": "invariant_driven" | "standard"` 与分级治理档位 `"governance_tier": "L1_standard" | "L2_scoped_invariant" | "L3_full_contract"`，`--legacy-v1` 仅用于恢复旧版 Run）与范围拆分阈值（涉及 `>= 3` 个高风险子系统、补丁 `> 120 KB`、`> 15` 个文件或 `> 1,500` 改动行则建议拆分）。对于可逆/局部的高维逻辑与状态机，**`L2_scoped_invariant`（`scoped_lite`）**仅使用单源精简规范或分表 `tables[]` 增量契约，配合实现者编写的可执行 Reference Oracle / PBT / MBT 验证（`matrix_evidence_sha256`、`matrix_case_count >= 1`），无需强行起独立 `Spec-to-Test Author` 测试锁；仅在涉及不可逆访问/数据/公共契约风险或同根返修 `>= 2` 轮时进入 **`L3_full_contract`（`enforced`）**，启用分表 `tables[]` [版本化决策契约](.agents/skills/orca-redblue/references/decision-contract.md)（`check_decision_contract.py` 执行 `G0`–`G4`、单源 `render-md` 渲染、复杂度坏味道告警与 `--strict-complexity`、以及 `hold_clarification` 定向 Grill-me）、契约切片对齐（`slice_id` 与跨切片集成验证）及隔离的[契约测试作者](.agents/skills/orca-redblue/references/agents/test-author.md)哈希锁（`locked_test_contract_sha256 == observed_test_contract_sha256`；私改测试阻断于 `test_contract_sha256_mismatch`，真实冲突走 `spec_test_dispute` → `hold_dispute` / `max_test_contract_disputes = 1`）。两个 `invariant_driven` 档位均每轮校验矩阵/Oracle 证据，并在第 2 轮起强制将受损不变量收口至共享实现并交付兄弟分支审计表（`sibling_audit_sha256`、`audited_sibling_branches`），由 `check_convergence.py` 通过 `hold_prerequisite`、`hold_clarification`、`hold_incomplete_review` 与 `preflight`（`--snapshot-budget-kb`、`--decision-contract` 冗余规范与复杂度预算）机检门禁；若已审范围零 `P0`/`P1` 仅缺具体验收案例，可用 `CONDITIONAL_PASS_PENDING_EVIDENCE` 暂停在 `hold_evidence_gap`，通过 `check_acceptance.py` 与 `supplemental_evidence_closures` 确定性闭环（全 `MATCH` 直接 `satisfied_evidence_closed` 免重跑审查，任何 `MISMATCH` 直接转入代码返修）。未解决的复杂证据冲突、`P1` 严重度争议或 `spec_test_dispute` 均交给同一 Run 内[独立的 `max` 会话](.agents/skills/orca-redblue/references/formal-review.md#complex-adjudication)裁决。首轮先并行派 Gemini 红、蓝方，再并行派 Astra 红、蓝方审阅全量冻结输入（补丁 `> 64 KB` 仅走只读快照与清单）；仅确认的 `P0`/`P1` 缺陷阻断放行（`P2`/`P3` 记为 Deferred Follow-ups）。第 2 轮起采用**增量复审**并由**打回组优先**收敛，收口前再由第一组对累计增量做一次最终确认；触发轮次或收敛熔断时暂停在**收敛决策门**交由用户裁决（含 `max_test_contract_disputes = 1`）。

## 全链路 UML

### 端到端主流程（UML 活动图）

```mermaid
flowchart TD
    Start(["收到请求 · $orca-redblue"]) --> EntryType{"入口类型"}

    EntryType -->|"首次部署 / 预检"| Preflight["核对仓库规则、orca/codex/agy 状态、模型目录与隔离能力"]
    Preflight --> PreflightReport(["只读汇报预检结果 · 不创建 Run 或 Task"])

    EntryType -->|"临时项目清理"| CleanupOnly["运行 cleanup_projects.py 预览与归属核对"]
    CleanupOnly --> CleanupEnd(["注销或隐藏临时项目并复核状态"])

    EntryType -->|"原 Run 续跑"| Resume["用 run_id 对账 Task、Worker、已有回执及可选收敛覆盖授权"]
    Resume --> ResumeGate{"未完成门禁"}
    ResumeGate -->|"方案门未完"| PlanPrereq
    ResumeGate -->|"代码门未完"| CodePrereq
    ResumeGate -->|"仅待交付收尾"| CrossSlice

    EntryType -->|"新开发需求"| RiskAssess["风险分级 · check_review_risk.py 与 7 项业务事实"]
    RiskAssess --> RouteChoice{"选择执行路径"}

    RouteChoice -->|"直接实现"| DirectWork["当前 agent 按复杂度选 Sol medium / high / xhigh 修改并自测"]
    DirectWork --> DirectVerify["从正常入口验收"]
    DirectVerify --> DirectDone(["按授权提交、推送并交付"])

    RouteChoice -->|"局部复核"| LocalRev["新建独立只读会话 · 首选 AGY Orchestrator"]
    LocalRev --> MainVerifyLocal["Main 核实复核结论、修复并从入口验证"]
    MainVerifyLocal --> LocalDone(["按授权提交、推送并交付"])

    RouteChoice -->|"完整红蓝"| ScopeSplit{"超大改动或 3+ 独立子系统？"}
    ScopeSplit -->|"采纳拆分建议"| SplitRuns["按模块边界拆为可独立验收的多个 Run / PR"]
    SplitRuns --> RunCreate
    ScopeSplit -->|"边界可控或确认整包评审"| RunCreate["Main · Sol medium · 创建 Run 并记录路由、基线与通知授权"]
    RunCreate --> PlanGate

    subgraph PlanGate["方案阶段（Plan Gate）"]
        PlanAuthor["方案作者 · Codex 审查模型 max 产出方案（invariant_driven 含正交不变量规范）"] --> FreezePlan["Main 冻结方案 candidate_id、invariant_spec_sha256 与隔离快照"]
        FreezePlan --> PlanPrereq{"前置契约核验 · check_convergence.py"}
        PlanPrereq -->|"缺 invariant_spec_sha256"| PlanHoldPrereq["暂停 · hold_prerequisite -> 补齐规范"]
        PlanHoldPrereq --> FreezePlan
        PlanPrereq -->|"就绪"| PlanReviewEntry{"首轮全量或打回组优先增量？"}
        PlanReviewEntry -->|"首轮或第一组打回"| PlanGroup1["第一组并行盲审 · Gemini 红方 & 蓝方 (agy)"]
        PlanReviewEntry -->|"第 2+ 轮第二组打回"| PlanGroup2["第二组并行盲审 · Astra 红方 & 蓝方 (Codex max)"]
        PlanGroup1 --> PlanG1Check{"第一组 P0/P1 门禁 · check_convergence.py"}
        PlanG1Check -->|"AGY 限额"| PlanG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        PlanG1Check -->|"缺证据"| PlanEvidence["派发针对性验证 · 暂停当前门禁"]
        PlanG1Check -->|"冲突或 P1 争议"| PlanAdjudication["另开 max 会话裁决 · 暂停当前门禁"]
        PlanG1Check -->|"其他阻塞"| PlanBlocked(["保留现场与已核实回执 · BLOCKED"])
        PlanG1Recover --> PlanG1Wait(["阻断等待恢复"])
        PlanG1Check -->|"确认 P0/P1 或升档 invariant_driven"| PlanBreaker{"是否触发熔断器？"}
        PlanG1Check -->|"0 P0/P1 · 记录 P2/P3"| PlanG1Done{"第二组是否也已满足？"}
        PlanG1Done -->|"否 · 进入第二组"| PlanGroup2
        PlanG1Done -->|"是 · 最终确认完成"| PlanApproved["锁定已批准方案 ID 并冻结范围"]
        PlanGroup2 --> PlanG2Check{"第二组 P0/P1 门禁 · check_convergence.py"}
        PlanG2Check -->|"缺证据"| PlanEvidence
        PlanG2Check -->|"冲突或 P1 争议"| PlanAdjudication
        PlanG2Check -->|"其他阻塞"| PlanBlocked
        PlanG2Check -->|"确认 P0/P1 或升档 invariant_driven"| PlanBreaker
        PlanBreaker -->|"触发（3 轮 / 同根 2 轮 / 非单调 / 2 次基建故障）"| PlanDecision(["暂停于收敛决策门 · 4 项人工裁决"])
        PlanBreaker -->|"预算内"| PlanRework["方案作者最小化定向返修并冻结增量包"]
        PlanRework --> FreezePlan
        PlanG2Check -->|"0 P0/P1 · 记录 P2/P3"| PlanG2Done{"第一组是否已绑定最终 ID？"}
        PlanG2Done -->|"是 · 首轮通过"| PlanApproved
        PlanG2Done -->|"否 · 第 2+ 轮最终确认"| PlanGroup1
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["代码阶段（Code Gate · 按方案 slice_id 对齐）"]
        CodeBridge["契约测试作者 · Codex max 编写哈希锁定矩阵测试（需要时先冻结极简契约骨架）"] --> CodeLock["Main 经 check_convergence.py test-contract-hash 锁定 locked_test_contract_sha256"]
        CodeLock --> CodeImpl["实现者 · Codex 实现模型 max 按 slice_id 实现并运行锁定矩阵测试"]
        CodeImpl --> CodePreflight["风险复检与磁盘/载荷预检 · check_convergence.py preflight"]
        CodePreflight --> FreezeCode["Main 冻结代码 ID、测试锁/矩阵/兄弟审计摘要与全量或增量包"]
        FreezeCode --> CodeDispute{"存在未决 spec_test_dispute？ · check_convergence.py"}
        CodeDispute -->|"争议超上限"| CodeDecision
        CodeDispute -->|"未决争议 · hold_dispute"| CodeAdjudicateTest["复杂裁决 max 裁定 resolved_update_test / resolved_fix_code"]
        CodeAdjudicateTest -->|"resolved_update_test"| CodeAuthorUpdate["契约测试作者仅修订争议断言，Main 重新锁定 SHA-256"]
        CodeAuthorUpdate --> CodeImpl
        CodeAdjudicateTest -->|"resolved_fix_code"| CodeImpl
        CodeDispute -->|"无未决争议"| CodePrereq{"前置摘要核验 · check_convergence.py"}
        CodePrereq -->|"缺项或测试锁不匹配 · hold_prerequisite"| CodeHoldPrereq["暂停 · hold_prerequisite -> 实现者 / 测试作者补齐证据"]
        CodeHoldPrereq --> CodePreflight
        CodePrereq -->|"就绪"| CodeReviewEntry{"首轮全量或打回组优先增量？"}
        CodeReviewEntry -->|"首轮或第一组打回"| CodeGroup1["第一组并行盲审 · Gemini 红方 & 蓝方 (agy)"]
        CodeReviewEntry -->|"第 2+ 轮第二组打回"| CodeGroup2["第二组并行盲审 · Astra 红方 & 蓝方 (Codex max)"]
        CodeGroup1 --> CodeG1Check{"第一组 P0/P1 门禁 · check_convergence.py"}
        CodeG1Check -->|"AGY 限额"| CodeG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        CodeG1Check -->|"缺证据"| CodeEvidence["派发针对性验证 · 暂停当前门禁"]
        CodeG1Check -->|"冲突或 P1 争议"| CodeAdjudication["另开 max 会话裁决 · 暂停当前门禁"]
        CodeG1Check -->|"其他阻塞"| CodeBlocked(["保留现场与已核实回执 · BLOCKED"])
        CodeG1Recover --> CodeG1Wait(["阻断等待恢复"])
        CodeG1Check -->|"确认 P0/P1"| CodeBreaker{"是否触发熔断器？"}
        CodeG1Check -->|"0 P0/P1 · 记录 P2/P3"| CodeG1Done{"第二组是否也已满足？"}
        CodeG1Done -->|"否 · 进入第二组"| CodeGroup2
        CodeG1Done -->|"是 · 最终确认完成"| CodeApproved["代码签审通过"]
        CodeGroup2 --> CodeG2Check{"第二组 P0/P1 门禁 · check_convergence.py"}
        CodeG2Check -->|"缺证据"| CodeEvidence
        CodeG2Check -->|"冲突或 P1 争议"| CodeAdjudication
        CodeG2Check -->|"其他阻塞"| CodeBlocked
        CodeG2Check -->|"确认 P0/P1"| CodeBreaker
        CodeBreaker -->|"触发（3 轮 / 同根 2 轮 / 非单调 / 2 次基建故障）"| CodeDecision(["暂停于收敛决策门 · 4 项人工裁决"])
        CodeBreaker -->|"预算内"| ScopeFrozen{"P0/P1 方案不可行或人工重置范围？"}
        ScopeFrozen -->|"是"| PlanRework
        ScopeFrozen -->|"否 · 范围已冻结"| CodeRework["实现者收口兄弟分支、交付审计表并重跑组合矩阵"]
        CodeRework --> CodePreflight
        CodeG2Check -->|"0 P0/P1 · 记录 P2/P3"| CodeG2Done{"第一组是否已绑定最终 ID？"}
        CodeG2Done -->|"是 · 首轮通过"| CodeApproved
        CodeG2Done -->|"否 · 第 2+ 轮最终确认"| CodeGroup1
    end

    CodeApproved --> Delivery

    subgraph Delivery["交付与收尾（Delivery）"]
        CrossSlice["运行跨切片集成验证门禁（切片 Run 必选）"] --> Collect8["核对方案 4 + 代码 4 份匹配签审、最终测试及 Deferred Follow-ups"]
        Collect8 --> Publish["逐笔核对按模块提交 · publish_round.py 合入并推送业务分支"]
        Publish --> StopCmds["停止后台命令、worker-release 并清理过期中间快照"]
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
    participant Main as Orca Main (Sol medium)
    participant Author as 方案作者 / 实现者 (Codex max)
    participant TestAuthor as 契约测试作者 (Codex max)
    participant GRed as Gemini 红方 (agy)
    participant GBlue as Gemini 蓝方 (agy)
    participant ARed as Astra 红方 (Codex max)
    participant ABlue as Astra 蓝方 (Codex max)
    participant Judge as 复杂裁决 (Codex max)
    participant Repo as 业务仓库 / 远端 / 通知

    User->>Main: 提交需求、验收条件与约束 ($orca-redblue)
    Main->>Main: 风险检查、范围拆分检查与主机预检 (check_review_risk.py & check_convergence.py)
    Main->>Main: 通过 orca orchestration run-create 创建边界受控的 Run

    rect rgba(59, 130, 246, 0.08)
        Note over Main,ABlue: 方案阶段（首轮全量 · 第 2+ 轮增量且打回组优先 · invariant_driven 附正交规范）
        Main->>Author: 派发方案任务 (审查模型 max · 需要时可升档 invariant_driven)
        Author-->>Main: 返回方案草稿（含正交不变量规范与 slice_id DAG）
        Main->>Main: 冻结方案 ID、核验 invariant_spec_sha256 (缺则 hold_prerequisite) 与快照

        par 第一组并行盲审（方案）
            Main->>GRed: 快照 + Gemini 红方规范 (P0-P3 + 轴/不变量审计)
            Main->>GBlue: 快照 + Gemini 蓝方规范 (P0-P3 + 1:1 矩阵映射)
        end
        GRed-->>Main: 方案回执 (gemini-red · 阻断项 vs 建议项)
        GBlue-->>Main: 方案回执 (gemini-blue · 阻断项 vs 建议项)

        alt AGY 限额
            Main->>Main: 按 AGY 规则恢复受影响任务
        else 未解决冲突或 P1 严重度争议
            Main->>Judge: 针对当前方案 ID 另开只读裁决任务
            Judge-->>Main: 返回裁决结论 (confirmed_blocking / downgraded_non_blocking / ruled_out / pending)
        else 预算内确认 P0/P1 或红方升档 invariant_driven
            Main->>Author: 最小化定向返修并同步正交规范，冻结增量包
        else 触发熔断器
            Main-->>User: 暂停于收敛决策门（4 项人工选项）
        else 第一组满足 P0/P1 门禁
            par 第二组并行盲审（方案）
                Main->>ARed: 同一快照 + Astra 红方规范
                Main->>ABlue: 同一快照 + Astra 蓝方规范
            end
            ARed-->>Main: 方案回执 (astra-red)
            ABlue-->>Main: 方案回执 (astra-blue)
            Note over Main: 若第二组因 P0/P1 打回或红方升档 invariant_driven，第 2+ 轮优先重审第二组直至收敛，再由第一组做 1 次累计增量最终确认。锁定方案 ID 并冻结范围。
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: 代码与交付阶段（按 slice_id 实现 · R1+ 锁定契约测试 · R2+ 兄弟审计 · 跨切片门禁）
        Main->>Author: 若引入新边界签名，先冻结极简契约骨架
        Main->>TestAuthor: 派发隔离契约测试作者 (审查模型 max · 按 slice_id 划分)
        TestAuthor-->>Main: 交回真实路径矩阵测试文件与红灯基线证据
        Main->>Main: 运行 check_convergence.py test-contract-hash 锁定 locked_test_contract_sha256
        Main->>Author: 按 slice_id 派发实现任务 (实现模型 max · 隔离 child worktree)
        Author-->>Main: 交回切片提交、matrix_evidence_sha256 与 observed_test_contract_sha256 (或发起 spec_test_dispute)
        opt 存在未决 spec_test_dispute (hold_dispute · max_test_contract_disputes = 1)
            Main->>Judge: 派发只读裁决核对锁定测试与冻结方案
            Judge-->>Main: 返回裁决 (resolved_update_test 由测试作者重锁 | resolved_fix_code 由实现者修复)
        end
        Main->>Main: 代码风险复检、预检与 check_convergence.py 门禁（缺项或不匹配则 hold_prerequisite）

        alt 首轮或第一组打回
            par 第一组并行盲审（代码）
                Main->>GRed: 冻结包或清单 + Gemini 红方规范
                Main->>GBlue: 冻结包或清单 + Gemini 蓝方规范
            end
            GRed-->>Main: 代码回执 (gemini-red)
            GBlue-->>Main: 代码回执 (gemini-blue)
            Note over Main: 第一组通过 P0/P1 门禁后派发第二组。
        else 第二组打回后的第 2+ 轮
            par 打回组优先增量复审（第二组）
                Main->>ARed: 增量复审包 + Astra 红方规范
                Main->>ABlue: 增量复审包 + Astra 蓝方规范
            end
            ARed-->>Main: 增量代码回执 (astra-red)
            ABlue-->>Main: 增量代码回执 (astra-blue)
            opt 第二组满足 P0/P1 门禁
                par 第一组累计增量最终确认
                    Main->>GRed: 累计增量 + Gemini 红方规范
                    Main->>GBlue: 累计增量 + Gemini 蓝方规范
                end
                GRed-->>Main: 最终确认回执 (gemini-red)
                GBlue-->>Main: 最终确认回执 (gemini-blue)
            end
        end

        alt 预算内确认 P0/P1 缺陷（范围冻结）
            Main->>Author: 附 Invariant ID 与轴清单派发返修 -> 收口兄弟分支、交审计表并重跑矩阵
        else 触发熔断器（3 轮 / 同根 2 轮 / 非单调 / 2 次基建故障）
            Main-->>User: 暂停于收敛决策门（补一轮 / 豁免 / 拆分 / 中止）
        else 四方在最终代码 ID 上均满足 P0/P1 门禁
            Main->>Main: 运行跨切片集成门禁（切片 Run 必选）并对账方案 4 + 代码 4 份签审
            Main->>Repo: 逐笔核对按模块提交并经 publish_round.py 合入推送
            Main->>Main: 停止后台命令、worker-release 并清理过期中间快照
            Main->>Repo: 按 run_id 去重发送授权完成通知（或仅 Main 预览）
            Main-->>User: 交付最终候选、提交记录、验证结果与 Deferred Follow-ups
        end
    end
```

## 模型选择优先级顺序

### 全局优先级（从高到低）

1. **P1 · 既有 Run 约定与用户 / 仓库显式指定**：续跑原 Run 时严格沿用该 Run 建单时锁定的角色、顺序、provider、模型与推理档位，不得中途私自降档或改路由。新需求若用户或目标仓库规则明确指定了流程、reviewer 或模型路由，优先遵守指定要求。
2. **P2 · 风险分级与失败保守升档**：派工前（`plan`）与冻结代码时（`code`）均须核对 7 项业务风险事实（含 `high_dimensional_decision_logic`；`--legacy-v1` 仅用于恢复旧版 Run）并运行 `check_review_risk.py`。命中任一敏感信号、同问题实测返修达 2 轮、资料缺失/未知，或脚本返回退出码 `2` 时，一律按 `elevated` 处理（只升不降——在 v2 下，`high_dimensional_decision_logic` 缺失/未知、实测返修达 2 轮或脚本返回退出码 `2` 时同时默认进入 `invariant_driven`）；`Plan Author`（首轮冻结前）或 `Plan Red`（锁定方案门禁并冻结范围前）也可将 `profile` 由 `standard` 单向升档为 `invariant_driven`。
3. **P3 · 按执行路径与角色的基线优先级**：遵循下表定义的默认模型、档位与降级顺序。
4. **P4 · 路由硬核验与禁止静默替换**：派工前静态核对（`codex debug models --bundled`、`agy models`、API 目录、非敏感配置）与实际请求回执须与预期路由一致（会话标题、模型自述及 `--model` 入参均不足以作证）。出现不符或无法核实时，受影响门禁标记为 `BLOCKED`，**禁止静默跨模型或跨模型族替换**。
5. **P5 · 评审降档或减席先做离线盲测**。在[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)中用同候选数据验证质量后，新 Run 才能采用调整后的评审配置。

### 按执行路径与角色的模型及档位优先级

| 路径 / 角色 | 优先级顺序与模型档位 | 适用条件与降级边界 |
| --- | --- | --- |
| 直接实现（Codex / Sol） | 1. 局部样式、文案或单点修复 → `Sol medium`<br>2. 常规方案与实现 → `Sol high`<br>3. 已识别的复杂实现或高风险改动 → `Sol xhigh` | 按改动复杂度与风险选择档位；发现超出当前档位驾驭范围时升级至 `xhigh` 或转入局部复核 / 完整红蓝。 |
| 局部复核（Local Reviewer） | 1. **首选**：Google 官方 `agy` 的 **Orchestrator**（独立只读会话；规划模型可选时从 `Neon Medium` 起步，推演复杂状态升至 `Neon High`，用 `agy models` 核对）<br>2. **次选兜底**：新的独立只读会话（允许与实现者同模型） | 仅在 AGY Orchestrator 不可用且无指定 reviewer 时使用次选；交付时须注明实际 reviewer 与核实结果。正式红蓝中的 Gemini 席位**不得**用本条兜底。 |
| 完整红蓝 · Main | 原生 Codex · Sol · `medium` | 协调新 Run，负责门禁决定。 |
| 完整红蓝 · 方案作者 / 返修 | 原生 Codex · `<审查模型>` · `max` | 独立会话编写和修订方案。 |
| 完整红蓝 · 复杂裁决 | 原生 Codex · `<审查模型>` · `max` | 遇到未解决的具体证据问题，另开只读会话核查并回报。 |
| 完整红蓝 · 第一组（Gemini 红 / 蓝） | Google 官方 `agy` → 授权账号下实际可用的 **Gemini**（两位并行盲审） | 必须先取得两份绑定同 `candidate_id` 的 `PASS` 才放行第二组；遇限额仅按 AGY 选号规则换号重试，禁止静默切至非 Gemini 模型。 |
| 完整红蓝 · 第二组（Astra 红 / 蓝） | 原生 Codex · 部署指定的 **Astra** 型号 · `max` | 仅在第一组双 `PASS` 后启动，独立复核冻结原始材料，不读第一组报告。 |
| 完整红蓝 · 契约测试作者 | 原生 Codex · `<审查模型>` · `max` | `L3_full_contract` 必选（`L2_scoped_invariant` `scoped_lite` 可选）；与实现者完全隔离，将冻结分表契约/规范与契约骨架转化为哈希锁定的真实路径 Oracle/PBT/MBT 或验收测试（`locked_test_contract_sha256`）。 |
| 完整红蓝 · 实现与代码返修 | 原生 Codex · `<实现模型>` · `max` | 仅消费已批准方案 ID（`invariant_driven` 下须通过未篡改的锁定契约测试）；实现者不得签审自己的代码。 |
| 简单执行（机械子任务） | 1. **确定性本地脚本优先**（`check_review_risk.py`、`check_decision_contract.py`、`check_convergence.py`、`check_acceptance.py`、`agy_quota.py`、`publish_round.py`、`cleanup_projects.py`）<br>2. **限定文本理解** → 部署可用 `Sol low`（有工具分流时常规摘要才用 `Sol medium`）<br>3. **授权 API 执行** → 部署选定的 OpenAI API provider 与实际模型选择器 | 优先不消耗 LLM；API 通道异常时按下方故障恢复顺序回退原生 Codex。 |

### AGY 账号选择与 OpenAI API 异常回退优先级

- **AGY 账号选择优先级**（见 [AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)）：
  1. 当前官方 `agy` 已登录账号若在部署者授权列表中，且目标 Gemini 池的**所有适用窗口**（如 `5h` 与 `weekly`）均满足剩余额度阈值（`> 0`，长任务或分片审查可通过 `--min-remaining-fraction 0.20` 预留余量）→ **优先沿用**。
  2. 否则通过 Orca 托管账号（`orca account list --agent antigravity --json` / `orca account select --agent antigravity --account <account-id> --json`，或官方 `agy` CLI 账号选择器）按授权列表顺序切换至下一个满足额度阈值的账号，并在实际启动器上下文中新启官方 `agy` 重新核对账号与模型额度（`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py --pool 'Gemini Models' --window 5h --window weekly --min-remaining-fraction 0.20`）。
  3. 若列表中所有授权账号均无可用额度 → 保留现场与未完成门禁，标记 `BLOCKED` 等待恢复。
- **AGY ACP 传输与快照规范**（见 [AGY ACP 传输与快照读取](.agents/skills/orca-redblue/references/agy-acp-transport.md)）：自管 `agy acp` 审查必须由驱动脚本直接通过子进程 stdio 管道拉起 `agy acp`（读取缓冲 `>= 16 MiB`，禁止 FIFO 或 shell 管道中转），将顺序分页读取与定向行区间 MCP 读取统一封顶在 **`<= 7 KB`（序列化 JSON UTF-8 `<= 7000` 字节）**（每轮一页/一块、禁止并行工具调用），并同时核对精确页/预载标记回执、`end_turn` 正式响应与协调方读取审计日志；在允许范围内内联分片安全的精简清单摘要（`<= 4 KB`）以消除判定阶段多余的 `manifest.json` 二次查询，维持 `1500s` 默认判定时限（`> 8` 页大包强制 `>= 1200s` 下限或拆分为分段 `audit_steps`），使用同拓扑零截断多页预检样本验证通道，并记录含 `effective_config`、`phase`、`request_id`、`elapsed_s`、`timeout_kind` 的脱敏帧元数据日志。若 `check_convergence.py preflight --snapshot-dir` 报出 `orthogonal_sharding_recommended` 或 `oversized_single_session_bundle`（`> 120 KB`、`> 8` 页必读包或超快照预算），应优先通过 `review_shards` 按正交审计视角并行拆分为 `2–3` 个（上限 `4` 个）子审查并由脚本确定性合票（遗留单 Task 续跑无法拆任务时改用分段 `audit_steps` 或保留 `>= 1500s` 预算）。
- **OpenAI API 异常恢复优先级**（见 [OpenAI API 异常恢复](.agents/skills/orca-redblue/references/formal-review.md#openai-api-exception-recovery)）：
  1. 任务使用 OpenAI API 遇额度耗尽、限流、连接中断或服务错误时，先对账已有回执与远端状态，确认原尝试已结束或隔离。
  2. 默认切回**原生 Codex**，在同一 Run、同一 Task 下通过新 Dispatch 接续，严格保持原有模型与推理档位。
  3. 若原生 Codex 无法执行所要求模型/档位，或通道持续不可用 → 保留已完成工作并标记 `BLOCKED`。

### 离线盲测中的降档探索顺序

只有在明确开展[同候选路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)时，才允许按以下顺序依次对比，未证实等效前不得用于正式基线：

1. 仅从 `risk = standard` 候选抽取脱敏包，先对比将 Codex 蓝方从 `Astra max` 调整为 `Sol high`。
2. 仅当常规实现的 `Sol high` 配置已单独验证通过后，再进一步评估用 `Sol xhigh` 担任常规代码红方。
3. 当实现本身使用了 `Sol xhigh` 或 `max` 时，**保留 `Astra` 强红审**。

## Agent 一览

根目录的 `agents/` 指向 Skill 内随包安装的角色目录。派工时，Main 将对应角色的 Markdown 正文与本次输入、验收条件一起写进 Task 规格。正式 reviewer 各自收到同一冻结候选的独立只读快照和自己的角色说明。

| 角色 | 接手时机 | 交回结果 |
| --- | --- | --- |
| [Orca Main](.agents/skills/orca-redblue/references/agents/main.md) | 收到开发需求或续跑交接 | 派工、回执核对、门禁决定和交付记录。 |
| [复杂裁决](.agents/skills/orca-redblue/references/agents/adjudicator.md) | 正式 Run 中需要解决影响验收的疑难证据问题 | 对应候选和疑点的裁决、原始证据及待验证条件。 |
| [方案作者](.agents/skills/orca-redblue/references/agents/planner.md) | 完整红蓝的方案阶段与方案返修 | 可冻结、可验收的方案。 |
| [契约测试作者](.agents/skills/orca-redblue/references/agents/test-author.md) | `L3_full_contract` 方案门锁定后（`L2_scoped_invariant` 可选） | 经 `locked_test_contract_sha256` 锁定的隔离真实路径 Oracle/PBT/MBT 或组合验收测试及红灯基线证据。 |
| [实现者](.agents/skills/orca-redblue/references/agents/implementer.md) | 方案签审通过后与代码返修 | 改动、模块分组和对应的验证结果。 |
| [局部复核 reviewer](.agents/skills/orca-redblue/references/agents/local-reviewer.md) | 一个具体风险需要独立判断 | 针对该问题的可核实发现。 |
| [Gemini 红方](.agents/skills/orca-redblue/references/agents/gemini-red.md) | 方案或代码候选进入第一组签审 | 反例、失效路径、回归及带证据的结论。 |
| [Gemini 蓝方](.agents/skills/orca-redblue/references/agents/gemini-blue.md) | 与 Gemini 红方并行 | 验收条件和证据的逐项核对及结论。 |
| [Astra 红方](.agents/skills/orca-redblue/references/agents/astra-red.md) | 同一候选的两份 Gemini 回执通过后 | 独立复核反例、失效路径和回归。 |
| [Astra 蓝方](.agents/skills/orca-redblue/references/agents/astra-blue.md) | 与 Astra 红方并行 | 独立复核验收条件、实际入口和证据。 |
| [简单执行](.agents/skills/orca-redblue/references/agents/simple-execution.md) | 有可用脚本或范围明确的机械子任务 | 摘要、字段核对或计数及其来源。 |

各角色的 provider、模型与档位按实际部署和 Run 约定核对。[正式角色与路由](.agents/skills/orca-redblue/references/formal-review.md#roles-and-routing)

## 参考（以下 Skill 规范以英文单一版本维护）

- 路由选择和本地风险检查。[风险分级](.agents/skills/orca-redblue/references/risk-routing.md)
- 决策契约 G0–G4 机检、证据与授权溯源及定向 Grill-me。[决策契约与语义验证](.agents/skills/orca-redblue/references/decision-contract.md)
- 严重度分级门禁、正交不变量驱动收敛、契约切片对齐、增量复审、打回组优先与 `hold_prerequisite`/熔断机制。[收敛控制与放行门禁](.agents/skills/orca-redblue/references/convergence.md)（架构设计与实战重构示例：[v2 正交不变量收敛方案](docs/iterations/orca-redblue/v2-orthogonal-invariant-convergence.md)）
- 正式 Gemini 审查的额度核对和任务重启。[AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)
- `agy acp` 直连 stdio 传输、有界分页快照读取与帧元数据追踪。[AGY ACP 传输与快照读取](.agents/skills/orca-redblue/references/agy-acp-transport.md)
- 缺陷核实、返修派工与逐轮归档。[迭代记录](.agents/skills/orca-redblue/references/iteration-history.md)
- 在同一候选上对比审查配置。[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)
- 试跑与审查 Run 生成的临时项目盘点、残留终端与探针进程清理、隐藏及注销。[临时项目清理](.agents/skills/orca-redblue/references/project-cleanup.md)
