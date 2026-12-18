---
type: Reference
title: Horizontal client consistency
description: Source, aggregation, and client adapter layers for Claude Code, OpenCode, Codex, Kimi Code, Pi, and Antigravity.
resource:
tags: [ai-meta, architecture, clients]
---

# Horizontal Client Consistency

## Scope

本文件记录 ai-meta 的水平维度：Claude Code、OpenCode、Codex、Kimi Code、Pi、Antigravity 如何在各自能力边界内共享规则、入口和本机运行态桥接。

## Current Facts

ai-meta 的水平维度是三层适配：

```text
owner repositories  可版本管理的源文件层
<maintenance-checkout>/   全局底座、ai-meta 自有 workflow 与发布注册
~/.ai/              本机运行态聚合层
工具配置目录         Claude Code / OpenCode / Codex / Kimi Code / Pi / Antigravity 的最后一跳适配层
```

原则：源文件进 repo，运行态留本机，客户端目录保持薄软链。

源文件层：

```text
instructions.md         全局 agent 指令
rules/claude/           Claude Code 用户级规则，整目录发布到 ~/.claude/rules/
tool-routes.md          任务意图到稳定工具入口的路由
.agents/plugins/        Codex 本地 plugin marketplace 描述
plugins/*/.codex-plugin/ Codex plugin manifest
commands/               缩写 slash command 薄入口；不与 skill 同名
plugins/                本地 plugin 独立 source 目录
mcp/                    去敏 MCP 配置模板
scripts/                共享 helper
skills/                 ai-meta 自有 skills 和模板；项目能力 skill 留在 owner repo
docs/                   当前目标、运行架构、系统地图
install.sh              发布软链到本机运行态
```

`~/.ai/` 聚合层：

```text
~/.ai/instructions.md    -> <maintenance-checkout>/instructions.md
~/.ai/instructions.antigravity.md -> <maintenance-checkout>/instructions.antigravity.md
~/.ai/rules/claude/      -> <maintenance-checkout>/rules/claude/*.md
~/.ai/tool-routes.md     -> <maintenance-checkout>/tool-routes.md
~/.ai/frictions/         本机摩擦登记（JSONL）与客观事件，只经 agent-frictions 读写，不进 Git
~/.ai/commands/          -> <maintenance-checkout>/commands/*.md
~/.ai/antigravity/command-skills/ -> 由 install.sh 从 commands/*.md 生成的 Antigravity 缩写薄包装（均带 disable-model-invocation: true）
~/.ai/scripts/           -> <maintenance-checkout>/scripts/ 中稳定发布的 helper
~/.ai/mcp/config.json    本机私有 MCP 运行态配置，不进 git
~/.ai/contexts/          本机 context 恢复索引，不进 git
```

客户端适配层：

```text
~/.config/opencode/AGENTS.md  -> ~/.ai/instructions.md
~/.claude/CLAUDE.md           -> ~/.ai/instructions.md
~/.claude/rules/              -> ~/.ai/rules/claude/  # Claude Code 补充层，用户级规则目录，启动时加载
~/.codex/AGENTS.md            -> ~/.ai/instructions.md
~/.codex/config.toml          developer_instructions 受管块 <- instructions.codex.md（sync-codex-instructions 写入，新会话生效）
~/.agents/AGENTS.md           -> ~/.ai/instructions.md  # Kimi Code 全局规则
~/.pi/agent/AGENTS.md         -> ~/.ai/instructions.md
~/.pi/agent/skills/           -> ~/.agents/skills/
~/.gemini/config/AGENTS.md    -> ~/.ai/instructions.md  # Antigravity 全局规则：每个规则文件 24,000 字节（展开引用后），超出按行截断
~/.gemini/GEMINI.md           -> ~/.ai/instructions.antigravity.md  # Antigravity 补充层（2026-11-20 会话自述：作为 RULE[user_global] 注入在 core 之前）
~/.gemini/config/skills/      -> ~/.agents/skills/
~/.gemini/config/skills.json  注册 ~/.ai/antigravity/command-skills/，暴露 /bb../rr 缩写 slash 命令

~/.config/opencode/commands/  -> ~/.ai/commands/
~/.claude/commands/           -> ~/.ai/commands/

~/.config/opencode/skills/    -> ~/.ai/skills/
~/.claude/skills/             -> ~/.ai/skills/
~/.agents/skills/             -> <maintenance-checkout>/skills/ + registered owner-repo skills
~/.codex/plugins/cache/       Codex plugin 安装缓存，本机运行态
~/.claude/settings.json       本机运行态：status line 指向 ~/.ai/scripts/claude-statusline，Notification hook 指向 ~/.ai/scripts/claude-notify，UserPromptSubmit hook 直接运行本 checkout 的 route-context 脚本，SessionStart / Stop / StopFailure 的后台 hook 运行 session-inbox-wake.js 等待 RS 会话信箱，StopFailure 另运行 session-resume-after-drop.js，睡眠或断网后续跑
~/.gemini/config/hooks.json   本机运行态：PreInvocation hook 直接运行本 checkout 的 route-context-antigravity.js 脚本（每轮首次调用注入 route context；每次调用前经 agent-inbox.js 认领本会话的 RS 信箱和本 cmux surface 的排队消息并注入；连续自动唤醒达到 wake-guard.js 的上限后暂停认领，等用户输入）
~/.gemini/antigravity-cli/settings.json 本机运行态：status line 指向 ~/.ai/scripts/antigravity-statusline
~/.codex/hooks.json           本机运行态：UserPromptSubmit 和 Stop 末尾的 codex-inbox.js 认领本会话的 RS 信箱（回合开始时注入，回合结束时接力一次）；其余条目归 cmux、agent-state 和 route-context
```

