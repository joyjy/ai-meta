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

LOCAL_SKIP_SKILLS=(coding-conventions jev-evaluation)
LOCAL_SKIP_COMMANDS=(cc.md)

is_in_list() {
  local needle="$1"; shift
  local item
  for item in "$@"; do
    [ "$item" = "$needle" ] && return 0
  done
  return 1
}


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
  base="$(basename "$f")"
  if is_in_list "$base" "${LOCAL_SKIP_COMMANDS[@]}"; then
    cleanup_ai_command_symlink "$base"
    continue
  fi
  symlink "$f" "$AI/commands/$base"
done
for name in aa.md load-context.md save-context.md; do
  cleanup_ai_command_symlink "$name"
done

# ── skills ────────────────────────────────────────────────────────────────────
echo ""
echo "[skills] skills/ -> ~/.ai/skills/"
for name in dd ff agent-assignment agent-status architecture-review daily-review document-slimming ll lark-ticket-insights rr larkbot beacon-say vikunja-snippets mms-ui-client "${LOCAL_SKIP_SKILLS[@]}"; do
  cleanup_skill_symlink "$AI/skills" "$name"
done
for d in "$REPO/skills"/*/; do
  if [ -L "${d%/}" ]; then
    continue
  fi
  if [ ! -f "$d/SKILL.md" ]; then
    continue
  fi
  name="$(basename "$d")"
  if is_in_list "$name" "${LOCAL_SKIP_SKILLS[@]}"; then
    continue
  fi
  symlink "$d" "$AI/skills/$name"
done

echo ""
echo "[codex skills] skills/ -> ~/.agents/skills/"
for name in agent-assignment agent-status architecture-review daily-review document-slimming ll lark-ticket-insights rr larkbot beacon-say vikunja-snippets mms-ui-client "${LOCAL_SKIP_SKILLS[@]}"; do
  cleanup_skill_symlink "$AGENTS_SKILLS" "$name"
done
for d in "$REPO/skills"/*/; do
  if [ -L "${d%/}" ]; then
    continue
  fi
  if [ ! -f "$d/SKILL.md" ]; then
    continue
  fi
  name="$(basename "$d")"
  if is_in_list "$name" "${LOCAL_SKIP_SKILLS[@]}"; then
    continue
  fi
  symlink "$d" "$AGENTS_SKILLS/$name"
done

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

# ── tool-layer (本机仅保留 Codex CLI 与 Antigravity) ──────────────────────────
echo ""
echo "[codex] shared instructions and Codex-only rules"
symlink "$AI/instructions.md" "$HOME/.codex/AGENTS.md"
link_if_unclaimed "$AI/instructions.md" "$HOME/.agents/AGENTS.md"
"$REPO/scripts/sync-codex-instructions" sync >/dev/null
echo "  ok: ~/.codex/config.toml developer_instructions <- instructions.codex.md"

echo ""
echo "[antigravity] workspace-scoped instructions, skills and command aliases"
AGY_WS="${AI_META_ANTIGRAVITY_WORKSPACE:-$HOME/Documents/projects}"
# Antigravity cuts each rule file at 24,000 bytes on a line boundary, silently.
mkdir -p "$AI/antigravity"
{
  cat "$REPO/instructions.md"
  printf '\n'
  cat "$REPO/instructions.antigravity.md"
} > "$AI/antigravity/GEMINI.md"
if [ "$(wc -c < "$AI/antigravity/GEMINI.md")" -gt 24000 ]; then
  echo "  FAIL: combined GEMINI.md is over Antigravity's 24,000-byte rule limit" >&2
  exit 1
fi
# Disconnect legacy global Antigravity links so non-code workspaces (e.g. novel vault) stay clean.
for pair in \
  "$HOME/.gemini/config/AGENTS.md|$AI/instructions.md" \
  "$HOME/.gemini/GEMINI.md|$AI/instructions.antigravity.md" \
  "$HOME/.gemini/config/skills|$AGENTS_SKILLS"; do
  dst="${pair%%|*}"
  expected_src="${pair#*|}"
  if [ -L "$dst" ] && [ "$(readlink "$dst")" = "$expected_src" ]; then
    rm -f "$dst"
    echo "  removed global antigravity link: $dst"
  fi
done
# Mount Antigravity rules, skills and command aliases inside the code workspace only.
symlink "$AI/antigravity/GEMINI.md" "$AGY_WS/GEMINI.md"
symlink "$AGENTS_SKILLS" "$AGY_WS/.agents/skills"
python3 - "$REPO/commands" "$AI/antigravity/command-skills" "$AGY_WS/.agents/skills.json" "$HOME/.gemini/config/skills.json" <<'PY'
import json
from pathlib import Path
import shutil
import sys

