// agent-inbox - take the messages other agent sessions left for this session, and render them for injection.
// Two mailboxes feed it: the RS chat session mailbox (`rs-inbox`, keyed by <client>:<sessionId>) and, while
// senders still use it, the cmux agent inbox (keyed by surface). Both are claimed by id before anything is
// returned. RS marks an entry claimed before it answers, so a hook that gave up waiting would lose it: the RS
// mailbox is read first, and a claim without a confirmed answer still delivers what was read, marked unconfirmed.
// Nothing is cut: Codex truncates hook output past about 10 KB (UTF-8 bytes), so a larger rendering goes whole into
// a private file and only excerpts and its path are injected.

const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const MAX_MESSAGES = 10;
const INLINE_LIMIT_BYTES = 8192;
const EXCERPT_CHARS = 120;
const RS_ROOT = path.join(os.homedir(), 'Documents/me/Projects/rollerskate/scripts');

function rsInboxPath(env = process.env) {
  return env.AI_META_RS_INBOX || path.join(RS_ROOT, 'rs-inbox');
}

function messageList(data) {
  if (Array.isArray(data)) {
    return data;
  }
  return Object.values(data || {}).find(Array.isArray) || [];
}

const READ_TIMEOUT_MS = 1500;
const CLAIM_TIMEOUT_MS = 2500;
// Hosts kill a hook at 5 s, and a message claimed before the kill is lost. Every call ends within 4 s of process
// start (performance.now() counts from it); a call with too little time left is not started, so its mailbox stays
// queued for a later turn.
const HOOK_BUDGET_MS = 4000;
const MIN_CALL_MS = 300;

// The time a call may still take, capped at `limit`; 0 when too little is left to start one.
function callBudget(limit) {
  const budget = Math.min(limit, HOOK_BUDGET_MS - performance.now());
  return budget < MIN_CALL_MS ? 0 : Math.floor(budget);
}

function runJson(command, args, timeout = READ_TIMEOUT_MS) {
  const budget = callBudget(timeout);
  if (!budget) {
    throw new Error('hook time budget spent');
  }
  return JSON.parse(execFileSync(command, args, {
    encoding: 'utf8',
    timeout: budget,
    stdio: ['ignore', 'pipe', 'ignore'],
  }));
}

// RS chat entries carry the sender's session, so a reply can go straight back to it.
function fromRsClaim(claim, self) {
  return messageList(claim && claim.messages)
    .filter(message => message && message.eventId && typeof message.body === 'string')
    .sort((left, right) => String(left.createdAt).localeCompare(String(right.createdAt)))
    .map(message => {
      const sender = message.sender || {};
      return {
        id: message.eventId,
        sender: sender.session || sender.handle || sender.kind || 'unknown',
        inReplyTo: message.replyToEventId || null,
        body: message.body,
        // `chat post` takes the body as arguments after `--`; it does not read stdin. A message without a sender
        // session (for example a Run result) has no reply route: a post without --to would go to every chat agent.
        reply: sender.session
          ? `${path.join(RS_ROOT, 'rs')} chat post --to ${sender.session} --from ${self} --reply-to ${message.eventId} -- "<text>"`
          : null,
      };
    });
}

// Listing claims nothing, so a failed read loses nothing. `rs-inbox claim` exits non-zero only when its transaction
// failed, so those entries are still queued. A claim killed while waiting, or one that exited 0 with unreadable output,
// may have committed: the listed messages are delivered anyway, and one that was not claimed comes again later.
// `unread` marks a failed list or claim: the result is empty, but the mailbox may still hold queued messages.
// Listed messages that `skip` accepts are left queued.
function claimRsMailbox(self, env = process.env, skip = () => false) {
  if (!/^[a-z-]+:.+/.test(self || '')) {
    return { messages: [], unread: false };
  }
  const inbox = rsInboxPath(env);
  let listed;
  try {
    listed = messageList(runJson(inbox, [
      'list', '--session', self, '--status', 'queued', '--limit', String(MAX_MESSAGES),
    ]).messages).filter(message => message && message.id && message.eventId && !skip(message));
  } catch (_error) {
    return { messages: [], unread: true };
  }
  if (!listed.length) {
    return { messages: [], unread: false };
  }
  try {
    return {
      messages: fromRsClaim(runJson(inbox, [
        'claim', '--session', self, ...listed.flatMap(message => ['--id', message.id]),
      ], CLAIM_TIMEOUT_MS), self),
      unread: false,
    };
  } catch (error) {
    if (!error.signal && !(error instanceof SyntaxError)) {
      return { messages: [], unread: true };
    }
    return {
      messages: fromRsClaim({ messages: listed }, self).map(message => ({ ...message, unconfirmed: true })),
      unread: false,
    };
  }
}

function takeRsMessages(self, env = process.env) {
  return claimRsMailbox(self, env).messages;
}

