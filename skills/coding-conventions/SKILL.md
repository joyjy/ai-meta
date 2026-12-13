---
name: coding-conventions
description: Use only on explicit invocation to route team coding conventions and reusable engineering patterns during implementation, debugging, verification or review. Use for cc, consumer pattern, consumer replay (消费后内部重放), bastion-host script handoff (跳板机脚本交付), convention init or validation (约定初始化 / 校验), preference and pitfall maintenance, pattern distillation (范式提炼), and data-warehouse modeling (数仓建模).
disable-model-invocation: true
---

# coding-conventions

本地路由层：连接团队仓 `example-org/dev/code-conventions`、个人 `preferences/`/`references/` 与私有工程 `patterns/`。

## Invocation

- Run this workflow only when the user explicitly invokes `cc` / `$coding-conventions`. Do not select it automatically during implementation, verification, or review.
- Project-declared conventions remain applicable without invoking this workflow; reading a required reference does not authorize initialization, injection, or convention maintenance.

## 团队约定（归属团队仓 `code-conventions`）

- 只读本地缓存：`<团队约定>` = `~/.cache/code-conventions/main/docs/conventions`（可用 ID 与读取时机以 `<团队约定>/README.md` 为准）。首次使用若目录缺失或需刷新，运行 `test -d ~/.cache/code-conventions/main || git clone -q git@gitlab.example.com:example-org/dev/code-conventions.git ~/.cache/code-conventions/main` 与 `git -C ~/.cache/code-conventions/main pull -q --ff-only`。
- 项目 `AGENTS.md` 含 `code-conventions:begin links`（或旧 `coding-conventions:begin <id>`）时，按块中列出的 ID 直接读 `<团队约定>/<id>.md`（发现固定提交的链接块或未知 ID 时报告）；无块时按技术栈读 `general.md` 及有 repo 证据的约定。
- 高频直达：
  - 自有 CLI：`cli.md`（含 `usage` 时同读 `patterns/cli-usage-observability.md`；改个人本机工具归属/发布时同读 `../../docs/architecture/local-tool-management.md`）。
  - 非琐碎功能实现或涉及测试变动：`general.md`、`testing.md`。
  - K8s integration namespace 创建/调试/清理：`lintest.md`。
  - 创建/更新 MR、合并冲突或 stacked branch 同步：`git.md`。

## 个人层与维护入口（不注入团队仓）

- 代码实现结构检查：`references/structural-checkpoints.md`
- 创建或清理 Git worktree：`references/worktree-lifecycle.md`
- 接入/迁移团队约定链接块、配置 hook 或 `node-test-kit`：`references/project-initialization.md`；只读巡检读 `references/project-audit.md`
- 维护 pitfall：`references/pitfall-maintenance.md`（候选查 `preferences/pitfall-watch.md`，晋升同读 `../../docs/reference/evidence-classification.md`）
- 维护 pattern：`references/pattern-maintenance.md`（调 label 才读 `patterns/label.md`）
- 个人交付偏好：后台手工 SQL 读 `preferences/sql.md`；跳板机脚本交付读 `preferences/bastion-script-handoff.md`；SQL 方言特例读 `preferences/temporary.md`；IDaaS 行为变更读 `preferences/lintest-walkthrough.md`
- Auth/Account UI 或浏览器集成套件（`iam-account-integration`、`example-partner-integration`）改动：先读套件 `AGENTS.md`，再经 `git -C ~/Documents/projects/lint-test show origin/master:docs/scenario-organization.md` 读「缺陷」「运行参数」两节

## Pattern 路由

按当前变更域精准加载命中的那一份 SOP；先核对前提，再采用满足当前约束的最简方案。命中 Mermaid 决策图 pattern 时同步读 `references/decision-graph.md`。

### 条件必查 SOP
- Kafka/RocketMQ consumer 确认、重试、并发、顺序或 `consumer pattern`/`consumer replay`：`patterns/consumer-delivery-failure-isolation.md`（路径到达 R1/R2 时读 `patterns/consumer-owned-retryable-execution-unit.md`）
- 线程池、后台队列或 listener 资源装配与启停：`patterns/graceful-shutdown-anti-leak.md`
- 多阶段 UI、连续输入协调、乐观更新或 Undo：`patterns/ui-interaction.md`（简单提交走 `<团队约定>/frontend.md`）
- 软删除与业务唯一键共存的创建/删除/恢复：`patterns/lifecycle-safe-soft-delete-uniqueness.md`
- 分布式锁/租约保护任务：`patterns/renewable-owner-checked-lease.md`
- 数仓建模、共享指标或回刷：`patterns/business-process-first-warehouse-modeling.md`
- Java/JDBC 时间持久化、跨时区或周期调度：`patterns/explicit-wall-time-and-instant-boundaries.md`
- 存量对象强制动作上线前的通知门控：`patterns/notice-gated-enforcement-rollout.md`
- 首次接入或变更外部 API/SDK 契约：`patterns/vendor-api-contract-preflight.md`
- 缓存选型、读写与失效链路：`patterns/authority-first-cache-consistency.md`
- 跨进程/存储/区域状态设计（按待决问题单选）：职责分离读 `patterns/authority-ordering-replication-separation.md`；读写一致性与超时读 `patterns/operation-scoped-consistency-contract.md`；故障恢复读 `patterns/failure-model-first-distributed-state-design.md`

### 可选解法参考
- 批量清理持久数据与 checkpoint：`patterns/primary-key-sweep-for-destructive-cleanup.md`
- 多区域单写转发与边缘副本：`patterns/single-writer-forwarding-edge-replica.md`
- 同 key 昂贵下游请求合并：`patterns/inflight-request-coalescing.md`

## 边界

- 团队/外部项目严格隔离个人路径、私有 helper 与 `preferences/*`。
- 仅使用 `hooks/` 已提供的 partial 注入项目 hook，注入前在目标仓验证命令。
- 仅将经可核验 evidence 支撑的可复用模式晋升进团队约定。
