---
name: loop-ledger
description: "Start or resume an authorized, recoverable Codex goal, Claude Code /goal, or Antigravity /goal backed by one loop-ledger file. Use for ll, /ll, a confirmed goal offer, or an exact loop-ledger-bound goal; also use automatically when authorized work the agent can finish without the user's decisions will not finish in this turn: working through such a list or backlog in batches, a reply that would end with such items still remaining, the user answering a batch report with 继续, or a sustained implement/verify loop. Not for batches the user decides or reviews."
---

# loop-ledger

将已授权的多轮/批处理任务绑定到单个可恢复账本（默认 `~/.ai/loop/<session>.ll`；Antigravity 宿主默认落在当前会话持久化 scratch 目录 `<appDataDir>/brain/<conversation-id>/scratch/<slug>.ll`，任意工作区均沙箱原生可读写且跨压缩持久，`~/.ai/loop/` 可写时亦兼容，收尾仍传 exact path 给 `engineering-exit` / `save-context`），由宿主 goal 连续推进。

## 准入与授权

- **适用场景**：用户显式 `/ll <task>`、确认上一轮 `goal-offer` 提议，或存在无需逐批人工拍板、单轮无法完成的清单/批处理/连续实现验证闭环（需用户逐批审阅/决策的批处理保持按批交付）。
- **授权门禁**：未获 goal 启动授权时，先完成当前批次，末尾用一行提议「剩下 N 条要我用 ll 开 goal 连续做完吗？」；用户确认即授权。

## 启动（Start）

1. 获授权后以固定句开头：`先站起来活动一下身体，上个厕所喝点水；我开始 /loop。`
2. 仅当缺失决策会改变范围、验收、破坏性/远端操作或数据模型时暂停询问；否则直接提炼最小 `ff`（Goal / Scope / Acceptance）写入临时 JSON，运行 `../../scripts/ll-compile <exact-path> --input <input.json>` 后删除临时文件。
3. 按宿主派发：
   - **Codex**：将 `../../scripts/ll-goal-objective <exact-path>` 输出直接传给 goal 工具。
   - **Claude Code**：打印 `../../scripts/ll-goal-objective <exact-path> --host claude` 输出并结束本轮，由用户粘贴启动。
   - **Antigravity**：打印 `../../scripts/ll-goal-objective <exact-path> --host antigravity` 输出并结束本轮，由用户粘贴启动 `/goal`。注：`~/.ai/scripts/ll-*` 软链指向 `Documents/me/<maintenance-checkout>/scripts/`，若当前工作区不在 `Documents/me` 且未全局放行该目录只读，标准沙箱跑 `ll-*` 仍可能报 `Operation not permitted`；遇拦时仅对该单条 `ll-*` 命令用 `BypassSandbox: true` 且保持 prefix-matchable 形态（不串 `&&`/`;`/`$(...)`/包装脚本），用户一次「Always allow」或全局放行 `ai-meta/scripts` 只读后即不再打断。
   - **其他宿主**：返回 `needs_human`。
4. 已有精确 ledger 路径的 `/goal` 直接复用该路径；文件缺失时立即告知用户。

## 常规轮次（Ordinary Turn）

1. 从当前 goal 取得精确 ledger 路径，运行 `../../scripts/ll-hot-block <exact-path>`，按其 8 行投影推进当前 Focus。
2. 产出 `Reply:` 要求的 JSON（`ll-turn@2` 仅在有实证时将新达成的 Root `done_when` 填入 `acceptance_met[]`），运行 `../../scripts/ll-turn compile-reply <exact-path> --input <result.json>`。
3. 出现约束后续工作的用户决策或关键转向时，按 `references/decision-trail.md` 记录到同一 ledger（用户决策用 `ll-turn human-decision`）。
4. Claude Code 每轮结束前附上最新 hot block 首行（供 evaluator 识别），遇门禁时末尾附 `--host claude` 重启行；Antigravity 仅在 `status=completed` 且全部验收有实证时附 hot block 首行并输出 `<!-- GOAL_COMPLETE -->`，遇门禁（`needs_human` / `blocked` / `hot_rejected`）时附 hot block 首行、拍板项与 `--host antigravity` 续跑行并输出 `<!-- GOAL_COMPLETE -->` 干净退出自动续跑（仅用户明确取消时输出 `<!-- GOAL_CANCELLED -->`）。
5. 仅 Root 可在全部验收满足后终结；阶段切换或受阻时给简明进展。

## 按需参考

- 变更契约/编译器/适配器：`../../docs/architecture/vertical-agent-ll.md`
- 异常恢复、压缩重连、人工门禁或非常规状态流转：`references/runtime-control.md`
- 验收、收尾归档与 `engineering-exit` 交接：`references/closeout.md`
- 决策留痕细则：`references/decision-trail.md`
