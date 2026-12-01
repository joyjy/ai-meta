# Project Audit

用于 `/cc check`、`/cc audit` 或自然语言要求检查当前 repo 的工程约定与验证能力。默认只读，只报告事实和缺口；除非用户明确要求修复，否则不创建 hook、不修改 `AGENTS.md` 或构建配置。

## Workflow

1. 先读取用户或项目 `AGENTS.md` 明确启用的仓库检查白名单。白名单为空时跳过共享检查。仅当已采用 CC 标记且明确启用 `test_cc_blocks` 时，检查标记配对、重复和 ID。其他可选项为 `test_agent_entry` 和 `test_gradle_wrapper_is_tracked`。
   有启用项时，从目标仓库根目录逐项传入完整测试名。以 Gradle Wrapper 为例，运行 `PYTHONPATH="$HOME/.cache/code-conventions/main/checks" python3 -B -m unittest check_repository.RepositoryConventions.test_gradle_wrapper_is_tracked`。副本按主 skill「团队约定」准备。准备失败时，仅报告已启用检查缺少执行入口。
   仅报告白名单内的发现。用户决定是否处理。检查返回非零时，继续完成代码和工程审查。
2. 项目有团队约定链接块时，从项目根运行 `python3 ~/.cache/code-conventions/main/tools/agents_md.py check`，报告块与索引的漂移、块仍固定提交或 `CLAUDE.md` 未导入。检查链接块是否含 `general` 和有技术栈证据的约定。仍用旧 `coding-conventions:begin <id>` 正文块的项目列为迁移候选。检查团队或外部项目是否混入 `preferences/*`、个人路径或私有 helper。
3. 检查受众分工。README 向人说明用途和用法。AGENTS 向 agent 说明怎么写和验证。
4. 从 `package.json`、`pyproject.toml`、`tox.ini`、`pytest.ini`、`Makefile`、`build.gradle`、`gradlew`、`pom.xml`、`Cargo.toml`、`go.mod` 等识别技术栈和验证入口。必要时检查 package scripts / dependencies 中的 React / Vue / Svelte / Next / Vite / Playwright 等前端信号，以及 `bin/`、`cli/`、`commands/` 或命令注册信号；不读取无关业务源码。
5. 检查是否有可执行的编译 / typecheck、测试、格式化、lint / 静态分析、风险匹配的覆盖率、pre-commit 或等价 gate。`../hooks/` 有对应技术栈的 partial 时，用 `git rev-parse --git-path hooks/<hook-name>` 定位本 clone 的 hook，比较受控 block 与当前 partial，报告缺失、重复或漂移；能精确识别的 markerless 旧版 partial hook 作为迁移候选，无法归属的内容只报告、不改写。formatter hook 还要静态检查它不会把 staged 删除传给 formatter，也不会在格式化后把同一文件原本未暂存的 hunks 带入 index。
6. 检查项目文档是否给出 slice 完成时应运行的具体命令；只有原则没有命令是缺口。
7. GitLab flow、settings lint、MR baseline 或 MR 创建规则转到 `tool-routes.md`、`load-context`、`engineering-exit` 和项目 `index.md`，不复制到本 audit。

## Output

```markdown
cc 校验结果

已接入：
- <已确认的入口 / 团队约定 / 验证能力>

缺口：
- <缺失项>：<影响>；建议 <下一步>

可选处理：
- <白名单检查发现>：<影响>

建议优先级：
1. <最小修复>
2. <后续增强>
```

白名单为空或没有发现时，省略「可选处理」。只把有证据的约定列为推荐；可能有用但证据不足的放入可选，不把个人偏好包装成团队缺口。
