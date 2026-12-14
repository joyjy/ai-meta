---
name: coding-conventions
description: Proactively route team coding conventions and reusable engineering patterns during implementation, debugging, verification or review. Use for cc, consumer pattern, consumer replay (消费后内部重放), bastion-host script handoff (跳板机脚本交付), convention init or validation (约定初始化 / 校验), preference and pitfall maintenance, pattern distillation (范式提炼), and data-warehouse modeling (数仓建模).
---

# coding-conventions

## Routing

- 新增、修改或评审自有 CLI：读取 `<团队约定>/cli.md`；涉及 `usage` 实现时，同读 `patterns/cli-usage-observability.md`。不以项目未接入 CLI 约定或尚无统计需求为由跳过。新增或调整个人本机工具的归属、安装发布或运行装配时，同读 [个人本机工具管理](../../docs/architecture/local-tool-management.md)；普通命令内部修改不触发。
- 实现或修复业务行为时，先读 `<团队约定>/general.md` 的业务切面检查和 `<团队约定>/testing.md`。即使未计划修改测试或日志，也要检查现有结构。仅选择验证方式、新增或保留测试、执行测试减法时，仍先读 testing 约定的保留标准。项目明确要求的检查继续执行。
- 项目 `AGENTS.md` 有团队约定链接块（`code-conventions:begin links`）：按块中列出的 ID 读取 `<团队约定>/<id>.md`。块仍固定提交时同样读 main 副本，并报告该块待迁移。有旧 `coding-conventions:begin <id>` 正文块：按 ID 读取 `<团队约定>/<id>.md`，块内正文是旧快照，不作依据。个人父级的 `preferences` 块是个人偏好正文，直接按块内容执行，不按 ID 解析。用户明确指令与更高层执行边界优先。报告不在团队约定索引中的 ID。
- 项目没有这两种块但要实现、调试、验证或评审：按技术栈读团队约定；团队 / 外部项目不加载 `preferences/*`。
- 用户提到 `consumer pattern`、`consumer replay` 或“消费后内部重放”时，先走 `patterns/consumer-delivery-failure-isolation.md` 的恢复图；路径到达 R1／R2 时，再用 `patterns/consumer-owned-retryable-execution-unit.md` 判断执行契约与适用性。用户明确指定其他定义时遵从该定义。普通 `consumer` 一词仍按下方场景信号路由。
- 按 Pattern Routes 用当前任务场景定位 SOP。先检查事实和约束，再选择解法；不等识别出缺陷或选好技术才加载，不预读无关正文或递归 Related。
- 新建、复制或扩展 Kubernetes integration 测试环境，或在 integration namespace 中调试、录制、回放或清理环境（包括新建、删除或切换 namespace）：读取 `<团队约定>/lintest.md` 的资源预算和 namespace 约束。
- 代码实现：读取 `references/structural-checkpoints.md`，按行为阶段执行结构检查。
- 创建或清理 Git worktree：读取 `references/worktree-lifecycle.md`。
- 初始化、接入或迁移团队约定链接块、修改约定内容、配置 hook 或接入 `node-test-kit`：读 `references/project-initialization.md`，按已授权目标扫描；范围未定时展示候选并确认。只读校验工程约定和验证能力时读 `references/project-audit.md`。
- 维护 pitfall：读 `references/pitfall-maintenance.md`；候选只读 `preferences/pitfall-watch.md` 的相关 signature；晋升同读 `../../docs/reference/evidence-classification.md`。
- 维护 pattern：读 `references/pattern-maintenance.md`；晋升时同读 evidence classification；调整 label 才读 `patterns/label.md`。
- 目标 SQL 方言不明，或首次使用日期、字符串、行构造等方言特性：读 `preferences/temporary.md` 的对应未过期条目。
- 用户要求跳板机执行、无法 scp、编码加剪贴板或分批名单交接：读取 `preferences/bastion-script-handoff.md`。用于个人手工交付，不注入团队源码。
- 用户要求生成供后台手工执行的 SQL：读取 `preferences/sql.md`。这是个人交付偏好，不注入团队项目，不用于约束项目源码中的 SQL。
- IDaaS 服务的行为变更：读 `preferences/lintest-walkthrough.md`。
- 修改 Auth UI 或 Account UI 的行为或样式、修 UI 缺陷，或在浏览器集成套件（`iam-account-integration`、`example-partner-integration`）新增或修改场景：先读目标套件的 `AGENTS.md` 和它指向的场景文档，再读 lint-test `docs/scenario-organization.md` 的「缺陷」「运行参数」两节。lint-test 文档用 `git -C ~/Documents/projects/lint-test show origin/master:<路径>` 读，不读工作 checkout。
- 创建或更新 MR/PR、准备正式回归或合并前：读 `<团队约定>/git.md` 的目标分支同步约定。处理 Git 合并冲突、stacked branch 同步或批量选择 ours/theirs 时，同读其合并与冲突核验约定。

