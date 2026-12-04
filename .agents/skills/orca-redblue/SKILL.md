---
name: orca-redblue
description: 供 Orca Main 按风险处理开发需求。支持直接实现、AGY 局部复核、双模型族正式红蓝签审、路由盲测、部署预检、原 Run 续跑及红蓝审查临时项目清理。
---

# Orca Main 接单与审查

Main 的接单、裁定与交付职责见 [角色说明](references/agents/main.md)。

## 新需求

Main 从原始需求和仓库规则判断验收范围。[风险分级](references/risk-routing.md)给出派工前与冻结代码时的检查方法。只有会改变交付结果、且现有材料无法澄清的歧义才问用户。

- 目标清楚、改动可回退且能从正常入口验收时，默认**直接处理**。当前 agent 自己修改、验证并交付。可选档位时，局部样式、文案或单点修复用 Sol `medium`，常规方案与实现用 Sol `high`，已识别的复杂实现用 Sol `xhigh`。
- 实施前或途中发现值得独立判断的具体风险时，采用**局部复核**，只将这个问题交给[一位 reviewer](#局部复核)。其余可独立验收的工作可以继续。
- 用户明确要求完整红蓝、仓库指定该流程，或关键方案选错会产生难以恢复的后果、确实需要在实现前独立审查方案时，按[完整红蓝流程](references/formal-review.md)执行。

直接处理和局部复核都沿用当前任务。只有进入完整红蓝的新需求才创建 Run。候选摘要、回执字段、计数及去重优先交给脚本，Main 核验业务证据并裁定。各路径均遵守目标仓库的 Git、凭据、验收和指定签审规则。提交、推送及外部通知按本次授权执行。

## 局部复核

首选 Google 官方 Antigravity CLI `agy` 的 **Orchestrator**。使用新只读会话并核对实际路由。规划模型可选时，从 Neon `Medium` 开始，需推演复杂状态时用 `High`。用 `agy models` 核对当前账号实际可选的名称或标识。[Google 官方说明](https://antigravity.google/docs/models#orchestrator)

给 reviewer [局部复核角色说明](references/agents/local-reviewer.md)、原始需求、一个可判定的风险问题、相关代码改动和已有验证证据。Main 从实际入口或候选产物核实结论，负责修复和验证。

AGY Orchestrator 不可用时，普通局部复核可以交给新的独立只读会话，允许使用与实现者相同的模型。若用户或仓库指定了必须使用的 reviewer，遵循指定要求。交付时说明实际 reviewer 和核实结果。正式流程里的 Gemini 审查按该流程的 AGY 恢复规则处理。

## 预检、试跑与续跑

首次部署预检、在临时仓库验证完整流程，以及续跑已有正式 Run 时，直接按[对应入口](references/formal-review.md#接单与预检)执行。续跑使用原 `run_id` 和已完成的签审记录。

只有任务要求衡量降档或减少席位时才读[同候选路由盲测](references/route-evaluation.md)。盲测回执用于评估路由。

## 临时项目清理

收到 Orca 项目清理请求，或本轮审查生成的临时项目需要收尾时，按[临时项目清理](references/project-cleanup.md)识别归属、预览项目列表并复核处理结果。已有导入项目和仍在使用的项目按该流程保护。