全局规则分两层。`instructions.md` 是六端共用的 core，各端软链直读，改动立即生效；只对单个客户端有效的规则放该客户端的补充层，不写进 core。现在 Claude Code、Codex 和 Antigravity 有补充层：

- Claude Code：`rules/claude/` 整目录经 `~/.ai/rules/claude/` 软链为 `~/.claude/rules/`，补充规则是其中的 `instructions.claude.md`。Claude Code 启动时自动加载用户级规则目录，不用在 `CLAUDE.md` 里写 `@` 导入，所以 `~/.claude/CLAUDE.md` 仍直接链到 core。新增规则文件放进 `rules/claude/` 后运行 `install.sh`，新会话生效。

- Codex：`instructions.codex.md` 由 `scripts/sync-codex-instructions sync`（`install.sh` 会运行）写进 `~/.codex/config.toml` 开头的 `developer_instructions` 受管块，新 Codex 会话开始时读取，改源文件后要重新同步。
- Antigravity：`instructions.antigravity.md` 经 `~/.ai/` 软链到 `~/.gemini/GEMINI.md`，新会话读取。它是单独的规则文件，另有 24,000 字节额度。Antigravity 的 `/learn` 可能往这个文件追加规则，追加内容会出现在 ai-meta 的未提交改动里，按普通改动审。

加客户端特定规则时，按各端的遵守程度选方式（用户判断，2026-12-01）：

- Claude Code 和 Antigravity 遵守规则文件，规则直接写进各自的补充层。
- Codex 对规则文件遵守较差。要它稳定做到的行为，用 UserPromptSubmit hook 每轮注入。现有例子是 `plugins/route-context/hooks/codex-response-style.js`，做法见 `docs/runbook/codex-response-style.md`。

Antigravity 静默截断超限的规则文件，所以 core 和补充层都不超过 24,000 字节，`install.sh` 超限即失败。全局规则和常驻规则另外共用 20,000 token 的总预算。超出预算的规则只显示文件路径，由 agent 按需读取。所以补充层保持短小。

Codex 没有本地 slash command / subagent 目录概念，因此共享全局指令，并通过可发现
skills、MCP tools、单一脚本入口或 Codex plugin lifecycle hooks 桥接能力。repo 可维护本地
plugin marketplace 和独立 plugin 目录；`~/.codex` 中的安装缓存、启用状态和 hook trust 属于
本机运行态。Claude Code 不安装该插件。`~/.claude/settings.json` 的 UserPromptSubmit hook 直接运行同一输入侧脚本。为弥补 Codex 行为缺口而设的 Stop 检查不在 Claude 启用。各客户端目录和入口细节的维护归属见 [project-map](../project-map.md)。

项目能力 skill 由能力 owner repo 维护 canonical 包，ai-meta `install.sh` 只登记其 source root，并将同一目录软链到 `~/.ai/skills/` 与 `~/.agents/skills/`。owner repo 不存在时跳过该能力并清理 ai-meta 管理的旧软链，不在 ai-meta 复制 fallback 内容。

显式调用策略属于客户端适配元数据。仅允许用户主动运行的 skill 在共享 `SKILL.md` frontmatter 中声明 `disable-model-invocation: true`。Claude 读取这个字段。command 只承载缩写（如 `ee`、`ll`）；全名入口就是 skill 本身，Claude 与 OpenCode 都把 skill 列为 slash 命令，同名 command 会重复，由 `scripts/check-skill-invocation-policies` 拦截。缩写 command 指向仅显式调用的 skill 时，也声明相同字段。Codex 在 skill 目录的 `agents/openai.yaml` 中声明 `policy.allow_implicit_invocation: false`。

`load-context` 和 `save-context` 始终仅显式调用。`engineering-exit` 允许 agent 调用，用于全局 Safety Gates 允许的 `l2`、`l3` 自行交付；`l1` 和 flow unknown 未经用户显式 `ee` 时，由该 skill 的授权段降为 `prepare-only`。缩写 `ee` 仍只供用户输入。`agent-doc-hygiene`、`final-form`、`loop-ledger`、`grill`、`review-router`、`steelman` 和 `piggyback` 保留语义触发及 agent 主动路由能力。`loop-ledger` 的自动选择条件与平台 goal 授权检查由其 Admission 规则持有。缩写只存在于用户 command / invocation，不作为第二个 skill identity。

## Relationships

- [Architecture index](./index.md)
- [Project map](../project-map.md)
- [Source-of-truth boundaries](./source-of-truth-boundaries.md)

## Decisions / Invariants

- 一致性是能力边界对齐，不是把所有客户端强行做成同一种入口。
- 命令文件只做薄入口，具体流程进入 skill、script 或 durable docs。
- 客户端目录只做最后一跳适配，不成为跨工具事实源。
- 显式调用策略必须在 Claude 和 Codex 的元数据层同时表达，并由 `scripts/check-skill-invocation-policies` 在安装前校验。
- 共享 `skills/*/SKILL.md` 与 `skills/*/references/*.md` 正文由 `scripts/check_skill_content.py`（经 `check-skill-invocation-policies` 串联）在安装前校验：禁止相对 Markdown 断链，禁止正文混入未声明的单端专属原语（`AskUserQuestion`、`TodoWrite`、`MultiEdit`、`NotebookEdit`、`.cursor/rules`）。

## Change Guidance

改水平维度时，先检查：

- 是否改变 `<maintenance-checkout>/`、`~/.ai/`、客户端适配目录之间的 source-of-truth 边界。
- 是否需要更新 `install.sh`、`tool-routes.md`、[project-map](../project-map.md)、Codex plugin
  marketplace / manifest 或客户端软链说明。
- 是否引入新的本机私有状态；如有，默认不进 git，并说明运行态位置。
