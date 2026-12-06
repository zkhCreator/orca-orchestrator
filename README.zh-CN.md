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

新的完整红蓝 Run 默认由 **Sol `medium`** 担任 Main，负责派工、收回执与门禁推进，并按[收敛控制与放行门禁](.agents/skills/orca-redblue/references/convergence.md)执行防发散约束。建单前先核对范围拆分阈值（涉及 `>= 3` 个高风险子系统、补丁 `> 120 KB`、`> 15` 个文件或 `> 1,500` 改动行则建议拆分）。高风险模块在 Round 1 冻结前须通过缺陷类别不变量自测（走真实生产校验路径而非绕过校验的 mock），确认的 `P0`/`P1` 回归同步泛化为覆盖兄弟入口的参数化测试矩阵。未解决的复杂证据冲突或 `P1` 严重度争议交给同一 Run 内[独立的 `max` 会话](.agents/skills/orca-redblue/references/formal-review.md#complex-adjudication)裁决。首轮先并行派 Gemini 红、蓝方，再并行派 Astra 红、蓝方审阅全量冻结输入（补丁 `> 64 KB` 仅走只读快照与清单）；仅确认的 `P0`/`P1` 缺陷阻断放行（`P2`/`P3` 记为 Deferred Follow-ups）。第 2 轮起采用**增量复审**并由**打回组优先**收敛，收口前再由第一组对累计增量做一次最终确认；触发轮次或收敛熔断时暂停在**收敛决策门**交由用户裁决。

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
    ResumeGate -->|"方案门未完"| PlanReviewEntry
    ResumeGate -->|"代码门未完"| CodeReviewEntry
    ResumeGate -->|"仅待交付收尾"| Collect8

    EntryType -->|"新开发需求"| RiskAssess["风险分级 · check_review_risk.py 与 6 项业务事实"]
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
        PlanAuthor["方案作者 · Codex 审查模型 max 产出方案"] --> FreezePlan["Main 冻结方案 candidate_id 与隔离只读快照"]
        FreezePlan --> PlanReviewEntry{"首轮全量或打回组优先增量？"}
        PlanReviewEntry -->|"首轮或第一组打回"| PlanGroup1["第一组并行盲审 · Gemini 红方 & 蓝方 (agy)"]
        PlanReviewEntry -->|"第 2+ 轮第二组打回"| PlanGroup2["第二组并行盲审 · Astra 红方 & 蓝方 (Codex max)"]
        PlanGroup1 --> PlanG1Check{"第一组 P0/P1 门禁 · check_convergence.py"}
        PlanG1Check -->|"AGY 限额"| PlanG1Recover["按 AGY 规则换号重启单侧 Task 或保留阻塞"]
        PlanG1Check -->|"缺证据"| PlanEvidence["派发针对性验证 · 暂停当前门禁"]
        PlanG1Check -->|"冲突或 P1 争议"| PlanAdjudication["另开 max 会话裁决 · 暂停当前门禁"]
        PlanG1Check -->|"其他阻塞"| PlanBlocked(["保留现场与已核实回执 · BLOCKED"])
        PlanG1Recover --> PlanG1Wait(["阻断等待恢复"])
        PlanG1Check -->|"确认 P0/P1"| PlanBreaker{"是否触发熔断器？"}
        PlanG1Check -->|"0 P0/P1 · 记录 P2/P3"| PlanG1Done{"第二组是否也已满足？"}
        PlanG1Done -->|"否 · 进入第二组"| PlanGroup2
        PlanG1Done -->|"是 · 最终确认完成"| PlanApproved["锁定已批准方案 ID 并冻结范围"]
        PlanGroup2 --> PlanG2Check{"第二组 P0/P1 门禁 · check_convergence.py"}
        PlanG2Check -->|"缺证据"| PlanEvidence
        PlanG2Check -->|"冲突或 P1 争议"| PlanAdjudication
        PlanG2Check -->|"其他阻塞"| PlanBlocked
        PlanG2Check -->|"确认 P0/P1"| PlanBreaker
        PlanBreaker -->|"触发（3 轮 / 同根 2 轮 / 非单调 / 2 次基建故障）"| PlanDecision(["暂停于收敛决策门 · 4 项人工裁决"])
        PlanBreaker -->|"预算内"| PlanRework["方案作者最小化定向返修并冻结增量包"]
        PlanRework --> FreezePlan
        PlanG2Check -->|"0 P0/P1 · 记录 P2/P3"| PlanG2Done{"第一组是否已绑定最终 ID？"}
        PlanG2Done -->|"是 · 首轮通过"| PlanApproved
        PlanG2Done -->|"否 · 第 2+ 轮最终确认"| PlanGroup1
    end

    PlanApproved --> CodeGate

    subgraph CodeGate["代码阶段（Code Gate）"]
        CodeImpl["实现者 · Codex 实现模型 max 在子 worktree 开发、测试并按模块分组"] --> CodePreflight["风险复检与磁盘/载荷预检 · check_convergence.py preflight"]
        CodePreflight --> FreezeCode["Main 冻结代码 ID、全量或增量包（> 64 KB 仅走快照清单）"]
        FreezeCode --> CodeReviewEntry{"首轮全量或打回组优先增量？"}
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
        ScopeFrozen -->|"否 · 范围已冻结"| CodeRework["实现者最小化定向返修并重跑受影响测试"]
        CodeRework --> CodePreflight
        CodeG2Check -->|"0 P0/P1 · 记录 P2/P3"| CodeG2Done{"第一组是否已绑定最终 ID？"}
        CodeG2Done -->|"是 · 首轮通过"| CodeApproved
        CodeG2Done -->|"否 · 第 2+ 轮最终确认"| CodeGroup1
    end

    CodeApproved --> Delivery

    subgraph Delivery["交付与收尾（Delivery）"]
        Collect8["核对方案 4 + 代码 4 份匹配签审、最终测试及 Deferred Follow-ups"] --> Publish["逐笔核对按模块提交 · publish_round.py 合入并推送业务分支"]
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
        Note over Main,ABlue: 方案阶段（首轮全量 · 第 2+ 轮增量且打回组优先）
        Main->>Author: 派发方案任务 (审查模型 max)
        Author-->>Main: 返回完整方案草稿
        Main->>Main: 冻结方案 candidate_id 与只读盲审快照

        par 第一组并行盲审（方案）
            Main->>GRed: 快照 + Gemini 红方规范 (P0-P3 分级)
            Main->>GBlue: 快照 + Gemini 蓝方规范 (P0-P3 分级)
        end
        GRed-->>Main: 方案回执 (gemini-red · 阻断项 vs 建议项)
        GBlue-->>Main: 方案回执 (gemini-blue · 阻断项 vs 建议项)

        alt AGY 限额
            Main->>Main: 按 AGY 规则恢复受影响任务
        else 未解决冲突或 P1 严重度争议
            Main->>Judge: 针对当前方案 ID 另开只读裁决任务
            Judge-->>Main: 返回裁决结论 (confirmed_blocking / downgraded_non_blocking / ruled_out / pending)
        else 预算内确认 P0/P1 缺陷
            Main->>Author: 最小化定向返修并冻结增量复审包
        else 触发熔断器
            Main-->>User: 暂停于收敛决策门（4 项人工选项）
        else 第一组满足 P0/P1 门禁
            par 第二组并行盲审（方案）
                Main->>ARed: 同一快照 + Astra 红方规范
                Main->>ABlue: 同一快照 + Astra 蓝方规范
            end
            ARed-->>Main: 方案回执 (astra-red)
            ABlue-->>Main: 方案回执 (astra-blue)
            Note over Main: 若第二组因 P0/P1 打回，第 2+ 轮优先重审第二组直至收敛，再由第一组做 1 次累计增量最终确认。锁定方案 ID 并冻结范围。
        end
    end

    rect rgba(16, 185, 129, 0.08)
        Note over Main,Repo: 代码与交付阶段（P0/P1 门禁 · > 64 KB 走快照清单 · 磁盘清理）
        Main->>Author: 派发实现任务 (实现模型 max · 隔离 child worktree)
        Author-->>Main: 交回按模块分组的代码改动与测试证据
        Main->>Main: 代码风险复检、磁盘/载荷预检并冻结代码 ID（> 64 KB 用清单）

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
            Main->>Author: 最小化定向返修代码（仅 P0/P1 方案不可行才退回方案门）
        else 触发熔断器（3 轮 / 同根 2 轮 / 非单调 / 2 次基建故障）
            Main-->>User: 暂停于收敛决策门（补一轮 / 豁免 / 拆分 / 中止）
        else 四方在最终代码 ID 上均满足 P0/P1 门禁
            Main->>Main: 核对方案 4 + 代码 4 份匹配签审、最终测试及 Deferred Follow-ups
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
2. **P2 · 风险分级与失败保守升档**：派工前（`plan`）与冻结代码时（`code`）均须核对 6 项业务风险事实并运行 `check_review_risk.py`。命中任一敏感信号、同问题实测返修达 2 轮、资料缺失/未知，或脚本返回退出码 `2` 时，一律按 `elevated` 处理（只升不降）。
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
| 完整红蓝 · 实现与代码返修 | 原生 Codex · `<实现模型>` · `max` | 仅消费已批准方案 ID；实现者不得签审自己的代码。 |
| 简单执行（机械子任务） | 1. **确定性本地脚本优先**（`check_review_risk.py`、`check_convergence.py`、`check_acceptance.py`、`agy_quota.py`、`publish_round.py`、`cleanup_projects.py`）<br>2. **限定文本理解** → 部署可用 `Sol low`（有工具分流时常规摘要才用 `Sol medium`）<br>3. **授权 API 执行** → 部署选定的 OpenAI API provider 与实际模型选择器 | 优先不消耗 LLM；API 通道异常时按下方故障恢复顺序回退原生 Codex。 |

### AGY 账号选择与 OpenAI API 异常回退优先级

- **AGY 账号选择优先级**（见 [AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)）：
  1. 当前官方 `agy` 已登录账号若在部署者授权列表中，且目标 Gemini 池的**所有适用窗口**（如 `5h` 与 `weekly`）剩余额度均 `> 0` → **优先沿用**。
  2. 否则按授权列表顺序选择下一个所有适用窗口均 `> 0` 的账号，并在实际启动器上下文重新核对账号与模型额度（`agy usage --json | python3 .agents/skills/orca-redblue/scripts/agy_quota.py ...`）。
  3. 若列表中所有授权账号均无可用额度 → 保留现场与未完成门禁，标记 `BLOCKED` 等待恢复。
- **AGY ACP 传输与快照规范**（见 [AGY ACP 传输与快照读取](.agents/skills/orca-redblue/references/agy-acp-transport.md)）：自管 `agy acp` 审查必须由驱动脚本直接通过子进程 stdio 管道拉起 `agy acp`（读取缓冲 `>= 16 MiB`，禁止 FIFO 或 shell 管道中转），`> 64 KB` 快照须拆分为有界顺序分页（每页 `<= 7–8 KB`、每轮一页、禁止并行工具调用）并同时核对精确页标记回执、`end_turn` 正式响应与协调方读取审计日志，使用同拓扑多页预检样本验证通道，并记录仅含 `phase`、`request_id` 等字段的脱敏帧元数据日志。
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
- 严重度分级门禁、增量复审、缺陷类别不变量测试、打回组优先与熔断机制。[收敛控制与放行门禁](.agents/skills/orca-redblue/references/convergence.md)
- 正式 Gemini 审查的额度核对和任务重启。[AGY 选号与任务重启](.agents/skills/orca-redblue/references/agy-accounts.md)
- `agy acp` 直连 stdio 传输、有界分页快照读取与帧元数据追踪。[AGY ACP 传输与快照读取](.agents/skills/orca-redblue/references/agy-acp-transport.md)
- 缺陷核实、返修派工与逐轮归档。[迭代记录](.agents/skills/orca-redblue/references/iteration-history.md)
- 在同一候选上对比审查配置。[路由盲测](.agents/skills/orca-redblue/references/route-evaluation.md)
- 试跑与审查 Run 生成的临时项目盘点、残留终端与探针进程清理、隐藏及注销。[临时项目清理](.agents/skills/orca-redblue/references/project-cleanup.md)
- 可选本机扩展（不包含在默认 Skill 中）：[Cockpit Tools AGY 选号辅助](extensions/agy-cockpit-accounts/SKILL.md)
