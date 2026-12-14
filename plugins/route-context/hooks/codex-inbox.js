#!/usr/bin/env node
// codex-inbox - Codex hook (~/.codex/hooks.json) on UserPromptSubmit and Stop that hands this session the messages
// other sessions left in its RS chat mailbox (`codex:<session_id>`; a Desktop chat's session_id is its thread id).
// Codex runs hooks synchronously, so it cannot wait for mail the way Claude's session-inbox-wake.js does:
// - UserPromptSubmit claims and injects them as additionalContext. The RS doorbell starts such a turn in an idle
//   session; when the mailbox is already empty by then, the turn is told to end at once. When the mailbox cannot be
//   read in time, the turn is told its messages stay queued and come later, never that the mailbox is empty.
// - Stop claims what arrived during the turn and blocks once with the messages as the reason, so the session
//   handles them before going idle. With stop_hook_active the turn already continued once, and it ends.
//   Stop leaves RS Run tasks queued. Codex shows the reason as a user-role hook prompt, and the model will not run a
//   Run task's commands from there (2026-12-02), so the doorbell starts a new turn that injects the task first.
// Every Codex session runs this, headless RS threads included; with no mail it prints nothing and never blocks.
// wake-guard.js pauses claims in doorbell turns after WAKE_LIMIT automatic wake-ups until the user writes.

const fs = require('fs');
const { claimRsMailbox, isRunTask, renderMessages } = require('./agent-inbox');
const guard = require('./wake-guard');

const EMPTY_DOORBELL = 'The RS doorbell started this turn, but the mailbox is already empty: another turn took the '
  + 'messages. End this turn now with one short line and start no other work.';
const UNREAD_DOORBELL = 'The RS doorbell started this turn, but the mailbox could not be read in time. Its messages '
  + 'stay queued and are delivered later; handle them as usual when they arrive.';

function readInput() {
  try {
    return JSON.parse(fs.readFileSync(0, 'utf8').replace(/^﻿/, '') || '{}');
  } catch (_error) {
    return {};
  }
}

function promptOutput(self, prompt) {
  guard.startTurn(self, prompt);
  const doorbell = guard.isDoorbell(prompt);
  if (guard.turnPaused(self)) {
    return guard.pausedNote();
  }
  const { messages, unread } = claimRsMailbox(self);
  const text = [renderMessages(messages), doorbell ? guard.countWake(self, messages) : '']
    .filter(Boolean).join('\n');
  if (text || !doorbell) {
    return text;
  }
  return unread ? UNREAD_DOORBELL : EMPTY_DOORBELL;
}

function stopOutput(self, input) {
  if (input.stop_hook_active === true || guard.turnPaused(self)) {
    return '';
  }
  const { messages } = claimRsMailbox(self, process.env, isRunTask);
  if (!messages.length) {
    return '';
  }
  return [renderMessages(messages), guard.countWake(self, messages)].filter(Boolean).join('\n');
}

function run(input) {
  const sessionId = String(input.session_id || '');
  if (!/^[\w-]+$/.test(sessionId)) {
    return {};
  }
  const self = `codex:${sessionId}`;
  if (input.hook_event_name === 'UserPromptSubmit') {
    const additionalContext = promptOutput(self, input.prompt);
    return additionalContext
      ? { hookSpecificOutput: { hookEventName: 'UserPromptSubmit', additionalContext } }
      : {};
  }
  if (input.hook_event_name === 'Stop') {
    const reason = stopOutput(self, input);
    return reason ? { decision: 'block', reason } : {};
  }
  return {};
}

const output = run(readInput());
if (Object.keys(output).length) {
  process.stdout.write(JSON.stringify(output));
}
