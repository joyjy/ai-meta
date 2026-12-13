---
name: engineering-exit
description: "Close out implemented source, docs, verification evidence and MR preparation. Use for ee, engineering exit, 工程收尾, 准备提审, 开 MR 前收束, ship this change, or turning a plan into final docs/ADR before opening an MR."
disable-model-invocation: true
---

# engineering-exit

收束源码、文档、验证与 Git 交付；context 保存归 `save-context`。

## Flow 交付边界

Follow the [shared Git authorization rules](../../instructions.md#1-safety-gates). Reuse an existing deployment or publication authorization for its clear scope and target; do not ask separately for necessary commits or pushes. Invoking `ee` alone grants no Git write authority. `prepare-only` performs no Git writes; `local-only` permits only authorized local actions. Failed gates block the affected write.

On this machine, use `l3` without looking up or requiring `gitlab.flow`. Deliver on the current branch; branch position does not grant merge or push authority. Use PR/MRs only when explicitly requested or required by project rules. Do not automatically switch branches or merge into the default branch. If a branch, remote, or target cannot be resolved, prepare the reviewable result and clarify only the missing decision. User and project review gates still apply.

## 工作区一并收拾

检查目标仓完整 working tree 与未推送提交：
- 在当前授权范围内，已完成、验证通过的改动按 concern 核验、提交并交付；超出当前授权范围的独立 ready 改动需单独授权（参考 `references/dirty-closeout.md`），WIP / 损坏 / 测试失败项留在工作区并说明原因。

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

1. **核对范围与工作区**：确认 repo root、当前/目标分支（本机统一按 `l3`，无需查 `gitlab.flow`），盘点工作区全部 dirty 与未推送提交；首次 push 或已有 MR 时先 fetch 目标分支检查分叉。
2. **验证与反代理门禁**：
   - 有发版版本号/发布产物或 `l1`/`l2` 业务服务时，按 [release-version-check.md](../../docs/reference/release-version-check.md) 核对版本遗漏。
   - 跑完项目必需检查与最窄主路径验收，提供真实运行输出或可观测证据（编译通过或 mock 绿灯不能替代行为验收）。
   - 若本次 diff 新增或修改了测试文件，顺手按团队 `testing.md` 去掉与实现同构的低价值测试；未改测试直接跳过。
3. **代码评审（按 flow）**：
   - `l1`/`l2`：当前会话经 `../review-router/SKILL.md` 自审（`caller=engineering-exit`）；涉及跨模块/高风险且 `agent-state budget --client codex` 返回 `allow` 时，可选按 `references/gpt-review.md` 交 GPT 复审。
   - `l3`：仅执行用户或项目显式指定的评审。
   - 评审意见按 `act on` / `consider` / `noted` / `dismissed` 四桶处置，否决项在 `dismissed` 桶附代码或实跑依据。
4. **同步文档与状态**：运行 `~/.ai/scripts/check-docs-hygiene <root>`，按其输出的 `triggers`、`pending_plans`、`okf_issues` 与 `broken_links` 确定性执行命中的 `agent-doc-hygiene` / `doc-arch-review` 或 plan 沉淀；行为、契约、runtime 或入口变化同步对应 owner 文档。
5. **Git 交付与生效读回**：复核 staged diff、分支、授权范围与检查结果后按上述交付边界提交与推送；MR 写后回读 identity 与 CI 状态；若项目声明了重启/部署生效步骤，一并执行并读回 running identity 与健康状态。
6. **结算 Finding**：scope 对应的 repo-maintenance finding 已提交验证后，按 GTD「修复交付收尾」结算。

## Output

先给终态（提交号、远端回读、MR 链接、生效状态），再精简列出 checks、保留项与风险。
