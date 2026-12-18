---
name: browser-buddy
description: Coordinate guarded browser collaboration in draft-fill, live-copilot, or distill-cli mode. Use for bb, filling a form without submitting, guiding while the user operates, or watching a live browser action to capture the interface or network requests it causes. Do not use for ordinary web research or deterministic project E2E.
---

# browser-buddy

仅在需要真实渲染交互、复用用户登录态或采集浏览器独占证据时使用浏览器；可走专用 CLI/API/HTTP 的场景优先走对应工具，可重复项目回归走项目 Playwright 套件。

## 三种模式

先明确模式并在同轮完成首次目标绑定；绑定失败时直接请用户定位页面：

- **Draft Fill**（读 `references/draft-fill.md`）：填写已打开表单，最终提交/发布/发送/付款/删除等确认动作留给用户。
- **Live Copilot**（读 `references/live-copilot.md`）：用户操作页面，agent 仅观察并生成当前字段内容，不执行点击、输入或上传。
- **Distill CLI**（读 `references/distill-cli.md`）：观测一次有界操作并捕获触发的网络/应用接口，评估沉淀为 CLI、connector 或自动化测试。

组合模式切换前显式告知并保持各自权限边界。

## 运行时选择

- 操作用户真实 Chrome 会话时优先用健康的 Kimi WebBridge（按 `kimi-webbridge` skill 调用）；脚本化调试/备用运行时与动作预算按 `references/runtime-routing.md` 选择。

## 浏览器安全边界

1. **登录全权归用户**：复用有效登录态；工具连接失败或 tab 失效不作为重登理由。确实需要登录时，只打开登录页即暂停，由用户完成选号、SSO、密码/验证码与授权并确认后继续。
2. **精确绑定目标**：操作前锁定具体浏览器、tab 与 URL；浏览器或 daemon 重启后重新发现目标，不按相似标题猜测。
3. **写副作用预警**：若填写字段会触发 autosave 或远端写入，立即告知并暂停确认或切到 Live Copilot；输入敏感数据前按当前客户端规则确认。
4. **收尾清理**：结束时停止有界抓包与观测，保留借来的用户 tab 与共享 daemon，仅在用户要求时关闭 WebBridge 新建 tab。

## 输出

简报所用模式、目标页面、已完成操作/观测、独立回读结果与留存状态（Draft Fill 明确提醒最终提交留给用户；Distill CLI 区分“抓到的请求”与“已验证可复用接口”）。
