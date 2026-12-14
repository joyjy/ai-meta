#!/usr/bin/env node
'use strict';
// goal-offer - UserPromptSubmit hook for Claude Code and Codex. When the user answers a turn with a bare 「继续」
// for the second time in a session, the agent is told to offer a loop-ledger goal, so an authorized list is
// worked through in one run instead of one batch per 「继续」. It offers once per session and stays quiet once the
// user has started a goal or invoked ll. State is one small file per session under $TMPDIR.

const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const BARE_NUDGE = /^(继续|继续吧|接着|接着做|继续做|继续处理)[。.！!～~]*$/u;
const GOAL_PROMPT = /^\s*(\/goal\b|\/ll\b|\$ll\b|\$loop-ledger\b|\/loop-ledger\b)/u;
const OFFER_AT = 2;
const OFFER = [
  '[goal-offer] 用户在本会话已第 2 次只回「继续」，上一轮停在了还能接着做的地方。',
  '若你在分批处理一份用户已授权的清单（剩余摩擦、待修复项、逐条核对等），本轮照常接着做；',
  '回复最后单独一行提议：「剩下 N 条要我用 ll 开 goal 连续做完吗？回 OK 就开始。」N 写实际剩余数。',
  '用户同意即按 loop-ledger skill 启动 goal（Codex 直接创建 goal；Claude Code 输出 /goal 那一行）。',
  '不是清单批处理（断网后续跑、普通讨论、单步任务），或每批都要用户决定、审阅（「继续」是在要下一批给用户看）时，忽略本提示，不要提。',
].join('\n');

function stateFile(sessionId, dir) {
  return path.join(dir, `${String(sessionId).replace(/[^A-Za-z0-9_-]/g, '_')}.json`);
}

function goalOffer(input, dir = path.join(os.tmpdir(), 'ai-meta-goal-offer')) {
  if (input?.hook_event_name !== 'UserPromptSubmit' || !input.session_id) return {};
  const prompt = String(input.prompt || '').trim();
  const nudge = BARE_NUDGE.test(prompt);
  const goal = GOAL_PROMPT.test(prompt);
  if (!nudge && !goal) return {};
  const file = stateFile(input.session_id, dir);
  let state = { nudges: 0, done: false };
  try { state = { ...state, ...JSON.parse(fs.readFileSync(file, 'utf8')) }; } catch (_error) { /* first hit */ }
  if (state.done) return {};
  if (goal) state.done = true;
  else state.nudges += 1;
  const offer = !goal && state.nudges >= OFFER_AT;
  if (offer) state.done = true;
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  fs.writeFileSync(file, JSON.stringify(state));
  if (!offer) return {};
  return { hookSpecificOutput: { hookEventName: 'UserPromptSubmit', additionalContext: OFFER } };
}

if (require.main === module) {
  let raw = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', chunk => { raw += chunk; });
  process.stdin.on('end', () => {
    try { process.stdout.write(JSON.stringify(goalOffer(JSON.parse(raw || '{}')))); }
    catch (error) {
      // Never block the prompt: a broken offer is only a missed hint.
      process.stderr.write(`goal-offer: ${error.message}\n`);
      process.stdout.write('{}');
    }
  });
}

module.exports = { goalOffer, BARE_NUDGE };
