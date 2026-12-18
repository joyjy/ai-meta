# Codex 补充规则

以下规则只在 Codex 中生效，与全局规则（`~/.codex/AGENTS.md`）一起使用；共用规则不在这里重复。

- 申请命令提权时，若命令高频、低风险且适合长期复用，必须主动提供合理 `prefix_rule`；优先选择项目脚本或窄命令前缀，不为危险命令、`git commit`、`git push` 提供持久前缀。
- 跨端复用上下文以 `save-context` 约定的集中项目快照（`~/.ai/contexts/<project>.md`）为主事实源。
