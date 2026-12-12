# `orca-redblue` v2 编排优化方案与正交抽象不变量实战重构

> **历史记录**　本文记录 [`df0ac66` 时期的工作流](https://github.com/zkhCreator/orca-orchestrator/tree/df0ac66667a19f2ef28d9a141d7256ed4348ed07/.agents/skills/orca-redblue)。新任务使用[当前技能入口](../../../.agents/skills/orca-redblue/SKILL.md)。

> **当时的状态**：`v2-lite` 已通过全新零上下文复核（`COMPLETE`，零 `P0`/`P1` 阻塞项），现已进一步将 **`v2-full`（前置极简契约骨架 + 独立 `Spec-to-Test Author` + SHA-256 测试契约锁 + `spec_test_dispute` 裁决与熔断）正式并入默认 `invariant_driven` 流程**；`standard` 任务保持零额外开销，历史未完结 Run 可通过 `--legacy-v1` / `"test_contract_lock_mode": "legacy_v2_lite"` 平滑恢复。

---

## 0. 背景与问题诊断：为什么“详尽方案 + 双模型红蓝全过”仍会多轮返工？

以 **JoyDay 2026 年度总结 Workstream A / A1** 在 v1 `orca-redblue` 收敛规则下的真实迭代轨迹为复盘样本（Plan 共 3 轮、A1 Code 共 4 轮并触发 `max_rounds = 3` 熔断；同时 A2 因数值与平局边界进入 R2 返修、A3 经历 2 轮），可以排除“思考深度或参数异常”这一表面猜想——该案例中 Plan 作者、Implementer 与 Group 2 审查均运行在旗舰模型 `max` 档位。

经对全过程回执与补丁的交叉核验，真正导致 A1 连续返工 4 轮的根因是四个结构性错配：

1. **现有风险分类器对“高维纯逻辑状态机”完全失明**
   - A1 的代码阶段风险元数据中，v1 全部 5 个布尔风控字段（`access_or_privacy`、`stored_data_or_compatibility`、`async_state_or_retry`、`public_contract_or_external_effect`、`material_review_conflict`）均判定为 `false`（风险等级 `standard`），脚本未能识别其背后是一个 7 轴正交、规模达数百格的判定真值表。
2. **自然语言方案存在“语义压缩黑洞”（Plan 通过 ≠ 状态空间完备）**
   - 尽管初版方案（`plan-a-draft.md`）正文详尽，但核心覆盖判据在方案中仍以高度压缩的散文陈述表达。自然语言 Plan Red-Blue 评审只能检查“架构与业务意图无明显矛盾”，无法在脑中穷举多维输入轴的笛卡尔积；真正的缺口往往直到代码展开成具体 `switch` / `if` 分支时才暴露。
3. **“整块实现 + 事后拆分审查”及同源测试盲区**
   - 首轮实现将 A1/A2/A3 打包一次性交付，高上下文负载下直接漏掉了 `RecapDailyMetric.init` 对 `read.status` 的门控及 `.limited` 语义（`A1-001`）和双空列表下的已知覆盖缺口透传（`A1-002`）。
   - 同时实现者与单测作者为同一人，实现时忽略的状态组合也不会出现在单测中，使本应在本地 0.1 秒通过组合矩阵扫出的漏洞，外包给了四路跨模型静态审查逐轮“人肉推演”。
4. **返修“按单点反例打补丁”与规则张力引发次生回归**
   - v1 收敛规则同时要求“Round 2+ 仅做最小定点修复、禁止顺手重构”和“补齐同类缺陷不变量测试”，但缺少明确边界与机械门禁。
   - 实际执行中，R2 为修 `A1-002` 重构参数时引入了新回归 `A1-003`（2026 空列表 + 2025 保留 Health 记录 + 缺失当前检查点时漏报 `.unprovenCoverage`）；R3 返修指令仅复述了评审方给出的 `.sameTransaction` 反例，Implementer 便只修改了 `case .sameTransaction`，**漏掉了紧邻下方 6 行的 `case .recordsOnly` 兄弟分支**，直接触发 3 轮熔断并迫使开启授权 R4 才从源头统一不变量。

> **关键结论**：把任务无原则地拆成微任务（类似“1+1=2”）不能消除此类返工——`1+1=2` 不出错是因为公理无歧义且无外部耦合状态，而非因为体量小。A1 R3 仅改 2 个生产文件、核心改动不足 20 行却仍漏兄弟分支，证明**真正决定返工率的是“状态空间维度 × 不变量是否单一事实来源”，而不是代码行数**。

---

## 1. 零上下文独立审阅（No-Context Review）核心发现与修订闭环

在方案落地前，已通过零上下文独立架构审阅子智能体对照 `orca-redblue` 现行脚本/规范及 JoyDay 源码进行了盲审。审阅结论为 **`PASS_WITH_REVISIONS`**，确认问题诊断完全成立，并拦截了初稿中的 4 类编排缺陷与 3 处 A1 逻辑漏洞。下表记录已吸收的全部核心修订：

| 类别 | 零上下文审阅发现（P0/P1） | 本定稿吸收后的修订方案 |
| :--- | :--- | :--- |
| **脚本兼容性** | 直接向 `RISK_FIELDS` 增字段会破坏现有 6 字段调用方及恢复中的 v1 Run；依赖散文触发规则会导致 Sol `medium` Main 误路由。 | 新增第 7 字段 `high_dimensional_decision_logic` 并提供 `--legacy-v1` 兼容旧 Run；脚本直接输出确定性 `"profile": "invariant_driven" \| "standard"`；给 Main 具体低门槛触发清单，并授权 `Plan Author (max)` / `Plan Red` 在冻结前单向升级。 |
| **门禁语义与绕过风险** | 矩阵检查若只放在 Code R1，则 R2+ 返修可绕过；自证布尔值无摘要证据；复用 `hold_verification` 混淆了仲裁待核实状态；门禁顺序若错位会掩盖 `BLOCKED` 或浪费评审轮次。 | `check_convergence.py` 在所有 Code 轮次（`round >= 1`）强制核验 `invariant_spec_sha256`、`matrix_evidence_sha256` 与 `matrix_case_count >= 1`，在 `round >= 2` 追加 `sibling_audit_sha256` 与非空 `audited_sibling_branches`；求值顺序严格为 `consecutive_infra_failures` → `blocked_roles` → 前置缺失返回独立动作 `hold_prerequisite`（exit `1`）。 |
| **多切片与 `test-author` 风险** | 前置 `A0` 骨架 + 独立 `test-author` 会额外引入 2 个串行 Worker 与多次构建耗时；仅数断言行数的 `removed_assertion` 无法防止断言弱化；`A1` 测试直调 `A2` 的 `AnnualRecapSnapshotBuilder` 会制造循环切片依赖；Skill 不应硬编码 A1 四阶段结构且须控制篇幅防 AGY ACP 超时。 | 拆分为 **`v2-lite`（本轮落地）** 与 **`v2-full`（`A0 + test-author + spec_test_dispute`，留待 Phase 2 消融验证）**；`Slice DAG` 显式引入 **Cross-Slice Integration Gate** 打破 `A1`/`A2` 循环依赖；Plan 规范改写为领域无关的紧凑表格化约束，并强制 Plan Author 先审计目标仓 `AGENTS.md` 与既有存储契约。 |
| **A1 逻辑漏洞修复** | 初稿把 `checkpoint.initialSyncCompleted == false` 映射为 `.syncing` 违反 `iOS/AGENTS.md` 断连规则（会导致断连用户永久卡死 `.observingSync`）；`proofNeedsEvidence` 漏了 `CP_FULL_OBSERVED` 在 `!permitsProof` 时的情形；并确认现网 `DailyMetric` 对休眠 `source.coverage != nil` 存在误报 `.unprovenCoverage` 的真 Bug。 | 移除 `proofIsSyncing` 持久化推断（严格仅用实时 `RecapReadStatus.syncing`）；`proofNeedsEvidence` 覆盖全部非确认无数据的有效流检查点；明确约定 `DailyMetric` 仅在 `source.coverage != nil && source.hasObservedReadableData` 时触发缺口提示；补齐 `I1–I12`、精确 `0` vs `>0` 准入表及 8 态 `RecapDetailState` 矩阵。 |

---

## 2. 第一部分：`orca-redblue` v2-lite 编排优化架构

本轮落地的 **`v2-lite`** 围绕以下五大支柱构建低摩擦、可机检的收敛闭环：

### 2.1 自适应复杂度路由（`risk-routing.md` + `check_review_risk.py`）
- 风险元数据由 6 项扩展为 **7 项**，新增 `high_dimensional_decision_logic`（`true / false / null`）。
- **低判断门槛触发清单**（命中任一即为 `true`）：
  1. 显式多维规则真值表、多源覆盖证明或复合资格/权限矩阵；
  2. 状态数 `>= 4` 的状态机或跨阶段并发/重试竞态；
  3. 跨多个入口点共享的统一业务不变量；
  4. 多轴数值计算、平局决胜或取整顺序敏感的口径规范。
- 脚本确定性输出 `"profile": "invariant_driven" | "standard"`：v2 下只要 `high_dimensional_decision_logic` 非 `false`（含 `true` 或 `null` 未知）或 `confirmed_rework_rounds >= 2`，即进入 `invariant_driven`。
- 恢复历史 v1 Run 时使用 `--legacy-v1` 保留原 6 字段契约（在 `--legacy-v1` 下，当 `confirmed_rework_rounds >= 2` 时同样输出 `profile = "invariant_driven"`）。
- **防漏升机制**：`Plan Author (max)` 与 `Plan Red` 若在规划或审阅中识别出上述特征，有权单向将 `standard` 升级为 `invariant_driven` 并补齐规范后再冻结。

### 2.2 紧凑的领域无关 `Orthogonal Invariant Spec`（Plan 门禁）
当 `profile == "invariant_driven"` 时，冻结 Plan 必须附带紧凑表格化的 **Orthogonal Invariant Spec**（控制篇幅以保护 AGY ACP 分页与 verdict 时限），且先完成 **仓库既有契约审计**（核对目标仓 `AGENTS.md`、底层存储/协议既有空值与断连语义）：
1. **正交输入轴清单（Input Axes Inventory）**：每条独立输入维度的互斥完备划分（含缺失、非法、边界、休眠/失败态）。
2. **单一事实来源分层（Single-Point-of-Enforcement Factoring）**：按领域无关三层抽象组织判定逻辑——**输入规范化（Normalization）→ 正交不变量判定（唯一落点，严禁跨 `switch`/`enum` 分支复制同一判定）→ 下游投影/副作用（Surface Projection）**。
3. **全局不变量、对称律与数值/平局契约（Global Invariants & Numeric/Tie Laws）**：每条赋稳定 ID（`I1, I2, ...`），锁定 `∀ x: P(x) ⇒ Q(x)` 规则、跨年/跨端对称律、`0` vs `>0` vs `nil` 准入与平局取整先后。
4. **可执行组合测试契约（Combinatorial Matrix Contract）**：声明参与笛卡尔积的轴、最小测试规模及必须走真实生产入口（而非绕过校验的 mock）的断言目标。

Plan Red 重点攻击轴遗漏、分支重复不变量、非法状态可表示性与对称/数值漏洞；Plan Blue 核验「需求 + 仓规 → 轴/不变量 ID → 组合测试契约」1:1 映射。

### 2.3 机械门禁硬化（`check_convergence.py`）
新增 `test-contract-hash` 子命令（确定性按相对路径排序并计算规范聚合 SHA-256，校验 `--expected` 不匹配返回 exit `1`，越界/符号链接逃逸/重复路径返回 exit `2`），并扩展 `evaluate` 输入状态（可选字段，完全向后兼容既有用例）：
- `slice_id: str | null`
- `invariant_driven: bool`（默认 `false`）
- `invariant_spec_sha256: str | null`（无首尾空白的 64 位小写 hex）
- `test_contract_lock_mode: "enforced" | "legacy_v2_lite"`（默认 `"enforced"`；`"legacy_v2_lite"` 仅用于恢复 `v2-full` 之前已创建的 Run 或 Phase 2 消融对照）
- `locked_test_contract_sha256: str | null` + `observed_test_contract_sha256: str | null`
- `test_contract_dispute_status: "open" | "resolved_update_test" | "resolved_fix_code" | null`、`test_contract_dispute_count: int`（默认 `0`）、`max_test_contract_disputes: int`（默认 `1`）
- `matrix_evidence_sha256: str | null` + `matrix_case_count: int | null`
- `sibling_audit_sha256: str | null` + `audited_sibling_branches: list[str] | null`

求值优先级严格固定为：
1. `consecutive_infra_failures >= max_consecutive_infra_failures` → `pause_circuit_breaker`（exit `1`）；
2. `test_contract_dispute_count > max_test_contract_disputes` → `pause_circuit_breaker`（`test_contract_dispute_cap_reached`，exit `1`）；
3. 任意活跃组（`primary_group` / `confirm_group`）存在 `BLOCKED` 回执 → `hold_blocked`（exit `1`）；
4. `test_contract_dispute_status == "open"` → `hold_dispute`（exit `1`，交由 `Complex Adjudicator` 裁决）；
5. **`invariant_driven` 前置产物核验**：
   - 任意 `stage` 缺失合法 `invariant_spec_sha256`；
   - `stage == "code"` 且 `test_contract_lock_mode == "enforced"` 时，缺失 `locked_test_contract_sha256` / `observed_test_contract_sha256` 或两者不等（`test_contract_sha256_mismatch`）；
   - `stage == "code"`（**所有轮次 `round >= 1`**，防止 R2+ 绕过）缺失 `matrix_evidence_sha256` 或 `matrix_case_count` 为空 / `< 1`；
   - `stage == "code"` 且 `round >= 2` 缺失 `sibling_audit_sha256` 或 `audited_sibling_branches` 为空；
   - 任一缺失立即返回**独立动作 `hold_prerequisite`（exit `1`）及 `missing_prerequisites`**（不再占用仲裁专用的 `hold_verification`）；前置核验通过时，输出报告通过 `verified_prerequisites` 回显已校验的锁模式、摘要、用例数与分支列表。
6. 正常进入分组推进 / `hold_verification` / `rework` / `advance_gate`。

### 2.4 契约切片对齐与返修“去打地鼠”闭环
- **契约切片对齐（消除“整块实现、切片审查”）**：跨越 `>= 3` 独立高风险子系统默认拆分为独立 Runs；若因内在耦合留在同一 Run 内且 Plan 声明了按契约解耦的 `slice_id` 边界，**实现阶段必须与审查阶段采用同一套 `slice_id` 切片**，并在 Plan 中声明切片依赖 DAG 与 Delivery 前强制执行的 **Cross-Slice Integration Verification Gate**。
- **消解“最小修复 vs 缺陷类根治”的规则冲突**：在 `convergence.md`、`iteration-history.md` 与 4 份 Reviewer 规范中明确约定——禁止重构*无关模块*，但**把被击穿的不变量在受影响 `enum`/`switch` 的全部兄弟分支间收口为单一事实来源，是强制的最小根因修复，Round 2+ 增量复审不得判为范围蔓延**。
- **Sol `medium` Main 与 `max` Implementer 的务实分工**：Main 派发返修时无需人肉扫描源代码，只需引用冻结 Spec 中的 **Invariant ID 与输入轴清单**；`max` Implementer 负责扫描并收口所有兄弟分支，在回执中强制交付 **Sibling-Branch & Downstream-Caller Audit Table**（逐条列出修改前失败/修改后通过及全组合矩阵回归结果），摘要入 `sibling_audit_sha256`。

### 2.5 `v2-full` 默认并入契约（`Spec-to-Test Author` 与密码学契约锁）
在 `v2-lite` 通过二次零上下文复核（`COMPLETE`）后，`v2-full` 已正式并入 `invariant_driven` 默认流程：
- **隔离的 `Spec-to-Test Author`（`references/agents/test-author.md`）**：使用 `<review model>` `max` 在独立会话运行。Plan Gate 锁定后（若涉及新公共/跨切片边界签名，先由 Main 冻结极简 Contract Skeleton），按无环 `slice_id` 边界及 Cross-Slice Integration 目标将组合测试契约翻译为真实路径测试并验证红灯基线。
- **密码学测试契约锁**：Main 调用 `check_convergence.py test-contract-hash` 锁定 `locked_test_contract_sha256`。Implementer 在全部 Code 轮次必须零篡改通过锁定测试（`observed_test_contract_sha256 == locked_test_contract_sha256`）；新增回归测试须写在锁定清单之外的独立测试文件中。Code 审阅者同时独立审阅锁定测试断言本身，防止把 `test-author` 当作绝对真值。
- **`spec_test_dispute` 裁决与防死锁熔断（`references/agents/adjudicator.md`）**：Implementer 若认为锁定断言与冻结需求或获批方案矛盾，不得私自改弱断言，须向 Main 提交 `spec_test_dispute`（触发 `hold_dispute`）并由独立 `max` 裁决者返回 `resolved_update_test`（仅由 `Spec-to-Test Author` 修订争议断言并重锁）或 `resolved_fix_code`（锁不变，退回实现修改）；超出 `max_test_contract_disputes = 1` 时触发 `test_contract_dispute_cap_reached` 熔断交用户裁决。
- Phase 2 Benchmark 仍可通过 `"test_contract_lock_mode": "legacy_v2_lite"` 对 `v2-lite` 与 `v2-full` 做三臂消融对比，量化 `test-author` 相对 `v2-lite` 的净成本与缺陷拦截增益。

---

## 3. 第二部分：基于 Workstream A 初始方案的“正交抽象不变量”定稿示例

以 JoyDay 2026 年度总结 Workstream A 最初始方案（`plan-a-draft.md`）与产品交接稿 §4.1–§4.4、目标仓 `iOS/AGENTS.md` 及共享存储行为为依据，演示在 `v2-lite` 下 Plan 阶段应冻结的紧凑正交规范（已修复零上下文审阅指出的全部问题）。

### 3.1 切片 DAG 与集成门禁（打破循环依赖）
```text
Shared Contract Types (Window / Read / Proof / Coverage / Page / MetricInput / DetailInput)
 ├── Slice A1: 日历、覆盖证明、P1–P6/P8–P10 核心统计与 A1 侧 Coverage 投影
 │     └─ 独立验收：AnnualRecapStatistics（coverage.cover + byPage[.steps/.activities/.routes/.records/.personality]）
 ├── Slice A2: P7 心率分段、P11 四维人格
 │     └─ 独立验收：AnnualRecapHeartRate / AnnualRecapPersonalityCalculator
 ├── Slice A3: SQLite annual_recap_state 仓库、串行 CompletionWriter、时间/Debug 入口策略
 │     └─ 独立验收：AnnualRecapStateRepository / AnnualRecapAvailabilityPolicy
 └── Cross-Slice Integration Gate (A1 + A2):
       └─ AnnualRecapSnapshotBuilder.build(...)（visiblePages 排序、CoverState 状态机、完整 cover/P10/P11 投影）
```

### 3.2 A1 正交输入轴清单（Axis Inventory — 含仓规与既有存储契约审计）

| 轴 ID | 轴名 | 互斥完备划分 | 来源依据 |
| :--- | :--- | :--- | :--- |
| **X1** | 窗口与历法 `Window` | `pre2026Debug` \| `jan1Empty (duration==0)` \| `midYear (含未来日)` \| `post2026FullYear`；含 `DST 23h/25h` 与 `同 UTC 偏移不同 TZ ID`；**2026 与 2025 共用对称函数** | 初始方案 §2.1；交接稿 §4.1 |
| **X2** | 读取状态 `ReadStatus` | `.read` \| `.syncing` \| `.limited` \| `.failed` \| `.storageUnavailable`（有效本地值可与任意状态共存） | 初始方案 §1、§2.3 |
| **X3** | 权限起点 `Limit` | `nil` \| `nonFinite (NaN/±∞)` \| `≤ range.start`（不截断本区间） \| `> range.start`（截断本区间；逐自然日按 `limit > day.start` 判定） | 初始方案 §2.3–2.4；交接稿 §4.1 |
| **X4a** | 日指标证明 `MetricProof` | `nilSnapshot` \| `wrongMetricOrSourceOrTZ`（严格 ID 等价） \| `needsRebuild` \| `notCovered(partial\|nil)` \| `syncingAvail` \| `gappedOrStaleVersionProofs` \| `completeMergedProofs` \| `confirmedAbsenceDormantEndpoints`（`!hasObservedReadableData && availability == .supportedButNoReadableData`，**即使 `source.coverage != nil` 也不得报缺口**） | 交接稿 §4.1；`HealthDatabaseStore` 既有空检查点行为 |
| **X4b** | 运动证明 `WorkoutProof` | `.sameTransaction(nil, L)` \| `.sameTransaction(wrongStreamCP, L)` \| `.sameTransaction(CP_FULL_OBSERVED, L)` \| `.sameTransaction(CP_CONFIRMED_ABSENCE, L)`（无观测数据+已完成+同版本+有限成功时间+无失败/重试字段，即使留有休眠端点） \| `.sameTransaction(CP_PARTIAL_OR_UNFINISHED, L)` \| `.recordsOnly(.separateReads)` \| `.recordsOnly(.authorizationReadFailed)` \| `.recordsOnly(.checkpointReadFailed)` | 交接稿 §4.1；`iOS/AGENTS.md` 确认无数据规则 |
| **X5** | 可观测本地历史 `History`（**与 X4 严格正交**） | 日指标：`!days.isEmpty \|\| !proofs.isEmpty \|\| needsRebuild \|\| reportedGap \|\| (source.coverage != nil && source.hasObservedReadableData)`；运动当前年：`!currentWorkouts.isEmpty \|\| hasPriorRetainedHealthWorkout`（2025 有效未删且保留非空 `healthUUID`，耐受改时/移源，排除纯手动/非法/窗外）；运动往年：`!previousWorkouts.isEmpty`（仅 `P2` 可见时检查） | 交接稿 §4.1；`iOS/AGENTS.md` |
| **X6** | 详情与可选字段状态 `DetailState` | 8 态 `.settled \| .noSamples \| .queued \| .running \| .failed \| .limited \| .disconnected \| .cancelled` × `留存值存在 vs nil`；可选单次 `activeEnergy == nil` 属字段缺值而非覆盖缺口 | 交接稿 §4.1–§4.2 |
| **X7** | 页面与封面投影 `Surface` | `P1 可见` \| `P2 可见` \| `P2 隐藏但其他页(P1/P8/P10/P11)可见` \| `全空 visiblePages == []`（在 Integration Gate 判 `CoverState`） | 交接稿 §4.2–§4.3 |

### 3.3 单一事实来源四层正交管道（从结构上杜绝漏改兄弟分支）
1. **输入规范化与留存值提取（与 `X2/X4` 完全解耦）**：过滤非有限/负值/错分区，按准入表保留全部有效本地值（含实测 `0`），不因读取失败或未覆盖清空已有测量值。
2. **完备性与逐日零值证明门控**：
   - `isRangeLimited(S, L, range) := (L == nil ? S == .limited : !L.isFinite || L > range.start)`
   - `permitsProof(S, L, range) := S ∉ {.failed, .storageUnavailable} && !isRangeLimited(S, L, range)`
     - *明确规定 `S == .syncing ∧ proofCovers(P, range)`*：当已提交证明完整覆盖至昨日的冻结窗口时，后台增量同步不推翻历史完整度（`isComplete == true, reasons == ∅`）；全空报告时的 `.observingSync` 仅由实时 `S == .syncing` 触发，**严禁依据持久化的 `checkpoint.initialSyncCompleted == false` 伪造 `.syncing`**，以遵守断连用户绝不显示同步提示的仓库铁律。
   - `isComplete(range) := range.duration > 0 && permitsProof(S, L, range) && proofMechanicallyCovers(P, range)`（`CP_CONFIRMED_ABSENCE` 永不返回 `true`）。
   - 运动零分钟格（P2/P5）成立当且仅当 `day.interval.end <= current.end && isComplete(day.interval)`；日指标永不凭覆盖生成零值。
3. **缺口原因正交合成（`switch X4` 分支内严禁出现 `if history`）**：
   - 若 `range.duration == 0 || isComplete(range)` → 返回 `∅`。
   - 否则在 `switch` 之外统一合并四路正交原子事实：
     - `statusReasons = incompleteReasons(S, L, range)`
     - `proofReadFailure = P.readFailure`（`.authorizationReadFailed` / `.checkpointReadFailed`）
     - `proofNeedsEvidence = (cp != nil && cp.streamID == workoutStreamID && !isConfirmedAbsence(cp))`（显式涵盖 `CP_FULL_OBSERVED` 在 `!permitsProof` 时与 `CP_PARTIAL_OR_UNFINISHED`；同时在 Plan 阶段明确锁死 `wrongStreamCP` 对称性决策——参照 `DailyMetric` 错误标识符路径，是否直接按未知覆盖处理）
     - `historyRequiresProof = H(window)`（**在 `switch P` 之外只算一次**）
     - 唯一出口：`reasons = statusReasons ∪ proofReadFailure ∪ ((historyRequiresProof || proofNeedsEvidence) ? {.unprovenCoverage} : ∅)`
4. **下游投影、并发与封面裁决**：
   - 同比仅在 `currentComplete && previousComplete && priorBaseline > 0` 时输出；
   - 当前年 `reasons` 投向全部消费页与 `cover`；往年 `reasons` 仅在消费页（`P1`/`P2`）可见时投向 `[.steps]` / `[.activities]`，绝不泄漏至 `cover`/`P10`/`P11`；
   - **并发原子性边界（面向 Workstream B 接口）**：不同域在共享 `DatabasePool` 并发读取、各自独立报域级错；仅运动证据组 `(workouts2026, workouts2025, checkpoint, authLimit)` 共用同一读事务，否则降级 `.recordsOnly(.separateReads)`。

### 3.4 全局数学不变量清单（`I1–I12`，约 750 组合格，本地执行 `< 0.15s`）

| ID | 形式化不变量（直接映射为组合 XCTest 断言） |
| :--- | :--- |
| **I1** | **留存守恒**：有效本地值在 `.failed` / `.storageUnavailable` / `.limited` / 无证明下永不丢失。 |
| **I2** | **无假完整**：`S ∈ {.failed, .storageUnavailable} \|\| isRangeLimited(S,L,R) ⇒ !isComplete(R) ∧ coveredDays(R) = ∅`。 |
| **I3** | **跨年对称**：对 2025 与 2026 施加相同 `(S, L, P)` 扰动（相接片 / 1s 缺口 / 同偏移错 TZ / 需重建），`complete` 与同比开关严格对称。 |
| **I4** | **历史证据与证明来源正交**：`∀ P ∈ 8 种 WorkoutProof`: `R.duration > 0 ∧ !isComplete(R) ∧ H(current) ⇒ .unprovenCoverage ∈ currentReasons`（A1 验 `statistics.coverage.{cover, byPage[.records/.personality]}`；Integration Gate 验 `SnapshotBuilder.build`）。 |
| **I5** | **确认无数据洁净律（双域对称）**：`CP_CONFIRMED_ABSENCE`（含休眠端点）与 `DailyMetric` 无观测休眠 `source.coverage != nil` 在空列表无故障时均满足 `!isComplete ∧ coveredDays = ∅ ∧ reasons = ∅`。 |
| **I6** | **往年隔离律**：`P1` 隐藏时 `previousSteps` 失败/受限不污染 `cover/P10`；`P2` 隐藏时 `previousWorkouts` 失败/受限以及跨入 2025 的限制起点均不污染 `cover/P10/P11`。 |
| **I7** | **字段/详情与覆盖分离**：覆盖完整时单次 `activeEnergy == nil` 不产生覆盖提示；`RecapDetailState` 全 8 态 × 留存值矩阵中，留存缓存优先不报缺、`.cancelled` 不报缺且 `pending == false`、已结算无轨迹运动的距离失败仅影响 `[.records]` 不影响 `[.routes]`、无轨迹缺爬升不影响 `[.routes]`。 |
| **I8** | **精确 `0` vs `>0` vs `nil` 准入表**：步数（P1 `>0` / P10 `≥0`，纯 0 步仅显 P10）；步行距离/爬楼/爬升 `≥0`；日热量(P3) `>0`；单次运动热量(P2/P10) `0...maxActiveEnergy`；运动距离(P6/P10) 严格 `>0`（0 m 排除）；运动时长明确约定 `>0`（消除 `duration == 0` 在 P2 可见但 P10 剔除的歧义）；心率 `(0,1000]`；睡眠 `>0`。全空/全非法 → `visiblePages == []`。 |
| **I9** | **并发原子性契约（B 接口）**：运动证据组在门控暂停期间，独立域（如 Profile）可并发完成读；穿插写入提交后旧读事务仍见旧一致组，新读事务见新一致组。 |
| **I10** | **全局极值平局与排列不变性**：P1/P2/P7/P10 所有极值逆序/乱序输入赢家不变（原值 → 最新自然日/`startDate` → 稳定 `id` 升序，先选赢家再取整）。 |
| **I11** | **P4/P5/P6/P8/P9 专项不变量**：P4 三层排序与 Top-3；P5 三态格；P6 `M ≤ 56` 全取 vs `M > 56` 首尾保留采样且顶部始终按 `M` 计；P8 有评分月均值 vs 无评分 `nil`；P9 跨夜 `logicalNightMinute` 与四档并列优先级。 |
| **I12** | **断连与 `CoverState` 一致律（Integration Gate）**：`!isConnected` 永不产出 `.observingSync`；`visiblePages == []` 时严格按 `storageUnavailable > readFailed > observingSync > empty` 分流并明确规定辅助/往年失败对空态封面的影响边界。 |

---

## 4. 第三部分：Phase 2 JoyDay Benchmark 检验方案（待 `v2-lite` 落地后执行）

为防止“拿训练集考自己”，Phase 2 采用分层评测与三臂消融：

1. **样本集分层**：
   - **诊断回归集（v1 基线）**：将本次 JoyDay 2026 年度总结 Workstream A 脱敏整理为 **`docs/benchmarks/joyday/04-annual-recap-2026-workstream-a.md`**（完整涵盖 Plan 3 轮 + A1 4 轮 + A2 + A3，而不仅挑 A1），验证 `v2-lite` 是否在首轮即阻断原多轮返工根因。
   - **留出泛化集（v0 基线，未参与 v2 设计）**：复用现有 `docs/benchmarks/joyday/` **套件 2**（预览态/分享兑换与并发竞态）与 **套件 3**（审核台 CRM 登录/游标分页/审核状态机），从干净基线重放。
   - **全新未见任务**：年度总结 **Workstream B**（异步加载器 + 5/8 秒计时器 + 退后台续拉状态机）。
   - **负向对照组（2 个普通线性任务）**：测量 `high_dimensional_decision_logic` 的误触发率与非高维任务的额外开销。
2. **三臂消融对照**：
   - `v1`（线上历史基线） vs `v2-lite`（本轮落地版） vs `v2-full`（`A0 + test-author + spec_test_dispute`）。
3. **客观度量与防作弊协议**：
   - 严格从干净基线启动，屏蔽一切历史产物目录与后期提交历史；高方差节点做 `>= 2–3` 次独立重放；
   - **缺陷召回率（盲评）**：构造跨版本联合缺陷清单（交叉运行各方测试套件与组合矩阵至对方产出代码，参照 `route-evaluation.md` 盲审），避免“轮数少但漏 Bug”；
   - **真实净成本**：分角色（Main + Planner + Reviewers + Implementer + Adjudicator）统计全链路 Token（区分缓存/非缓存）与纯模型+编译活跃耗时，**剥离**配额切换、ACP 超时重试与人工决策等待时长。

---

## 5. 第四部分：v2.1 增量演进——决策契约与语义验证（G0–G4 与 AC-01..AC-14）

针对自然语言 `Orthogonal Invariant Spec` 仍缺少机检覆盖/冲突验证、业务授权与测试通过未分离、以及未决语义问题缺乏独立门禁的问题，在保留原有 v2-full 编排主干与全部向后兼容契约的前提下，新增轻量、确定性的决策契约闭环（[decision-contract.md](https://github.com/zkhCreator/orca-orchestrator/blob/df0ac66667a19f2ef28d9a141d7256ed4348ed07/.agents/skills/orca-redblue/references/decision-contract.md)）：

1. **确定性决策契约检查器（`check_decision_contract.py`）**：
   - `check` 子命令：实现 **G0（证据溯源）**、**G1（语义授权：`evidence.type` / `decision.status` / `verification.status` / `risk` 分离，禁止 `PASS` 洗白未授权假设，支持经 `authorization_ref` 授权的低风险 `DELEGATED`，明确区分 `DEFINED null` 与 `UNKNOWN`）**、**G2（合法域全量枚举、缺失组合定位、规则优先级/可机检 `merge_effects` 冲突、死规则、不变量与跨年/对称蜕变关系检查；超限或超时返回 `UNKNOWN` 而非伪 `PASS`）** 与 **G4（冻结前置门禁与验证计划映射）**，并对规则 `verification.status=FAIL/UNKNOWN` 实施阻断。
   - `diff` 子命令：检测 `frozen=true` 契约未升版本篡改（`frozen_version_violation`），覆盖轴/域/冲突/验证计划/规则重叠/不变量变更并给出 `full` / `targeted` 复验范围与失效 `test_refs`。
   - `render-md` 子命令：从单一规范 JSON 确定性渲染人读 Markdown 视图（保留精确 `Decimal` 数值与效应/冲突/验证计划表）。
2. **门禁与返修分流硬化（`check_convergence.py` + `check_acceptance.py`）**：
   - `evaluate --decision-contract` 支持实时 G0–G4 与规则级 `rule_verification_evidence` 校验（传入候选验证证据时必须配合 `--decision-contract` 实时契约校验目标清单、覆盖风险必验项与 `verification_plan` 显式计划项、拒绝 `NOT_RUN` 与未声明规则路由、并在 `hold_verification_failure` 中保留未完成范围 `incomplete_verification_rule_ids`、发现重复 `rule_id` 报 Schema 错误）、`hold_clarification`（定向反例 Grill-me）、`hold_verification_failure`（规则验证失败回退实现）、无论 `optional`/`enforced` 模式只要激活契约即统一执行版本/哈希/阶段/冻结状态绑定（并对 `stage` 去空白归一化、`contract_sha256` / `contract_version` / `decision_contract_frozen` / `decision_contract_g4_status` / `decision_contract_verified_stage` / `decision_contract_verified_sha256` / `test_contract_bound_decision_sha256`）、预算耗尽或未检项守卫（`hold_incomplete_review`），以及基于 `category` 与 `rule_ids` 的 `rework_target` / `requires_plan_return` 分流；`check_acceptance.py --contract` 复用规范 G0/G1 溯源与授权校验（含 `conflict.rule_ids` 与 `decision.conflict_refs` 双向冲突链接），拒绝 `ASSUMPTION`/未授权委派/冲突关联规则与不变量（同时显式界定：AC-13 依赖隔离的 `Spec-to-Test Author` + SHA-256 契约锁 + `check_acceptance.py --contract` 协同保障；若调用方在期望与观测 JSON 中同时填入相同错误值，静态检查器本身无法证明预言机独立性）。
3. **验收基准（AC-01 至 AC-14）与文档案例合成回放验证**：
   - `test_check_decision_contract.py` 与 `test_check_convergence.py` 覆盖 AC-01..AC-12、AC-14 与上述边界界定后的 AC-13 机制（契约锁防篡改 + `check_acceptance.py --contract` 溯源授权拦截），并基于本文件记录的 JoyDay A1（`A1-001`/`A1-002`/`A1-003` 留存 2025 Health 记录返回 `.unprovenCoverage` 的 `I4` 不变量与 2025–2026 对称性）与 `review-evidence.md`（Roster Editor 双完成顺序）构建**明确标注的合成回放用例**，验证在 Plan 阶段即可确定性拦截上述缺失组合、`I4` 违反与跨年不对称问题。
