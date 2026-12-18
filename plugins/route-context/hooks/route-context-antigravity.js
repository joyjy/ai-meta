#!/usr/bin/env node
// route-context - PreInvocation adapter for Antigravity (~/.gemini/config/hooks.json).
// Route context runs only on invocationNum === 0, so each user turn injects it at most once.
// cmux agent messages addressed to this surface are injected before every model call (see agent-inbox.js). The RS chat
// mailbox is claimed by the hook RS ships (`scripts/rs hooks install`), not here: two claimers would split it.

const { execFileSync } = require('child_process');
const path = require('path');
const { callBudget, takeCmuxMessages, renderMessages } = require('./agent-inbox');
const { isDoorbell } = require('./wake-guard');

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
  return hookOutput([...peerMessages(), routeContext(data)]);
}

function peerMessages() {
  return [renderMessages(takeCmuxMessages())];
}

function routeContext(data) {
  // PreInvocation fires before every model call within a turn.
  // Restrict to invocationNum === 0 (or omitted zero in protojson) so route context
  // is injected once per user turn rather than repeated after every tool call.
  if (data.invocationNum !== undefined && data.invocationNum !== 0) {
    return '';
  }

  const rawPrompt = typeof data.lastUserInput === 'string' ? data.lastUserInput : '';
  const prompt = rawPrompt.replace(
    /<(task-notification|agent-message|peer-messages)(?:\s[^>]*)?>[\s\S]*?<\/\1>/g, '');
  if (!prompt.trim() || isDoorbell(prompt)) {
    return '';
  }

  // Runs after the mailboxes are claimed, so it only gets the time they left: a hook killed now loses those messages.
  const timeout = callBudget(3000);
  if (!timeout) {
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
      timeout,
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
