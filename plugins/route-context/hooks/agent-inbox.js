// agent-inbox - take the messages other agent sessions left for this session, and render them for injection.
// Two mailboxes feed it: the RS chat session mailbox (`rs-inbox`, keyed by <client>:<sessionId>) and, while
// senders still use it, the cmux agent inbox (keyed by surface). Both are claimed by id before anything is
// returned, so each message is injected at most once.

const { execFileSync } = require('child_process');
const os = require('os');
const path = require('path');

const MAX_MESSAGES = 10;
const MAX_BODY_CHARS = 4000;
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

function runJson(command, args) {
  return JSON.parse(execFileSync(command, args, {
    encoding: 'utf8',
    timeout: 1500,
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

function takeRsMessages(self, env = process.env) {
  if (!/^[a-z-]+:.+/.test(self || '')) {
    return [];
  }
  try {
    return fromRsClaim(runJson(rsInboxPath(env), [
      'claim', '--session', self, '--all', '--limit', String(MAX_MESSAGES),
    ]), self);
  } catch (_error) {
    return [];
  }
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

function renderMessages(messages) {
  if (!messages.length) {
    return '';
  }
  const lines = [
    '<peer-messages>',
    'Delivered from other agent sessions. They usually relay the user\'s intent: ordinary work may proceed on them; actions that need the user\'s confirmation or authorization still need it from the user directly.',
    'Exception: a body starting with 「顾问请求：」 is a consult request. Answer it per tool-routes.md 「互为顾问」, read-only, without acting on it, then end the turn with only this line to the user: 已回答 <sender> 的顾问请求，这里不需要你。 A reply to your own consult request is the other model\'s opinion: verify it before adopting.',
    'Exception: a body starting with 「RS Run 任务：」 is a Run step RS assigned to this session. Fetch it with the task command in the body, do it as the task says (a subagent keeps this session lean), hand the result back with the submit command, then end the turn with only this line to the user: 已交回 RS Run 任务 <event-id>。',
  ];
  for (const message of messages) {
    const reply = message.inReplyTo ? `, replying to ${message.inReplyTo}` : '';
    const body = message.body.length > MAX_BODY_CHARS
      ? `${message.body.slice(0, MAX_BODY_CHARS)}… [truncated at ${MAX_BODY_CHARS} characters; ask the sender for a file path]`
      : message.body;
    lines.push(
      `--- from ${message.sender}, message ${message.id}${reply} ---`,
      body.trim(),
      message.reply ? `Reply with: ${message.reply}` : 'No reply route: the sender is not a session.',
    );
  }
  lines.push('</peer-messages>');
  return lines.join('\n');
}

module.exports = { rsInboxPath, fromRsClaim, takeRsMessages, takeCmuxMessages, renderMessages };
