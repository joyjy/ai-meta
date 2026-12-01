# GPT Review

`engineering-exit` 第 4 步在 `l1/l2/unknown` flow 下读取本文件，仅适用于 Claude Code 与 Antigravity 会话。Codex 写的代码再交给 GPT 审是同一模型自审，所以 Codex 会话按 `review-router` 执行。

## 派发

- 时机：第 2、3 步完成之后、第 7 步 Git exit 之前。审查对象是完整交付 diff：交付基线之后的提交，加上本次交付的 dirty 改动。
- 门槛：派发前读取团队约定 `general.md`（位置见 `../../coding-conventions/SKILL.md`「团队约定」）中「是否增加防御机制」这一条，把原文放进 objective。不要在本文件或 objective 里改写这条标准。
- 命令：

```sh
~/Documents/me/Projects/rollerskate/scripts/rs run start \
  --id <repo>-gpt-review-<head 短 SHA>-r<轮次> \
  --direct --worker codex --model gpt-6.2-sol --effort high \
  --effect read --workspace file://<仓库根目录> \
  --objective '<objective>' \
  --acceptance '每条 finding 标 blocking 或 suggestion；blocking 写明触发路径和 file:line' \
  --return-to <client>:<sessionId>
```

- `--return-to`：Claude Code 用 `claude:$CLAUDE_CODE_SESSION_ID`，Antigravity 用 `antigravity:$ANTIGRAVITY_CONVERSATION_ID`。结果回投到本会话信箱，不轮询。
- objective 写明以下内容：
  - 仓库、交付基线 SHA、当前 HEAD，以及 dirty 改动是否在审查范围内。审查方用 `git diff <基线>` 读取完整 diff。
  - 本次交付的目标和验收条件。
  - 上面的门槛原文。只有说得出触发路径、且后果是这条标准不允许保留的后果，才标 blocking。其余标 suggestion。这条标准允许保留的异常，不要建议增加防御机制。
  - 只读审查，不修改文件。

## 处理结果

- blocking：修复后重跑相关检查，再派一轮。轮次加 1，`--id` 随新 HEAD 变化。
- 最多两轮。第二轮仍有 blocking 时，停在 Git exit 之前，向用户报告剩余 blocking 及证据，由用户决定。
- suggestion：记为 follow-up，不阻塞交付。
- Run 失败、超时或取消时，重派一次。仍失败则停在 Git exit 之前并报告 Run ID，不改为自审。
