#!/usr/bin/env node
'use strict';
// consult-before-rule - Claude Code PreToolUse hook on Write, Edit and MultiEdit. The rules have Claude Code ask
// Antigravity before adding or changing agent behaviour rules, yet a memory on 2026-12-14 was written without it.
// A write to a memory file, instructions*.md, rules/claude/ or a SKILL.md is blocked once per session with a
// reminder, unless this session already sent Antigravity a consult request. A retry goes through.

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const RULE_FILE = [
  /\/\.claude\/projects\/[^/]+\/memory\/[^/]+\.md$/,
  /\/instructions(\.[a-z]+)?\.md$/,
  /\/rules\/claude\/.+\.md$/,
  /\/SKILL\.md$/,
];
const TAIL_BYTES = 4 * 1024 * 1024;
const REMINDER = '这次写入的是 agent 行为规则文件（memory、instructions、rules/claude 或 SKILL.md）。按 instructions.md「互为顾问」，新增或修改 agent 行为规则先问 Antigravity。已经问过，或者这次只是改事实、拼写，直接重试即可；本会话不再提醒。';

function consulted(transcript) {
  if (!transcript) return false;
  let text;
  try {
    const fd = fs.openSync(transcript, 'r');
    try {
      const size = fs.fstatSync(fd).size;
      const start = Math.max(0, size - TAIL_BYTES);
      const buffer = Buffer.alloc(size - start);
      fs.readSync(fd, buffer, 0, buffer.length, start);
      text = buffer.toString('utf8');
    } finally { fs.closeSync(fd); }
  } catch (_error) { return false; }
  for (const line of text.split('\n')) {
    if (!line.includes('rs chat post') || !line.includes('antigravity')) continue;
    let item;
    try { item = JSON.parse(line); } catch (_error) { continue; }
    if (item.type !== 'assistant') continue;
    for (const part of item.message?.content || []) {
      const command = part.type === 'tool_use' ? String(part.input?.command || '') : '';
      if (command.includes('rs chat post') && command.includes('antigravity') && /顾问请求|consult-/.test(command)) return true;
    }
  }
  return false;
}

function main() {
  let input;
  try { input = JSON.parse(fs.readFileSync(0, 'utf8')); } catch (_error) { return 0; }
  const file = String(input.tool_input?.file_path || '');
  if (!RULE_FILE.some(pattern => pattern.test(file))) return 0;
  const dir = path.join(process.env.TMPDIR || os.tmpdir(), 'ai-meta-consult-before-rule');
  const state = path.join(dir, `${String(input.session_id || 'unknown').replace(/[^\w-]/g, '_')}.json`);
  if (fs.existsSync(state) || consulted(input.transcript_path)) return 0;
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(state, JSON.stringify({ reminded_at: new Date().toISOString(), file }));
  process.stderr.write(REMINDER + '\n');
  return 2;
}

process.exitCode = main();
