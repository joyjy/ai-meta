---
type: Reference
title: Source-of-truth boundaries
description: Repo, runtime, context, MCP, and install boundaries for ai-meta.
resource:
tags: [ai-meta, architecture, source-of-truth]
---

# Source-of-Truth Boundaries

## Scope

本文件记录 ai-meta 中 repo 源文件、`~/.ai` 聚合层、本机运行态、context、MCP 和 install 脚本的 source-of-truth 边界。

## Current Facts

### Repo And Runtime

- 可版本管理源文件留在各自 owner repo；`<maintenance-checkout>/` 拥有全局底座、ai-meta 自有 workflow 和跨客户端发布注册。
- `~/.ai/` 是本机运行态 aggregation 点，不是长期事实源。
- 能进 git 的内容应该回到对应 owner repo 维护；项目能力 skill 不复制进 ai-meta。
- `~/.ai/contexts/`、`~/.ai/skill-verification/` 和 token 类本机私有状态不进 git。
- skill verification 的规则、schema 和 CLI 归 ai-meta；逐次改动的加载回执与行为样本属于本机运行证据，只写入 `~/.ai/skill-verification/changes/`。
- Codex plugin 的 marketplace 描述、manifest、hook adapter 和 helper 脚本进 repo；
  `~/.codex` 里的 marketplace 注册、安装缓存、启用状态和 hook trust 是本机运行态。

### Context Protocol

- `~/.ai/projects/index.yaml` 将项目 ID 映射到绝对目录列表，允许多仓库或空列表。显式 ID 优先，否则从当前目录向上取最近匹配，遇到未登记的 Git 根或同目录多项目时停止。空列表仅可显式选择。
- `skills/save-context/SKILL.md` 拥有快照格式和写入流程；`skills/load-context/SKILL.md` 只读 `~/.ai/contexts/<project>.md`，不执行保存的下一步。
- `context.v3` 使用第二行路由索引、`mainline` 对象和以分线 ID 为键的 `workstreams` 映射。格式见 [快照协议](../../skills/save-context/references/context-schema.md)。目录映射归本机项目索引，恢复路径和共享备注留在 Markdown。
- 子任务和排查进展合入当前目标。只有独立推进且需要跨会话恢复的并行目标才开分线。主线完成时提升剩余分线，无未完成目标时主线状态为 `idle`。
- 本机保存时用 `--expected` 核对读取版本，用 `--open-stream` 和 `--close` 确认新增、移除的分线和主线关闭，冲突后重新合并。索引和快照保持本机私有，不进 Git；保存不产生提交、远端写入、审计或继续执行授权，长期事实仍归既有 source of truth。

### MCP Boundary

- `~/.ai/mcp/config.json` 保存使用共享配置的独立 MCP client 所需 endpoint、headers 和 OAuth refresh 信息。
- repo 只保留 `mcp/config.example.json`，用于说明结构，不包含 token。
- 各客户端原生注册和认证状态由该客户端拥有；共享配置不覆盖原生 OAuth，也不把客户端私有状态作为跨工具事实源。
- Codex MCP server 由 Codex 原生命令注册和授权；`install.sh` 不复制 MCP 配置或凭据。`scripts/sync-mcp-config` 仅保留为旧共享配置中兼容 remote server 的手工迁移工具，并明确排除使用 Codex 原生 OAuth 的 Meego。

### Install Boundary

`install.sh` 是本机发布脚本，负责软链、旧软链清理和本机配置适配：

- 发布前运行 ai-meta 专用入口预检，确保会发布的 command 有 Codex 可发现 skill / 桥接或显式例外。
- 发布核心文件到 `~/.ai/`。
- 发布 command、ai-meta 自有 skill、已登记 owner-repo skill、hook 和选定 helper。
- 不复制共享 MCP 私有配置或 token 到客户端；各 MCP client 独立注册 server 并持有自己的认证状态。
- 发布客户端最后一跳软链。
- 清理 install script 中仍显式登记的退役入口。

项目 skill source 不存在时，安装器清理自己管理的旧发现软链并跳过该能力；source 存在但缺少 Codex metadata 时失败，避免发布半个 skill。它不负责生成私有 token 配置，也不把运行态 context 写入 git。

### Project Source Map

- 每个受管源码项目维护独立的 `docs/architecture/source-map.md`，记录稳定 source roots、ownership、共享 contract、生成关系和验证入口。
- 架构入口必须链接 source map；AGENTS 只保留发现指针，不复制正文。
- 内容与 review 分工以 [Project Source Map Contract](./source-map-contract.md) 为准。

## Relationships

- [Architecture index](./index.md)
- [Horizontal client consistency](./horizontal-client-consistency.md)
- [Vertical agent ll](./vertical-agent-ll.md)
- [Project source map contract](./source-map-contract.md)
- [ai-meta source map](./source-map.md)
- [Skill verification trace](./skill-verification.md)

## Decisions / Invariants

- 源文件进 repo，运行态留本机，客户端目录保持薄软链。
- 新增长期规则时，必须能归属到全局指令、工具路由、skill、script、项目文档或运行态
  context 之一。
- 新增工具入口时，优先沉淀成薄入口，具体流程进入 skill、script 或 durable docs。
- README 面向人说明参考价值，AGENTS.md 面向 agent 说明执行边界。
- 每个项目只有一份 canonical source map；AGENTS 负责发现，架构文档负责事实。

## Change Guidance

改 source-of-truth 边界时，先检查：

- 是否引入新的本机私有状态；如有，默认不进 git，并说明运行态位置。
- 是否让 `~/.ai` 或客户端目录承载了本应进入 repo 的长期事实。
- 是否把 context 变成了过程记录或 durable docs 副本。
- 是否需要同步更新 `install.sh`、`mcp/config.example.json`、Codex plugin marketplace / manifest
  或客户端软链说明。
