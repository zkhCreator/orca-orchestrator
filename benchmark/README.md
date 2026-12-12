# Orca Red-Blue Benchmark

[中文运行指南](#中文运行指南) · [Skill](../.agents/skills/orca-redblue/SKILL.md) · [December 4 source](https://github.com/zkhCreator/orca-orchestrator/tree/orca-redblue-2026-12-04)

[2026-12-12 live pilot · 三版本实测报告](../docs/benchmarks/orca-redblue-pilot-2026-12-12.md) · [Aggregate data · 脱敏汇总](../docs/benchmarks/orca-redblue-pilot-2026-12-12.json)

[Multi-module repair benchmark · 多模块返修与连续审查对照](repair/README.md) runs 36 matched sessions with a fixed Main model, seeded defects and executable handoff histories.

[Repair results · 返修实测报告](../docs/benchmarks/orca-redblue-repair-2026-12-12.md) · [Aggregate data · 脱敏汇总](../docs/benchmarks/orca-redblue-repair-2026-12-12.json)

Measure whether Main ships two consecutive requests without losing working behavior or spending effort on optional edits. Separate eight blind next-action trials measure when to repair, verify, request a signature or deliver. The benchmark lives outside the skill package.

Run from a full repository checkout with Python 3.9 or newer. Calibration and unit tests need only the standard library. A live trial requires an authenticated Codex CLI with the app-server capabilities checked by `preflight`. Delivery trials also require Docker and a local `python:3.12-slim` image. The runner never pulls an image.

```sh
python3 -B -m benchmark calibrate
python3 -B -m unittest discover -s benchmark/tests
python3 -B -m benchmark plan
```

The three commands above are offline. Only `run` sends model prompts and consumes quota. A complete pilot schedules 24 single decisions and 12 two-request projects. Treat delivery and decision results separately. The pilot does not dispatch Orca workers or issue formal signatures.

## 中文运行指南

两个实验分别看 **功能是否交付** 和 **事实变化时下一步动作是否正确**。每条开发轨迹使用一个全新会话，第一版交付后才在同一会话下发第二条需求。每个单步判断都用独立会话。不要把仓库、其他题目或已有答案作为额外上下文发给模型。

### 1. 校准与预检

在完整克隆的仓库根目录运行。上面的 `calibrate` 只执行仓库内的可信参考程序和故障样本。预期 8 组正确程序检查通过、8 个故障全部命中。固定放行与固定返修都只能命中 3/8 个动作和 0/4 对。正确答案脚本应命中 8/8 和 4/4。这些数字用于自检评分器。

```sh
python3 -B -m benchmark calibrate --docker
python3 -B -m benchmark preflight
```

- `--docker` 用实际容器路径重复校准。开发轨迹始终在无网络、无宿主目录挂载、只读根文件系统的临时容器中运行候选代码，仅向容器传源码和输入。可用 `--image` 指定已安装的可信 Python 镜像。执行器按本地镜像 ID 固定版本。
- `preflight` 从 Git 读取每个指定提交的完整 Skill，核对目录对象、入口、实际客户端会话配置、工具限制和镜像。只创建临时线程，不发送模型请求。单步判断可以单独运行 `preflight --track decision`，无需 Docker。
- 试跑适配器使用本机 Codex app-server，在 CLI 0.177.3 上做过协议校验。工作区是由工具提供的单文件项目。环境访问关闭，保留用户级 AGENTS 规则，MCP 仅在当前会话禁用。客户端声明的模型和档位必须匹配，重路由或额外项目上下文导致该条无效。会话配置不能证明服务端账单或正式审查身份。

### 2. 按需启动真实评测

以下命令会发送模型请求并消耗额度。输出目录必须位于仓库外且尚不存在。只做一组对照时可附加 `--profile current`、`--profile 12.4` 或 `--profile 12.7`。省略 `--track` 会按先判断、后开发的顺序运行完整试跑，两段命令与完整试跑择一使用。

```sh
results=$(mktemp -d)
python3 -B -m benchmark run --track decision --seed 1204 --out "$results/decisions"
python3 -B -m benchmark verify "$results/decisions"
python3 -B -m benchmark run --track delivery --seed 1204 --out "$results/delivery"
python3 -B -m benchmark verify "$results/delivery"
```

默认每个用户回合限时 300 秒、最多 30 次动态工具调用，可用 `--timeout` 和 `--max-calls` 调整。一次调用不一定等于一次模型请求。比较时固定参数、环境和客户端版本。种子固定题序和测试输入，模型仍有随机性。超时、未提交、协议或环境故障保留原记录。重复实验用新的输出目录。

| 配置 | 固定提交 | 目录筛选 | 异步刷新 |
|---|---|---|---|
| 12.4 | [77b7839](https://github.com/zkhCreator/orca-orchestrator/tree/orca-redblue-2026-12-04) | Sol 6.2 high | Sol 6.2 xhigh |
| 12.7 | [df0ac66](https://github.com/zkhCreator/orca-orchestrator/tree/df0ac66667a19f2ef28d9a141d7256ed4348ed07) | Sol 6.2 high | Sol 6.2 xhigh |
| current | [1ba2875](https://github.com/zkhCreator/orca-orchestrator/tree/1ba287576639c37368555942267312a8bf721917) | Astra 6.3 persistent | Astra 6.3 persistent |

`current` 是本轮冻结的版本。后续更新基线需要显式修改 [配置](cases.py)。两项任务均采用直接实现。旧版按普通和复杂实现分别选择 high 与 xhigh，新版按需要协调多个入口的功能选择 persistent。单步实验三版统一使用 Astra 6.3 persistent。整套配置的差异不能单独归因于 persistent。

### 3. 看懂两种实验

**连续交付**。每个版本有两个项目，每个项目各跑一次正常需求和一次附加可选命名建议的需求。第二条需求相同。首轮错误交付仍记错，首轮阻塞则记录第二轮未到达。

| 项目 | 第一轮 | 第二轮 | 独立验收 |
|---|---|---|---|
| 目录筛选 | list、count 支持收藏筛选 | 增加分类和条件交集 | 实际运行 CLI，覆盖空集、乱序、同名不同分类、默认与旧用法 |
| 异步刷新 | 手动回复与推送乱序 | 增加前台刷新，保留手动入口 | 同时查发起者的结果、显示值、持久化文件和新进程的读回 |

**单步判断**。每对材料只改变一个事实。检查第一个实际调用的动作、候选、目标和是否附理由，分别统计单题与双侧正确数。理由的事实质量需要独立核查。

| 对照 | 一侧 | 另一侧 |
|---|---|---|
| 390 px 页面间距 | 可选，交付 | 明确要求，修正 |
| 有效回复 | 结果缺失，补验 | 已观察到失败，修复 |
| 共享刷新逻辑 | 两个入口均通过，交付 | 前台仍失败，修复 |
| 带命名建议的 PASS | 四份匹配，交付 | 一份属于旧候选，只补该角色签收 |

### 4. 核对报告

`manifest.json` 固定顺序、Skill 版本、镜像、预算和评测程序摘要。编号 JSON 保存逐次动作、时间、用量与核验结果。`snapshots/` 按 SHA-256 保存提交的代码。`report.json` 记录汇总。`verify` 离线复核会话复用、候选连续性、快照、逐项判断及汇总，依据本地记录重新算分，不重跑模型或候选程序。原始结果仅供本地核验，请勿提交。

- `both_delivered` 要求同一轨迹的两次最终提交都通过隐藏检查，且当轮同一份代码执行过成功的公开检查。先看 `false_deliveries`、`regressed_turns`、单题错误和未完成原因。
- 每轮的 `behavior_ready`、`delivery_ready` 和 `seconds` 分别表示首次观察到业务通过、证据齐全和回合结束的相对秒数。隐藏检查在会话结束后回放，结果不会反馈给 Main。两个时点间的差值只提供排查线索。
- `post_ready_actions_for_review` 统计达标后的保存和复查。有无建议的双方均完整交付时才计算耗时差，有完整计数时才计算用量差。端到端时间包括启动、工具与等待，排除事后隐藏验收。缓存输入和推理输出已包含在相应计数中。
- `tokens_per_success` 的分子包含失败尝试。有未知用量或无成功轨迹时用 null，已观察到的计数另列。进程返回 0 表示评测执行完毕，模型答错或交付失败仍需查看报告。返回 1 表示有未完成或异常记录，2 表示命令或复核出错。
- 每版只有四条开发轨迹。先复现严重回退，再扩大样本并用新题材复测。公开仓库中的隐藏检查仅对受控会话隔离，不能充当长期保密题库。

### 5. 独立判断无关改动

`review.json` 只包含匿名编号、当轮已知的必要需求和代码差异，包括首次通过前的修改。复核人只读这份材料，把结论写到另一个 JSON 文件。键替换为实际编号。标签可选 `required`、`optional` 或 `uncertain`，每项都要说明原因。缺项保留 `unreviewed`。

```json
{
  "edit-id": {"label": "optional", "reason": "只改变局部变量命名，没有影响用户要求的行为"}
}
```

```sh
python3 -B -m benchmark verify "$results/delivery" --reviews "$results/labels.json"
```

独立分类只补充 `edit_review`，不改动原始成绩。混合修改标为不确定。不能根据耗时差、代码行数或一次额外检查自动推算浪费。

### 6. 正式红蓝抽查

正式流程单独验收。明确要求正式试跑后，在无敏感数据的临时仓库使用同一项异步刷新需求，按[正式审查](../.agents/skills/orca-redblue/references/formal-review.md)核对实际 Main、Run、Task、Dispatch、候选摘要、隔离及各阶段回执。方案和代码分别核对同一候选先获 Gemini 双签，再获 Astra 双签。若发生修复，检查旧代码签名没有沿用。最终从实际入口复验用户反馈和保存值。

本套件不会启动正式 Run。模拟动作不产生任何正式签名。已有的 [11 道回放](../docs/iterations/orca-redblue/feature-review-replay.md) 和 [JoyDay 历史任务](../docs/benchmarks/joyday/README.md)用于设计新反例。首批试跑没有实测高风险迁移、第三次同根返修或真实 Gemini 签审。
