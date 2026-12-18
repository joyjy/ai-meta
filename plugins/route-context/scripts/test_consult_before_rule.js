'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const HOOK = path.join(__dirname, '../hooks/consult-before-rule.js');
const MEMORY = '/Users/example/.claude/projects/-Users-example/memory/principle-not-options.md';

function session(id, transcriptLines = []) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'consult-before-rule-test-'));
  const transcript = path.join(dir, 'transcript.jsonl');
  fs.writeFileSync(transcript, transcriptLines.map(line => JSON.stringify(line)).join('\n'));
  return file => spawnSync(process.execPath, [HOOK], {
    input: JSON.stringify({ hook_event_name: 'PreToolUse', session_id: id, transcript_path: transcript, tool_name: 'Write', tool_input: { file_path: file } }),
    encoding: 'utf8', env: { ...process.env, TMPDIR: dir },
  }).status;
}

test('a rule write without a consult is blocked once, then goes through (2026-12-14 memory)', () => {
  const write = session('rule');
  assert.equal(write('/tmp/notes.md'), 0);
  assert.equal(write(MEMORY), 2);
  assert.equal(write(MEMORY), 0);
  assert.equal(write('/repo/skills/x/SKILL.md'), 0);
});

test('no reminder once this session sent Antigravity a consult request', () => {
  const asked = { type: 'assistant', message: { content: [{ type: 'tool_use', input: {
    command: 'rs chat post --to antigravity:abc --from claude:def -- "$(cat /tmp/consult-principle.md)"' } }] } };
  assert.equal(session('asked', [asked])('/repo/instructions.md'), 0);
  const other = { type: 'assistant', message: { content: [{ type: 'tool_use', input: {
    command: 'rs chat post --to antigravity:abc -- "进第 2 轮"' } }] } };
  assert.equal(session('chat', [other])('/repo/rules/claude/instructions.claude.md'), 2);
});
