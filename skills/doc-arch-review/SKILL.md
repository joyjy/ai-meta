---
name: doc-arch-review
description: 编写、更新或评审架构文档、source-map、ADR 与长期文档，或将已实现的 docs/plan/ 沉淀收尾为正式文档；校验正确性、唯一事实源、变更指引与 OKF 分层标准。Use when drafting, updating, or reviewing architecture/durable docs, source maps, ADRs, OKF docs, or promoting/closing implemented plans.
---

# doc-arch-review

用于编写、更新或评审架构与长期文档，防止文档与真实实现脱节、事实源冲突或 `docs/plan/` 长期积灰。默认只读评审，收到编辑授权后直接按归属修订。

## 核心触发与按需参考

- **确定性预检**：开始前运行 `~/.ai/scripts/check-docs-hygiene <root>`，直接获取 `docs/plan/` 积压、OKF `type` frontmatter 缺失与断链清单。
- **新建或大改架构/长期文档**：先读 `references/okf-standard.md` 对齐对象边界、事实源与分层（存在规范冲突才读 `references/okf-spec.md`；需结构重组读 `references/okf-architecture-layout.md`；新建知识对象用 `templates/okf-knowledge-object.md`）。
- **已实现 plan 沉淀与收尾**：读 `references/history-placement.md`，将仍有效的契约/边界升入正式架构文档，过时 plan 归档或清理。
- **全仓架构或 `source-map` 变更**：读 `references/repo-architecture-review.md` 与 `../../docs/architecture/source-map-contract.md`。
- **ADR 准入与评审**：读 `references/decision-records.md`（ADR 不是默认产物，不满足正向准入条件时留注释或架构正文）。
- **混合证据分级**：读 `../../docs/reference/evidence-classification.md`。

## 分工与落点边界

- Agent 入口瘦身、重复规则清理归 `agent-doc-hygiene`；本 skill 聚焦产品/工程架构语义与长期文档严谨性。
- 长期文档只保存**当前有效事实、边界、决策、不变量与变更指引**；未实现计划归项目控制目录 `docs/plan/`（由 `route-context` 解析）。

## 评审五轴与严重度

1. **正确性**：路径、模块、命令、生成物、流程与 owner 核对真实代码与运行态。
2. **完整性**：范围、拓扑、归属、主流程、不变量、风险与变更指引齐备（仅当缺失会影响决策时提为 finding）。
3. **一致性**：相邻文档无冲突，同一事实仅有一个 canonical owner。
4. **可维护性**：当前事实与计划、历史、runbook 清晰分离，链接稳定。
5. **变更指引**：维护者能直接看出影响层、校验入口、风险与决策依据。

严重度：`P0` 导致危险或不可能操作；`P1` 错误/模糊的边界或事实源易致错误实现；`P2` 明显维护成本；`P3` 纯措辞改进。

## 输出

只读评审按严重度先给 `Findings`（含精确证据与修正建议），再按需附 `Completeness` / `Open Questions` / `Overall`；无实质问题直接说明并标出未核实范围。授权编辑后简报改了哪些文件、迁移内容与链接/路径核验结果。
