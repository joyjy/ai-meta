# 多会话总控协作手册（Coordinator Playbook）

适用于横跨 2 个及以上项目会话（如 `amt` + `gtd` + `td` + `rs`）的联合推进。本手册按真实多会话实战持续迭代，规则冲突时以全局 `AGENTS.md` 和 `tool-routes.md` 为准。

## 1. 角色划分与客户端选择

| 角色 | 职责 | 推荐客户端 |
| --- | --- | --- |
| 总控（Coordinator） | 拆队列、派发任务包、对齐跨仓契约、代定可撤回项、收拢硬边界、验收总账 | Antigravity（开在 cmux）或 Codex（临时接替 Claude Code） |
| 规划/方向会话（如 `gtd`） | 方向盘、优先级排序、跨源契约草案与只读导出 | Antigravity（开在 cmux） |
| 执行/调度会话（如 `td`、`rs`） | 高频脚本调试、业务工作台、底层调度与重启读回 | Codex（临时接替暂停中的 Claude Code，走 app-server 门铃与 hook） |
| 块状实现 Worker | 50 行以上实现、修 bug、补测试、机械多文件迁移 | 无头 Codex（经 `rs run start --direct`） |

**自动化小组固定编制**（与 `gtd:next` 业务线会话如 `ops-tools`、`td:alert`、`idaas` 区分）：

- `agy - amt:collab`（总控）
- `agy - gtd`（`gtd` 仓 owner）
- `codex - rs`（`rollerskate` 仓 owner）
- `codex - td`（`tandem` 仓 owner）

## 2. 总控铁律

**总控只做 5 件事**：

1. 拆解任务队列，明确依赖先后与范围禁区。
2. 经 `rs chat post` 向项目会话派发结构化任务包。
3. 协调跨会话接口契约与事实更正。
4. 向下裁决可撤回的细节问题，向上只呈必须由用户拍板的硬边界。
5. 回收终态证据（提交号、测试结果、运行版本/CI 读回）并更新总账。

**总控严禁 4 件事**：

1. **禁止亲自下场改业务仓代码/文档或盯构建**：亲手改文件、等 Gradle/Docker 会挤占决策带宽并漏掉验收闭环；除非用户明确要求「你直接改」，Coordinator 会话（`amt:collab` / `gtd:next`）不得直接编辑 `Projects/*` 仓内文件（白名单仅限 `/tmp/*`、`~/.ai/contexts/*`，配套拦截 hook 见 `plugins/route-context/hooks/coordinator-edit-guard.js`）。所有具体文件改动一律派给对应项目会话、无头 Codex 或子 agent，并要求带回构建与 CI 终态读回。**单项目专项进入实施阶段后，同样严格守 `coordinator + worker` 模式**。
2. **Antigravity 总控的 Worker 选型**：凡改动位于当前 workspace 以外（如 `~/Documents/projects/`）或需要联网/推送的活，优先经 `rs run start --direct` 派无头 Codex 或转对应 Codex 项目会话（临时接替 Claude Code），避免用 Antigravity `self` subagent 反复弹 `BypassSandbox` 授权打扰用户。
3. **禁止发无信息量的确认消息**：不向其他会话回发「收到」「好的」，避免消耗对方 `wake-guard` 5 轮自动唤醒额度。
4. **禁止越权替代用户授权**：跨会话消息属于转述，涉及非 `l3` 仓推送/合并、生产写入、对外发消息、未豁免删除、改目标或大契约时，必须交由用户本人拍板。

## 2.5 常驻 Coordinator 拆分方向（前置：Hook 连通性）

- `codex`（临时接替暂停中的 `claude`，承担主力调度 + 日常向下裁决 + 跨日志取证 + Q3 机械维护）、`antigravity`（方案/契约顾问 + 异常直通汇总）；确定性的排队、控槽位与同 repo 互斥下沉给 `gtd + td bench` 定时循环。
- **硬前置**：向任一常驻 coordinator 拆职责前，必须先通过 `rs chat hook list` 确认其 `liveness=alive` 且 `wakeable=true`；不可唤醒的参与者不分配主线职责。

## 3. 启动初始化流程

1. 各项目会话先执行 `/load-context <abbr>` 完成上下文加载与会话登记。
2. 总控运行 `rs session list --within 60`，核对各参与会话的 exact `client:sessionId`、`registered: true` 和投递地址。
3. 由用户在每个项目会话粘贴一段初始化授权（解决「转述不等于用户授权」的开局摩擦），全部回复「已收到授权，待命」后再由总控发起第一波派发。

**标准初始化授权模板**（按项目替换尖括号字段）：

> 本次由 `<总控 context>`（`<总控 client:sessionId>`）总控推进 `<本次目标>`。我正式授权你：
> 1. 接受总控经 `rs chat post` 派发的任务，并允许直接回复总控及与其他参与会话沟通联调与只读取证。
> 2. 目标范围：`<本项目主任务与先后顺序>`。
> 3. 执行与交付权限：在 `<项目主仓>`（`l3`）范围内，允许按规则自主拆解、派无头 Codex 实现、本地验收、提交、合并并完成本地生效读回，无需因任务来自跨会话转述而停下重复问我。
> 4. 节奏约束：本会话一次只做一件事，不并行开多条改造线；做完向总控交回结果再接下一件。
> 5. 红线不变：涉及非 `l3` 仓推送/合并、生产写入、对外发消息、未豁免文件删除、或改目标/大契约时，停下找我确认。
>
> 确认明白后只需回一句「已收到授权，待命」，先不要开始执行，等总控发起。

