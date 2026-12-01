#!/usr/bin/env node
// route-context - PreInvocation adapter for Antigravity (~/.gemini/config/hooks.json).
// Route context runs only on invocationNum === 0, so each user turn injects it at most once.
// Messages other sessions left for this conversation are injected before every model call (see agent-inbox.js),
// except in a doorbell-started turn after wake-guard.js has paused automatic wake-ups.

const { execFileSync } = require('child_process');
const path = require('path');
const { takeRsMessages, takeCmuxMessages, renderMessages } = require('./agent-inbox');
const guard = require('./wake-guard');

function readStdin(done) {
  let input = '';
  let finished = false;
  const finish = () => {
    if (finished) {
      return;
    }
    finished = true;
    done(input);
  };
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', chunk => { input += chunk; });
  process.stdin.on('end', finish);
  process.stdin.on('error', finish);
  setTimeout(finish, 1000).unref();
}

function pluginRoot() {
  return path.resolve(__dirname, '..');
}

function cwdFromPayload(data) {
  if (data.cwd) {
    return data.cwd;
  }
  if (Array.isArray(data.workspacePaths) && data.workspacePaths[0]) {
    return data.workspacePaths[0];
  }
  return process.cwd();
}

function hasContext(result) {
  return Boolean(
    (result.projects || []).some(project => project.source === 'prompt') ||
    (result.matches && result.matches.length) ||
    (result.resolved_paths && Object.keys(result.resolved_paths).length) ||
    (result.special_routes && result.special_routes.length) ||
    (result.notes && result.notes.length)
  );
}

function renderContext(result) {
  return [
    '<route-context>',
    'The following facts were resolved deterministically before agent execution.',
    'Treat resolved paths and routes as routing facts. When a special route has execution.required=true, execute that workflow in this turn unless a higher-priority instruction conflicts.',
    JSON.stringify(result, null, 2),
    '</route-context>',
  ].join('\n');
}

function hookOutput(contexts) {
  const steps = contexts.filter(Boolean).map(systemMessage => ({ systemMessage: { systemMessage } }));
  return steps.length ? { injectSteps: steps } : {};
}

function run(rawInput) {
  let data = {};
  try {
    data = JSON.parse(String(rawInput || '').replace(/^\uFEFF/, ''));
  } catch (_error) {
    return {};
  }
  return hookOutput([...peerMessages(data), routeContext(data)]);
}

function peerMessages(data) {
  const self = data.conversationId ? `antigravity:${data.conversationId}` : '';
  if (!self) {
    return [renderMessages(takeCmuxMessages())];
  }
  const first = data.invocationNum === undefined || data.invocationNum === 0;
  if (first) {
    guard.startAntigravityTurn(self, data.lastUserInput);
  }
  if (guard.antigravityPaused(self)) {
    return first ? [guard.pausedNote()] : [];
  }
  const rs = takeRsMessages(self);
  const note = first && guard.antigravityTurnIsAuto(self) ? guard.countWake(self, rs) : '';
  return [renderMessages([...rs, ...takeCmuxMessages()]), note];
}

function routeContext(data) {
  // PreInvocation fires before every model call within a turn.
  // Restrict to invocationNum === 0 (or omitted zero in protojson) so route context
  // is injected once per user turn rather than repeated after every tool call.
  if (data.invocationNum !== undefined && data.invocationNum !== 0) {
    return '';
  }

  const rawPrompt = typeof data.lastUserInput === 'string' ? data.lastUserInput : '';
  const prompt = rawPrompt.replace(/<task-notification>[\s\S]*?<\/task-notification>/g, '');
  if (!prompt.trim()) {
    return '';
  }

  try {
    const resolver = path.join(pluginRoot(), 'scripts', 'route-context-resolve');
    const output = execFileSync(resolver, [
      '--cwd',
      cwdFromPayload(data),
      '--prompt',
      prompt,
    ], {
      encoding: 'utf8',
      timeout: 3000,
      stdio: ['ignore', 'pipe', 'ignore'],
    });
    const result = JSON.parse(output);
    return hasContext(result) ? renderContext(result) : '';
  } catch (_error) {
    return '';
  }
}

readStdin(input => {
  process.stdout.write(JSON.stringify(run(input)));
});
