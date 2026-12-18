#!/usr/bin/env python3
"""Main-path session recall and checkpoint write-gate coverage."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from save_context_recall import recall_candidates
from save_context_orchestrator import Commands, orchestrate, parse_admission

SCRIPT = Path(__file__).with_name('save-context-recall')


def write_events(path: Path, events: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n'.join(json.dumps(event) for event in events) + '\n', encoding='utf-8')


def antigravity_events() -> list[dict]:
    return [
        {'type': kind, 'created_at': f'2026-12-11T06:{minute:02d}:00Z',
         'content': f'<USER_REQUEST>\n{text}\n</USER_REQUEST>' if kind == 'USER_INPUT' else text}
        for minute, kind, text in (
            (0, 'USER_INPUT', 'old question'),
            (1, 'PLANNER_RESPONSE', '结论：old answer'),
            (2, 'USER_INPUT', '/save-context'),
            (3, 'PLANNER_RESPONSE', 'saved'),
            (4, 'USER_INPUT', 'short question'),
            (5, 'PLANNER_RESPONSE', 'OK'),
            (6, 'USER_INPUT', 'evaluate synthetic change'),
            (7, 'PLANNER_RESPONSE', 'intermediate draft'),
            (8, 'PLANNER_RESPONSE', '结论：采用增量方案。' + '具体依据。' * 90),
            (9, 'PLANNER_RESPONSE', ''),
            (10, 'USER_INPUT', '/save-context'),
            (11, 'PLANNER_RESPONSE', '结论：current turn must be excluded'),
        )
    ]


class RecallWorkflowTest(unittest.TestCase):
    def test_antigravity_window_and_real_list_show_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '.gemini/antigravity-cli/brain/synthetic/.system_generated/logs/transcript.jsonl'
            write_events(path, antigravity_events())
            env = {**os.environ, 'HOME': tmp}
            with patch.dict(os.environ, {'ANTIGRAVITY_CONVERSATION_ID': 'synthetic'}, clear=True):
                with patch('pathlib.Path.home', return_value=Path(tmp)):
                    full = recall_candidates()
            command = [str(SCRIPT), 'list', '--session', 'antigravity:synthetic']
            result = subprocess.run(command, env=env, capture_output=True, text=True)
            self.assertEqual(0, result.returncode, result.stderr)
            listing = json.loads(result.stdout)
            self.assertEqual({'after_save_at': '2026-12-11T06:02:00Z', 'turns': 2}, listing['window'])
            self.assertEqual(0, listing['omitted'])
            self.assertEqual(1, len(listing['candidates']))
            item = listing['candidates'][0]
            expected_id = hashlib.sha1(b'antigravity:synthetic:2026-12-11T06:06:00Z').hexdigest()[:10]
            self.assertEqual(expected_id, item['id'])
            self.assertEqual(full['candidates'][0]['id'], item['id'])
            self.assertEqual(400, len(item['reply']))
            self.assertGreater(item['reply_chars'], 400)
            show = subprocess.run([str(SCRIPT), 'show', item['id'], '--session', 'antigravity:synthetic'],
                                  env=env, capture_output=True, text=True)
            self.assertEqual(0, show.returncode, show.stderr)
            self.assertEqual(f"{full['candidates'][0]['user']}\n\n{full['candidates'][0]['reply']}\n", show.stdout)
            self.assertEqual([path], [p for p in Path(tmp).rglob('*') if p.is_file()])

    def test_claude_ignores_machine_users_and_uses_last_text_block(self) -> None:
        events = [
            {'type': 'user', 'timestamp': '2026-12-11T06:00:00Z',
             'message': {'role': 'user', 'content': 'question'}},
            {'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'draft'}]}},
            {'type': 'user', 'isMeta': True, 'message': {'role': 'user', 'content': '/save-context'}},
            {'type': 'user', 'message': {'role': 'user', 'content': [{'type': 'tool_result', 'content': 'tool result'}]}},
            {'type': 'assistant', 'message': {'content': [
                {'type': 'text', 'text': 'earlier block'}, {'type': 'tool_use'},
                {'type': 'text', 'text': '结论：final block'}, {'type': 'text', 'text': ''}]}},
            {'type': 'user', 'timestamp': '2026-12-11T06:10:00Z',
             'message': {'role': 'user', 'content': '<command-name>/save-context</command-name>'}},
        ]
        with tempfile.TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)):
            write_events(Path(tmp) / '.claude/projects/project/synthetic.jsonl', events)
            result = recall_candidates('claude:synthetic')
        self.assertEqual(1, result['window']['turns'])
        self.assertEqual('结论：final block', result['candidates'][0]['reply'])

    def test_codex_recovers_user_and_final_agent_response(self) -> None:
        def user(at: str, text: str) -> dict:
            return {'type': 'response_item', 'timestamp': at,
                    'payload': {'type': 'message', 'role': 'user',
                                'content': [{'type': 'input_text', 'text': text}]}}

        events = [
            user('2026-12-11T06:00:00Z', 'question'),
            user('2026-12-11T06:00:01Z', '# AGENTS.md instructions for /synthetic'),
            {'type': 'response_item', 'payload': {'type': 'message', 'role': 'assistant',
             'content': [{'type': 'output_text', 'text': 'draft'}]}},
            {'type': 'event_msg', 'payload': {'type': 'agent_message', 'message': '结论：final answer'}},
            user('2026-12-11T06:10:00Z', '[$save-context](skill://save-context)'),
        ]
        with tempfile.TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)):
            write_events(Path(tmp) / '.codex/sessions/rollout-synthetic.jsonl', events)
            result = recall_candidates('codex:synthetic')
        self.assertEqual(1, result['window']['turns'])
        self.assertEqual('结论：final answer', result['candidates'][0]['reply'])

    def test_orchestrator_recomputes_recall_before_any_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch('pathlib.Path.home', return_value=Path(tmp)):
            path = Path(tmp) / '.gemini/antigravity-cli/brain/synthetic/.system_generated/logs/transcript.jsonl'
            write_events(path, antigravity_events())
            candidate = recall_candidates('antigravity:synthetic')['candidates'][0]
            settled = {'id': candidate['id'], 'disposition': 'context',
                       'ref': 'Key Decisions', 'reason': 'synthetic conclusion'}
            base = {'schema': 'save-context.admission.v1', 'decision': 'checkpoint_ready',
                    'checked': ['task settled'], 'actionable': []}
            args = argparse.Namespace(pause_override=False, audit_thread_id=None, audit_rollout=None)
            for items, expected_status in (([], 'failed'), ([settled], 'succeeded'),
                                            ([settled, settled], 'failed'),
                                            ([settled, {**settled, 'id': 'extra'}], 'failed')):
                with self.subTest(items=items):
                    calls = []

                    def runner(command, input_text):
                        calls.append(command)
                        return subprocess.CompletedProcess(command, 0, 'wrote /synthetic\n', '')

                    admission = parse_admission(json.dumps({**base, 'recall': {
                        'session': 'antigravity:synthetic', 'items': items}}))
                    code, receipt = orchestrate(args, ['synthetic'], None, admission,
                                                Commands(context=('context',)), runner)
                    self.assertEqual(expected_status, receipt['stages']['recall']['status'])
                    if expected_status == 'failed':
                        self.assertNotEqual(0, code)
                        self.assertEqual([], calls)
                        self.assertEqual('skipped', receipt['stages']['context']['status'])
                        if not items:
                            self.assertEqual([candidate['id']], receipt['stages']['recall']['missing'])
                    else:
                        self.assertEqual(0, code)
                        self.assertEqual(2, len(calls))
                        self.assertEqual(1, receipt['stages']['recall']['count'])
            with self.assertRaisesRegex(ValueError, 'recall'):
                parse_admission(json.dumps(base))


if __name__ == '__main__':
    unittest.main()
