[English](risk-routing.md) | 中文

# 派工前的风险分级

Main 先从需求、验收条件和受影响模块核对风险，再选择直接处理、局部复核或完整红蓝。完整流程在方案派工前和冻结代码时各查一次。代码复审沿用已确认的风险，结合新候选和本轮实测更新记录。既有 Run 使用建立时约定的模型、角色和顺序。

## 风险记录

对每项风险记录证据出处。已核实涉及填 `true`，已核实不涉及时填 `false`，缺资料填 `null` 或留空。以冻结的原始需求、计划改动和文件职责判定方案风险。代码阶段补查实际完整补丁及其读写方。未知风险走高档。

| 字段 | 应核对的事实 |
| --- | --- |
| `access_or_privacy` | 权限与信任边界、身份、敏感数据流、计费和权益是否变化。 |
| `stored_data_or_compatibility` | 旧数据、序列化、默认值、迁移、失败重试和跨版本读写是否受影响。 |
| `async_state_or_retry` | 回执顺序、取消、重入、异步写入、事务、重复执行或撤回是否影响结果。 |
| `public_contract_or_external_effect` | 跨端或公开契约、发布权限配置、不可逆外部副作用是否改变。 |
| `material_review_conflict` | 红方是否指出已确认的重大结构风险，或独立回执是否对影响验收的事实存在未解决分歧。 |
| `confirmed_rework_rounds` | 围绕同一问题经实测确认的返修轮数。首轮填 `0`，达到两轮触发高档。 |

若验收有会影响结果的歧义、存在重大架构取舍，或近期同一路径已有确证缺陷，将相应风险记为涉及或待核实。文件数量与改动行数可提示查看高扇入接口及隐含依赖。风险依据落实到行为、数据流或调用边界。

## 本地预检

从目标仓库根运行 [check_review_risk.py](../scripts/check_review_risk.py)。`$orca_redblue` 指本 Skill 的目录。元数据 JSON 使用表中的六个字段。代码阶段传给脚本的补丁应和 reviewer 收到的完整 Git 补丁一致，含新增和删除。优先生成 `--no-renames` 补丁以显式列出两端。

```sh
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage plan --metadata "$risk_metadata"
python3 -B "$orca_redblue/scripts/check_review_risk.py" --stage code --metadata "$risk_metadata" --patch "$frozen_code_patch"
```

脚本按元数据、高风险源码路径和实际增加或删除的机制判定。它输出 `risk`、触发项、元数据和补丁摘要。命中任一项、元数据未知或同问题已返修两轮，均为 `elevated`。退出 0 表示分类结果可读。读取或解析失败退出 2，按未知处理。静态线索只覆盖已编码规则，Main 仍须按上表核对业务含义和调用方。

在本地检查点把分类结果和事实出处绑定到方案或代码的 `candidate_id`。新增风险或实测反例提高后续阶段档位。对于直接实现中的复杂改动，选 Sol `xhigh`。若关键方案出错后难以恢复，或用户和仓库要求完整红蓝，采用[正式流程](formal-review.zh-CN.md)。正式高风险的新 Run 使用该流程的强红审配置。只有 `standard` 候选可进入第一轮[降档试验](route-evaluation.zh-CN.md)，试验结论留在独立记录中。
