// wake-guard - keeps agent sessions from waking each other forever while the user is away.
// Each session counts the automatic turns that messages from other sessions started since the user last wrote
// in it (Run results do not count). The WAKE_LIMIT-th such turn still gets its messages, with a note that
// automatic wake-ups now pause; after it the messages stay in the RS mailbox until the user writes there.
// Claude finds the user's last input in its transcript; Antigravity tells it apart from the RS doorbell sentence.

const fs = require('fs');
const os = require('os');
const path = require('path');

const WAKE_LIMIT = 5;
// The fixed sentence the RS mailbox monitor pastes into an idle Antigravity session.
const DOORBELL = '（自动门铃：';
const TRANSCRIPT_TAIL_BYTES = 512 * 1024;

function statePath(self, env = process.env) {
  const dir = env.AI_META_WAKE_GUARD_DIR || path.join(os.tmpdir(), 'ai-meta-wake-guard');
  fs.mkdirSync(dir, { recursive: true });
  return path.join(dir, `${self.replace(/[^\w-]/g, '_')}.json`);
}

function load(self, env) {
  try {
    const state = JSON.parse(fs.readFileSync(statePath(self, env), 'utf8'));
    return { since: Number(state.since) || 0, wakes: Number(state.wakes) || 0, auto: Boolean(state.auto) };
  } catch (_error) {
    return { since: 0, wakes: 0, auto: false };
  }
}

function save(self, state, env) {
  const file = statePath(self, env);
  fs.writeFileSync(`${file}.${process.pid}`, JSON.stringify(state));
  fs.renameSync(`${file}.${process.pid}`, file);
}

// Time of the user's last prompt in a Claude transcript, or 0 when none is in the tail.
function lastHumanInputAt(transcriptPath) {
  try {
    const size = fs.statSync(transcriptPath).size;
    const start = Math.max(0, size - TRANSCRIPT_TAIL_BYTES);
    const buffer = Buffer.alloc(size - start);
    const handle = fs.openSync(transcriptPath, 'r');
    fs.readSync(handle, buffer, 0, buffer.length, start);
    fs.closeSync(handle);
    const lines = buffer.toString('utf8').split('\n');
    for (let index = lines.length - 1; index >= 0; index -= 1) {
      try {
        const item = JSON.parse(lines[index]);
        if (item.type === 'user' && item.turnOrigin === 'human' && !item.isMeta) {
          return Date.parse(item.timestamp) || 0;
        }
      } catch (_error) {
        // The first line of the tail may be cut.
      }
    }
  } catch (_error) {
    // No transcript.
  }
  return 0;
}

// Claude: restart the count once the user has written since it began. Returns whether wake-ups are paused.
function claudePaused(self, transcriptPath, env = process.env) {
  const state = load(self, env);
  const human = lastHumanInputAt(transcriptPath);
  if (human > state.since) {
    save(self, { since: human, wakes: 0 }, env);
    return false;
  }
  return state.wakes >= WAKE_LIMIT;
}

// Antigravity, first model call of a turn: a turn the user started restarts the count.
function startAntigravityTurn(self, lastUserInput, env = process.env) {
  const auto = String(lastUserInput || '').trim().startsWith(DOORBELL);
  const state = load(self, env);
  save(self, auto ? { ...state, auto } : { since: Date.now(), wakes: 0, auto }, env);
}

// Antigravity: paused only inside a turn the doorbell started.
function antigravityPaused(self, env = process.env) {
  const state = load(self, env);
  return state.auto && state.wakes >= WAKE_LIMIT;
}

function antigravityTurnIsAuto(self, env = process.env) {
  return load(self, env).auto;
}

// Count one automatic turn if any message came from another session; returns the note for the last one.
function countWake(self, messages, env = process.env) {
  if (!messages.some(message => message.reply)) {
    return '';
  }
  const state = load(self, env);
  const wakes = state.wakes + 1;
  save(self, { ...state, wakes }, env);
  return wakes >= WAKE_LIMIT ? lastWakeNote() : '';
}

function lastWakeNote() {
  return `Auto-wake limit: this is turn ${WAKE_LIMIT} in a row that messages from other sessions started without `
    + 'the user writing. Handle these messages; after this turn, automatic wake-ups pause until the user writes in '
    + 'this session. Tell the user so in one line.';
}

function pausedNote() {
  return `Auto-wake is paused: messages from other sessions already started ${WAKE_LIMIT} turns in a row without `
    + 'the user writing. New messages stay in the RS mailbox until the user writes here. Do not read or answer '
    + 'them now; tell the user in one line and stop.';
}

module.exports = {
  WAKE_LIMIT, DOORBELL, lastHumanInputAt, claudePaused, startAntigravityTurn, antigravityPaused,
  antigravityTurnIsAuto, countWake, pausedNote,
};
