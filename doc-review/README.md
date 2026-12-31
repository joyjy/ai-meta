# doc-review（本地文档审阅与批注工具）

`doc-review` 归属 `ai-meta`（`amt`），吸收了原 `html-annotate`，用于无侵入审阅本地任意 `.html`、`.md`、代码/文本文件及整个文档目录，并集中管理可随时清空的批注。

## 能力与运行形态

- **零侵入在线审阅（`doc-review <file|dir>`）**：按需在 `127.0.0.1:8788` 拉起本机轻量 HTTP 服务（仅 loopback 可访问），不修改任何原文件：
  - `.html` / `.htm`：代理原页面与同目录相对资源，在响应流动态注入批注条；
  - `.md` / `.markdown`：渲染为带源码行号（`data-line`）与 Mermaid 支持的阅读页；
  - 代码/配置/文本：渲染带行号的代码视图；
  - 目录：提供左侧文件树 + 批注数徽章 + 顶部跨文件汇总复制/清空。
- **受控内网分享（`doc-review share <file|dir> [--port 8789] [--ttl 120]`）**：独立监听局域网端口，生成随机访问 Token（`/s/<token>` 换取 `HttpOnly` Cookie），严格白名单隔离仅允许访问分享目标（拦截 `..`、软链越界与隐藏文件），禁用清空/关停/写盘接口；同事可署名并发评论（互不覆盖、仅可删改自己评论），到期自动关闭或 `Ctrl+C` 即停。
- **离线静态注入（`doc-review inject [--remove|--check] <file.html...>`）**：兼容原 `html-annotate`，把批注内核内联写入单个 HTML，适用于外发或 `file://` 离线打开。
- **集中存储与及时清理**：
  - 批注集中存于 `~/.ai/reviews/notes.json`（可通过 `DOC_REVIEW_STORE` 覆盖），不污染任何 Git 仓库；
  - 页面内支持「复制 MD」「复制并清空」「清空」与按需导出 Sidemark `.review.yaml`；
  - CLI 支持 `doc-review notes <file|dir>`、`doc-review clear <file|dir>`、`doc-review gc [--days 14]`（服务启动时亦自动清理源文件已删除或超 14 天未动的孤儿记录）。

## 安装与入口

- 依赖：仅本机 Node.js（零 npm 外部依赖）。
- 安装：运行 `ai-meta` 根目录 `bash install.sh`，发布：
  - `~/.ai/scripts/doc-review`
  - `~/.ai/scripts/html-annotate`（兼容入口，转发至 `doc-review inject`）

## 验证与停用

- 集成测试：`node --test /Users/example/Documents/me/<maintenance-checkout>/doc-review/test/doc-review.test.mjs`
- 停止本机服务：`~/.ai/scripts/doc-review stop`
- 清理全部本地批注：删除 `~/.ai/reviews/notes.json` 或执行 `doc-review clear <path>`
