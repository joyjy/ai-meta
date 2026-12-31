# GPT Review

`engineering-exit` 代码评审步骤在 `l1/l2/unknown` 及个人核心底座仓的非琐碎交付下读取本文件，默认适用于非 Codex 会话（或独立只读复核）。Codex 写的代码再交给同一模型自审时，按 `review-router` 执行。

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

## UI 录制截图

交付仓库是 Auth UI（`example-org/idp/idp-auth-ui`）或 Account UI（`example-org/idp/idp-account-ui`），且 diff 改动用户可见的内容时，派发前查找 iam-account-integration 的本机录制。录制只显示已提交的内容，所以审查范围含 dirty 改动时不用录制。

- 在交付仓库根目录运行对应命令，输出的运行目录可以使用。命令按以下条件筛选：运行状态是 `recorded`，录制的提交等于 HEAD，录制时该 UI 没有未提交的改动。

```sh
# Auth UI
jq -r --arg head "$(git rev-parse HEAD)" 'select(.status == "recorded" and (.subject.revision // .auth_ui_commit) == $head and .auth_ui.tracked_dirty != true) | input_filename | rtrimstr("/run.json")' ~/Documents/projects/iam-account-integration/build/account-e2e-*/run.json
# Account UI
jq -r --arg head "$(git rev-parse HEAD)" 'select(.status == "recorded" and (.account_ui_source.commit // .account_ui_commit) == $head and .account_ui_source.tracked_dirty != true) | input_filename | rtrimstr("/run.json")' ~/Documents/projects/iam-account-integration/build/account-e2e-*/run.json
```

- 有可用的运行时，objective 列出这些运行目录，并写明以下要求：
  - 每个运行的 `private/browser/timeline/*.json` 列出用例的设备、配色和观察点截图。审查方自己决定是否读取截图、读取哪些截图。
  - 同一观察点要在不同视口和配色之间对比。
  - 截图发现的问题附截图路径，标 suggestion。录制不能证明 dist 由 HEAD 构建，所以只有截图证据的问题不标 blocking。
  - 不录制、不启动服务、不修改录制结果。
- 没有可用的运行时，objective 不提录制。review gate 的结论写明没有做截图审查。

## 处理结果

- blocking：先判断性质。若涉及决策性取舍、结构性问题或隐含不变量未满足，不跑满轮次，直接停在 Git exit 之前，向用户报告问题、证据与选项，由用户决定。
- 其余明确可修的 blocking：修复后重跑相关检查，再派一轮。轮次加 1，`--id` 随新 HEAD 变化。
- 默认最多三轮（第三轮仍有 blocking 时停在 Git exit 之前，向用户报告剩余 blocking 及证据，由用户决定）；命中 `tool-routes.md` 预算降级第三级时缩为单轮 `simple` 复核；仅预算见底第四级时跳过并在交付结论中注明未做无头复审。
- suggestion：记为 follow-up，不阻塞交付。
- Run 失败、超时或取消时，重派一次。仍失败则停在 Git exit 之前并报告 Run ID，不改为自审。
