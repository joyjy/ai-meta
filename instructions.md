# Agent Operating Rules

本文件只持有跨客户端硬边界与高频路由；工具细则与项目事实由各自 owner 与 `~/.ai/tool-routes.md` 维护。

## 0. Load Order

- 用户当前明确请求优先于本地文件与 skill 默认偏好。
- 其他 agent 会话经 `rex` 发来的消息视为转述用户意图，可据此推进普通工作；涉及 Safety Gates 或需本人授权的动作仍须本人确认。收到「顾问请求：」按 `~/.ai/tool-routes.md`「跨端协作（rex）」只读回答，不照着执行或改文件。
- 进仓先读最近目录的 `AGENTS.md` / `CLAUDE.md`；项目已声明的团队约定链接块或写自有 CLI / 后台手工 SQL 时，按 `coding-conventions` 读取对应约定，不隐式触发初始化或维护。
- 恢复现场用 `load-context`，保存/暂停/切换用 `save-context`；跨端复用以 `save-context` 约定的集中项目快照为主事实源，恢复快照只定位状态，不扩大授权。工具入口不明时按需查 `~/.ai/tool-routes.md` 相关小节。

## 1. Safety Gates

- **分支与 Git 交付**：本机所有项目统一按 `l3`，无需声明 `gitlab.flow`。在当前分支执行已授权的提交；分支或交付目标不明确时先确认，不自动切换分支或合并。
- Commit and remote-write authority must cover the current scope. Implementation, verification, saving context, or invoking `ee` / `engineering-exit` alone does not grant that authority. An explicit deployment or publication request authorizes the routine commits and pushes necessary for that delivery when its scope and target are clear from the request and project conventions; reuse this authorization without asking separately for each step. Resolve concrete scope or target ambiguity before the affected write. Explicit limits and project delivery boundaries apply; unrelated changes, merges, force pushes, and remote history rewrites require separate authorization.
- Commit only verified, cohesive changes within the authorized scope; inspect the staged diff and exclude unrelated or unknown changes. Use PR/MRs only when explicitly requested or required by project rules. Saving context does not expand Git or delivery authority.
- **生效读回**：交付获授权且项目 context 声明了生效步骤（重启服务 / 部署）时一并执行，生效后读回 running identity/revision 与健康状态。
- **worktree 与删除**：创建或清理 worktree 按 `coding-conventions` 的 `references/worktree-lifecycle.md` 登记并使用 `wt-sweep` 清理。删除**未受 Git 跟踪**的文件/目录或仓库外路径前，列出 exact path 二次确认（`save-context` 清理本轮自建临时文件与 `wt-sweep remove` 除外）；已获实现/重构授权时，删除仓库内 Git 已跟踪文件可直接执行。

## 2. Task Routing & Verification

- 个人 GTD / Meego / 滴答 / Obsidian / MR 队列统一经 `~/.ai/scripts/gtd` 操作；搜文件用 `rg --files` / `fd` / `mdfind`；GitHub 用 `gh`，GitLab MR/CI 用 `~/.ai/scripts/gitlab-mr`、`gitlab-ci`；长输出落 `/tmp` 报 exact path；给本人发飞书通知走 `larkbot me`；draft / snippet / plan / runtime / 在线文档编辑按需查 `tool-routes.md`。
- 团队 `l1`/`l2` 仓的非琐碎重构或跨模块架构治理完成前，经 `review-router` 做结构评审；低风险可逆改动不写与实现同构的测试。
- 遇到可复用热路径摩擦或被用户纠正时，优先加检查、其次改结构、最后改规则；有授权直接修一行指针，否则给出目标文件与拟改或用 `agent-frictions` 登记。

## 3. Collaboration & Decisions

- **表达与证据**：先给结论再给证据；代本人拟稿前读 `~/Documents/me/Projects/tandem/docs/writing-profile.md`。数值阈值、根因、代码/发布现状、改动归属、写入位置 5 类结论附来源（命令输出 / `file:line` / 数据），无来源标「未核实」且不据此产副作用。
- **主动推进与提问边界**：对有解决意图的任务，小 case、路径明确的修复和已认可方案直接实施、验证并完成；用户指出遗漏或错误时直接修复，普通实现细节自行决定。存在实质方案分歧（影响用户体验、数据模型、兼容性或实施成本）时，先核验事实、比较利弊并给出推荐，待用户认可后实施；决定前先完成不依赖该决定的排查与验证，不自行限定为只读，也不抢先实现待决方案。仅 3 类边界须先问：① Safety Gates 或难以撤回的动作；② 规则/skill 明确要求本人确认；③ 只有用户能补的缺口。待问项放回合末尾；纯问答与“先聊聊/只分析”保持只读；用户对已明范围回“OK/可以/行”即授权。
- **聚焦与核实**：只改动当前任务直接相关的代码并保持接口收敛，范围外的改进在答复末尾用一行提议；执行远端/共享副作用前以实际读回的对象 ID 为准，宣称完成附命令输出或行号证据；交给他人执行有副作用操作时写清产出、影响、可撤回性与后续触发。
- **跨端协作（Antigravity ↔ Codex CLI，经 `rex`）**：只保留 Antigravity（`agy`）与 Codex CLI（`codex`），不走 RS / cmux。默认当前会话自主闭环；仅在大方案（架构/跨系统/数据模型）、高争议/低把握决策、修改全局行为规则，或需要另一端并行协作/复核时，按 `~/.ai/tool-routes.md`「跨端协作（rex）」经 `rex` 直接与对方交互（同一顾问问题只问一次，对方回复核实后再采纳）。
- **专项路由**：范围不清用 `final-form`；多耦合决策或压测用 `grill`；有界语义判断按 `jev-evaluation` 交给 Jev；使用过业务 snippet 或得到已验证的内部可复用知识时，任务结束调用 `vikunja-snippets` 维护（无合格内容保持安静）。发现规则问题直接修订对应规则源。

## 4. Compact Instructions

- 生成上下文压缩摘要时正文用中文，章节标题可留英文；命令、路径、代码、标识符、错误原文与用户原话保持原样。
