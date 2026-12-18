#!/usr/bin/env python3
"""Read session turns for save-context admission; never persist transcript text."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from typing import Any

from claude_session_title import transcript
from save_context_recover import (
    default_codex_home, iter_rollout_events, locate_rollout, text_from_content,
)
from save_context_timeline import (
    INJECTED_PREFIXES, claude_candidates, codex_candidates,
)

KEYWORDS = ('结论', '评估', '不做', '先不', '暂不', '不动', '推荐', '决定',
            '定案', '支线', '后续', '以后再', '重构', '方案')
CLIENT_ENV = (('claude', 'CLAUDE_CODE_SESSION_ID'), ('codex', 'CODEX_THREAD_ID'),
              ('antigravity', 'ANTIGRAVITY_CONVERSATION_ID'))
DISPOSITIONS = {'covered', 'context', 'durable', 'backlog', 'dropped'}


def resolve_session(session: str | None) -> tuple[str, str]:
    if session is None:
        session = next((f'{client}:{os.environ[var]}' for client, var in CLIENT_ENV
                        if os.environ.get(var)), '')
    client, sep, identity = session.partition(':')
    if not sep or client not in dict(CLIENT_ENV) or not identity:
        raise ValueError('session must be <claude|codex|antigravity>:<id>')
    return client, identity


def session_turns(client: str, identity: str) -> list[dict[str, str]]:
    """Reuse timeline's human-message rules and recovery's event parser."""
    try:
        if client == 'claude':
            path = transcript(identity, Path.home() / '.claude/projects')
            _, users = claude_candidates(path, identity)
        elif client == 'codex':
            path = locate_rollout(default_codex_home(), None, identity)
            _, users = codex_candidates(path, identity, allow_empty=True)
            seen: set[str] = set()
            humans = []
            for user in users:
                if (user['content'].lstrip().startswith(INJECTED_PREFIXES)
                        or user['dedupe_key'] in seen):
                    continue
                seen.add(user['dedupe_key'])
                humans.append(user)
            users = humans
        else:
            path = (Path.home() / '.gemini/antigravity-cli/brain' / identity
                    / '.system_generated/logs/transcript.jsonl')
            users = []
        by_line = {user['line_number']: user for user in users}
        turns: list[dict[str, str]] = []
        with path.open(encoding='utf-8') as handle:
            for line, event in iter_rollout_events(handle):
                if event is None:
                    continue
                if client == 'antigravity':
                    if event.get('type') == 'USER_INPUT':
                        match = re.search(r'<USER_REQUEST>(.*?)</USER_REQUEST>',
                                          event.get('content', ''), re.S)
                        if match:
                            turns.append({'at': event['created_at'],
                                          'user': match.group(1).strip(), 'reply': ''})
                            continue
                    reply = (event.get('content', '')
                             if event.get('type') == 'PLANNER_RESPONSE' else '')
                else:
                    if line in by_line:
                        turns.append({'at': event['timestamp'],
                                      'user': by_line[line]['content'], 'reply': ''})
                        continue
                    trigger = hook_trigger(client, event)
                    if trigger:
                        # A hook or peer message starts its own reply; without a
                        # boundary its reply would overwrite the human turn's.
                        turns.append({'at': event['timestamp'], 'user': trigger, 'reply': ''})
                        continue
                    reply = assistant_text(client, event)
                if turns and reply.strip():
                    turns[-1]['reply'] = reply
        return turns
    except (OSError, ValueError, SystemExit) as error:
        raise ValueError(f'transcript_unavailable: {error}') from error


def hook_trigger(client: str, event: dict[str, Any]) -> str:
    """Return the text of a non-human Claude prompt that starts a new assistant reply."""
    if (client != 'claude' or event.get('type') != 'user' or event.get('isSidechain')
            or event.get('isCompactSummary')):
        return ''
    content = event.get('message', {}).get('content')
    if isinstance(content, list):
        if any(isinstance(block, dict) and block.get('type') == 'tool_result' for block in content):
            return ''
        content = ''.join(block.get('text', '') for block in content
                          if isinstance(block, dict) and block.get('type') == 'text')
    text = content.strip() if isinstance(content, str) else ''
    return f'[hook] {text}' if text.startswith('<task-notification>') else ''


def assistant_text(client: str, event: dict[str, Any]) -> str:
    if client == 'claude':
        if event.get('type') != 'assistant' or event.get('isSidechain'):
            return ''
        content = event.get('message', {}).get('content', [])
        if isinstance(content, str):
            return content
        texts = [block.get('text', '') for block in content
                 if isinstance(block, dict) and block.get('type') == 'text'
                 and block.get('text', '').strip()]
        return texts[-1] if texts else ''
    payload = event.get('payload', {})
    if (event.get('type') == 'event_msg'
            and payload.get('type') == 'agent_message'):
        return payload.get('message', '')
    if (event.get('type') == 'response_item' and payload.get('type') == 'message'
            and payload.get('role') == 'assistant'):
        return text_from_content(payload.get('content'))
    return ''


def is_save(user: str) -> bool:
    return user.lstrip().startswith(('/save-context', '$save-context', '[$save-context]('))


def recall_candidates(session: str | None = None) -> dict[str, Any]:
    """Return full candidates in memory; list truncates only at the stdout boundary."""
    client, identity = resolve_session(session)
    session = f'{client}:{identity}'
    turns = session_turns(client, identity)[:-1]
    last_save = next((i for i in range(len(turns) - 1, -1, -1)
                      if is_save(turns[i]['user'])), None)
    after_save_at = turns[last_save]['at'] if last_save is not None else None
    window = turns[last_save + 1:] if last_save is not None else turns
    candidates = [
        {'id': hashlib.sha1(f"{session}:{turn['at']}".encode()).hexdigest()[:10],
         **turn, 'reply_chars': len(turn['reply'])}
        for turn in window
        if not is_save(turn['user']) and (len(turn['reply']) >= 300
                       or any(word in turn['reply'] for word in KEYWORDS))
    ]
    omitted = max(0, len(candidates) - 15)
    if omitted:
        candidates = sorted(candidates, key=lambda item: item['reply_chars'], reverse=True)[:15]
    candidates.sort(key=lambda item: item['at'])
    return {'schema': 'save-context-recall.v1', 'session': session,
            'window': {'after_save_at': after_save_at, 'turns': len(window)},
            'omitted': omitted, 'candidates': candidates}


def validate_recall(recall: Any) -> None:
    if recall is None:
        return
    def bounded(value: Any) -> bool:
        return isinstance(value, str) and bool(value.strip()) and len(value) <= 300

    if not isinstance(recall, dict):
        raise ValueError('admission requires a recall object')
    if 'skipped' in recall:
        if set(recall) != {'skipped'} or not bounded(recall['skipped']):
            raise ValueError('recall skipped requires a reason only (1..300 characters)')
        return
    if not bounded(recall.get('session')) or not isinstance(recall.get('items'), list):
        raise ValueError('recall requires session and items, or skipped')
    resolve_session(recall['session'])
    for item in recall['items']:
        if (not isinstance(item, dict) or not bounded(item.get('id'))
                or not isinstance(item.get('disposition'), str)
                or item['disposition'] not in DISPOSITIONS
                or not bounded(item.get('reason'))
                or (item['disposition'] != 'dropped' and not bounded(item.get('ref')))
                or ('ref' in item and not bounded(item['ref']))):
            raise ValueError('invalid recall item: requires id, disposition, reason and ref unless dropped; strings 1..300 characters')


def recall_stage(recall: Any) -> dict[str, Any]:
    if recall is None:
        return {'status': 'skipped', 'reason': 'optional_not_provided', 'count': 0}
    try:
        validate_recall(recall)
        if 'skipped' in recall:
            return {'status': 'skipped', 'reason': recall['skipped'], 'count': 0}
        result = recall_candidates(recall['session'])
    except ValueError as error:
        return {'status': 'failed', 'count': 0,
                'detail': f'{error}; use recall.skipped with a reason if transcript is unavailable'}
    expected = {item['id'] for item in result['candidates']}
    actual = Counter(item['id'] for item in recall['items'])
    missing, extra = sorted(expected - actual.keys()), sorted(actual.keys() - expected)
    duplicates = sorted(key for key, count in actual.items() if count > 1)
    if missing or extra or duplicates:
        return {'status': 'failed', 'count': len(expected), 'missing': missing,
                'extra': extra, 'duplicates': duplicates}
    return {'status': 'succeeded', 'count': len(expected)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('list', help='print recall candidate excerpts as JSON')
    showing = commands.add_parser('show', help='print a candidate in full as plain text')
    showing.add_argument('id')
    for command in (listing, showing):
        command.add_argument('--session', help='<claude|codex|antigravity>:<id>; defaults to current session environment')
    args = parser.parse_args()
    try:
        result = recall_candidates(args.session)
        if args.command == 'list':
            result['candidates'] = [{**item, 'user': item['user'][:200],
                                     'reply': item['reply'][:400]}
                                    for item in result['candidates']]
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            item = next((item for item in result['candidates'] if item['id'] == args.id), None)
            if item is None:
                raise ValueError('candidate id not in current recall window')
            print(f"{item['user']}\n\n{item['reply']}")
        return 0
    except ValueError as error:
        print(json.dumps({'error': str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
