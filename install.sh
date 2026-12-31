#!/usr/bin/env bash
# install.sh — 发布 ai-meta 软链、Codex skills 和本机客户端适配配置
# 幂等：已存在的软链和 ai-meta 受管配置块会原位更新，不影响其他项目的条目
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
AI="$HOME/.ai"
AGENTS_SKILLS="$HOME/.agents/skills"

symlink() {
  local src="$1" dst="$2"
  mkdir -p "$(dirname "$dst")"
  ln -sfn "$src" "$dst"
  echo "  linked: $dst -> $src"
}

link_if_unclaimed() {
  local src="$1" dst="$2"
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then
    echo "  ok (exists): $dst"
  elif [ -e "$dst" ] || [ -L "$dst" ]; then
    echo "  [WARN] not replacing existing client resource: $dst"
  else
    symlink "$src" "$dst"
  fi
}

cleanup_skill_symlink() {
  local root="$1" name="$2"
  local dst="$root/$name"
  if [ -L "$dst" ]; then
    rm -f "$dst"
    echo "  removed stale skill: $dst"
  elif [ -e "$dst" ]; then
    echo "  [WARN] not removing non-symlink skill: $dst"
  fi
}

cleanup_ai_script_symlink() {
  local name="$1"
  local dst="$AI/scripts/$name"
  if [ -L "$dst" ]; then
    rm -f "$dst"
    echo "  removed stale script: $dst"
  elif [ -e "$dst" ]; then
    echo "  [WARN] not removing non-symlink script: $dst"
  fi
}

cleanup_ai_command_symlink() {
  local name="$1"
  local dst="$AI/commands/$name"
  if [ -L "$dst" ]; then
    rm -f "$dst"
    echo "  removed stale command: $dst"
  elif [ -e "$dst" ]; then
    echo "  [WARN] not removing non-symlink command: $dst"
  fi
}

publish_project_skill() {
  local name="$1" src="$2"
  if [ ! -f "$src/SKILL.md" ]; then
    cleanup_skill_symlink "$AI/skills" "$name"
    cleanup_skill_symlink "$AGENTS_SKILLS" "$name"
    echo "  [WARN] project skill unavailable: $name ($src)"
    return
  fi
  if [ ! -f "$src/agents/openai.yaml" ]; then
    echo "  [ERROR] project skill lacks Codex metadata: $src/agents/openai.yaml" >&2
    return 1
  fi
  symlink "$src" "$AI/skills/$name"
  symlink "$src" "$AGENTS_SKILLS/$name"
}

echo "==> ai-meta install (repo: $REPO)"
mkdir -p "$AI/agents/opencode" "$AI/agents/claude"


echo ""
echo "[preflight] cross-client skill invocation policies"
"$REPO/scripts/check-skill-invocation-policies"

# ── core files ────────────────────────────────────────────────────────────────
echo ""
echo "[core] instructions.md -> ~/.ai/"
symlink "$REPO/instructions.md" "$AI/instructions.md"
symlink "$REPO/instructions.antigravity.md" "$AI/instructions.antigravity.md"
symlink "$REPO/tool-routes.md" "$AI/tool-routes.md"
symlink "$REPO/route-context.json" "$AI/route-context.json"

# ── commands ──────────────────────────────────────────────────────────────────
echo ""
echo "[commands] commands/ -> ~/.ai/commands/"
for f in "$REPO/commands"/*.md; do
  symlink "$f" "$AI/commands/$(basename "$f")"
done
for name in aa.md load-context.md save-context.md; do
  cleanup_ai_command_symlink "$name"
done

# ── skills ────────────────────────────────────────────────────────────────────
echo ""
echo "[skills] skills/ -> ~/.ai/skills/"
cleanup_skill_symlink "$AI/skills" "dd"
cleanup_skill_symlink "$AI/skills" "ff"
cleanup_skill_symlink "$AI/skills" "agent-assignment"
cleanup_skill_symlink "$AI/skills" "agent-status"
cleanup_skill_symlink "$AI/skills" "architecture-review"
cleanup_skill_symlink "$AI/skills" "daily-review"
cleanup_skill_symlink "$AI/skills" "document-slimming"
cleanup_skill_symlink "$AI/skills" "ll"
cleanup_skill_symlink "$AI/skills" "lark-ticket-insights"
cleanup_skill_symlink "$AI/skills" "rr"
for d in "$REPO/skills"/*/; do
  if [ -L "${d%/}" ]; then
    continue
  fi
  if [ ! -f "$d/SKILL.md" ]; then
    continue
  fi
  symlink "$d" "$AI/skills/$(basename "$d")"