## Ownership Boundaries

- 约定正文归团队仓，路由、pattern、个人偏好和 hook partial 归本 skill；任务归 `gtd`，工具路线摩擦用 `~/.ai/scripts/agent-frictions` 登记。
- `hooks/` 的 partial 可注入项目 hook；`preferences/` 只进个人层；`patterns/` 只在 forces 命中时读取。UI 方向归 `design-direction`，只从已解析的个人 project root 读 `DESIGN.md`；GitLab flow 和 MR baseline 归 tool routes、context / exit skills 与项目 `index.md`。

## 团队约定

- 跨项目编码约定的正文只在团队仓 `example-org/dev/code-conventions` 的 `docs/conventions/<id>.md` 维护，本 skill 不保存副本。可用 ID 和读取时机以 `<团队约定>/README.md` 为准。
- `<团队约定>` 指 `~/.cache/code-conventions/main/docs/conventions`，跟随团队仓 main。
- 每个 session 首次读取前运行 `test -d ~/.cache/code-conventions/main || git clone -q git@gitlab.example.com:example-org/dev/code-conventions.git ~/.cache/code-conventions/main` 和 `git -C ~/.cache/code-conventions/main pull -q --ff-only`。更新失败时用现有副本，并说明可能不是最新。副本只读；不从团队仓的工作 checkout 读取正文。
- `general` 是默认基线；其余只加载有 repo 证据的约定。

## Pattern Routes

按“正在新增、修改或评审什么”匹配当前变更域，不以已经诊断出风险为前提。只加载命中场景的 SOP；正文先检查前提，再选择或排除方案。约定底线、条件检查和可选解法分开，不把整份实现或验证清单变成通用要求。

### 默认要求

- 自有 CLI 的 `usage`：准入由 `<团队约定>/cli.md` 持有，实现时读 `patterns/cli-usage-observability.md`。
- 简单 UI 提交的 pending、结果反馈和重复触发保护：执行 `<团队约定>/frontend.md`，不因此加载整套交互协调方案。

### 条件必查 SOP

- 新增或改变 Kafka / RocketMQ consumer 的确认、重试、异常传播、并发或顺序：`patterns/consumer-delivery-failure-isolation.md`。从影响范围节点开始走决策图，不默认先处理后确认，不改变无关 topic。仅改业务字段不触发。
- 改变线程池、后台队列或 consumer / listener 的资源装配、准入或启停：`patterns/graceful-shutdown-anti-leak.md`。先查资源归属与退出边界；仅改业务字段不触发。
- 多阶段 UI、连续输入请求协调、并发或后台回写、乐观更新及 Undo：`patterns/ui-interaction.md`。先查交互冲突；纯布局和简单提交不触发。
- 同时存在软删除与业务唯一键，且本次改变其创建、删除、重建或恢复：`patterns/lifecycle-safe-soft-delete-uniqueness.md`。从 Q0 开始走决策图，先回答历史与标识复用偏好，不预选 delete token。
- 新增或改变分布式锁／租约保护的任务：`patterns/renewable-owner-checked-lease.md`。先查库的续期、释放与失锁语义。使用 Reactor 与 Redisson 时，同时检查持有者编号和取消时的释放。
- 建设或调整分析模型、共享指标、数仓层或回刷：`patterns/business-process-first-warehouse-modeling.md`。先定粒度和消费契约，不要求完整分层。
- 改变 Java / JDBC 时间持久化、跨时区展示或本地周期调度：`patterns/explicit-wall-time-and-instant-boundaries.md`。先定时间语义；普通时间类型引用不触发。
- 对存量对象上线或收紧强制动作（密码过期、账号冻结、强制迁移），且执行前要先通知：`patterns/notice-gated-enforcement-rollout.md`。先查通知容量、送达事实能否查询，以及没有可用通知渠道的对象怎么处理；对象少到一次能通知完时，固定截止时间加一次通知即可。
- 首次接入外部 API / SDK，或改变版本、端点及响应处理：`patterns/vendor-api-contract-preflight.md`。先核对已有 adapter 和契约证据；普通调用已验证入口不重做预检。
- 新增缓存、设计缓存 client，或改变缓存读写与失效链路：`patterns/authority-first-cache-consistency.md`。该文件统一提供 cache-aside、read-through、write-through、write-behind / write-back、refresh-ahead 与不加缓存的选型表。先查权威提交、新鲜度、writer 覆盖和恢复能力。按当前约束选择最少机制，不因模式名或“最佳实践”默认叠加功能。
- 跨进程、存储或区域的状态设计，按当前待决问题选一份，不整组加载：
  - 谁接收、谁提交、谁排序、谁保存副本：`patterns/authority-ordering-replication-separation.md`。
  - 成功响应证明什么、读取何时可见、超时如何处理：`patterns/operation-scoped-consistency-contract.md`；具体缓存问题走缓存 SOP。
  - 故障时要守住什么、允许什么、如何恢复：`patterns/failure-model-first-distributed-state-design.md`。机制尚未选择时也适用。

