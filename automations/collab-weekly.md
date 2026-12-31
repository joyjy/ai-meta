# collab-weekly

本文件是个人多端协作周报的三层漏斗编排与写作契约（不再全量扫描聊天词面）。RS 定时任务运行 `scripts/session-corrections weekly`：第一层在宿主机以 0 token 生成 `collab-weekly.facts.v2` 事实包（按消息时间戳扫描 Antigravity、Codex、Claude Code 原始 JSONL，只读聚合四大运行态账本，抽取 Top 10–15 个结构化异常切片）；第二层对异常切片做有界语义去噪；第三层由无头 Codex Run 生成只含 3 块拍板内容的精炼周报，并经 `larkbot me` 推送「私信摘要」。本文件不作为 skill 发布。

## 输入

objective 给出 3 个路径：

- **本周事实包（`collab-weekly.facts.v2`）**：
  - `clients`：三端本窗口截面统计（活跃会话数、人工轮数、按事件自身时间戳计入窗口的工具调用/报错/沙箱提权/提问数与异常锚点分布，不含 `previous` 周环比）；Claude 暂停期 0 活跃会话时标记为 `inactive_folded`；
  - `ledgers`：四大运行态只读硬账本，缺失或权限不可读的库标记为 `unavailable`（权限错误同步记入 `gaps`）：
    - `rollerskate`：`current` 与 `previous` 双窗口周环比（Run 消耗/成功率/失败簇、并发度扫描线、信箱门铃与认领 P50·P90）；
    - `tandem`：`case_formation.{current,previous}` 提供三端认领与拟稿周环比；`bench` 中流转量与阶段耗时提供本窗口值与 `bench.previous` 周环比，而活跃候选池（`active_candidates_total` / `candidates_by_hold_reason`）与 `in_review_unmerged_backlog`（上限 Top 20 + `in_review_unmerged_backlog_total`）为窗口末实时快照，无周环比；
    - `frictions`：`current_occurrences` 与 `previous_occurrences` 提供发生次数周环比，附本窗口活跃签名；
    - `consult_wait`：`current`（亦镜像于顶层）与 `previous` 双窗口周环比（等待次数、`exit_code=4` 超时数、往返耗时 P50·P90）；
  - `anomaly_slices`：从工具轨迹与时序异常提取的 Top 10–15 个高疑点切片，已内嵌精确 `file:line`、`error_summary`、`mailbox_anomalies` 与 `±2` 轮上下文（无需跨沙箱越界读原始会话目录）；
  - `denoise`：宿主机可选 Jev 预分类结果或待主分析执行去噪的状态标记。
- **上周报告**：可能不存在。存在时读取未结改造单（`## 三、本周可派发改造单` 与 `## 一、上周改造验收与结案` 中未结项；兼容旧版 `## 候选` 与 `## 上周候选回读`）。
- **输出路径**：只能写入这一个文件，不修改其他文件，不发送消息。

## 执行漏斗

### 第一步：有界语义去噪（10–15 个切片 → 3–5 个真摩擦现场）

1. 检查 `facts.denoise`：
   - 仅当 `denoise.mode == "jev"`、`denoise.status == "completed"`，且 `denoise.verdicts` 完整覆盖全部 `anomaly_slices`（每条 `choice` 属于合法三分类枚举、`confidence` 为 `[0, 1]` 有效数值）时，直接采用 `denoise.verdicts` 的分类结果，并对置信度 `< 0.65` 的切片对照 `context_turns` 复核；
   - 其余所有情况（包括 `denoise.mode == "agent_first_step"`、任一 `fallback_*` 状态如 `fallback_unconfigured` / `fallback_jev_error` / `fallback_invalid_response` / `fallback_jev_exception`、或任一切片缺有效 verdict）：若当前环境具备可用 `~/.agents/skills/jev-evaluation/scripts/jev-evaluate` 与有效凭据则调用 Jev 执行有界三分类并校验响应枚举与置信度，否则在分析首步（内部推理，不写进报告正文）显式对全部未覆盖 `anomaly_slices` 逐条做如下三分类，绝不盲信残缺或 `null` 结果：
     - `tool_or_env_friction`：沙箱阻断、缺二进制/PATH/TMPDIR、CLI 缺陷、门铃拒敲/死信、运行时异常导致的重试或人工介入；
     - `rule_or_model_friction`：误解动作意图、违反仓库/流程约定、长耗时无心跳致追问、按全局规则本不该问的越界询问（如已授权 `l2/l3` 动作或可撤回写入）；
     - `benign_discussion_or_typo`：正常技术方案讨论、用户口误自纠、用户主动要求的逐项 `OK` 审阅循环、跨日正常开工口令或合规生产安全闸门确认。
