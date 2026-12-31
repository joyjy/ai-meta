#!/usr/bin/env node
'use strict';
// git-flow-guard - PreToolUse hook for Claude Code, Codex, and Antigravity.
// Deterministic guard for Safety Gates:
//   1. Blocks `git push` with --force / -f / --force-with-lease unless ALLOW_FORCE_PUSH=1.
//   2. Blocks direct `git commit` or `git push` on default branch (main/master/origin HEAD)
//      when the repo's gitlab.flow is l1, l2, or unknown (only l3 allows default branch).
// Non-git commands short-circuit in <1ms without spawning any subprocess.

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');

const GIT_MUTATION_RE = /\bgit\b[\s\S]*?\b(commit|push)\b/;
const FORCE_PUSH_RE = /\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*(?:--force(?:-with-lease)?|\s-[a-zA-Z]*f\b)/;

function extractCommandAndCwd(input) {
  const toolName = input.tool_name || input.toolName || '';
  const toolInput = input.tool_input || input.toolInput || {};
  let cmd = '';
  if (toolName === 'Bash' || toolName === 'bash') {
    cmd = String(toolInput.command || '');
  } else if (toolName === 'run_command') {
    cmd = String(toolInput.CommandLine || '');
  } else if (typeof toolInput.command === 'string') {
    cmd = toolInput.command;
  }
  const cwd = String(input.cwd || process.cwd());
  return { cmd, cwd };
}

function resolveGitDir(cmd, fallbackCwd) {
  const match = cmd.match(/\bgit\s+-C\s+(?:"([^"]+)"|'([^']+)'|(\S+))/);
  if (match) {
    const raw = match[1] || match[2] || match[3];
    return raw.startsWith('~') ? path.join(os.homedir(), raw.slice(1)) : path.resolve(fallbackCwd, raw);
  }
  return fallbackCwd;
}

function runGit(dir, args) {
  try {
    return execFileSync('git', ['-C', dir, ...args], {
      encoding: 'utf8',
      stdio: ['ignore', 'pipe', 'ignore'],
      timeout: 1500,
    }).trim();
  } catch {
    return '';
  }
}

function detectGitlabFlow(repoRoot) {
  // 1. Check repo's own index.md first (fast, offline, works for l3 personal repos like ai-meta/agent-pulse).
  const localIndex = path.join(repoRoot, 'index.md');
  if (fs.existsSync(localIndex)) {
    const text = fs.readFileSync(localIndex, 'utf8');
    const m = text.match(/flow:\s*(l1|l2|l3)\b/);
    if (m) return m[1];
  }
  // 2. Fallback to gtd projects resolve --cwd
  const gtd = path.join(os.homedir(), '.ai/scripts/gtd');
  if (fs.existsSync(gtd)) {
    try {
      const out = execFileSync(gtd, ['projects', 'resolve', '--cwd', repoRoot], {
        encoding: 'utf8',
        stdio: ['ignore', 'pipe', 'ignore'],
        timeout: 2000,
      });
      const parsed = JSON.parse(out);
      const first = Array.isArray(parsed.projects) ? parsed.projects[0] : null;
      // GTD local-source results use entry. Bind only the exact repo in the frontmatter.
      if (first && first.entry && !first.index && !first.root) {
        const header = fs.readFileSync(first.entry, 'utf8').split(/^---\s*$/m)[1];
        if (!header) return 'unknown';
        const entries = header.split(/^  - path:\s*/m).slice(1).filter(block => {
          const dir = block.split('\n', 1)[0].trim().replace(/^~\//, os.homedir() + '/');
          return dir === repoRoot;
        });
        if (entries.length !== 1) return 'unknown';
        const match = entries[0].match(/^    gitlab: *\{ *flow: *(l1|l2|l3) *(?:,|\})/m);
        return match ? match[1] : 'unknown';
      }
      const indexPath = first && (first.index || (first.root && path.join(first.root, 'index.md')));
      if (indexPath && fs.existsSync(indexPath)) {
        const text = fs.readFileSync(indexPath, 'utf8');
        const repoName = path.basename(repoRoot);
        const lines = text.split('\n');
        for (let i = 0; i < lines.length; i++) {
          if (lines[i].includes(repoName)) {
            const windowText = lines.slice(i, i + 6).join('\n');
            const m = windowText.match(/flow:\s*(l1|l2|l3)\b/);
            if (m) return m[1];
          }
        }
        const m = text.match(/flow:\s*(l1|l2|l3)\b/);
        if (m) return m[1];
      }
    } catch {
      // ignore and fall through to unknown
    }
  }
  return 'unknown';
}

function evaluateCommand(input, opts = {}) {
  const { cmd, cwd } = extractCommandAndCwd(input);
  if (!cmd || !GIT_MUTATION_RE.test(cmd)) return null;

  if (FORCE_PUSH_RE.test(cmd) && !/\bALLOW_FORCE_PUSH=1\b/.test(cmd)) {
    return 'git-flow-guard: 禁止未经授权的 force push（需用户明确授权后再执行）。';
  }

  const targetDir = resolveGitDir(cmd, cwd);
  const repoRoot = opts.repoRoot || runGit(targetDir, ['rev-parse', '--show-toplevel']);
  if (!repoRoot) return null;

  const branch = opts.branch !== undefined ? opts.branch : runGit(repoRoot, ['symbolic-ref', '--short', 'HEAD']);
  if (!branch) {
    return 'git-flow-guard: 当前处于 detached HEAD，禁止直接 commit/push，请先切出明确的非默认分支。';
  }

  let defaultBranch = opts.defaultBranch;
  if (defaultBranch === undefined) {
    const originHead = runGit(repoRoot, ['symbolic-ref', '--short', 'refs/remotes/origin/HEAD']);
    defaultBranch = originHead ? originHead.replace(/^origin\//, '') : '';
  }
  const isDefault = defaultBranch ? branch === defaultBranch : (branch === 'main' || branch === 'master');
  if (!isDefault) return null;

  const flow = opts.flow !== undefined ? opts.flow : detectGitlabFlow(repoRoot);
  if (flow === 'l3') return null;

  return `git-flow-guard: 当前分支 ${branch} 为 default branch，且项目 gitlab.flow=${flow}（仅 l3 允许直接操作 default branch）。请先切出非默认分支再 commit/push。`;
}

function main() {
  let raw = '';
  try {
    raw = fs.readFileSync(0, 'utf8');
  } catch {
    return;
  }
  if (!raw.trim()) return;
  let input;
  try {
    input = JSON.parse(raw);
  } catch {
    return;
  }
  const reason = evaluateCommand(input);
  if (!reason) return;
  if (input.hookEventName) {
    process.stdout.write(JSON.stringify({ decision: 'deny', reason }) + '\n');
  } else {
    process.stdout.write(JSON.stringify({ decision: 'block', reason }) + '\n');
  }
}

if (require.main === module) {
  main();
}

module.exports = { evaluateCommand, resolveGitDir };
