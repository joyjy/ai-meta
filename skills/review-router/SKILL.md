---
name: review-router
description: Route code/MR/PR, module, whole-repository, simplification and explicit design reviews, plus concise change overviews for domain-boundary inspection. Use for rr. Excludes ordinary document requests and feedback triage.
---

# review-router

只读代码/设计评审路由：先固定 scope、target 与 baseline，再选 strategy，输出 findings、verdict 与必要时的升级建议（不修复代码或写入远端）。

## Scope 与 Baseline

开头简述 scope、target 与 baseline（不静默用 `HEAD~1` 代替缺失 baseline）：

| Scope | Boundary |
| --- | --- |
| Incremental re-review | 上次评审后的变更、未解决 finding 及受影响消费者 |
| Complete delivery | 交付基线后的 task commits、dirty、消费者与集成证据（MR 绑定真实 base/head） |
| Existing module | 当前实现、职责、依赖、兼容与调用方（无需 diff） |
| Whole repository | 已识别 repo 的代码、文档、构建配置与验证入口（按顶层区域标注 inspected/sampled/excluded） |

- **变更导读**：跨模块/大改动或用户明确要求解释改动构成时，先按 `references/change-overview.md` 写 ≤15 行导读；小改动直接进入评审。
- **版本核对**：仅在评审含版本号/发布配置的发版 MR 时，按 [release-version-check.md](../../docs/reference/release-version-check.md) 核对版本遗漏。
- **显式 `design`**：绑定提案、约束与待决问题，验证现实可行性（不替代 `doc-arch-review` 或 `grill`）。

## Strategy 路由

- 用户显式指定 strategy 时直接执行（含 `simple`、`design`）。
- 重构、架构治理、拆大文件或 code health → **`quality`**。
- 删除冗余、YAGNI、原生替代或过度设计 → **`prune`**；明确要求测试减法 → **`prune/tests`**。
- 其他普通 `rr` / `caller=engineering-exit` → **`simple`**（仅在有明确未决高风险问题时升级一次）。

## Direct Routes

- **Simple**：`references/simple-review.md`
- **Design**：`references/design-review.md`
- **Challenge**：`references/challenge-review.md`
- **Evolution**：`references/evolution-review.md`（需 caller 维护轮次状态）
- **Two-axis**：`~/Documents/reference/matt-skills/skills/engineering/code-review/SKILL.md`（Spec / Standards 双轴）
- **Quality**：`~/Documents/reference/addy-agent-skills/skills/code-review-and-quality/SKILL.md`（仅读 Five-Axis / Review Process / Verification）
- **Prune / tests**：`references/test-prune.md` + 团队约定 `testing.md`
- **Prune（代码）**：`~/Documents/reference/ponytail/skills/ponytail-review/SKILL.md`（标记 `delete|stdlib|native|yagni|shrink`，结尾给净减行数）

本地外部 lens 缺失时按其核心维度执行，不继承外部 tracker 工作流。

## 核查底线与输出

- **Findings**：按严重度排序，锚定 `file:line` 或命令证据，写清影响与修正建议；无实质问题写 `no material findings`。
- **反代理验证门禁**：纯编译通过、mock 绿灯、历史缓存或口头自述不构成行为验收；复核既有评审意见时按 `act on` / `consider` / `noted` / `dismissed` 四桶分流，其中 `dismissed` 必附代码或实跑拒斥依据。
- **热路径与并发核查**：涉及锁、热路径或短命 CLI 时，核查事务/锁内是否存在全表扫描、大查询或外部子进程，以及短命进程是否误用进程内内存防重。
- **升级建议**：仅在存在明确未解决的高风险问题时，结尾给出一行建议的下一轮 strategy 与具体问题。
