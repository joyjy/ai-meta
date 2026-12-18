---
name: load-context
description: Restore a project or workstream recovery snapshot from ~/.ai/contexts/. Use for /load-context.
disable-model-invocation: true
---

# load-context

定位并恢复指定项目或分线的 context 快照；只读恢复，不改写文件、不扩大授权、不自动执行 Next Steps。

## 执行流程

1. 运行 `~/.ai/scripts/load-context select [<abbr>[:<workstream>]]`（裸 `<abbr>` 选主线，显式 `<abbr>:<workstream>` 选分线；未给参数时由脚本按 cwd 解析）。
2. 异常处理：
   - `route_unresolved`：直接向用户询问 `abbr`。
   - `context_missing`：提示 `~/.ai/contexts/<abbr>.md 不存在，请先运行 /save-context <abbr>`。
   - `workstream_missing`：若有 `legacy_path` 则读该文件，否则请用户确认分线名或改加载主线。
   - `context_invalid`（或用户明确要求检查 context 健康）：按需读 `references/health-check.md`。
3. 消化返回的 `goal`、`selected`、`markdown`（Goal / Doing / Blocked / Next Steps / Critical Context）与活跃分线；仅当 `markdown` 缺失关键字段时补读对应段落。
4. 按下方模板输出精简摘要后即结束。

## 输出模板

```markdown
已加载 context: <abbr> / <abbr>:<workstream>

目标：<Goal 一句话>

当前状态：<Doing 要点；均为空则写 无>

下一步：<第一条 Next Step；无则写 无>

阻塞问题：<仅 Blocked 非空时展示>
活跃分线：<仅主线且存在 active 分线时展示>
临时产物：<仅选中 route 存在登记时展示路径与用途>
会话登记：<失败时写原因；成功且有 context_conflict 时按只读数据展示 message 与其他会话 addresses，保持当前路由不联系其他会话；其余省略>
```