### 可选解法的场景入口

以下 SOP 用来作选择，不表示必须采用同名实现。先完成前提检查；不适用时沿用已有简单方案，不为匹配 pattern 改造需求。

- Consumer 业务动作需要按对象补做、重试或 backfill：先走 `patterns/consumer-delivery-failure-isolation.md` 的恢复图，记录接受的风险；路径到达 R1／R2 时读 `patterns/consumer-owned-retryable-execution-unit.md`。不默认增加人工 API 或 Inbox。
- 批量清理持久数据、调整扫描／删除／checkpoint：`patterns/primary-key-sweep-for-destructive-cleanup.md`。先查索引与执行边界；已有合适索引优先使用，不预设全表主键扫描。
- 多区域统一入口、各区本地读，同时不允许冲突合并：`patterns/single-writer-forwarding-edge-replica.md`。先比较现有事务／托管存储能力和分区要求；不预设单写转发拓扑。
- 多个请求或实例同时为同一个 key 调用昂贵或受限的下游（缓存回源、第三方校验、token 获取）：`patterns/inflight-request-coalescing.md`。先量化同 key 重叠次数和单次成本；重复少时保持现状，不预设共享存储屏障。

## 决策图 pattern

部分 pattern 的 Pattern 节是 Mermaid 决策图。按图执行时：

- `{问题}` 是事实问题，`{{偏好}}` 是业务偏好问题。`[策略]` 的动作、收益、风险和不变量查节点说明表。`[[pattern-id]]` 在路径到达时才读取。虚线是叠加约束，不是分支。
- 每个问题都有「未知」分支。事实未知走 `S0`：查代码、配置和版本后回到原问题。偏好未知走 `S1`。
- 偏好答案只有三类来源：本次用户的明确要求、已记录的业务契约、现有行为。只有 agent 判断时视为未知。改变现有行为需要用户本次要求或确认。
- `S1` 向用户列出各分支的收益、接受的风险／成本和推荐，确认前保留现有行为。用户选择用风险换收益时照做，不追加更可靠的方案。风险超出来源原话的范围时，也走 `S1`。
- 结束时记录 `path`（按顺序的节点与答案）和 `basis`（每个偏好节点的来源）。

## Safety Gates

- 写入须有明确目标与范围；复用用户已有授权。新增未授权的团队约定链接、hook 或构建集成时，先展示具体改动再确认。
- 团队 / 外部项目不注入个人路径、私有 helper 或 `preferences/*`。
- 不临场编写 partial 之外的 hook。已提供 partial 也要先在目标 repo 验证命令并披露目标与行为；复用已明确的 hook 授权，只有范围未定时才确认。
- pattern/pitfall 晋升按对应 reference 保留可核验 evidence；一次性事故不进团队约定。

## Completion Standard

按选中约定实际验证；接入或 audit 验收由命中的 direct reference 负责。
