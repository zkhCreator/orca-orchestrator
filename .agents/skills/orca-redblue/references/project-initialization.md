# Project Initialization

Use this workflow when the user asks to initialize `orca-redblue` in a target repository. A request for preflight alone remains read-only and does not invoke this workflow.

1. Identify the target repository root and read its applicable instructions, including existing root and relevant scoped `AGENTS.md` files. Follow the user's and repository's Git isolation and credential rules; preserve unrelated changes.
2. Compare the existing project rules with the file-organization convention below. Add missing, non-conflicting guidance to the root `AGENTS.md`, creating that file if needed. Preserve existing content and applicable stricter or more specific rules. Do not write through a symlink outside the repository. If an existing rule conflicts, preserve it and report the conflict instead of silently changing it.
3. Avoid duplicating equivalent guidance; repeated initialization must leave the rules unchanged. Adapt the template's language and formatting to the target repository without changing its meaning. Report the file changed or why no change was needed. Do not commit or push unless authorized for the current task.

## File-Organization Convention

- 新建或修改业务代码时，以文件职责清晰、数据流和依赖容易追踪为目标，根据可读性和维护成本判断是否需要拆分。
- 当文件较长、职责过多、数据流难以追踪或局部修改容易影响无关逻辑时，先判断是否存在可独立理解的职责。适合拆分时，按职责和数据流划分，并明确文件间的输入、输出与依赖。
- 避免为了满足行数而机械拆分；如果拆分会隐藏关键关联、增加循环依赖或造成频繁跨文件跳转，可以保留较长文件。
- 修改已有大文件时，优先处理与当前任务相关、确实影响理解的部分，不要求顺带重构整个文件。
- 自动生成文件、静态数据、框架要求集中声明的文件等，可以不按行数拆分。
- 拆分时保持原有行为和对外接口，按改动风险验证关键调用路径；文件头已有职责说明时，应同步更新。
