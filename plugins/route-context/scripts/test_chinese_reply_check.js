'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { chineseReplyCheck } = require('../hooks/chinese-reply-check.js');

function transcript(event, items) {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'zh-check-')), 't.jsonl');
  fs.writeFileSync(file, items.map(item => JSON.stringify(item)).join('\n') + '\n');
  return { hook_event_name: event, transcript_path: file };
}
const human = text => ({ type: 'user', turnOrigin: 'human', message: { content: text } });
const say = text => ({ type: 'assistant', message: { content: [{ type: 'text', text }] } });
const progress = say('Now handle the old run stuck in needs_human, then rerun end-to-end.');

test('an English final reply blocks the stop once', () => {
  const input = transcript('Stop', [human('周报没生成'), say('先查 Run。'), say('The report was resent and the fix is pushed to master.')]);
  assert.equal(chineseReplyCheck(input).decision, 'block');
  assert.deepEqual(chineseReplyCheck({ ...input, stop_hook_active: true }), {});
});

test('English progress lines do not block, but remind on the next prompt', () => {
  const items = [human('周报没生成'), progress, say('周报已补发，改动在 `goal-offer.js`。\n\n```\ngit push -q origin master\n```')];
  assert.deepEqual(chineseReplyCheck(transcript('Stop', items)), {});
  assert.match(chineseReplyCheck(transcript('UserPromptSubmit', items)).hookSpecificOutput.additionalContext, /Now handle/);
  assert.deepEqual(chineseReplyCheck(transcript('UserPromptSubmit', [...items, human('然后呢'), say('好的。')])), {});
  assert.match(chineseReplyCheck(transcript('UserPromptSubmit', [...items, human('然后呢')])).hookSpecificOutput.additionalContext, /Now handle/);
});

test('the loop-ledger status line a goal reply repeats is not English prose', () => {
  const items = [human('/goal 账本'), say('LL: ll-ff-9b71018f03dc | status=active | hot=92989543569b\n\n评审还在运行，结果回来后继续。')];
  assert.deepEqual(chineseReplyCheck(transcript('Stop', items)), {});
  assert.deepEqual(chineseReplyCheck(transcript('UserPromptSubmit', [...items, human('继续')])), {});
});

test('an English sentence inside a Chinese reply is not a switch to English', () => {
  const items = [human('看下日志'), say('日志里只有这一行报错：\n\nConnection reset by peer while reading the response body from upstream')];
  assert.deepEqual(chineseReplyCheck(transcript('Stop', items)), {});
});
