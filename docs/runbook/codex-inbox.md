# Codex 会话信箱 hook

`plugins/route-context/hooks/codex-inbox.js` 让 Codex 会话认领 RS 会话信箱 `codex:<session_id>` 里的消息。CLI 和桌面端聊天都适用，桌面端聊天的 `session_id` 就是聊天 UUID。

- UserPromptSubmit：认领信箱，用 `additionalContext` 注入。
- Stop：`stop_hook_active` 为 false 时认领。有消息就返回 `decision: "block"`，消息放在 `reason` 里，这一轮接着处理一次。正文以「RS Run 任务：」开头的 Run 任务不在 Stop 认领，留在信箱里，由下一个门铃回合在开头注入。Codex 把 `reason` 作为用户角色的 hook 提示展示，模型不会照其中的命令执行 Run 任务（2026-12-02 实测两次都被拒）；普通消息在 Stop 送达时照常处理。
- 信箱为空时不输出任何内容，Stop 也不 block。RS 无头运行的 codex 同样加载这份 hook，只多一次 `rs-inbox list` 调用，有消息时再按 id 认领。
- 以 RS 门铃句开头的回合是自动回合，由 `wake-guard.js` 计数。连续 5 个自动回合后暂停认领，等用户在该会话输入。门铃回合发现信箱已空时，注入一句让模型直接结束这一轮。读取失败或超时（例如机器负载高）时不说信箱已空，只说消息仍在排队、稍后送达，届时照常处理。
- 渲染结果超过 8 KiB 时，`agent-inbox.js` 把全文写到 `$TMPDIR/ai-meta-inbox/<eventId>.md`（权限 0600），只注入摘要和路径。Codex 对单次 hook 输出的上限约为 10 KB，超出部分会被截掉中间。

空闲会话不会自己醒来，由 RS 的门铃（`thread/queue/add` 入队门铃句）开始新的一轮。

## 安装

将同目录 `codex-inbox-hooks.json` 的两个条目分别追加到 `~/.codex/hooks.json` 的 UserPromptSubmit 和 Stop 数组末尾。模板中的 `node` 替换为本机已验证的绝对路径，`${CLAUDE_PLUGIN_ROOT}` 替换为当前 checkout 的 `plugins/route-context` 绝对路径。

- 只追加，不插到已有条目之前。Codex 的信任记录按「事件、组序号、条目序号」加内容哈希存储，序号变了，后面的条目都要重新信任。
- 按脚本路径判重，已存在就不再追加。
- 不改 cmux 管理的条目。

安装前用 `rs chat inbox list --status queued` 确认没有发给 `codex:` 会话的积压。信任后的第一轮就会把积压注入对应聊天。

在 Codex 里审核并信任两个新条目。信任状态由本人确认，agent 不写 `[hooks.state]`。命令文本改动后需要重新信任。

在 CLI 里信任后，桌面端已打开的聊天不会立即生效。2026-12-01 实测（桌面端 0.171.0-alpha.13.2）：新建一个聊天之后，新聊天和安装前已打开的聊天都开始认领信箱。触发条件推断为新建聊天，没有单独验证。

## 验证

运行 `python3 -m unittest plugins/route-context/scripts/test_route_context_hook.py`。

真机验证用临时会话，不用正式聊天。以信箱状态为准：`rs chat inbox list --session codex:<UUID> --status all` 读到 `claimed`。

1. `rs chat post --to codex:<UUID> --from <本会话> -- "<text>"`，再触发目标会话的一个回合，确认认领。
2. 目标会话正在跑回合时发消息，确认 Stop 接力认领。
3. 发一条超过 8 KiB 的消息。确认注入的是文件路径，模型能读到文件中段。
4. 用安装后的命令原文和一个非目标 `session_id` 运行一次：stdout 为空，退出码为 0。

## 停用

从 `~/.codex/hooks.json` 删除这两个条目。删除后，信箱里的消息留在 RS，等其他送达方式认领。
