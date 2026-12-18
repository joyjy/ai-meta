"""CLI-level safety regressions using a scripted GitLab transport, never a real write."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from gitlab_pipeline import PipelineReader  # noqa: E402

FAKE_GLAB = '''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
p=Path(os.environ['GITLAB_FIXTURE'])
s=json.loads(p.read_text()); step=s['steps'].pop(0)
args=sys.argv[1:]
for token in step.get('expect',[]):
    assert token in args, (token,args)
call={'args':args}
if '--input' in args:
    call['body']=json.loads(Path(args[args.index('--input')+1]).read_text())
s['calls'].append(call);p.write_text(json.dumps(s))
if step.get('sleep'):time.sleep(step['sleep'])
if step.get('error'):print(step['error'],file=sys.stderr)
if 'response' in step:print(json.dumps(step['response']))
sys.exit(step.get('code',0))
'''
SHA = 'a' * 40
PROJECT = {'id': 7, 'web_url': 'https://gitlab.example/g/p', 'path_with_namespace': 'g/p'}
PIPELINE = {'id': 81, 'project_id': 7, 'sha': SHA, 'status': 'success'}
MR = {'sha': SHA, 'head_pipeline': PIPELINE}


class GitlabWorkflowTest(unittest.TestCase):
    def call(self, cli, args, steps, *, timeout=5):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            glab = root / 'glab'; glab.write_text(FAKE_GLAB); glab.chmod(0o755)
            fixture = root / 'state.json'; fixture.write_text(json.dumps({'steps': steps, 'calls': []}))
            env = {**os.environ, 'PATH': str(root) + os.pathsep + os.environ['PATH'],
                   'GITLAB_FIXTURE': str(fixture), 'AI_META_USAGE_DIR': str(root / 'usage')}
            proc = subprocess.run([str(SCRIPTS / cli), *args], env=env, text=True, capture_output=True, timeout=timeout)
            state = json.loads(fixture.read_text())
            usage = subprocess.run([str(SCRIPTS / cli), 'usage'], env=env, text=True, capture_output=True, timeout=5)
            self.assertEqual(0, usage.returncode, usage.stderr)
            self.assertEqual(1, json.loads(usage.stdout)['total_calls'])
            return proc, state

    def test_suggest_filters_preferred_users_and_counts_path_history(self):
        endpoint = 'projects/g%2Fp/merge_requests'
        paths = [{'new_path': 'src/main.py'}]
        proc, state = self.call('gitlab-mr', [
            'reviewers', 'suggest', '12', '-R', 'g/p', '--prefer', 'author', '--prefer', 'robot',
        ], [
            {'expect': [endpoint + '/12'], 'response': {**MR, 'author': {'username': 'author'}}},
            {'expect': [endpoint + '/12/approval_rules'], 'response': [{'approvals_required': 2}]},
            {'expect': ['user'], 'response': {'username': 'me'}},
            {'expect': ['users?username=robot'],
             'response': [{'id': 1, 'username': 'robot', 'state': 'active', 'bot': True}]},
            {'response': [{'iid': 11, 'merged_at': datetime.now(timezone.utc).isoformat(),
                           'merged_by': {'username': 'twice'}}]},
            {'expect': [endpoint + '/12/diffs?per_page=100'], 'response': paths},
            {'expect': [endpoint + '/11/diffs?per_page=100'], 'response': paths},
            {'expect': [endpoint + '/11/approvals'], 'response': {'approved_by': [
                {'user': {'username': 'once'}}, {'user': {'username': 'twice'}}]}},
            {'expect': ['users?username=twice'],
             'response': [{'id': 2, 'username': 'twice', 'state': 'active'}]},
        ], timeout=15)
        self.assertEqual(0, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result['ready'])
        self.assertEqual(2, result['needed'])
        self.assertEqual([('twice', 'path_history')],
                         [(c['username'], c['level']) for c in result['candidates']])
        self.assertFalse(state['steps'])
        self.assertTrue(all('--method' not in call['args'] for call in state['calls']))

    def test_suggest_stops_for_draft_or_empty_history(self):
        no_ci = {'sha': SHA, 'head_pipeline': None}
        for draft in (True, False):
            steps = [
                {'response': {**(MR if draft else no_ci), 'author': {'username': 'author'}, 'draft': draft}},
                *([] if draft else [{'expect': ['projects/g%2Fp/pipelines?per_page=1'], 'response': []}]),
                {'expect': ['projects/g%2Fp/merge_requests/12/approval_rules'], 'response': []},
                {'expect': ['user'], 'response': {'username': 'me'}},
            ]
            if not draft:
                steps.append({'response': []})
            proc, state = self.call('gitlab-mr', ['reviewers', 'suggest', '12', '-R', 'g/p'], steps)
            self.assertEqual(0, proc.returncode, proc.stderr)
            result = json.loads(proc.stdout)
            self.assertEqual(not draft, result['ready'])
            self.assertEqual([], result['candidates'])
            self.assertFalse(state['steps'])
            if draft:
                self.assertEqual('draft', result['not_ready_reason'])
            else:
                self.assertEqual('no_evidence', result['stop_reason'])

    def test_assignees_add_preserves_author_and_reads_back(self):
        author = {'id': 1, 'username': 'author'}
        me = {'id': 2, 'username': 'me', 'state': 'active'}
        endpoint = 'projects/g%2Fp/merge_requests/12'
        proc, state = self.call('gitlab-mr', ['assignees', 'add', '12', '-R', 'g/p'], [
            {'expect': ['user'], 'response': me},
            {'expect': ['users?username=me'], 'response': [me]},
            {'expect': [endpoint], 'response': {'author': author, 'assignees': [author]}},
            {'expect': ['PUT', endpoint], 'response': {}},
            {'expect': [endpoint], 'response': {'assignees': [author, me]}},
        ])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertFalse(state['steps'])
        self.assertEqual({'assignee_ids': [1, 2]}, state['calls'][3]['body'])
        result = json.loads(proc.stdout)
        self.assertTrue(result['changed'])
        self.assertEqual(['me'], result['added'])
        self.assertEqual(['author', 'me'], result['assignees'])

    def test_branch_scan_cli_paginates_and_keeps_settings_separate(self):
        settings = {'default_branch': 'main', 'merge_method': 'ff', 'only_allow_merge_if_pipeline_succeeds': True,
                    'allow_merge_on_skipped_pipeline': False, 'remove_source_branch_after_merge': True,
                    'only_allow_merge_if_all_discussions_are_resolved': True, 'squash_option': 'default_on'}
        prefix = [{'response': settings}, {'response': {}}, {'response': []},
                  {'response': {'branch_name_regex': '.*'}}, {'response': []}]
        args = ['--repo', 'g/p', '--flow', 'l2', '--scan-branches', '--json']
        proc, state = self.call('gitlab-project-lint', args, prefix + [
            {'expect': ['projects/g%2Fp/repository/branches?per_page=100&page=1'],
             'response': [{'name': 'main'}] + [{'name': f'feat-{i}'} for i in range(99)]},
            {'expect': ['projects/g%2Fp/repository/branches?per_page=100&page=2'],
             'response': [{'name': 'legacy-branch'}]},
        ])
        self.assertEqual(1, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(['legacy-branch'], result['branch_scan']['violations'])
        self.assertEqual(101, result['branch_scan']['count'])
        self.assertTrue(result['branch_scan']['complete'])
        self.assertTrue(result['findings'])
        self.assertFalse(state['steps'])
        proc, _ = self.call('gitlab-project-lint', args, prefix + [{'response': {'message': 'bad'}}])
        self.assertEqual(2, proc.returncode)
        self.assertIn('scan incomplete', proc.stderr)
        self.assertEqual('', proc.stdout)

    def test_sha_wait_uses_pinned_pipeline_and_paginates_jobs(self):
        proc, state = self.call('gitlab-ci', ['wait', '--sha', SHA, '-R', 'g/p', '--interval', '0.001'], [
            {'response': PROJECT},
            {'expect': [f'projects/7/pipelines?sha={SHA}&order_by=id&sort=desc&per_page=1'], 'response': []},
            {'expect': [f'projects/7/pipelines?sha={SHA}&order_by=id&sort=desc&per_page=1'], 'response': [PIPELINE]},
            {'expect': ['projects/7/pipelines/81'], 'response': {**PIPELINE, 'status': 'running'}},
            {'expect': ['projects/7/pipelines/81'], 'response': PIPELINE},
            {'expect': ['--paginate', 'projects/7/pipelines/81/jobs?per_page=100'], 'response': [{'id': 1, 'name': 'test', 'status': 'success'}]},
        ])
        self.assertEqual(0, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertTrue(result['complete']); self.assertEqual(SHA, result['pipeline']['sha'])
        self.assertEqual('test', result['jobs'][0]['name']); self.assertFalse(state['steps'])

    def test_mr_wait_rejects_old_green_pipeline_after_new_push(self):
        proc, state = self.call('gitlab-ci', ['wait', '--mr', 'https://gitlab.example/g/p/-/merge_requests/12'], [
            {'response': PROJECT}, {'response': MR}, {'response': PIPELINE},
            {'response': {**MR, 'sha': 'b' * 40}},
        ])
        self.assertEqual(4, proc.returncode, proc.stderr)
        self.assertEqual('superseded', json.loads(proc.stdout)['outcome'])
        self.assertFalse(json.loads(proc.stdout)['complete'])

    def test_mr_selection_refuses_stale_green_head_pipeline(self):
        proc, state = self.call('gitlab-ci', ['wait', '--mr', '12', '-R', 'g/p'], [
            {'response': PROJECT}, {'response': {**MR, 'sha': 'b' * 40}},
        ])
        self.assertEqual(1, proc.returncode)
        self.assertFalse(json.loads(proc.stdout)['complete'])
        self.assertIn('SHA differs', json.loads(proc.stdout)['error'])
        self.assertFalse(state['steps'])

    def test_wait_deadline_bounds_hung_request(self):
        proc, _ = self.call('gitlab-ci', ['wait', '81', '-R', 'g/p', '--timeout', '0.1'], [
            {'sleep': 2, 'response': PROJECT},
        ])
        self.assertEqual(124, proc.returncode, proc.stderr)
        self.assertEqual('timeout', json.loads(proc.stdout)['outcome'])

    def test_wait_recovers_transient_read_without_changing_pipeline(self):
        proc, state = self.call('gitlab-ci', ['wait', '81', '-R', 'g/p', '--interval', '0.001'], [
            {'response': PROJECT},
            {'expect': ['projects/7/pipelines/81'], 'code': 1, 'error': 'net/http: TLS handshake timeout'},
            {'expect': ['projects/7/pipelines/81'], 'response': PIPELINE},
            {'response': []},
        ])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)['complete'])
        self.assertFalse(state['steps'])

    def test_wait_does_not_retry_permission_errors_or_retry_forever(self):
        for error, attempts in [('HTTP 403 Forbidden', 1), ('HTTP 503 Service Unavailable', 3)]:
            with self.subTest(error=error):
                proc, state = self.call('gitlab-ci', ['wait', '81', '-R', 'g/p', '--interval', '0.001'], [
                    {'response': PROJECT}, *[{'code': 1, 'error': error} for _ in range(attempts)],
                ])
                self.assertEqual(1, proc.returncode, proc.stderr)
                self.assertEqual('error', json.loads(proc.stdout)['outcome'])
                self.assertIn(error, json.loads(proc.stdout)['error'])
                self.assertFalse(state['steps'])

    def test_wait_retry_delay_respects_total_deadline(self):
        failure = subprocess.CompletedProcess([], 1, '', 'TLS handshake timeout')
        reader = PipelineReader(deadline=10, retry_interval=3)
        with (
            mock.patch('gitlab_pipeline.subprocess.run', return_value=failure) as run,
            mock.patch('gitlab_pipeline.time.monotonic', side_effect=[8, 9, 10]),
            mock.patch('gitlab_pipeline.time.sleep') as sleep,
            mock.patch('gitlab_pipeline.sys.stderr'),
        ):
            with self.assertRaises(TimeoutError):
                reader.api('projects/7/pipelines/81')
        sleep.assert_called_once_with(1)
        self.assertEqual(1, run.call_count)

    def test_manual_pipeline_is_not_success(self):
        proc, _ = self.call('gitlab-ci', ['wait', '81', '-R', 'g/p'], [
            {'response': PROJECT}, {'response': {**PIPELINE, 'status': 'manual'}}, {'response': []},
        ])
        self.assertEqual(3, proc.returncode, proc.stderr)
        self.assertFalse(json.loads(proc.stdout)['complete'])

    def test_fail_fast_returns_on_first_blocking_job_failure(self):
        running = {**PIPELINE, 'status': 'running'}
        proc, state = self.call('gitlab-ci', ['wait', '81', '-R', 'g/p', '--fail-fast', '--interval', '0.001'], [
            {'response': PROJECT},
            {'response': running},
            {'expect': ['--paginate'], 'response': [{'id': 1, 'name': 'lint', 'status': 'failed', 'allow_failure': True}]},
            {'response': running},
            {'expect': ['--paginate'], 'response': [{'id': 2, 'name': 'test', 'status': 'failed', 'allow_failure': False}]},
        ])
        self.assertEqual(3, proc.returncode, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual('job_failed', result['outcome']); self.assertFalse(result['complete'])
        self.assertEqual('test', result['jobs'][0]['name']); self.assertFalse(state['steps'])

    def test_inline_comment_finds_file_beyond_first_diff_page(self):
        paths = [{'new_path': f'src/{i}.ts', 'old_path': f'src/{i}.ts'} for i in range(101)]
        proc, state = self.call('gitlab-mr', [
            'comments', 'add', '12', '-R', 'g/p', '--hostname', 'gitlab.example',
            '--inline', '--file', 'src/100.ts', '--line', '71', '--message', 'Review', '--dry-run',
        ], [
            {'response': [{'id': 1, 'base_commit_sha': 'base',
                           'start_commit_sha': 'start', 'head_commit_sha': SHA}]},
            {'expect': ['--paginate', '--output', 'ndjson', '--hostname', 'gitlab.example',
                        'projects/g%2Fp/merge_requests/12/diffs?per_page=100'], 'response': paths},
        ])
        self.assertEqual(0, proc.returncode, proc.stderr)
        position = json.loads(proc.stdout)['payload']['position']
        self.assertEqual(('src/100.ts', 71, SHA),
                         (position['new_path'], position['new_line'], position['head_sha']))
        self.assertFalse(state['steps'])
        self.assertTrue(all('--input' not in call['args'] for call in state['calls']))

    def test_draft_title_and_ordered_replacements_share_one_write(self):
        # Legacy Managed PR Agent tails lack the footer required by --description-file.
        before = {'title': 'Draft: Before', 'draft': True, 'description':
                  'Colleague\r\n\n## Release Candidate\nversion=old\n\n## PR Type\nEnhancement\n\n## Description\n  managed tail\n'}
        after = {'title': 'Draft: After', 'description': before['description'].replace('version=old', 'version=new')}
        proc, state = self.call('gitlab-mr', ['update', '12', '-R', 'g/p', '--hostname', 'gitlab.example',
                                          '--title', 'After', '--replace', 'version=old', 'version=interim',
                                          '--replace', 'version=interim', 'version=new'], [
            {'response': before}, {'response': before},
            {'expect': ['PUT', '--header', 'Content-Type: application/json'], 'response': after},
            {'response': {**after, 'draft': True, 'squash': False}},
        ])
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertEqual(after, state['calls'][2]['body'])
        result = json.loads(proc.stdout)
        self.assertEqual(['description', 'title'], result['verified_fields'])
        self.assertIn('squash is off', result['warnings'][0]); self.assertIn('squash is off', proc.stderr)

    def test_replace_refuses_duplicates_and_concurrent_edits(self):
        for before, later in [({'description': 'old old'}, None),
                              ({'description': 'old\n'}, {'description': 'old\r\n'})]:
            with self.subTest(before=before):
                steps = [{'response': before}]
                if later: steps.append({'response': later})
                proc, state = self.call('gitlab-mr', ['update', '12', '-R', 'g/p', '--replace', 'old', 'new'], steps)
                self.assertEqual(1, proc.returncode)
                self.assertTrue(all('--input' not in c['args'] for c in state['calls']))

    def test_title_readback_checks_that_draft_was_preserved(self):
        before = {'title': '[Draft] Before', 'draft': True}
        after = {'title': 'Draft: After', 'draft': False}
        proc, state = self.call('gitlab-mr', ['update', '12', '-R', 'g/p', '--title', 'After'], [
            {'response': before}, {'response': before},
            {'expect': ['PUT'], 'response': after}, {'response': after},
        ])
        self.assertEqual(1, proc.returncode)
        self.assertIn('draft state changed', proc.stderr)
        self.assertEqual({'title': 'Draft: After'}, state['calls'][2]['body'])

    def test_failed_update_readback_is_ambiguous_without_retry(self):
        before = {'title': 'Before', 'description': 'keep'}
        proc, state = self.call('gitlab-mr', ['update', '12', '-R', 'g/p', '--title', 'After'], [
            {'response': before}, {'response': before}, {'response': {}},
            {'code': 1, 'error': 'HTTP 503'},
        ])
        self.assertEqual(1, proc.returncode)
        self.assertIn('ambiguous', proc.stderr)
        self.assertEqual(1, sum('--input' in c['args'] for c in state['calls']))
        self.assertEqual({'title': 'After'}, state['calls'][2]['body'])


if __name__ == '__main__':
    unittest.main()
