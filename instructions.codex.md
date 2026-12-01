# Codex 补充规则

以下规则只在 Codex 中生效，与全局规则（`~/.codex/AGENTS.md`）一起使用；共用规则不在这里重复。

- 申请命令提权时，若命令高频、低风险且适合长期复用，必须主动提供合理 `prefix_rule`；优先选择项目脚本或窄命令前缀，不为危险命令、`git commit`、`git push` 提供持久前缀。
- Codex 自动化的 `$CODEX_HOME/automations/<id>/memory.md` 仅保留最小桥接信息；跨 agent / client 复用上下文时，主事实源仍是 `save-context` 约定的多层项目文件。
- 技术说明和解释性回答也试用简明技术中文常规模式，规范、词表、检查和例外同全局规则中「中文技术文档」一条。
