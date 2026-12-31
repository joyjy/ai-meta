---
name: engineering-exit
description: "Close out implemented source, docs, verification evidence and MR preparation. Use for ee, engineering exit, 工程收尾, 准备提审, 开 MR 前收束, ship this change, or turning a plan into final docs/ADR before opening an MR."
---

# engineering-exit

收束源码、文档、验证与 Git 交付；context 保存归 `save-context`。

## Flow 交付边界

核对项目 `index.md` 的 `gitlab.flow`（分支与强推保护由 `git-flow-guard` hook 自动兜底）：

- `l1`：非 default 分支交付；存在未核实的 release-impact 时暂停远端写入，纯 post-merge 事项留具体动作。
- `l2`：非 default 分支推送并创建/更新 MR（按 `references/mr-template.md` 设 assignee/reviewers）；非关键 release 风险交用户确认。
- `l3`：本地合回或直接在 default branch 提交并推送，无 MR；合并冲突时停在本地报告。
- `unknown`：仅本地提交与准备，待 flow 明确后再推送。

用户显式 `/ee` 时按上述 flow 完整执行；若有 `local-only` / `prepare-only` 等显式限制，按限制执行。worker 与顾问只交回结果。

## 工作区一并收拾

检查目标仓完整 working tree 与未推送提交：
- 已完成、验证通过的改动（包含其他会话留下的干净改动）按 concern 一并核验、提交并交付；仅明显损坏、测试失败或用户明确要求保留的 WIP 留在工作区并说明原因。
- 存在需拆分交付的独立改动且复杂时，按需参考 `references/dirty-closeout.md`。

## 按需加载 Reference

只加载本次命中的直接 reference：
- plan 收尾与历史归属：`../doc-arch-review/references/history-placement.md`；ADR 准入：`../doc-arch-review/references/decision-records.md`
- agent 文档门禁：`../agent-doc-hygiene/SKILL.md`
- 架构/source-map 变更：`../doc-arch-review/SKILL.md`
- release preflight：`references/review-gates.md`
- MR/PR 模板：`references/mr-template.md`
- 关联 loop-ledger / final-form 收口：`references/state-closeout.md`
- 修复了 repo-maintenance finding：`../../../gtd/docs/architecture/repo-maintenance.md`「修复交付收尾」

## Workflow

1. **核对范围与工作区**：确认 repo root、当前/目标分支、`gitlab.flow`，一并盘点工作区全部 dirty 与未推送提交；首次 push 或已有 MR 时先 fetch 目标分支检查分叉。
2. **验证与反代理门禁**：
   - 有发版版本号/发布产物或 `l1`/`l2` 业务服务时，按 [release-version-check.md](../../docs/reference/release-version-check.md) 核对版本遗漏。
   - 跑完项目必需检查与最窄主路径验收，提供真实运行输出或可观测证据（编译通过或 mock 绿灯不能替代行为验收）。
   - 若本次 diff 新增或修改了测试文件，顺手按团队 `testing.md` 去掉与实现同构的低价值测试；未改测试直接跳过。
3. **代码评审（按 flow 与预算阶梯）**：
   - `l1`/`l2` 及个人核心底座仓的非琐碎交付：预算够（`allow`）时默认经 `references/gpt-review.md` 派无头 Codex 独立评审（Codex 会话自写代码走 `../review-router/SKILL.md`）；预算收紧按 `tool-routes.md`「多端分工与派活」四级阶梯降级（先停执行/顾问，再缩为单轮 `simple` 复核，最后才跳过 review 并在结论注明）。
   - 普通 `l3` 琐碎改动：按需自审或执行用户/项目显式指定的评审。
   - 评审意见按 `act on` / `consider` / `noted` / `dismissed` 四桶处置，否决项在 `dismissed` 桶附代码或实跑依据。
4. **同步文档与状态**：运行 `~/.ai/scripts/check-docs-hygiene <root>`，按其输出的 `triggers`、`pending_plans`、`okf_issues` 与 `broken_links` 确定性执行命中的 `agent-doc-hygiene` / `doc-arch-review` 或 plan 沉淀；行为、契约、runtime 或入口变化同步对应 owner 文档。
5. **Git 交付与生效读回**：复核 staged diff、分支、flow 与检查结果后提交推送；MR 写后回读 identity 与 CI 状态；若项目声明了重启/部署生效步骤，一并执行并读回 running identity 与健康状态。
6. **结算 Finding**：scope 对应的 repo-maintenance finding 已提交验证后，按 GTD「修复交付收尾」结算。

## Output

先给终态（提交号、远端回读、MR 链接、生效状态），再精简列出 checks、保留项与风险。