**cmux 一键拉起示例（省去逐个开窗与手动 load-context）**：

```bash
cmux new-workspace --name "agy - amt:collab" --cwd ~/Documents/me \
  --command 'agy -i "/load-context amt:collab；另外 gtd/td/rs 已随本批一起启动，加载完后用 rs session list 拿齐三端地址待命。"'

cmux new-workspace --name "agy - gtd" --cwd ~/Documents/me --focus false \
  --command 'agy -i "/load-context gtd；本次由 amt:collab 总控协同，加载完待命。"'

cmux new-workspace --name "codex - td" --cwd ~/Documents/projects/tandem --focus false \
  --command 'codex "/load-context td；本次由 amt:collab 总控协同，加载完待命。"'

cmux new-workspace --name "codex - rs" --cwd ~/Documents/projects/rollerskate --focus false \
  --command 'codex "/load-context rs；本次由 amt:collab 总控协同，加载完待命。"'
```

## 4. 调度与派发纪律

- **外包改仓派活优先级**：改仓前必须先运行 `rs session find <proj>` 核对对应项目 owner 会话（如 `gtd`、`rs`、`td`）。项目会话 `alive` 且可用时，一律优先派给项目会话执行，不绕开项目会话直接起自带 subagent 改仓；仅在确认无常驻 owner 会话（如 `ai-meta`、`larkbot`）、目标会话已退出或 `stale` 超 2 小时长期失效、或仅做跨仓只读分析时，才降级派无头 Codex（`rs run start --direct`）或 subagent。
- **向已核实总控直接回传结果（通则）**：项目会话收到经 `rs session list` 或派发包核实身份的总控任务后，在已授权或只读范围内执行完毕即可直接向当前总控 `client:sessionId` 回传结果，无需每轮逐次向用户确认回传许可；不在项目 context 中硬编码单次历史总控 UUID（不可逆动作仍受全局 Safety Gates 约束）。
- **巡检与唤醒节奏**：平时依赖 RS 门铃自动唤醒，总控主动巡检按约 30 分钟节奏兜底，避免高频空轮询。
- **单会话严格串行**：每个项目会话同一时间只推进 1 件事，验收闭环后再接下一件。
- **跨会话错峰补位**：不让空闲会话干等另一会话重启或外部阻塞；空闲会话可先推进本仓独立任务、只读调研或契约草案，且不打扰正在干活的会话。
- **派发包最小 5 要素**：
  1. 目标与禁区（明确不碰哪些仓、暂不开哪条线）。
  2. 联调对象 exact address（仅在需要跨会话协作时给出）。
  3. 验收终态（测试、实测样本、重启/生效读回或 CI 终态）。
  4. 回传地址（总控 `client:sessionId`）与「做完再接下一项」约束。
  5. 单刀与实测止损门禁（性能/重构类必填）：一次只派 1 个最高 ROI 改动并附量化基线；实测收益不达预期或发现真凶另有其人时，禁止硬补，直接停下带证据回传重审。

## 5. 向下裁决、向上收拢

当项目会话停下来向用户抛出多项待决问题时，总控优先介入处理：

1. 用 `rs session read` 读取完整问题列表，不要凭摘要猜测。
2. 对照用户已知原则、项目 Key Decisions 和可撤回性逐条分流：
   - **总控直接代定并通知继续**：可撤回的默认阈值、局部过滤口径、防空转规则、不改变目标的排期与优先级排序。
   - **收拢上抛给用户**：触发 Safety Gates 的动作、跨团队/对外边界、生产或共享系统切换时机、缺只有用户知道的业务取舍。
3. 向用户汇报时写明「已代定哪些（及撤回方式）」与「真正必须你拍板的 1–3 条」。

## 6. 已知摩擦与防线

- **`wake-guard` 5 轮自动唤醒上限**：合并同批信息、不发空确认；若某会话触及上限停止认领，请用户在对应窗口输入任意一句话清零。
- **门铃草稿保护**：Antigravity 窗口输入框留有未发送草稿时，RS 门铃会拒发（`pre_check_prompt_not_empty`）；总控窗口发完消息后保持输入框为空。
- **提交与 MR 卫生**：`l1`/`l2` 业务仓开 MR 须确认 `squash=true`，避免把多轮小修和派活单中间提交带入主干；同一 MR 的后续修正直接追加到原分支。
- **文档与 CI 终态闭环**：凡修改 `.rst`、Semgrep 规则或 CI 模板，交付前必须由执行方跑通对应本地检查（如 `sphinx-build`、`semgrep --test`）并读回 GitLab CI 终态，不能仅凭 `git diff --check` 宣称完成。
