# Decision Trail 细则

- `ll-turn@2` 下，遇到约束后续工作的用户决策（收窄范围、选定方案、暂缓某项）时，在当轮执行 `../../scripts/ll-turn human-decision <exact-path> --input <decision.json>`，由 `Decisions:` 行跨压缩保留；若显示 `+N more in ledger`，先读 ledger 尾部隐藏决策再推进。
- agent 遇到实质转向、放弃方案、回退或验收节点时，将选择、原因、证据指针（`evidence[]`）与实际观测结果写入当轮 `summary`；跳过常规琐碎操作。
- 所有记录统一经 `ll-turn compile-reply` 写入同一 ledger；更正早期决策时追加一条新 reply 注明旧决策与新证据，保留原记录历史。
- 阶段汇报只展示影响后续工作或需用户审阅的决策；交接时核对关键决策的 `evidence[]`，如实披露未决项。
