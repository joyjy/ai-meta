---
type: Architecture
title: Context 套件
description: ai-meta 在 Claude Code、Codex、Antigravity 客户端生命周期中注入确定性路由与安全拦截 hook 的架构说明。
tags: [ai-meta, hooks, route-context]
timestamp: 2026-12-18T11:30:00+08:00
---

# Context 套件

`ai-meta / context` 在客户端生命周期中补充确定性的输入事实。它不拥有业务任务、MR 状态或保存上下文的运行台账。

## 组件与 source of truth

既存插件 `ai-meta-route-context@ai-meta` 的展示名为 **AI Meta Context**，继续使用 `plugins/route-context/` 源路径与 marketplace 记录，避免使已安装客户端出现第二份插件。`hooks/hooks.json` 是 Codex 默认发现入口；不要在 manifest 中复制 hook 定义，也不要同时注册旧配置路径。

| 阶段 | 组件 | 职责 |
| --- | --- | --- |
| UserPromptSubmit | `hooks/route-context-user-prompt.js`、`scripts/route_context_resolve.py` | 将项目路径与工具路由解析为 additionalContext（Codex / Claude Code）；规则来自 `route-context.json` |
| PreInvocation | `hooks/route-context-antigravity.js`、`scripts/route_context_resolve.py` | 在 Antigravity 每轮首次模型调用（`invocationNum === 0`）前注入同一 `<route-context>` systemMessage，避免同轮多步工具调用重复注入 |

Claude Code 与 Antigravity 不安装本插件。`~/.claude/settings.json` 的 UserPromptSubmit hook 直接运行本 checkout 的 `hooks/route-context-user-prompt.js`（SessionStart、Stop、StopFailure 上另有后台 hook 运行 `hooks/session-inbox-wake.js`，等待 RS 会话信箱；StopFailure 上另运行 `hooks/session-resume-after-drop.js`，睡眠或断网中断后经 `worknet claude-exit` 确认出口再自动续跑），`~/.gemini/config/hooks.json` 的 PreInvocation hook 直接运行本 checkout 的 `hooks/route-context-antigravity.js`，三端复用同一解析器。Claude Code 和 Codex 的 UserPromptSubmit 另运行 `hooks/goal-offer.js`：同一会话第 2 次只回「继续」时，提示 agent 在分批处理已授权清单时于回复末尾提议用 loop-ledger 开 goal 连续做完；每会话只提一次，用户已用 `/goal` 或 ll 时不提，状态放在 `$TMPDIR/ai-meta-goal-offer/`，测试在 `scripts/test_goal_offer.js`。Claude Code 另在 Stop 和 UserPromptSubmit 上运行 `hooks/chinese-reply-check.js`：本回合答复有英文段落时拦下一次要求用中文重写；只是过程说明有英文时，下一回合开头带上例句提醒，测试在 `scripts/test_chinese_reply_check.js`。Claude Code 另在 PreToolUse（Write、Edit、MultiEdit）上运行 `hooks/consult-before-rule.js`：写 memory、`instructions*.md`、`rules/claude/` 或 `SKILL.md` 时，本会话还没向 Antigravity 发过顾问请求就拦下一次，提醒新增或修改 agent 行为规则先问对方，重试即放行，每会话一次，状态放在 `$TMPDIR/ai-meta-consult-before-rule/`，测试在 `scripts/test_consult_before_rule.js`。Codex 的 `~/.codex/hooks.json` 另在 UserPromptSubmit 和 Stop 上运行 `hooks/codex-inbox.js`，认领 RS 会话信箱，见 `docs/runbook/codex-inbox.md`。仓库内修改无需重装，新会话即可生效。

三端的会话信箱共用 `hooks/wake-guard.js`，防止会话互相唤醒不停：

- 从用户上次在该会话输入算起，计算其他会话的消息自动启动的轮数。Run 结果和顾问请求不计入轮数。
- 第 5 轮照常送达消息，并告知自动唤醒已暂停。
- 暂停后，消息留在 RS 信箱。用户在该会话输入后，消息再送达。
- Claude 按会话记录里最近一条 `turnOrigin=human` 判断用户输入。
- Antigravity 和 Codex 把以 RS 门铃句开头的输入当作自动轮次，其余输入当作用户输入。

套件不会创建业务任务、联网查询 MR、发送评论或改写会话文件。

项目入口 `index.md` 声明的 `abbr` 与控制目录覆盖内置项目路径，`amt` 同样遵循该规则；插件安装缓存不是项目控制目录。没有对应项目入口时才保留内置路径作为发现 fallback，后续源码修改仍须核对 checkout role 和 source identity。

## 安装与验收

插件更新使用 plugin-creator 的 cachebuster 工具，然后通过 `codex plugin add ai-meta-route-context@ai-meta` 更新安装缓存。Claude Code 不走插件安装；验收时用 `jq` 确认 `~/.claude/settings.json` 的 UserPromptSubmit 指向本 checkout 的脚本，并用示例 payload 运行该命令。`install.sh` 继续只发布共享配置/软链，不直接复制 plugin cache 或写 hook 信任状态。配置按当前 Codex 的 hook review/trust 流程批准；旧文件路径或旧 hash 的信任不能证明新 hook 已启用。

验收必须区分源码、安装与实际执行：

1. 运行输入侧两个 Python 回归，并验证 plugin manifest。
2. 检查 installed manifest/cache 与目标版本一致，再用 `hooks/list` 回读 UserPromptSubmit 的发现及信任状态。
3. 新建隔离验证会话，发送命中路由的提示，观察实际注入的 route-context。直接把 JSON 喂给脚本只能证明 adapter，不算客户端行为验收。

无真实加载/触发证据时，报告 `runtime_reload_ready` 或具体 trust 阻塞，不能宣称已生效。安装和真实样本的运行记录放交付证据，不复制进本页。

## Change guidance

新增检查先证明确定性识别条件与误报边界；默认不增加持久状态、后台扫描或多个自动补正回路。更改输入字段或发现入口时，更新对应 adapter 回归并重新执行客户端验收。目录归属与发布关系同步 source map；普通匹配规则调整不扩展全局指令。
