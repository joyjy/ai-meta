#!/usr/bin/env node
// route-context - UserPromptSubmit adapter for the Codex plugin hook and the
// Claude Code settings.json hook.

const { execFileSync } = require('child_process');
const path = require('path');
const { isDoorbell } = require('./wake-guard');

// end / error / timeout can all fire; only the first may run the hook, or
// stdout carries two concatenated JSON objects.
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

// Claude Code runs this script straight from settings.json without
// CLAUDE_PLUGIN_ROOT, so resolve the bundle root from the script location.
function pluginRoot() {
  return path.resolve(__dirname, '..');
}

function cwdFromPayload(data) {
  return data.cwd || data.current_working_directory || process.cwd();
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

function hookOutput(additionalContext) {
  if (!additionalContext) {
    return {};
  }
  return {
    hookSpecificOutput: {
      hookEventName: 'UserPromptSubmit',
      additionalContext,
    },
  };
}

function run(rawInput) {
  let data = {};
  try {
    data = JSON.parse(String(rawInput || '').replace(/^\uFEFF/, ''));
  } catch (_error) {
    return {};
  }

  // Background task summaries describe tool results, not a new routing request.
  // Keep any user request outside the notification available to the resolver.
  const prompt = (data.prompt || '').replace(
    /<(task-notification|agent-message|peer-messages)(?:\s[^>]*)?>[\s\S]*?<\/\1>/g, '');
  // The RS doorbell sentence names RS but is no routing request; the turn handles mailbox messages.
  if (!prompt.trim() || isDoorbell(prompt)) {
    return {};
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
    if (!hasContext(result)) {
      return {};
    }
    return hookOutput(renderContext(result));
  } catch (_error) {
    return {};
  }
}

readStdin(input => {
  process.stdout.write(JSON.stringify(run(input)));
});
