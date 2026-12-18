---
name: agent-doc-hygiene
description: 巡检 agent 文档、skill 与 context 的加载路径和规则效果；用于规则归属、外部 skill 机制吸收、文档瘦身、记忆清理及 engineering-exit 文档门禁。
---

# agent-doc-hygiene

按实际加载路径与行为效果巡检 agent 文档：保持热入口精简、规则单事实源，同时守住真实安全边界。默认只读评审，收到授权后在 canonical owner 处直接修订。

## 巡检范围

先锁定一种模式：
- `global`：跨项目指令、工具路由、共享 skill/command、约定与 context 协议。
- `project`：目标项目的 agent 加载入口与关联 context。
- `project + exit-gate`：仅巡检本次触碰的 agent 文档及直接关联加载路径。

涉及项目入口、README、source map、durable docs 或记忆/历史归属时，按需读取 `references/layer-rules.md`。

## 四维核心诊断

对每个热入口按体积（>4 KB 关注、>6 KB 优先拆解）与行为效果做四维巡检：

1. **卡点与负面摩擦**：找出过度仪式、过早阻断、强制高成本外部调用或与现行全局规则冲突的条款。
2. **冗余默认行为**：剔除现代模型或平台 harness 已内化的常识、以及与全局 `instructions.md` 重复的描述；极低频运维事实迁回对应 owner。
3. **禁止改正向引导**：将密集否定句改写为清晰的默认正向动作与单一正确入口。
4. **Tool / Hook 下沉**：机械确定性约束（分支保护、格式/策略校验、自动探测、定时自检）优先下沉为 hook、pre-commit 或守护进程，不靠自然语言背诵。

## 归属与分层原则

- 先定义行为缺口和触发条件，再查唯一归属 owner；把规则放在“做决策”的那一层，消费者只保留指针。
- 主 `SKILL.md` 只保留触发路由、核心边界与默认主路径；条件流程、清单、图例与示例下沉到 `references/`。
- 清理已废弃或被用户否决机制的残留说明，只保留有当前证据支撑的安全、兼容或契约边界。

## 分级与输出

- `Must Fix`：明确的加载浪费、规则冲突、归属缺失或反复发生的行为摩擦。
- `Watch`：潜在风险或单次偶发纠偏，证据尚不足以改规则。
- `Do Not Change`：改动收益低于维护成本或会破坏现有单事实源。

输出聚焦实质 findings、拟改/已改文件、体积变化与待决事项；涉及架构或 source-map 语义正确性时转交 `doc-arch-review`。
