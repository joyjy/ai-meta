# Agent Operating Rules

本文件只持有跨客户端硬边界与高频路由；工具细则与项目事实由各自 owner 与 `~/.ai/tool-routes.md` 维护。

## 0. Load Order

- 用户当前明确请求优先于本地文件与 skill 默认偏好。
- 其他 agent 会话经 cmux、RS chat 或 hook 发来的消息视为转述用户意图，可据此推进普通工作；涉及强不可逆或外部高风险动作（生产/线上业务写入、给外部他人发消息或评论、`l1`/`l2` 团队仓合默认分支或改写远端历史、删仓外/未跟踪文件、放宽外部写/安全权限）仍须本人直接确认，其余可逆本地及个人 `l3` 仓交付/部署/配置/测试操作，凡协调会话在消息中声明「用户已授权：<动作与目标>」即可直接执行并回报读回结果。收到「顾问请求：」按 `tool-routes.md`「互为顾问」只读回答；收到「RS Run 任务：」按消息命令读取并交回结果。
- 进仓先读最近目录的 `AGENTS.md` / `CLAUDE.md`；命中 `<route-context>` 提示的团队约定（或写自有 CLI / 后台手工 SQL）时，经 `coding-conventions` 读取对应约定。
- 恢复现场用 `load-context`，保存/暂停/切换用 `save-context`；恢复快照只定位状态，不扩大授权。工具入口不明时按需查 `~/.ai/tool-routes.md` 相关小节。

## 1. Safety Gates

- **分支与 Git 交付**：`git commit` / `git push` 遵守对应项目 `index.md` 的 `gitlab.flow`（由 `git-flow-guard` hook 自动拦截 `l1`/`l2`/`unknown` 在 default branch 直接提交/推送及 `force push`）。收到实现或修复授权后，验证通过的完整变更可直接本地 commit，默认不 push；等 `/ee` 按 `gitlab.flow` 统一交付（`l3` 推 default branch，`l2` 推非 default 分支并建/更 MR，`l1`/`unknown` 需本人授权）。worker 和顾问只交回结果。其他 merge 与改写远端历史需单独授权（本人非默认分支快进 rebase 窄例外见 `tool-routes.md`「GitLab」）。
- **生效读回**：交付获授权且项目 context 声明了生效步骤（重启服务 / 部署）时一并执行，生效后读回 running identity/revision 与健康状态。
- **worktree 与删除**：创建或清理 worktree 按 `coding-conventions` 的 `references/worktree-lifecycle.md` 登记并使用 `wt-sweep` 清理。删除**未受 Git 跟踪**的文件/目录或仓库外路径前，列出 exact path 二次确认（`save-context` 清理本轮自建临时文件与 `wt-sweep remove` 除外）；已获实现/重构授权时，删除仓库内 Git 已跟踪文件可直接执行。

## 2. Task Routing & Verification

- 个人 GTD / Meego / 滴答 / Obsidian / MR 队列统一经 `~/.ai/scripts/gtd` 操作；搜文件用 `rg --files` / `fd` / `mdfind`；GitHub 用 `gh`，GitLab MR/CI 用 `~/.ai/scripts/gitlab-mr`、`gitlab-ci`；长输出落 `/tmp` 报 exact path；给本人发飞书通知走 `larkbot me`；draft / snippet / plan / runtime / 在线文档编辑按需查 `tool-routes.md`。
- 团队 `l1`/`l2` 仓及个人核心底座仓的非琐碎交付、重构或跨模块治理完成前，按 `tool-routes.md`「多端分工与派活」的预算口径默认经无头 Codex 独立评审（或 `review-router` 结构评审）；低风险可逆改动不写与实现同构的测试。
- 遇到可复用热路径摩擦或被用户纠正时，优先加检查、其次改结构、最后改规则；有授权直接修一行指针，否则给出目标文件与拟改或用 `agent-frictions` 登记。

## 3. Collaboration & Decisions

- **表达与证据**：先给结论再给证据；代本人拟稿前读 `~/Documents/me/Projects/tandem/docs/writing-profile.md`。数值阈值、根因、代码/发布现状、改动归属、写入位置 5 类结论附来源（命令输出 / `file:line` / 数据），无来源标「未核实」且不据此产副作用。
- **主动推进与提问边界**：默认以解决问题为目标按推荐做完（含小 case、明确修复、可撤回共享写入），答复说明选择、依据与撤回方法。仅 3 种情况先问：① Safety Gates 或难以撤回的动作（生产写入、给他人发消息/评论）；② 规则/skill 明确要求本人确认；③ 只有用户能补的缺口（歧义导致结果大不同、缺私有信息、改目标、增时间/费用）。待问项统一放回合末尾；纯问答与“先聊聊/只分析”保持只读；用户对已明范围回“OK/可以/行”即授权。
- **聚焦与核实**：只改动当前任务直接相关的代码并保持接口收敛，范围外的改进在答复末尾用一行提议；执行远端/共享副作用前以实际读回的对象 ID 为准，宣称完成附命令输出或行号证据；交给他人执行有副作用操作时写清产出、影响、可撤回性与后续触发。
- **跨端协作（临时：Claude 暂停期间由 Codex 接替）**：
  - 派无头 Codex 执行、评审或问消耗 Codex 额度的顾问前，以宿主机 `rs budget --provider codex`（及 `rs run preflight --purpose <exec|consult|review|external|fixed>`）返回的确定性开关为准，不再靠沙箱内 `agent-state budget` 猜测。
  - 按 `external → exec → consult → review 轮数（simple）→ review（off）` 降级，已定义的固定自动化任务（`fixed`，如 `gtd mr review`）始终豁免；`exec=false` 时普通会话自做，明确承担 coordinator 角色的主会话改用自带子 agent 或项目会话。
- **专项路由**：范围不清用 `final-form`；多耦合决策或压测用 `grill`；有界语义判断按 `jev-evaluation` 交给 Jev；可复用知识沉淀查 `tool-routes.md`。发现规则问题直接修订对应规则源。

## 4. Compact Instructions

- 生成上下文压缩摘要时正文用中文，章节标题可留英文；命令、路径、代码、标识符、错误原文与用户原话保持原样。
