#!/usr/bin/env node
// session-inbox-wake - Claude Code background hook (`async` + `asyncRewake`) on SessionStart, Stop and StopFailure.
// It waits on this session's RS chat mailbox; when messages arrive they are claimed, written to stderr
// and the hook exits 2, which wakes Claude even when the session is idle.
// Claude Code starts a new background process for every Stop, so each waiter replaces the previous one
// for the same session; `rs-inbox wait` exits on SIGTERM without claiming anything.
// A waiter must not claim mail for a session that has ended: it waits in short chunks and stops as soon as
// the Claude process that started it is gone, so even an orphaned `rs-inbox wait` lives at most one chunk.
// wake-guard.js stops the waiting once other sessions' messages have woken this session WAKE_LIMIT times in a row
// without the user writing; the messages then stay in the mailbox until the user's next turn ends.

const { spawn } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { rsInboxPath, fromRsClaim, renderMessages } = require('./agent-inbox');
const guard = require('./wake-guard');

// Stays under the 86400 s hook timeout so the waiter ends on its own instead of being cancelled.
const TOTAL_SECONDS = 86000;
const CHUNK_SECONDS = 60;
const PARENT_CHECK_MS = 5000;
const WAKE_EXIT = 2;
const TIMED_OUT = 124;

function readStdin() {
  try {
    return JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
  } catch (_error) {
    return {};
  }
}

function replacePreviousWaiter(pidFile) {
  try {
    const previous = Number(fs.readFileSync(pidFile, 'utf8'));
    if (previous && previous !== process.pid) {
      process.kill(previous, 'SIGTERM');
    }
  } catch (_error) {
    // No earlier waiter, or it already exited.
  }
  fs.writeFileSync(pidFile, String(process.pid));
}

function main() {
  const input = readStdin();
  const sessionId = String(input.session_id || '');
  if (!/^[\w-]+$/.test(sessionId)) {
    return process.exit(0);
  }
  const self = `claude:${sessionId}`;
  const pidDir = process.env.AI_META_INBOX_WAKE_DIR || path.join(os.tmpdir(), 'ai-meta-session-inbox-wake');
  fs.mkdirSync(pidDir, { recursive: true });
  const pidFile = path.join(pidDir, `${sessionId}.pid`);
  replacePreviousWaiter(pidFile);
  if (guard.claudePaused(self, input.transcript_path)) {
    fs.unlinkSync(pidFile);
    return process.exit(0);
  }

  const total = Number(process.env.AI_META_INBOX_WAIT_SECONDS) || TOTAL_SECONDS;
  const chunk = Math.min(CHUNK_SECONDS, total);
  let chunksLeft = Math.ceil(total / chunk);
  const parent = process.ppid;
  let stopping = false;
  let child;

  const finish = (code, text = '') => {
    try {
      if (fs.readFileSync(pidFile, 'utf8') === String(process.pid)) {
        fs.unlinkSync(pidFile);
      }
    } catch (_error) {
      // Already replaced or removed.
    }
    if (text) {
      process.stderr.write(`${text}\n`);
    }
    process.exit(code);
  };
  const stop = () => {
    stopping = true;
    if (child) {
      child.kill('SIGTERM');
    } else {
      finish(0);
    }
  };
  // A newer waiter took over, or the session ended: let the child stop cleanly,
  // and still deliver anything it already claimed.
  process.on('SIGTERM', stop);
  setInterval(() => {
    if (process.ppid !== parent) {
      stop();
    }
  }, PARENT_CHECK_MS);

  const waitChunk = () => {
    chunksLeft -= 1;
    child = spawn(rsInboxPath(), ['wait', '--session', self, '--timeout', String(chunk)],
      { stdio: ['ignore', 'pipe', 'ignore'] });
    let stdout = '';
    child.stdout.on('data', data => { stdout += data; });
    child.on('error', () => finish(0));
    child.on('close', code => {
      child = undefined;
      if (code === 0) {
        let text = '';
        try {
          const messages = fromRsClaim(JSON.parse(stdout), self);
          // The user may have written while this waiter was waiting.
          guard.claudePaused(self, input.transcript_path);
          text = [renderMessages(messages), guard.countWake(self, messages)].filter(Boolean).join('\n');
        } catch (_error) {
          text = '';
        }
        return text ? finish(WAKE_EXIT, text) : finish(0);
      }
      if (code === TIMED_OUT && !stopping && chunksLeft > 0 && process.ppid === parent) {
        return waitChunk();
      }
      return finish(0);
    });
  };
  waitChunk();
}

main();
