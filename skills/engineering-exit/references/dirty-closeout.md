# Dirty Closeout: Separate Ready Concerns

仅在完整 dirty inventory 出现 `separate-ready` 时读取。它仍属于当前已解析 repo 的 closeout，不授权扩扫其他 repo。

- 先确认额外 concern 的 owner、scope、验证证据，以及可与当前交付独立解释的 commit 边界；同文件按 hunk 区分，无法安全分离则保留并说明。
- Apply the main skill's Git Exit Authority to each separate concern. Readiness does not expand the authorized delivery scope; an unrelated ready concern requires its own authorization before commit or push.
- For authorized concerns, keep commits cohesive and reuse the confirmed target. Do not infer authority to switch branches, merge, or create a PR/MR from `ee` or the flow level.
- 显式 scope 限制优先；`preserve/unknown` 不进入交付。
