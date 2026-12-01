# Project Initialization

用于 `/cc init`、初始化 `coding-conventions`、在项目 `AGENTS.md` 接入或迁移团队约定、配置 hook partial、接入 Node test kit，或修改约定内容。先扫描目标与现有配置；用户已明确约定组合和改动范围时直接完成，否则展示具体候选供确认。

## Scan And Selection

1. 读取目标 repo 最近的 `AGENTS.md` / `CLAUDE.md`、README / CONTRIBUTING、构建与测试配置，以及已有的团队约定链接块（`code-conventions:begin links`）和旧 `coding-conventions:begin <id>` 正文块。
2. 从 package、Gradle、Python、CLI、前端、测试、Redis 和多 VDC 信号，在团队约定索引中选择约定。`general` 是基线。
3. Repo 已有团队维护的 AGENTS / CLAUDE / README / CONTRIBUTING 或 CI 约定时，默认按团队 / 外部项目处理，并排除 `../preferences/*`、个人本机路径、私有 helper 和个人 workflow。
4. 展示：已接入、推荐接入、可选接入、已验证的附属资源；Node 项目还要说明推荐 `node-js` 或 `node-ts-build`、将新增的配置与 npm scripts。
5. 复用用户已选定的组合与范围；仅在约定组合、hook 或构建接入仍未确定时，给出具体候选并询问一次。

## 团队约定链接块

- 用团队仓的 `tools/agents_md.py sync` 写链接块，不手写块内容，也不把约定正文复制进项目。命令、块格式和 `CLAUDE.md` 导入以团队仓 README「在项目 AGENTS.md 中引用团队约定」为准。
- 按主 skill「团队约定」更新 main 副本后，从项目根运行 `python3 ~/.cache/code-conventions/main/tools/agents_md.py sync`。先 `--dry-run` 核对 diff，再写入。块仍固定提交时，不带 `--add` 运行一次即迁移为跟随 main。
- 项目约定和例外写在链接块外。
- 旧 `coding-conventions:begin <id>` 正文块在用户授权该 repo 写入时迁移：用 `sync --add <同一组 ID>` 写入链接块，核对后删除旧块。
- `../preferences/*` 不进项目。`sync-conventions.sh` 只把 `general.md`、`java.md`、`review.md` 写入个人父级 `~/Documents/projects/AGENTS.md` 的 `preferences` 受控块，这个块不迁移；其余偏好按主 skill 的信号条件读取。

## Node Test Kit

`../node-test-kit/` 只维护 runner orchestration、fresh-build preset、共享 fixture、V8 coverage 和 entrypoint 诊断；项目继续直接使用 `node:test` / `node:assert`，只保存 `node-test.config.mjs`、标准 npm scripts、业务 fixture、断言与项目预算。

- Node-only CLI / server 选 `node-js`；需要测试编译产物的 TypeScript 项目选 `node-ts-build`，标准 test 必须先 build，不能读取旧 `dist`。
- V8 是 coverage / profiler 数据源，不是 runner。只有真实消费者存在时才讨论 Vitest adapter，不为统一迁移现有项目或预建无消费者 preset。
- 用 `node-test-kit init --preset <node-js|node-ts-build>` 创建薄配置；仍受上述扫描、披露和确认 gate 约束。

## Hook Partials

- `../hooks/<id>/` 提供 `pre-commit-hook.partial` 或 `pre-push-hook.partial`，当前有 `java-gradle` 和 `python`；实现只维护在 partial。
- 注入前必须在目标 repo 实际运行并证明 partial 调用的命令、Gradle task 或脚本存在且通过。formatter hook 的 probe 至少覆盖 staged 修改、staged 删除，以及同一文件同时存在 staged / unstaged hunks：删除路径不得传给 formatter，原有删除仍保持 staged；hook 必须拒绝或保留未暂存 hunks，不能把它们带入 index。失败时报告，由用户决定调整或放弃。
- 写入前披露 partial、目标 hook、行为和验证结果。用户已明确选择该 partial/目标/行为时直接执行；确认推荐组合也覆盖已列出的 partial，未授权的新增 hook 需确认。
- 只注入 `../hooks/` 提供的 partial，不临场编写。用 `git rev-parse --git-path hooks/<hook-name>` 定位当前 clone / worktree 的统一 hook。
- Partial 使用受控 block；有同名 block 时与当前 partial 比较并原位更新，没有时追加，保留 marker 外内容。无 marker 的 hook 若能与已知旧版 partial signature 精确对应，先披露迁移 diff 并在获得确认后替换该旧 block，不要与当前 partial 叠加执行；无法可靠归属的 markerless 内容保持不动并报告。目标 hook 不存在时才创建最小 `#!/bin/sh`、`set -e` 入口，并确保可执行。
- 同一 hook 中多个 block 串行执行；partial 不得用顶层 `exit 0` 跳过后续 block，无相关变更时用条件块跳过自身逻辑。
- Hook 是本地配置，不把生成文件、个人 hook 路径或安装状态写进项目源码或提交记录。

## 约定内容更新

修改约定正文时，先确定团队仓的目标文件；若内容是 pitfall，转到 `pitfall-maintenance.md`。按用户已明确的规则只改对应文件，向团队仓提 MR，并运行团队仓 README 列出的测试；规则或范围未定时展示现状与拟写内容并确认。只对本人成立的内容写 `../preferences/`。MR 合入 main 后，项目不需要改动。

完成接入后，报告未被 partial 覆盖的 CI、Git hook 或 verify 缺口；不要临场补写新的 hook。
