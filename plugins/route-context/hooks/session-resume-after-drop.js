#!/usr/bin/env node
// session-resume-after-drop - Claude Code background hook (`async` + `asyncRewake`) on StopFailure, no matcher:
// the error type of a network failure is not documented, so the error text decides. When a turn was cut off
// because the computer slept or the network failed, it waits for the network to come back and wakes the session
// (exit 2) so the turn continues without the user typing 继续. Other API errors (limits, auth) are left alone.
// "Back" means `worknet claude-exit` confirms Clash's TUN carries Claude and the exit is the recorded IP;
// otherwise Claude would leave from the local or a wrong IP. It resumes at most once per interruption, and not
// at all when the user has typed meanwhile, the exit is wrong or unrecorded, or the network stays down. A probe
// that outlives its timeout counts as the network not being back yet, since a dead network is what makes it hang.

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

// The texts Claude Code shows for sleep and network failures; the error is the message's last line.
const CUT_OFF = new RegExp('API Error: (?:Your computer went to sleep mid-response|Connection lost mid-response'
  + "|Connection dropped \\(ECONNRESET\\)|Can't reach the API server|The response stopped arriving)");
const DELAY_SECONDS = 20;
// Each check asks ipleak.net once, so retries stay sparse.
const NETWORK_RETRY_SECONDS = 30;
const PROBE_TIMEOUT_SECONDS = 30;
// Stays under the 600 s hook timeout.
const NETWORK_BUDGET_SECONDS = 540;
// A drop again within this time means the network is still bad; leave it to the user instead of looping.
const RETRY_GUARD_MS = 10 * 60 * 1000;
const WAKE_EXIT = 2;

function readStdin() {
  try {
    return JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
  } catch (_error) {
    return {};
  }
}

function typedSince(transcriptPath, since) {
  try {
    return fs.readFileSync(transcriptPath, 'utf8').split('\n').slice(-200).some(line => {
      try {
        const item = JSON.parse(line);
        return item.type === 'user' && item.turnOrigin === 'human' && !item.isMeta
          && Date.parse(item.timestamp) > since;
      } catch (_error) {
        return false;
      }
    });
  } catch (_error) {
    return false;
  }
}

// ok, unavailable (network not back yet: retry), or anything else (wrong or unrecorded exit, error: give up).
function claudeExit(env = process.env) {
  const worknet = env.AI_META_WORKNET || path.join(os.homedir(), '.local/bin/worknet');
  const timeout = Number(env.AI_META_RESUME_PROBE_TIMEOUT_SECONDS ?? PROBE_TIMEOUT_SECONDS) * 1000;
  let stdout;
  try {
    stdout = execFileSync(worknet, ['claude-exit'], {
      encoding: 'utf8', timeout, stdio: ['ignore', 'pipe', 'ignore'],
    });
  } catch (error) {
    if (error.code === 'ETIMEDOUT') {
      return 'unavailable';
    }
    stdout = error.stdout || '';  // not-ok statuses exit 4 with the same JSON
  }
  try {
    return String((JSON.parse(stdout).result || {}).status || 'error');
  } catch (_error) {
    return 'error';
  }
}

function main() {
  const input = readStdin();
  const sessionId = String(input.session_id || '');
  const notice = String(input.last_assistant_message || '');
  if (!/^[\w-]+$/.test(sessionId) || !CUT_OFF.test(notice)) {
    return process.exit(0);
  }
  const dir = process.env.AI_META_RESUME_DIR || path.join(os.tmpdir(), 'ai-meta-resume-after-drop');
  fs.mkdirSync(dir, { recursive: true });
  const marker = path.join(dir, `${sessionId}.last`);
  const started = Date.now();
  try {
    if (started - Number(fs.readFileSync(marker, 'utf8')) < RETRY_GUARD_MS) {
      return process.exit(0);
    }
  } catch (_error) {
    // No earlier resume for this session.
  }
  fs.writeFileSync(marker, String(started));
  const parent = process.ppid;
  const delay = Number(process.env.AI_META_RESUME_DELAY_SECONDS ?? DELAY_SECONDS) * 1000;
  const budget = Number(process.env.AI_META_RESUME_NETWORK_BUDGET_SECONDS ?? NETWORK_BUDGET_SECONDS) * 1000;
  const retry = Number(process.env.AI_META_RESUME_RETRY_SECONDS ?? NETWORK_RETRY_SECONDS) * 1000;
  const attempt = () => {
    if (process.ppid !== parent || typedSince(input.transcript_path, started)) {
      return process.exit(0);
    }
    const exit = claudeExit();
    if (exit === 'unavailable' && Date.now() - started < budget) {
      return setTimeout(attempt, retry);
    }
    if (exit !== 'ok') {
      return process.exit(0);
    }
    process.stderr.write(`The previous turn was cut off ("${notice.split('\n').pop().trim()}"). `
      + 'This is an automatic resume from a hook, not user input: continue from where it stopped; '
      + 'if the work was already complete, say so in one sentence.\n');
    return process.exit(WAKE_EXIT);
  };
  setTimeout(attempt, delay);
}

main();
