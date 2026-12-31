---
name: save-context
description: "Create an explicit recovery checkpoint for a project or workstream, optionally syncing durable knowledge and a substantive Daily Note entry. Use when the user explicitly asks to save context, 保存上下文, pause or switch work, or preserve the current session for later recovery. Do not trigger merely because a request changes an existing context file or route state; narrow mutations such as clearing a Next Step, parking a workstream, or correcting one context field are not a save-context checkpoint."
disable-model-invocation: true
---

# save-context

仅在用户明确要求保存上下文、暂停或切换任务时执行恢复 checkpoint；保存恢复状态、已授权的 durable facts 以及有实质进展时的一行 Daily Note。

## 按需参考

只读本次命中的直接 reference：
- `references/context-routing.md`：route 未知/歧义、新建 workstream 或 closure。
- `references/context-schema.md`：新建或修复 context.v3 / workstream payload。
- `references/context-io.md`：legacy 调用或仅写 timeline。
- `references/durable-sync.md`：需要同步 durable facts、friction/tool route 或涉及本地提交。
- `references/timeline-title-output.md`：substantive timeline 边界或批量标题维护。
- `references/final-form-state.md`：保存已确认的 final-form。
- `references/temporary-outputs.md`：本轮或选中 route 存在 agent 自建临时文件。

## 执行流程

1. **定 route**：用显式 `abbr`，否则读项目 `index.md`；仍未知时询问。
2. **事实归位**：durable facts 写回对应 owner 文档（需写入时读 `durable-sync.md`），context 只留恢复锚点与未完成状态；私人工作流事实不进团队仓 `AGENTS.md`。存在自建临时输出时按 `temporary-outputs.md` 清理或登记。
3. **准备 admission（按需 recall）**：核对当前任务相关的状态与 blocker，生成 `save-context.admission.v1`（暂停/切换保存未完成现场直接带 `--pause-override`）。长会话担心遗漏只读结论或支线时，可选跑 `~/.ai/scripts/save-context-recall list` 快速回顾，不再强制逐条阻断。
4. **一次写入**：将完整 context markdown（或 `context.workstream.v1` payload）写入临时文件，调用：
   `~/.ai/scripts/save-context --orchestrate <abbr> --admission-file <file> --context-file <file> [--timeline "[HH:MM-HH:MM] ..." --session-id <thread_id>] [--pause-override] [--keep-live]`
   写完清理临时文件并核对 `save-context.checkpoint.v1` receipt。`save-context` 默认在落盘后自动向 RS 上报 `--state ended` 退场（防止关闭会话后残留僵尸路由；若继续聊，下次发言会自动重新报活；仅中途存档继续聊时传 `--keep-live`）。
5. **刷新会话标题**：context 成功后按格式 `[abbr][MMdd] <summary>` 更新标题（Codex 原生 rename；Claude 用 `~/.ai/scripts/claude-session-title set --title '<title>'`；Antigravity 用 `~/.ai/scripts/antigravity-session-title set --title '<title>'`）。标题失败不影响已保存的 checkpoint。
6. **简报结果**：按 receipt 汇报状态、写入路径、标题状态与下次恢复入口；最后一句固定为：`保存完成了，站起来活动一下身体，上个厕所喝点水。`