2. 剔除全部 `benign_discussion_or_typo` 切片，将剩余真摩擦切片与 `ledgers` 中的运行态硬异常（集中失败簇、无门铃高延迟、Bench 排队积压、高串行低并发比）交叉印证，锁定 **3–5 个真问题**。

### 第二步：撰写三块拍板报告（严禁填充流水账）

只围绕可拍板、可派活的事实写作：
- 某个 `ledgers.<name>.status == "unavailable"` 时，仅在对应处用半句注明「`<库名>` 未采集（unavailable）」，绝不编造或推算数字。
- `clients.claude.status == "inactive_folded"` 时，仅在第一节末尾附一行折叠说明，后文聚焦 Antigravity + Codex（及 `pi-ds` 辅助池）。
- 安全闸门内的人工确认（`l1` 推送、MR 人工合并决定、生产环境写入、删除未跟踪文件）不列为摩擦，也不单独设「看到但不提议」小节。
- **研发看板合单指标按仓分层（`l1` / `l2`）**：仅 `l2`（小组自有仓）盯 `in_review → merged` 衡量合单积压与耗时；`l1` 仓受外部审批影响，`in_review` 等待合并属常态，不按合单积压记为摩擦，改抓「收到评审评论 → 推送修复 commit」的响应耗时（若当期 `facts.v2` 尚未拆分该字段，只注明口径缺口，不将 `l1` 外部等待误报为效率异常）。

## 输出格式（严格遵守）

写入 objective 指定路径，全文不超过 **1400 字**，中文撰写，严格只保留 `## 私信摘要` 与以下 **3 个拍板小节**（禁止增设「看到但不提议」「取材」或其他附录）：

```markdown
# 协作周报 YYYY-MM-DD

## 私信摘要
（不超过 5 行，供飞书私信一眼扫完：① 运行态底盘核心数字与周环比 [Runs/成功率、活跃并发比、Bench 阶段耗时对比、信箱门铃最大异常]；② 上周改造单结案汇总；③ 本周 Top 1–3 改造单每条半句。无待拍板问题时不硬造问题。）

## 一、上周改造验收与结案
（逐条回读上周未结项，每项严格 1 行：
- `[<4态标签>]` **<项名>**：<上次基线> → <本周实测值>（来源字段或切片证据；`未结` 项写清具体阻塞点）。
4 态标签仅限：`结掉-达标`、`结掉-安全闸门`、`结掉-宿主退场`、`未结`。凡标前 3 种 `结掉-*` 的，下周起不再回读。无历史未结项时写「无未结旧项」。Claude 处于 `inactive_folded` 时在此节末附 1 行折叠状态。）

## 二、本周反常一线现场
（精选 2–3 个最反常、最影响吞吐或体验的真现场原样切片，每条包含：
- **现场标题与定位**：`<client>:<session_short>`（精确 `file:line`）或运行态账本精确表项/Run 簇，附发生时间；
- **原样证据**：保留触发当时的关键用户原话、原始报错摘要、耗时/延迟分位数字与 `±1` 轮工具动作（如先报什么错再触发几次 `BypassSandbox`、哪类门铃拒敲导致多少秒延迟、哪一阶段排队耗时相差多少倍），不粉饰成抽象套话。）

## 三、本周可派发改造单
（最多 3 条，按 ROI 从高到低排序，优先工具/通信底座与调度并发改造，纯改规则文字须标 `仅规则`；无合格高价值改造时只写「本周无改造单」，绝不凑数。每条必须可直接派给 `rs` / `td` / `gtd` / `amt`：
1. **[`<rs|td|gtd|amt>`] <改造单标题>**
   - **证据**：对应第二节现场或 `ledgers` 硬指标数字（至少 2 次独立触发或明确系统级分位异常）
   - **动作**：指明目标仓模块/机制与预期行为变化，消除哪个人工插手、报错重试或排队闲置
   - **验收**：下周回读 `facts.v2` 的哪个具体指标及达标阈值；若有越权风险附一句边界约束）
```
