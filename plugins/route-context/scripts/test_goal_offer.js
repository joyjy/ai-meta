'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const HOOK = path.join(__dirname, '../hooks/goal-offer.js');

function session(id) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'goal-offer-test-'));
  return prompt => {
    const result = spawnSync(process.execPath, [HOOK], {
      input: JSON.stringify({ hook_event_name: 'UserPromptSubmit', session_id: id, prompt }),
      encoding: 'utf8', env: { ...process.env, TMPDIR: dir },
    });
    assert.equal(result.status, 0, result.stderr);
    return JSON.parse(result.stdout).hookSpecificOutput?.additionalContext;
  };
}

test('the second bare 继续 offers a goal once (01a258d7 pattern)', () => {
  const send = session('batch');
  assert.equal(send('继续看那37条'), undefined);
  assert.equal(send('继续'), undefined);
  assert.match(send('继续'), /用 ll 开 goal/);
  assert.equal(send('继续'), undefined);
});

test('no offer once the user started a goal, or for ordinary talk', () => {
  const send = session('goal');
  assert.equal(send('继续'), undefined);
  assert.equal(send('/goal ~/.ai/loop/x.ll'), undefined);
  assert.equal(send('继续'), undefined);
  const talk = session('talk');
  for (const prompt of ['继续看下这个设计', '那继续呢？', '继续'])
    assert.equal(talk(prompt), undefined);
});
