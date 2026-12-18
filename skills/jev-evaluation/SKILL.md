---
name: jev-evaluation
description: 日常研究、开发、检索、评审和任务处理中，优先用 Jev 执行有界语义分类、候选选择、相关性排序和证据适用性判断；也用于设计可组合的 Noul、Choice、Score 工作流。
---

# jev-evaluation

结构化语义判断工具，经 `scripts/jev-evaluate` 调用固定 TypeSafe API（从 stdin 或文件读 JSON，成功原样输出响应）。

## 准入与兜底

- **适用**：已有明确证据与候选/维度的有界语义判断（如检索重排、工单意图、snippet 适用性、finding 与证据核验），直接调用，无需逐次点名。
- **不适用**：确定性匹配/计算用代码；显而易见的短判断、需要补取证或开放式推理的交给当前 agent。
- **凭据与失败回退**：依次取 `--env-file`、`TYPESAFE_API_KEY`、`~/.ai/jev.env`（仅读该 key）；缺凭据或服务失败时直接回到调用方处理并简短说明，不阻塞主任务。

## 原语与问题设计

- **`choice`**：从互斥候选（≤255 个）中单选并返回分布；需支持“都不适用”时显式提供 `none`。
- **`noul`**：独立 yes/no 概率（接近 0.5 表示难分而非“中等”）；多标签可同时适用时分别用 `noul`。
- **`score`**：按 2–10 级具体 rubric 评分。
- **构造要点**：`state` 只传任务必需且脱敏的具名字段（不含密钥与真实敏感 PII）；问题 ID 不传给模型，完整判定标准写入 `instructions` / `criteria`；同一 `state` 上的独立问题可合并一次请求。
- **消费边界**：保留原始 `answers` / `probabilities` / `confidence` / `usage`；业务阈值、人工复核与副作用授权由调用方决定。设计新长期工作流时可定向查 [官方文档](https://docs.typesafe.ai/llms.txt)。

## CLI 调用与退出码

```sh
printf '%s\n' '{"state":"A customer reports a duplicate charge.","questions":{"topic":{"type":"choice","instructions":"Which topic best fits?","criteria":{"billing":"Charges, invoices, refunds","technical":"Bugs or integrations","none":"None fits"}}}}' | ~/.agents/skills/jev-evaluation/scripts/jev-evaluate
```

- 省略 `model` 默认 `jev-latest`；默认超时 20s，429/529 最多重试 2 次（可用 `--timeout` / `--retries` 调整）。
- 错误写 stderr；退出码：`2` 输入/凭据，`3` 认证失败，`4` 限流/网络，`5` 上游错误。
