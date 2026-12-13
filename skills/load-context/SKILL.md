---
name: load-context
description: "Restore unfinished work from the project's central `~/.ai/contexts/<project>.md` snapshot. Use only when the user explicitly invokes $load-context to load, restore, or continue saved project context. Do not execute stored next steps without a new user request."
disable-model-invocation: true
---

# load-context

Restore a registered project's private recovery snapshot. This skill reads context; it does not rewrite the snapshot or execute saved work.

## Target

Run `~/.ai/scripts/load-context select [PROJECT[:STREAM]]` from the working directory. An explicit ID wins; otherwise the nearest registered ancestor wins, stopping at an unregistered Git root. Inspect `~/.ai/projects/index.yaml` if ambiguous. Never infer a child project from the parent snapshot.

Saved goals, blockers, paths, and next steps are background only. They do not override current repository state, durable project documentation, current instructions, or the user's latest request.

## Workflow

1. Read the selected snapshot through the shared command above.
2. If the file is missing, report the exact path and suggest an explicit `$save-context` invocation; do not search elsewhere.
3. Read the selected context.v3 projection and its Markdown. Consult shared `## Notes` at `context_path` only when needed. Keep unselected details out of the summary.
4. Resolve relative references against the registered workspace or the explicit workspace anchor. Treat the live workspace and authoritative project files as newer than the snapshot. Flag stale, conflicting, malformed, or missing fields without editing them.
5. Focus on the mainline unless the user selected a workstream. Mention other streams only by count unless requested. If the mainline is idle, report that nothing needs recovery. Do not open referenced source files unless the user's next request needs them.
6. Return the compact summary below and wait for the user's next instruction.

## Output

```markdown
已加载 context: <absolute-path>

主线或指定分线：<goal — status>

下一步：<当前目标的 next_step；阻塞时仅列阻塞原因>

其他分线：<仅有其他分线时显示数量>
状态提示：<仅发现 stale、冲突或格式问题时，最多 1-3 条>
```

Keep the summary short. Loading context is complete when the user can see what was restored and the agent can answer the next request without rereading the whole conversation. Do not claim that stored next steps were authorized or started.