commands_dir = Path(sys.argv[1])
out_dir = Path(sys.argv[2]).expanduser().resolve()
ws_skills_json = Path(sys.argv[3])
global_skills_json = Path(sys.argv[4])
entry_path = str(out_dir)
legacy_entry_path = "~/.ai/antigravity/command-skills"

out_dir.mkdir(parents=True, exist_ok=True)
expected = set()

for src in sorted(commands_dir.glob("*.md")):
    if src.name in {"cc.md"}:
        continue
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

# Remove command-skills from global ~/.gemini/config/skills.json if present.
if global_skills_json.exists():
    gdata = json.loads(global_skills_json.read_text(encoding="utf-8"))
    gentries = [
        item for item in gdata.get("entries", [])
        if not (isinstance(item, dict) and item.get("path") in {entry_path, legacy_entry_path})
    ]
    if len(gentries) != len(gdata.get("entries", [])):
        gdata["entries"] = gentries
        global_skills_json.write_text(json.dumps(gdata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"  removed global command-skills entry from {global_skills_json}")

# Register command-skills inside workspace .agents/skills.json.
data = json.loads(ws_skills_json.read_text(encoding="utf-8")) if ws_skills_json.exists() else {}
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
    ws_skills_json.parent.mkdir(parents=True, exist_ok=True)
    ws_skills_json.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  registered: {entry_path} in {ws_skills_json}")
else:
    print(f"  ok (registered): {entry_path} in {ws_skills_json}")
PY

# ── scripts ───────────────────────────────────────────────────────────────────
echo ""
echo "[scripts] personal helpers -> ~/.ai/scripts/"
symlink "$REPO/scripts/statusline" "$AI/scripts/statusline"
symlink "$REPO/scripts/antigravity-statusline" "$AI/scripts/antigravity-statusline"
symlink "$REPO/scripts/codex-statusline.py" "$AI/scripts/codex-statusline.py"
symlink "$REPO/scripts/check-docs-hygiene" "$AI/scripts/check-docs-hygiene"
symlink "$REPO/scripts/clean-codex-logs.sh" "$AI/scripts/clean-codex-logs.sh"
symlink "$REPO/scripts/codex-approval-records.sh" "$AI/scripts/codex-approval-records.sh"
symlink "$REPO/scripts/project-line-counts" "$AI/scripts/project-line-counts"
symlink "$REPO/scripts/context-ff-merge" "$AI/scripts/context-ff-merge"
symlink "$REPO/scripts/context_ff_merge.py" "$AI/scripts/context_ff_merge.py"
symlink "$REPO/scripts/wt-sweep" "$AI/scripts/wt-sweep"
symlink "$REPO/scripts/wt_sweep.py" "$AI/scripts/wt_sweep.py"
symlink "$REPO/scripts/save-context" "$AI/scripts/save-context"
symlink "$REPO/scripts/save_context_orchestrator.py" "$AI/scripts/save_context_orchestrator.py"
symlink "$REPO/scripts/save_context.py" "$AI/scripts/save_context.py"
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
symlink "$REPO/scripts/antigravity-session-title" "$AI/scripts/antigravity-session-title"
symlink "$REPO/scripts/antigravity_session_title.py" "$AI/scripts/antigravity_session_title.py"
symlink "$REPO/scripts/sync-mcp-config" "$AI/scripts/sync-mcp-config"
symlink "$REPO/scripts/sync_mcp_config.py" "$AI/scripts/sync_mcp_config.py"
symlink "$REPO/scripts/sync-codex-instructions" "$AI/scripts/sync-codex-instructions"
symlink "$REPO/scripts/sync_codex_instructions.py" "$AI/scripts/sync_codex_instructions.py"
symlink "$REPO/scripts/validate-skill" "$AI/scripts/validate-skill"
symlink "$REPO/scripts/html-annotate" "$AI/scripts/html-annotate"
symlink "$REPO/scripts/html_annotator.js" "$AI/scripts/html_annotator.js"

if [ -L "$HOME/.local/bin/agent-state" ]; then
  rm -f "$HOME/.local/bin/agent-state"
  echo "  removed stale script: $HOME/.local/bin/agent-state"
fi
for name in \
  claude-statusline claude-notify claude-session-title claude_session_title.py \
  agent-state gitlab-mr gitlab-ci gitlab-project-lint gitlab-inline-comment mr-comments.sh \
  consult-wait consult_wait.py docker-test-sweep docker_test_sweep.py \
  save-context-audit-rs save_context_audit_rs.py save_context_audit_archive.py save_context_audit_io.py \
  save_context_recover.py save-context-timeline save_context_timeline.py save-context-recall save_context_recall.py \
  agent-frictions agent_frictions.py skill-verification skill_verification.py \
  daily-review-collect daily_review_collect.py rule-eval rule_eval.py amt-git-refresh \
  sync-conventions.sh node-test-kit; do
  cleanup_ai_script_symlink "$name"
done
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

echo ""
echo "==> done"