done

echo ""
echo "[codex skills] skills/ -> ~/.agents/skills/"
cleanup_skill_symlink "$AGENTS_SKILLS" "agent-assignment"
cleanup_skill_symlink "$AGENTS_SKILLS" "agent-status"
cleanup_skill_symlink "$AGENTS_SKILLS" "architecture-review"
cleanup_skill_symlink "$AGENTS_SKILLS" "daily-review"
cleanup_skill_symlink "$AGENTS_SKILLS" "document-slimming"
cleanup_skill_symlink "$AGENTS_SKILLS" "ll"
cleanup_skill_symlink "$AGENTS_SKILLS" "lark-ticket-insights"
cleanup_skill_symlink "$AGENTS_SKILLS" "rr"
for d in "$REPO/skills"/*/; do
  if [ -L "${d%/}" ]; then
    continue
  fi
  if [ ! -f "$d/SKILL.md" ]; then
    continue
  fi
  symlink "$d" "$AGENTS_SKILLS/$(basename "$d")"
done

echo ""
echo "[project skills] owner repos -> shared discovery"
larkbot_project_root="${AI_META_LARKBOT_PROJECT_ROOT:-$HOME/Documents/me/Projects/larkbot}"
publish_project_skill "larkbot" "$larkbot_project_root/skills/larkbot"
agent_pulse_project_root="${AI_META_AGENT_PULSE_PROJECT_ROOT:-$HOME/Documents/me/Projects/agent-pulse}"
publish_project_skill "beacon-say" "$agent_pulse_project_root/skills/beacon-say"
tandem_knowledge_root="${AI_META_TANDEM_KNOWLEDGE_ROOT:-$HOME/Documents/projects/tandem/knowledge}"
publish_project_skill "vikunja-snippets" "$tandem_knowledge_root/skills/vikunja-snippets"
i18n_resource_project_root="${AI_META_I18N_RESOURCE_PROJECT_ROOT:-$HOME/Documents/projects/idp-i18n-resource}"
publish_project_skill "mms-ui-client" "$i18n_resource_project_root/skills/mms-ui-client"

for name in \
  bmad-create-ux-design \
  bmad-brainstorming \
  bmad-help \
  bmad-create-prd \
  bmad-create-architecture \
  bmad-create-epics-and-stories \
  bmad-check-implementation-readiness \
  bmad-sprint-planning \
  bmad-create-story \
  bmad-dev-story \
  bmad-code-review \
  bmad-quick-dev; do
  cleanup_skill_symlink "$AI/skills" "$name"
done

# ── tool-layer dirs (整目录软链，首次安装时建立) ──────────────────────────────
echo ""
echo "[tool-layer] ~/.config/opencode & ~/.claude -> ~/.ai/"

declare -A TOOL_DIRS=(
  ["$HOME/.config/opencode/commands"]="$AI/commands"
  ["$HOME/.config/opencode/agents"]="$AI/agents/opencode"
  ["$HOME/.config/opencode/skills"]="$AI/skills"
  ["$HOME/.config/opencode/AGENTS.md"]="$AI/instructions.md"
  ["$HOME/.claude/commands"]="$AI/commands"
  ["$HOME/.claude/agents"]="$AI/agents/claude"
  ["$HOME/.claude/skills"]="$AI/skills"
  ["$HOME/.claude/CLAUDE.md"]="$AI/instructions.md"
  ["$HOME/.codex/AGENTS.md"]="$AI/instructions.md"
)

for dst in "${!TOOL_DIRS[@]}"; do
  src="${TOOL_DIRS[$dst]}"
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$src" ]; then
    echo "  ok (exists): $dst"
  else
    symlink "$src" "$dst"
  fi
done

echo ""
echo "[claude] Claude-only rules -> ~/.claude/rules/"
# ~/.claude/rules/*.md load at launch, so ~/.claude/CLAUDE.md stays a plain link to the core.
mkdir -p "$AI/rules/claude"
for f in "$REPO/rules/claude"/*.md; do
  symlink "$f" "$AI/rules/claude/$(basename "$f")"
done
for link in "$AI/rules/claude"/*.md; do
  if [ -L "$link" ] && [ ! -e "$link" ]; then
    rm -f "$link"
    echo "  removed stale rule: $link"
  fi
done
link_if_unclaimed "$AI/rules/claude" "$HOME/.claude/rules"

echo ""
echo "[codex] Codex-only rules -> developer_instructions"
"$REPO/scripts/sync-codex-instructions" sync >/dev/null
echo "  ok: ~/.codex/config.toml developer_instructions <- instructions.codex.md"

echo ""
echo "[kimi/pi] shared instructions and skills"
link_if_unclaimed "$AI/instructions.md" "$HOME/.agents/AGENTS.md"
link_if_unclaimed "$AI/instructions.md" "$HOME/.pi/agent/AGENTS.md"
link_if_unclaimed "$AGENTS_SKILLS" "$HOME/.pi/agent/skills"

echo ""
echo "[antigravity] shared instructions, skills and command aliases"
# Antigravity cuts each rule file at 24,000 bytes on a line boundary, silently.
for rule_file in instructions.md instructions.antigravity.md; do
  if [ "$(wc -c < "$REPO/$rule_file")" -gt 24000 ]; then
    echo "  FAIL: $rule_file is over Antigravity's 24,000-byte rule limit" >&2
    exit 1
  fi
done
link_if_unclaimed "$AI/instructions.md" "$HOME/.gemini/config/AGENTS.md"
link_if_unclaimed "$AI/instructions.antigravity.md" "$HOME/.gemini/GEMINI.md"
link_if_unclaimed "$AGENTS_SKILLS" "$HOME/.gemini/config/skills"
python3 - "$REPO/commands" "$AI/antigravity/command-skills" "$HOME/.gemini/config/skills.json" <<'PY'
import json
from pathlib import Path
import shutil
import sys

commands_dir = Path(sys.argv[1])
out_dir = Path(sys.argv[2]).expanduser().resolve()
skills_json = Path(sys.argv[3])
entry_path = str(out_dir)
legacy_entry_path = "~/.ai/antigravity/command-skills"

out_dir.mkdir(parents=True, exist_ok=True)
expected = set()

for src in sorted(commands_dir.glob("*.md")):
    name = src.stem
    expected.add(name)
    text = src.read_text(encoding="utf-8")
    lines = text.splitlines()
    if len(lines) >= 3 and lines[0] == "---":
        end = lines.index("---", 1)
        fm = [line for line in lines[1:end] if not line.startswith("name:")]
        body = "\n".join(lines[end + 1 :]).lstrip("\n")
    else:
        fm = []
        body = text.lstrip("\n")
    fm = [f"name: {name}", *fm]
    if not any(line.startswith("disable-model-invocation:") for line in fm):
        fm.append("disable-model-invocation: true")
    rendered = "---\n" + "\n".join(fm) + "\n---\n\n" + body.rstrip("\n") + "\n"
    dst = out_dir / name / "SKILL.md"
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists() or dst.read_text(encoding="utf-8") != rendered:
        dst.write_text(rendered, encoding="utf-8")
        print(f"  synced alias: {dst} <- {src}")
    else:
        print(f"  ok (alias): {dst}")

for existing in sorted(out_dir.iterdir()):
    if existing.is_dir() and existing.name not in expected:
        shutil.rmtree(existing)
        print(f"  removed stale alias: {existing}")

data = json.loads(skills_json.read_text(encoding="utf-8")) if skills_json.exists() else {}
entries = [
    item for item in data.get("entries", [])
    if not (isinstance(item, dict) and item.get("path") == legacy_entry_path)
]
changed = len(entries) != len(data.get("entries", []))
if not any(isinstance(item, dict) and item.get("path") == entry_path for item in entries):
    entries.append({"path": entry_path})
    changed = True
if changed:
    data["entries"] = entries
    skills_json.parent.mkdir(parents=True, exist_ok=True)
    skills_json.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  registered: {entry_path} in {skills_json}")
else:
    print(f"  ok (registered): {entry_path} in {skills_json}")
PY

# ── scripts ───────────────────────────────────────────────────────────────────
echo ""
echo "[scripts] selected helpers -> ~/.ai/scripts/"
# The two status line entries exec the shared renderer next to them.
symlink "$REPO/scripts/statusline" "$AI/scripts/statusline"
symlink "$REPO/scripts/claude-statusline" "$AI/scripts/claude-statusline"
symlink "$REPO/scripts/antigravity-statusline" "$AI/scripts/antigravity-statusline"
symlink "$REPO/scripts/codex-statusline.py" "$AI/scripts/codex-statusline.py"
symlink "$REPO/scripts/claude-notify" "$AI/scripts/claude-notify"
symlink "$REPO/agent-state/agent-state" "$AI/scripts/agent-state"
symlink "$REPO/agent-state/agent-state" "$HOME/.local/bin/agent-state"
symlink "$REPO/scripts/check-docs-hygiene" "$AI/scripts/check-docs-hygiene"
symlink "$REPO/scripts/clean-codex-logs.sh" "$AI/scripts/clean-codex-logs.sh"
symlink "$REPO/scripts/codex-approval-records.sh" "$AI/scripts/codex-approval-records.sh"
symlink "$REPO/scripts/gitlab-mr" "$AI/scripts/gitlab-mr"
symlink "$REPO/scripts/gitlab-ci" "$AI/scripts/gitlab-ci"
symlink "$REPO/scripts/gitlab-project-lint" "$AI/scripts/gitlab-project-lint"
symlink "$REPO/scripts/gitlab-inline-comment" "$AI/scripts/gitlab-inline-comment"
symlink "$REPO/scripts/mr-comments.sh" "$AI/scripts/mr-comments.sh"
symlink "$REPO/scripts/project-line-counts" "$AI/scripts/project-line-counts"
symlink "$REPO/scripts/context-ff-merge" "$AI/scripts/context-ff-merge"
symlink "$REPO/scripts/context_ff_merge.py" "$AI/scripts/context_ff_merge.py"
symlink "$REPO/scripts/wt-sweep" "$AI/scripts/wt-sweep"
symlink "$REPO/scripts/consult-wait" "$AI/scripts/consult-wait"
symlink "$REPO/scripts/consult_wait.py" "$AI/scripts/consult_wait.py"
symlink "$REPO/scripts/wt_sweep.py" "$AI/scripts/wt_sweep.py"
symlink "$REPO/scripts/docker-test-sweep" "$AI/scripts/docker-test-sweep"
symlink "$REPO/scripts/docker_test_sweep.py" "$AI/scripts/docker_test_sweep.py"
symlink "$REPO/scripts/save-context" "$AI/scripts/save-context"
symlink "$REPO/scripts/save_context_orchestrator.py" "$AI/scripts/save_context_orchestrator.py"
symlink "$REPO/scripts/save_context.py" "$AI/scripts/save_context.py"
symlink "$REPO/scripts/save-context-audit-rs" "$AI/scripts/save-context-audit-rs"
symlink "$REPO/scripts/save_context_audit_rs.py" "$AI/scripts/save_context_audit_rs.py"
symlink "$REPO/scripts/save_context_audit_archive.py" "$AI/scripts/save_context_audit_archive.py"
symlink "$REPO/scripts/save_context_audit_io.py" "$AI/scripts/save_context_audit_io.py"
symlink "$REPO/scripts/save_context_recover.py" "$AI/scripts/save_context_recover.py"
symlink "$REPO/scripts/save-context-timeline" "$AI/scripts/save-context-timeline"
symlink "$REPO/scripts/save_context_timeline.py" "$AI/scripts/save_context_timeline.py"
symlink "$REPO/scripts/save-context-recall" "$AI/scripts/save-context-recall"
symlink "$REPO/scripts/save_context_recall.py" "$AI/scripts/save_context_recall.py"
symlink "$REPO/scripts/load-context" "$AI/scripts/load-context"
symlink "$REPO/scripts/load_context.py" "$AI/scripts/load_context.py"
symlink "$REPO/scripts/verify-ll-contract" "$AI/scripts/verify-ll-contract"
symlink "$REPO/scripts/ll-goal-objective" "$AI/scripts/ll-goal-objective"
symlink "$REPO/scripts/ll-brief" "$AI/scripts/ll-brief"
symlink "$REPO/scripts/ll-ledger" "$AI/scripts/ll-ledger"
symlink "$REPO/scripts/ll-hot-block" "$AI/scripts/ll-hot-block"
symlink "$REPO/scripts/ll-turn" "$AI/scripts/ll-turn"
symlink "$REPO/scripts/ll-compile" "$AI/scripts/ll-compile"
symlink "$REPO/scripts/ll_contract_file.py" "$AI/scripts/ll_contract_file.py"
symlink "$REPO/scripts/ll_compiler.py" "$AI/scripts/ll_compiler.py"
symlink "$REPO/scripts/agent-frictions" "$AI/scripts/agent-frictions"
symlink "$REPO/scripts/agent_frictions.py" "$AI/scripts/agent_frictions.py"
symlink "$REPO/scripts/skill-verification" "$AI/scripts/skill-verification"
symlink "$REPO/scripts/skill_verification.py" "$AI/scripts/skill_verification.py"
symlink "$REPO/scripts/daily-review-collect" "$AI/scripts/daily-review-collect"
symlink "$REPO/scripts/daily_review_collect.py" "$AI/scripts/daily_review_collect.py"
symlink "$REPO/scripts/rule-eval" "$AI/scripts/rule-eval"
symlink "$REPO/scripts/rule_eval.py" "$AI/scripts/rule_eval.py"
symlink "$REPO/scripts/claude-session-title" "$AI/scripts/claude-session-title"
symlink "$REPO/scripts/claude_session_title.py" "$AI/scripts/claude_session_title.py"
symlink "$REPO/scripts/antigravity-session-title" "$AI/scripts/antigravity-session-title"
symlink "$REPO/scripts/antigravity_session_title.py" "$AI/scripts/antigravity_session_title.py"
symlink "$REPO/scripts/amt-git-refresh" "$AI/scripts/amt-git-refresh"
symlink "$REPO/scripts/sync-mcp-config" "$AI/scripts/sync-mcp-config"
symlink "$REPO/scripts/sync_mcp_config.py" "$AI/scripts/sync_mcp_config.py"
symlink "$REPO/scripts/sync-codex-instructions" "$AI/scripts/sync-codex-instructions"
symlink "$REPO/scripts/sync_codex_instructions.py" "$AI/scripts/sync_codex_instructions.py"
symlink "$REPO/scripts/validate-skill" "$AI/scripts/validate-skill"
symlink "$REPO/doc-review/doc-review" "$AI/scripts/doc-review"
symlink "$REPO/scripts/html-annotate" "$AI/scripts/html-annotate"
symlink "$REPO/sync-conventions.sh" "$AI/scripts/sync-conventions.sh"
symlink "$REPO/skills/coding-conventions/node-test-kit/bin/node-test-kit.mjs" "$AI/scripts/node-test-kit"
if [ -L "$AI/claude-bypass.sh" ]; then
  rm -f "$AI/claude-bypass.sh"
  echo "  removed stale script: $AI/claude-bypass.sh"
fi
cleanup_ai_script_symlink "ll-state"
cleanup_ai_script_symlink "ll-workitem"
cleanup_ai_script_symlink "save-context-recover"
cleanup_ai_script_symlink "rr-state"
cleanup_ai_script_symlink "verify-rr-contract"
cleanup_ai_script_symlink "install-sync-conventions.sh"
cleanup_ai_script_symlink "agent_status.py"
cleanup_ai_script_symlink "agent_status_check.sh"
cleanup_ai_script_symlink "restart_agent_status.sh"

cleanup_ai_script_symlink "codex_session_titles.py"
cleanup_ai_script_symlink "resolve_config.py"
cleanup_ai_script_symlink "resolve_customization.py"
cleanup_ai_script_symlink "html_annotator.js"

echo ""
echo "==> done"
