---
name: design-direction
description: Set visual direction for new UI or a redesign, critique an existing interface, or save an accepted direction. Use for dd, 界面找毛病, 风格跑偏, or 先锁一下设计.
---

# design-direction

用于新 UI 立项、大幅改版、排查风格跑偏或锁定设计方向；清晰设计体系内的微小修复直接跳过。

## 现有界面评审（`dd 找毛病` / `dd review`）

直接进入 [rendered-verification.md](references/rendered-verification.md) 的阶段 1–2：基于请求或对话定位页面/组件/截图，结合已有设计契约检查一致性与核心任务，输出问题即止；仅当用户同时要求修复时继续阶段 3–4。

## 新建与改版流程

1. 明确产品、受众、高频任务、信息密度、参考与反例；读取现有 UI、截图、tokens、组件及设计文档（个人项目根的 `DESIGN.md` 为长期意图）。
2. 判定界面类型（内容阅读 / 操作台 / 数据探索 / 空间关系画布）与必需组件，输出紧凑的 `Design Read`（一句话定位 + 3–5 条可观测不变量 + 如引用专家则注明影响）；仅在关键分歧会显著改变方向时提最多 1 个问题。
3. 仅定方向在此收口；含实现时严格按 [rendered-verification.md](references/rendered-verification.md) 执行固定闭环：**初版渲染 → Taste Skill 评审 → Impeccable 修复 → 前后对比**。
4. 用户明确要求锁定/保存方向时，按 `references/design-persistence.md` 落盘。

## 按需参考

- 复杂工作流、仪表盘、图表交互：`~/Documents/reference/ui-ux-pro-max-skill/.claude/skills/ui-ux-pro-max/SKILL.md`
- 极端数据、长文本、空值或边界压测：`~/Documents/reference/skill-ref-emil/skills/break-ui/SKILL.md`（仅在当前授权内用原生 fixture 验证）
- 交互式信息图/关系网络导航：`patterns/information-graphic-navigation.md`
- 实现或评审前必读：[rendered-verification.md](references/rendered-verification.md)
- 持久化保存设计方向：`references/design-persistence.md`

## 文案与默认审美

- **界面文案**：省去标题上方的装饰眉标与标题下方的默认解释段落，靠分组、层级与清晰动作标签达意；补充说明用支持键盘/触控的 tooltip/popover，关键错误、无障碍标签与不可逆操作后果保持可见。
- **操作台/仪表盘**：安静、紧凑、易扫视、克制配色、状态完整。
- **内容/阅读**：清晰排版层级与克制留白，按内容节奏布局。
- **游戏/演示**：允许更强主题表现，同时保持清晰控件与响应式框架。
- **默认避开**：单调紫蓝渐变、米棕套色、玻璃拟态、泛滥的大卡片网格、浏览器默认控件、装饰性色块与通用营销 hero。

## 持久化边界

- `DESIGN.md` 仅在用户明确要求锁定/保存时写入，且只落在拥有 `index.md` 的个人项目根目录，采用局部补丁保留无关内容。
- 团队/源码仓既有设计文档默认只读，单独获授权才修改。
