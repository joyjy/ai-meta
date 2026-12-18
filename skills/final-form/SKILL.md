---
name: final-form
description: Turn a request, context next step, GTD item, or follow-up into an executable final-form for Codex or a human. Use for ff, final form, work order, clarify the requirement, make this dispatchable, or asking whether a next step is ready to execute.
---

# final-form

将模糊或待拆解的意图收敛为最小可执行规格（只出规格，不执行改动）。

## 核心步骤

1. **消除歧义**：把「这些」「全部问题」还原为精确对象与路径；绑定真实可运行的项目验证入口（Gradle 按 `tool-routes.md`），缺失命令如实标为验证缺口。
2. **收窄终态效果**：同一目标存在多种终态（如评论 vs 关闭、草稿 vs 发布、整理 vs 删除）时，默认按最窄已授权效果收敛；更强副作用显式标明未授权。
3. **只问最关键的 1 个阻塞项**：常规命名、格式与实现细节自行按推荐默认；仅当缺失选择会改变范围、验收、不可逆/远端动作或数据模型时提 1 个问题（多耦合结构决策转 `grill`）。
4. **输出规格**：未就绪时只展示 `Blocking question`；就绪后只展示 `Next`（显式 `/ll` 已含授权，直接把规格交回 `loop-ledger`）。

## 按需参考

- 机器契约、全量清单、已有会话续接、并行切分或 RS 自动化候选评估：`references/work-order-contract.md`
- 持久化、派发、就绪后修订与回归处理：`references/dispatch-and-regression.md`

## 输出模板

省略空的可选行：

```markdown
final-form:
- Goal: <单一目标>
- Scope: <包含项；关键排除项>
- Acceptance: <2–4 条可观测验收条件>
- Effect: <仅存在终态歧义时写：已授权效果 / 未授权的更强效果>
- Constraints: <仅任务特定约束>
- Blocking question: <仅受阻时>
- Ready: <yes|no>
- Next: <仅就绪时>
```
