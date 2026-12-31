import json
from pathlib import Path
import tempfile
import unittest

import agent_state


class ReconcileClientHooksTest(unittest.TestCase):
    def test_in_place_replacement_preserves_third_party_indices_and_fields(self):
        codex_inbox = {'type': 'command', 'command': 'node /path/to/codex-inbox.cjs', 'timeout': 5}
        route_ctx = {'type': 'command', 'command': 'node /path/to/route-context.js', 'timeout': 5}
        hooks = {
            'UserPromptSubmit': [
                {'hooks': [route_ctx]},
                {'hooks': [{'type': 'command', 'command': 'exec /old/agent-pulse/agent-state hook codex', 'timeout': 5}]},
                {'hooks': [codex_inbox]},
            ],
            'Stop': [
                {'hooks': [dict(codex_inbox)]},
                {'hooks': [{'type': 'command', 'command': 'exec /old/agent-pulse/agent-state hook codex', 'timeout': 5}]},
            ],
        }
        new_cmd = 'exec /new/ai-meta/agent-state/bin/agent-state hook codex'
        changed, removed = agent_state.reconcile_client_hooks(
            hooks, 'codex', new_cmd, 'agent-state: sync session state'
        )
        self.assertIn('UserPromptSubmit', changed)
        self.assertIn('Stop', changed)
        self.assertEqual(removed, [])

        # Index 0 (route_ctx) and index 2 (codex_inbox) must remain untouched at their exact indices
        ups = hooks['UserPromptSubmit']
        self.assertEqual(len(ups), 3)
        self.assertEqual(ups[0]['hooks'][0], route_ctx)
        self.assertEqual(ups[1]['hooks'][0]['command'], new_cmd)
        self.assertEqual(ups[1]['hooks'][0]['statusMessage'], 'agent-state: sync session state')
        self.assertEqual(ups[2]['hooks'][0], codex_inbox)
        self.assertNotIn('statusMessage', ups[2]['hooks'][0])

        # Stop index 0 (codex_inbox) untouched, index 1 updated in-place
        stop = hooks['Stop']
        self.assertEqual(stop[0]['hooks'][0], codex_inbox)
        self.assertEqual(stop[1]['hooks'][0]['command'], new_cmd)

    def test_idempotent_when_already_matching(self):
        cmd = 'exec /new/bin/agent-state hook codex'
        msg = 'agent-state: sync session state'
        hooks = {
            ev: [{'hooks': [{'type': 'command', 'command': cmd, 'timeout': 5, 'statusMessage': msg}]}]
            for ev in agent_state.CODEX_EVENTS
        }
        changed, removed = agent_state.reconcile_client_hooks(hooks, 'codex', cmd, msg)
        self.assertEqual(changed, [])
        self.assertEqual(removed, [])


class CodexHooksDriftTest(unittest.TestCase):
    def test_detects_stale_and_untrusted_slots(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hooks_file = root / 'hooks.json'
            config_file = root / 'config.toml'
            hooks_file.write_text(json.dumps({
                'hooks': {
                    'UserPromptSubmit': [
                        {'hooks': [{'type': 'command', 'command': 'cmd-0'}]},
                        {'hooks': [{'type': 'command', 'command': 'cmd-1'}]},
                    ],
                    'Stop': [
                        {'hooks': [{'type': 'command', 'command': 'stop-0'}]},
                    ],
                }
            }), encoding='utf-8')
            config_file.write_text(
                '[hooks.state]\n'
                f'"{hooks_file}:user_prompt_submit:0:0" = {{ trusted = true }}\n'
                f'"{hooks_file}:stop:0:0" = {{ trusted = true }}\n'
                f'"{hooks_file}:stop:2:0" = {{ trusted = true }}\n',
                encoding='utf-8',
            )
            res = agent_state.check_codex_hooks_drift(hooks_file, config_file)
            self.assertEqual(res['status'], 'drift')
            self.assertEqual(res['stale_state_keys'], [f'{hooks_file}:stop:2:0'])
            self.assertEqual(len(res['untrusted_slots']), 1)
            self.assertEqual(res['untrusted_slots'][0]['slot'], f'{hooks_file}:user_prompt_submit:1:0')

    def test_ok_when_slots_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            hooks_file = root / 'hooks.json'
            config_file = root / 'config.toml'
            hooks_file.write_text(json.dumps({
                'hooks': {
                    'Stop': [{'hooks': [{'type': 'command', 'command': 'stop-0'}]}],
                }
            }), encoding='utf-8')
            config_file.write_text(
                '[hooks.state]\n'
                f'"{hooks_file}:stop:0:0" = {{ trusted = true }}\n',
                encoding='utf-8',
            )
            res = agent_state.check_codex_hooks_drift(hooks_file, config_file)
            self.assertEqual(res['status'], 'ok')
            self.assertEqual(res['stale_state_keys'], [])
            self.assertEqual(res['untrusted_slots'], [])


if __name__ == '__main__':
    unittest.main()
