# AI 本机状态与旁路事件广播（agent-state）

`agent-state` 归属 `ai-meta`（`amt`），为 Claude Code、Codex 和 Antigravity 提供统一的零阻塞旁路事件发射与后台扇出：

- **热路径（`agent-state hook <client>`）**：超轻 Go 发射器，读 stdin JSON 并附带轻量环境字段（`PPID`、`CMUX_SURFACE_ID`、`CMUX_SOCKET_PATH`、`TERM_PROGRAM`），通过本机 Unix Domain Socket（默认 `~/Library/Application Support/agent-pulse/agent-state/daemon.sock`）非阻塞发往后台 daemon 后立刻退出（Antigravity 全事件和 Codex `Stop` 输出 `{}`）。daemon 未启动时静默返回 0，绝不阻塞客户端。
- **常驻服务（`agent-state daemon`）**：由 `gtd runtime` 托管（服务 ID：`agent-state-daemon`），后台异步完成：
  1. 归一化三端生命周期事件，按内存缓存（TTL 10m）调用 `gtd projects resolve --cwd` 解析项目标签；
  2. 原子更新快照 `~/Library/Application Support/agent-pulse/agent-state/sessions/<sha256>.json`（供 `rollerskate` 门铃与启动回读）与按日事件日志 `events/<YYYY-MM-DD>.jsonl`；
  3. 状态/轮次/项目变化时，发布 macOS 分布式通知 `com.agent-pulse.state.v1`（`userInfo.schema = agent-pulse.agent.v1`，供 `agent-pulse` 的 `worknet` / `beacon` 纯消费）；
  4. 吸收 Claude `Notification`（`idle_prompt` / `permission_prompt`），后台调用 `larkbot notify send`（替代同步 `claude-notify`）；
  5. 当事件携带 `CMUX_SURFACE_ID` 时，后台转发 A 类状态事件至 `cmux hooks enqueue`（`PermissionRequest` 决策桥接保留在客户端同步链路，不走旁路转发）。

## 构建与安装

```bash
./build                             # 编译 bin/agent-state（原子替换）
~/.local/bin/agent-state install    # 预览三端 hook 增量
~/.local/bin/agent-state install --write
~/.ai/scripts/gtd runtime restart agent-state-daemon
```

## 验证

- 单元测试：`go test -v ./...`、`python3 -m unittest test_agent_state.py`
- Codex hook 槽位漂移巡检：`~/.local/bin/agent-state doctor`（核对 `~/.codex/hooks.json` 与 `~/.codex/config.toml` `[hooks.state]`；`install --write` 仅原地替换自有 hook，不修改非自有 hook 的任何字段或下标，写入 `~/.codex/hooks.json` 后会提示在 Codex Desktop 重新信任）
- 实时观察：`~/.local/bin/agent-state watch --seconds 10`
- 快照回读：`~/.local/bin/agent-state snapshot`
- 运行健康：`~/.ai/scripts/gtd runtime check agent-state-daemon`