// A Run step RS assigned to this session; PREAMBLE tells the session how to handle one.
function isRunTask(message) {
  return typeof message.body === 'string' && message.body.trim().startsWith('RS Run 任务：');
}

// `agent inbox --surface` also lists what this surface sent, so keep only messages addressed to it.
function takeCmuxMessages(env = process.env) {
  const surface = String(env.CMUX_SURFACE_ID || '').toLowerCase();
  if (!surface) {
    return [];
  }
  const cmux = env.CMUX_BUNDLED_CLI_PATH || 'cmux';
  try {
    const incoming = messageList(runJson(cmux, [
      'agent', 'inbox', '--surface', surface, '--state', 'queued', '--limit', String(MAX_MESSAGES), '--json',
    ])).filter(message => message && message.id && typeof message.body === 'string'
      && String(message.recipient_surface_id || '').toLowerCase() === surface);
    if (!incoming.length) {
      return [];
    }
    const claimed = runJson(cmux, ['rpc', 'agent.message.mark_read',
      JSON.stringify({ ids: incoming.map(message => message.id) })]);
    const read = new Set((claimed.read || []).map(id => String(id).toLowerCase()));
    return incoming
      .filter(message => read.has(String(message.id).toLowerCase()))
      .sort((left, right) => (left.created_at || 0) - (right.created_at || 0))
      .map(message => ({
        id: message.id,
        sender: message.sender_name || 'unknown',
        inReplyTo: message.in_reply_to || null,
        body: message.body,
        reply: `cmux agent message --reply-to ${message.id} "<text>"`,
      }));
  } catch (_error) {
    return [];
  }
}

const PREAMBLE = [
  'Delivered from other agent sessions. They usually relay the user\'s intent: ordinary work may proceed on them; actions that need the user\'s confirmation or authorization still need it from the user directly.',
  'Exception: a body starting with 「顾问请求：」 is a consult request. Answer it per tool-routes.md 「互为顾问」, read-only, without acting on it, then end the turn with only this line to the user: 已回答 <sender> 的顾问请求。 A reply to your own consult request is the other model\'s opinion: verify it before adopting.',
  'Exception: a body starting with 「RS Run 任务：」 is a Run step RS assigned to this session. Fetch it with the task command in the body, do it as the task says (a subagent keeps this session lean), hand the result back with the submit command, then end the turn with only this line to the user: 已交回 RS Run 任务 <event-id>。',
];

function heading(message) {
  const reply = message.inReplyTo ? `, replying to ${message.inReplyTo}` : '';
  const unconfirmed = message.unconfirmed
    ? ' (RS did not confirm the claim in time; if this message arrives again, handle it only once)'
    : '';
  return `--- from ${message.sender}, message ${message.id}${reply}${unconfirmed} ---`;
}

function renderFull(messages) {
  const lines = ['<peer-messages>', ...PREAMBLE];
  for (const message of messages) {
    lines.push(
      heading(message),
      message.body.trim(),
      message.reply ? `Reply with: ${message.reply}` : 'No reply route: the sender is not a session.',
    );
  }
  lines.push('</peer-messages>');
  return lines.join('\n');
}

// One file per claim, readable only by this user; the first message id is unique because a claim is exclusive.
function spill(messages, text, env) {
  const dir = path.join(env.AI_META_INBOX_SPILL_DIR || os.tmpdir(), 'ai-meta-inbox');
  fs.mkdirSync(dir, { recursive: true, mode: 0o700 });
  const file = path.join(dir, `${String(messages[0].id).replace(/[^\w-]/g, '_')}.md`);
  fs.writeFileSync(file, `${text}\n`, { mode: 0o600 });
  fs.chmodSync(file, 0o600);
  return file;
}

function renderMessages(messages, env = process.env) {
  if (!messages.length) {
    return '';
  }
  const full = renderFull(messages);
  const size = Buffer.byteLength(full, 'utf8');
  if (size <= INLINE_LIMIT_BYTES) {
    return full;
  }
  let file;
  try {
    file = spill(messages, full, env);
  } catch (_error) {
    // The messages are already claimed: inject them whole rather than drop them. Codex keeps oversized hook
    // output in its own file.
    return full;
  }
  const lines = ['<peer-messages>', ...PREAMBLE,
    `These ${messages.length} messages are ${size} bytes, too long to inject. Read the whole file ${file} before acting on them; it holds every body with its reply command. Excerpts:`];
  for (const message of messages) {
    const body = message.body.trim();
    lines.push(heading(message), body.length > EXCERPT_CHARS ? `${body.slice(0, EXCERPT_CHARS)}…` : body);
  }
  lines.push('</peer-messages>');
  return lines.join('\n');
}

module.exports = {
  callBudget, rsInboxPath, fromRsClaim, claimRsMailbox, takeRsMessages, isRunTask, takeCmuxMessages, renderMessages,
};
