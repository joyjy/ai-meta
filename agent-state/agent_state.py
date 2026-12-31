"""agent-state install, doctor, watch and usage; hook, daemon and snapshot are implemented in main.go.

Hooks ownership boundary:
- When updating ~/.codex/hooks.json or ~/.claude/settings.json, only mutate handlers matching owned(handler, client).
- Never modify any field (including statusMessage) of unrelated third-party hooks.
- Replace owned handlers in-place to preserve array indices used by Codex Desktop [hooks.state] trust hashes.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tempfile
import time
import tomllib

import cli_usage

SCHEMA = 'agent-pulse.agent.v1'
NOTIFICATION = 'com.agent-pulse.state.v1'
ROOT = Path(__file__).resolve().parent
COMMANDS = ['hook-claude', 'hook-codex', 'hook-antigravity', 'daemon', 'snapshot', 'watch', 'install', 'doctor', 'usage']
CLAUDE_EVENTS = {'UserPromptSubmit', 'PermissionRequest', 'PostToolUse', 'Stop', 'Notification'}
CODEX_EVENTS = {'SessionStart', 'UserPromptSubmit', 'PermissionRequest', 'PostToolUse', 'Stop'}
ANTIGRAVITY_EVENTS = {'SessionStart', 'SessionEnd', 'PreInvocation', 'PostToolUse', 'Stop', 'Notification'}
ANTIGRAVITY_GROUPED = {'PostToolUse'}
EVENTS = {'claude': CLAUDE_EVENTS, 'codex': CODEX_EVENTS, 'antigravity': ANTIGRAVITY_EVENTS}
CODEX_TRUST_NOTICE = '已更新 ~/.codex/hooks.json，请在 Codex Desktop 中重新信任变更的 hook，否则 daemon 会静默跳过未信任条目。'


def state_root():
    default = Path.home() / 'Library/Application Support/agent-pulse/agent-state'
    return Path(os.environ.get('AGENT_PULSE_STATE_DIR', default))


def atomic_json(path, value):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
        temporary = stream.name
    os.replace(temporary, path)


def notification_name():
    return os.environ.get('AGENT_PULSE_NOTIFICATION', NOTIFICATION)


def entrypoint():
    """Stable command path created by ai-meta install.sh."""
    return Path.home() / '.local/bin/agent-state'


def hook_binary():
    """Compiled hook/daemon/snapshot binary built by ./build; hooks and the entry file call it directly."""
    return ROOT / 'bin' / 'agent-state'


def owned(handler, client):
    """Our handler under any install path (including legacy agent-pulse path or absorbed claude-notify)."""
    cmd = str(handler.get('command', ''))
    if re.search(r'(^|[/ ])agent-state hook ' + client + r'$', cmd) is not None:
        return True
    if client == 'claude' and cmd.rstrip().endswith('/.ai/scripts/claude-notify'):
        return True
    return False


def _snake_event(event):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', str(event)).lower()


def reconcile_client_hooks(hooks, client, command, status_msg):
    """Reconcile only owned handlers in-place; never alter unrelated handlers or shift their indices."""
    desired_handler = {'type': 'command', 'command': command, 'timeout': 5, 'statusMessage': status_msg}
    changed, removed = [], []

    for event in list(hooks.keys()):
        entries = hooks.get(event)
        if not isinstance(entries, list):
            continue
        in_scope = event in EVENTS[client]
        found_primary = False
        event_replaced = False
        event_removed = False
        new_entries = []

        for entry in entries:
            handlers = entry.get('hooks', [])
            if not isinstance(handlers, list):
                new_entries.append(entry)
                continue
            new_handlers = []
            entry_mutated = False
            for handler in handlers:
                if not owned(handler, client):
                    new_handlers.append(handler)
                    continue
                if in_scope and not found_primary:
                    found_primary = True
                    if handler != desired_handler:
                        new_handlers.append(dict(desired_handler))
                        entry_mutated = True
                        event_replaced = True
                    else:
                        new_handlers.append(handler)
                else:
                    entry_mutated = True
                    event_removed = True
            if entry_mutated:
                if new_handlers or not handlers:
                    new_entries.append(dict(entry, hooks=new_handlers))
            else:
                new_entries.append(entry)

        if event_replaced or event_removed:
            if new_entries:
                hooks[event] = new_entries
            else:
                del hooks[event]
            if event_replaced:
                changed.append(event)
            if event_removed:
                removed.append(event)

    for event in sorted(EVENTS[client]):
        entries = hooks.setdefault(event, [])
        if any(owned(handler, client) for entry in entries for handler in entry.get('hooks', [])):
            continue
        entries.append({'hooks': [dict(desired_handler)]})
        if event not in changed:
            changed.append(event)

    return changed, removed


def check_codex_hooks_drift(hooks_path=None, config_path=None):
    """Detect index/slot drift between ~/.codex/hooks.json and ~/.codex/config.toml [hooks.state]."""
    hooks_file = Path(hooks_path) if hooks_path else (Path.home() / '.codex/hooks.json')
    config_file = Path(config_path) if config_path else (Path.home() / '.codex/config.toml')

    if not hooks_file.exists():
        return {'status': 'ok', 'hooks_path': str(hooks_file), 'config_path': str(config_file),
                'stale_state_keys': [], 'untrusted_slots': [], 'note': 'hooks.json 不存在'}

    hooks_data = json.loads(hooks_file.read_text(encoding='utf-8'))
    hooks_map = hooks_data.get('hooks') if isinstance(hooks_data.get('hooks'), dict) else {}

    expected_slots = {}
    prefix = str(hooks_file) + ':'
    for event, entries in hooks_map.items():
        if not isinstance(entries, list):
            continue
        ev_key = _snake_event(event)
        for outer_idx, entry in enumerate(entries):
            handlers = entry.get('hooks', []) if isinstance(entry, dict) else []
            for inner_idx, handler in enumerate(handlers):
                slot_key = f'{prefix}{ev_key}:{outer_idx}:{inner_idx}'
                expected_slots[slot_key] = str(handler.get('command', '')) if isinstance(handler, dict) else ''

    state_keys = set()
    if config_file.exists():
        cfg = tomllib.loads(config_file.read_text(encoding='utf-8'))
        raw_state = (cfg.get('hooks') or {}).get('state') or {}
        if isinstance(raw_state, dict):
            state_keys = {k for k in raw_state.keys() if k.startswith(prefix)}

    stale_state_keys = sorted(k for k in state_keys if k not in expected_slots)
    untrusted_slots = [
        {'slot': k, 'command': expected_slots[k]}
        for k in sorted(expected_slots.keys())
        if k not in state_keys
    ]
    status = 'drift' if (stale_state_keys or untrusted_slots) else 'ok'
    result = {
        'status': status,
        'hooks_path': str(hooks_file),
        'config_path': str(config_file),
        'expected_count': len(expected_slots),
        'trusted_count': len(state_keys),
        'stale_state_keys': stale_state_keys,
        'untrusted_slots': untrusted_slots,
    }
    if status == 'drift':
        result['notice'] = '检测到 ~/.codex/hooks.json 与 ~/.codex/config.toml [hooks.state] 存在槽位漂移，请在 Codex Desktop 重新信任对应 hook，并核对 daemon 线程是否正常响应。'
    return result


def install(write=False):
    """Keep exactly our current command on our events in-place; leave unrelated handlers intact."""
    if entrypoint().resolve() != (ROOT / 'agent-state').resolve():
        raise RuntimeError(f'{entrypoint()} 未指向本仓库；先运行 ai-meta 根目录的 install.sh')
    if not os.access(hook_binary(), os.X_OK):
        raise RuntimeError(f'{hook_binary()} 不存在；先运行 {ROOT / "build"}')
    plans = []
    for client, relative in [('claude', '.claude/settings.json'), ('codex', '.codex/hooks.json')]:
        path = Path.home() / relative
        before = path.read_bytes() if path.exists() else b'{}'
        data = json.loads(before)
        hooks = data.setdefault('hooks', {})
        command = 'exec ' + shlex.join([str(hook_binary()), 'hook', client])
        status_msg = 'agent-state: sync session state'
        changed, removed = reconcile_client_hooks(hooks, client, command, status_msg)
        plans.append((path, before, data, changed, removed, client))
    agy_path = Path.home() / '.gemini/config/hooks.json'
    agy_before = agy_path.read_bytes() if agy_path.exists() else b'{}'
    agy_data = json.loads(agy_before)
    agy_command = 'exec ' + shlex.join([str(hook_binary()), 'hook', 'antigravity'])
    desired = {
        event: ([{'matcher': '*', 'hooks': [{'type': 'command', 'command': agy_command, 'timeout': 5}]}]
                if event in ANTIGRAVITY_GROUPED
                else [{'type': 'command', 'command': agy_command, 'timeout': 5}])
        for event in sorted(ANTIGRAVITY_EVENTS)
    }
    current = agy_data.get('agent-state') if isinstance(agy_data.get('agent-state'), dict) else {}
    agy_removed = [event for event, val in current.items() if event not in desired or val != desired[event]]
    agy_changed = [event for event, val in desired.items() if current.get(event) != val]
    if agy_changed or agy_removed:
        agy_data['agent-state'] = desired
    plans.append((agy_path, agy_before, agy_data, agy_changed, agy_removed, 'antigravity'))
    output = []
    for path, before, data, changed, removed, client in plans:
        row = {'path': str(path), 'add_events': changed, 'remove_events': removed, 'written': False}
        if (changed or removed) and write:
            tag = client if client == 'antigravity' else path.parent.name
            backup = state_root() / 'backups' / (datetime.now().strftime('%Y%m%dT%H%M%S%f') + '-' + tag + '.json')
            backup.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with backup.open('xb') as stream:
                os.chmod(backup, 0o600)
                stream.write(before)
            if (path.read_bytes() if path.exists() else b'{}') != before:
                raise RuntimeError('配置在预览后变化，停止写入：' + str(path))
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_json(path, data)
            if json.loads(path.read_text()) != data:
                raise RuntimeError('配置回读不符：' + str(path))
            row.update(written=True, backup=str(backup))
            if client == 'codex':
                row['codex_trust_notice'] = CODEX_TRUST_NOTICE
                print('agent-state: ' + CODEX_TRUST_NOTICE, file=sys.stderr)
        output.append(row)
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description='Claude/Codex/Antigravity 本机状态广播与旁路事件分发。')
    commands = parser.add_subparsers(dest='command', required=True)
    watcher = commands.add_parser('watch', help='订阅 macOS 广播，Ctrl-C 结束；不重放历史')
    watcher.add_argument('--seconds', type=int, default=0, help='观察秒数；默认直到 Ctrl-C')
    commands.add_parser('install', help='预览三个客户端的 hook 增量；--write 写入并备份').add_argument('--write', action='store_true')
    commands.add_parser('doctor', help='核对 ~/.codex/hooks.json 与 ~/.codex/config.toml [hooks.state] 槽位漂移')
    commands.add_parser('usage', help='本机调用统计')
    args = parser.parse_args(argv)
    started, code = time.monotonic(), 0
    try:
        if args.command == 'watch':
            if args.seconds < 0:
                raise ValueError('--seconds 必须不小于 0')
            code = subprocess.call(['/usr/bin/osascript', '-l', 'JavaScript', str(ROOT / 'agent_state_transport.js'), 'watch', str(args.seconds), notification_name()])
        elif args.command == 'doctor':
            result = check_codex_hooks_drift()
            print(json.dumps({'schema': SCHEMA, 'command': 'doctor', 'result': result}, ensure_ascii=False, indent=2))
            if result.get('status') != 'ok':
                code = 2
        else:
            result = install(args.write) if args.command == 'install' else cli_usage.summarize('agent-state', COMMANDS)
            print(json.dumps({'schema': SCHEMA, 'command': args.command, 'result': result}, ensure_ascii=False, indent=2))
    except KeyboardInterrupt:
        code = 130
    except (OSError, ValueError, RuntimeError) as error:
        print('agent-state: ' + str(error), file=sys.stderr)
        code = 3
    finally:
        cli_usage.record('agent-state', args.command, started, code)
    return code
