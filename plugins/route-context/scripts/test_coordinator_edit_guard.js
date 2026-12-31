#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const {
  evaluateToolUse,
  formatDenyOutput,
  isExplicitDirectEditPrompt,
  liveSessionRecordPath,
} = require('../hooks/coordinator-edit-guard.js');

const HOOK_SCRIPT = path.resolve(__dirname, '../hooks/coordinator-edit-guard.js');
const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'test-coordinator-edit-guard-'));

try {
  const fakeHome = path.join(tmpRoot, 'home');
  const runtimeDir = path.join(fakeHome, '.rollerskate');
  const projectsMe = path.join(fakeHome, 'Documents', 'me', 'Projects');
  const projectsWork = path.join(fakeHome, 'Documents', 'projects');
  const contextsDir = path.join(fakeHome, '.ai', 'contexts');
  fs.mkdirSync(path.join(runtimeDir, 'live-sessions'), { recursive: true });
  fs.mkdirSync(path.join(projectsMe, 'ai-meta'), { recursive: true });
  fs.mkdirSync(path.join(projectsWork, 'tandem'), { recursive: true });
  fs.mkdirSync(contextsDir, { recursive: true });

  // Seed RS live-sessions records
  function writeLiveSession(client, sessionId, context) {
    const file = liveSessionRecordPath(runtimeDir, client, sessionId);
    fs.writeFileSync(
      file,
      JSON.stringify({
        schemaVersion: 'LiveSessionRecord@1',
        client,
        sessionId,
        context,
        observedAt: '2026-12-22T00:00:00.000Z',
        updatedAt: '2026-12-22T00:00:00.000Z',
      })
    );
  }

  writeLiveSession('antigravity', 'coord-agy-1', 'amt:collab');
  writeLiveSession('claude', 'coord-claude-1', 'gtd:next');
  writeLiveSession('codex', 'coord-codex-1', 'amt:collab');
  writeLiveSession('antigravity', 'worker-agy-1', 'rs');
  writeLiveSession('antigravity', 'exec-antigravity-bound', 'td');

  const baseOpts = { homeDir: fakeHome, runtimeDir, env: {} };

  // 1. Coordinator Antigravity edit_file in Projects/* is blocked
  const agyBlocked = evaluateToolUse(
    {
      hookEventName: 'PreToolUse',
      conversationId: 'coord-agy-1',
      cwd: fakeHome,
      lastUserInput: '帮我修一下 ai-meta 里的一个小 bug',
      toolCall: {
        name: 'edit_file',
        args: { Path: path.join(projectsMe, 'ai-meta', 'scripts', 'foo.py') },
      },
    },
    { ...baseOpts, client: 'antigravity' }
  );
  assert.ok(agyBlocked && agyBlocked.includes('amt:collab'));

  // 2. Whitelist: ~/.ai/contexts/* and /tmp/* are allowed for Coordinator
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'coord-agy-1',
        cwd: fakeHome,
        toolCall: {
          name: 'edit_file',
          args: { Path: path.join(contextsDir, 'amt.md') },
        },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'coord-agy-1',
        cwd: projectsMe,
        toolCall: {
          name: 'write_file',
          args: { Path: '/tmp/coordinator-draft.md' },
        },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );

  // 3. Symlink under ~/.ai pointing into Projects/* is caught via realpath
  const realInstr = path.join(projectsMe, 'ai-meta', 'instructions.md');
  fs.writeFileSync(realInstr, '# test\n');
  const symlinkInstr = path.join(fakeHome, '.ai', 'instructions.md');
  fs.symlinkSync(realInstr, symlinkInstr);
  const symBlocked = evaluateToolUse(
    {
      hookEventName: 'PreToolUse',
      conversationId: 'coord-agy-1',
      cwd: fakeHome,
      toolCall: { name: 'edit_file', args: { Path: symlinkInstr } },
    },
    { ...baseOpts, client: 'antigravity' }
  );
  assert.ok(symBlocked && symBlocked.includes('coordinator-edit-guard'));

  // 3b. Symlink (existing or dangling) inside a whitelisted root pointing to a protected repo must NOT bypass guard
  const whitelistSymlinkRepo = path.join(contextsDir, 'repo-link');
  fs.symlinkSync(path.join(projectsMe, 'ai-meta'), whitelistSymlinkRepo);
  const whitelistSymlinkBlocked = evaluateToolUse(
    {
      hookEventName: 'PreToolUse',
      conversationId: 'coord-agy-1',
      cwd: fakeHome,
      toolCall: { name: 'edit_file', args: { Path: path.join(whitelistSymlinkRepo, 'scripts', 'foo.py') } },
    },
    { ...baseOpts, client: 'antigravity' }
  );
  assert.ok(whitelistSymlinkBlocked && whitelistSymlinkBlocked.includes('coordinator-edit-guard'));

  const danglingSymlinkFile = path.join(contextsDir, 'dangling-new.py');
  fs.symlinkSync(path.join(projectsMe, 'ai-meta', 'scripts', 'brand-new.py'), danglingSymlinkFile);
  const danglingSymlinkBlocked = evaluateToolUse(
    {
      hookEventName: 'PreToolUse',
      conversationId: 'coord-agy-1',
      cwd: fakeHome,
      toolCall: { name: 'write_file', args: { Path: danglingSymlinkFile } },
    },
    { ...baseOpts, client: 'antigravity' }
  );
  assert.ok(danglingSymlinkBlocked && danglingSymlinkBlocked.includes('coordinator-edit-guard'));

  // 4. Non-coordinator project session and execution sessions (e.g. @antigravity outside amt:collab/gtd:next) are allowed
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'worker-agy-1',
        cwd: projectsMe,
        toolCall: { name: 'edit_file', args: { Path: realInstr } },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'exec-antigravity-bound',
        cwd: projectsMe,
        toolCall: { name: 'edit_file', args: { Path: realInstr } },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'exec-antigravity-no-context',
        cwd: projectsMe,
        toolCall: { name: 'edit_file', args: { Path: realInstr } },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );

  // 5. Claude Code Coordinator Write/Edit blocked, subagent (agent_id) allowed
  const claudeBlocked = evaluateToolUse(
    {
      hook_event_name: 'PreToolUse',
      session_id: 'coord-claude-1',
      cwd: projectsWork,
      tool_name: 'Edit',
      tool_input: { file_path: path.join(projectsWork, 'tandem', 'triage.py') },
    },
    { ...baseOpts, client: 'claude' }
  );
  assert.ok(claudeBlocked && claudeBlocked.includes('gtd:next'));
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-claude-1',
        agent_id: 'subagent-42',
        cwd: projectsWork,
        tool_name: 'Edit',
        tool_input: { file_path: path.join(projectsWork, 'tandem', 'triage.py') },
      },
      { ...baseOpts, client: 'claude' }
    ),
    null
  );

  // 6. Codex session with coordinator context (amt:collab): Bash write & apply_patch blocked, read-only allowed
  const codexBashBlocked = evaluateToolUse(
    {
      hook_event_name: 'PreToolUse',
      session_id: 'coord-codex-1',
      cwd: path.join(projectsMe, 'ai-meta'),
      tool_name: 'Bash',
      tool_input: { command: 'echo hi >> scripts/foo.py' },
    },
    { ...baseOpts, client: 'codex' }
  );
  assert.ok(codexBashBlocked && codexBashBlocked.includes('amt:collab'));

  const codexPatchBlocked = evaluateToolUse(
    {
      hook_event_name: 'PreToolUse',
      session_id: 'coord-codex-1',
      cwd: path.join(projectsMe, 'ai-meta'),
      tool_name: 'apply_patch',
      tool_input: { input: '*** Begin Patch\n*** Update File: scripts/foo.py\n@@\n-a\n+b\n*** End Patch' },
    },
    { ...baseOpts, client: 'codex' }
  );
  assert.ok(codexPatchBlocked && codexPatchBlocked.includes('amt:collab'));

  // COORDINATOR_GUARD_ROUTES env extension works
  const customRouteBlocked = evaluateToolUse(
    {
      hookEventName: 'PreToolUse',
      conversationId: 'exec-antigravity-bound',
      cwd: projectsMe,
      toolCall: { name: 'edit_file', args: { Path: realInstr } },
    },
    { ...baseOpts, env: { COORDINATOR_GUARD_ROUTES: 'amt:collab,gtd:next,td' }, client: 'antigravity' }
  );
  assert.ok(customRouteBlocked && customRouteBlocked.includes('td'));

  // Read-only git/rg/cat commands and /tmp redirects are allowed
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'git status && rg foo scripts/ > /tmp/out.txt 2>&1' },
      },
      { ...baseOpts, client: 'codex' }
    ),
    null
  );

  // 6b. Shell parser edge cases: compact redirection, cd tracking, git subcommand position
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'echo hi>scripts/foo.py' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'echo hi>>scripts/foo.py' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'echo "hi > scripts/foo.py" 2>&1' },
      },
      { ...baseOpts, client: 'codex' }
    ),
    null
  );
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'git log --grep=merge' },
      },
      { ...baseOpts, client: 'codex' }
    ),
    null
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'git -c user.name=bot commit -m "x"' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  for (const destructiveGit of ['git checkout .', 'git clean -fd', 'git clean -fd -eenv', 'git pull', 'git rm scripts/foo.py', 'git mv a.py b.py', 'git stash drop']) {
    assert.ok(
      evaluateToolUse(
        {
          hook_event_name: 'PreToolUse',
          session_id: 'coord-codex-1',
          cwd: path.join(projectsMe, 'ai-meta'),
          tool_name: 'Bash',
          tool_input: { command: destructiveGit },
        },
        { ...baseOpts, client: 'codex' }
      ),
      `expected blocked: ${destructiveGit}`
    );
  }
  for (const readOnlyGit of ['git clean -nd', 'git stash list']) {
    assert.equal(
      evaluateToolUse(
        {
          hook_event_name: 'PreToolUse',
          session_id: 'coord-codex-1',
          cwd: path.join(projectsMe, 'ai-meta'),
          tool_name: 'Bash',
          tool_input: { command: readOnlyGit },
        },
        { ...baseOpts, client: 'codex' }
      ),
      null,
      `expected allowed: ${readOnlyGit}`
    );
  }
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'cd /tmp && touch example' },
      },
      { ...baseOpts, client: 'codex' }
    ),
    null
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: '/tmp',
        tool_name: 'Bash',
        tool_input: { command: `cd ${path.join(projectsMe, 'ai-meta')} && touch a.js` },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: '(cd /tmp && echo ok) && touch foo.py' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: '(cd /tmp && echo ok)>scripts/foo.py' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'cd /tmp | touch scripts/foo.py' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );
  assert.ok(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'cp /tmp/src scripts/foo.py > /tmp/cp.log' },
      },
      { ...baseOpts, client: 'codex' }
    )
  );

  // 7. Explicit user override ("你直接改") vs prohibitions & meta-discussion of the rule
  assert.equal(isExplicitDirectEditPrompt('改动很小，你直接改吧'), true);
  assert.equal(isExplicitDirectEditPrompt('不用派 subagent 直接改吧'), true);
  assert.equal(isExplicitDirectEditPrompt('别派人，直接改吧'), true);
  assert.equal(isExplicitDirectEditPrompt('补一条红线：除非用户明确说“你直接改”'), false);
  assert.equal(isExplicitDirectEditPrompt('不允许直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('不准直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('不得直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('不可直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('请勿直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('别直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('不要直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('不能直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('不能让你直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('不要擅自直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('不要 直接改代码'), false);
  assert.equal(isExplicitDirectEditPrompt('我不同意你直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('不希望你直接改'), false);
  assert.equal(isExplicitDirectEditPrompt('直接改代码是不行的'), false);
  assert.equal(isExplicitDirectEditPrompt('不要再问了，你直接改吧'), true);
  assert.ok(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'coord-agy-1',
        cwd: projectsMe,
        lastUserInput: '不允许直接改代码',
        toolCall: { name: 'edit_file', args: { Path: realInstr } },
      },
      { ...baseOpts, client: 'antigravity' }
    )
  );
  assert.equal(
    evaluateToolUse(
      {
        hookEventName: 'PreToolUse',
        conversationId: 'coord-agy-1',
        cwd: projectsMe,
        lastUserInput: '这个就两行，你直接改吧',
        toolCall: { name: 'edit_file', args: { Path: realInstr } },
      },
      { ...baseOpts, client: 'antigravity' }
    ),
    null
  );

  // Explicit command-level override ALLOW_COORDINATOR_EDIT=1
  assert.equal(
    evaluateToolUse(
      {
        hook_event_name: 'PreToolUse',
        session_id: 'coord-codex-1',
        cwd: path.join(projectsMe, 'ai-meta'),
        tool_name: 'Bash',
        tool_input: { command: 'ALLOW_COORDINATOR_EDIT=1 git commit -m "hotfix"' },
      },
      { ...baseOpts, client: 'codex' }
    ),
    null
  );

  // 8. Output contract smoke test via real CLI stdin/stdout (Antigravity + Codex)
  const agyPayload = JSON.stringify({
    hookEventName: 'PreToolUse',
    conversationId: 'coord-agy-1',
    cwd: fakeHome,
    toolCall: { name: 'edit_file', args: { Path: realInstr } },
  });
  const agyStdout = execFileSync(process.execPath, [HOOK_SCRIPT, '--client', 'antigravity'], {
    input: agyPayload,
    encoding: 'utf8',
    env: { ...process.env, HOME: fakeHome, ROLLERSKATE_RUNTIME_DIR: runtimeDir },
  });
  const agyJson = JSON.parse(agyStdout);
  assert.equal(agyJson.decision, 'deny');
  assert.ok(agyJson.reason.includes('amt:collab'));

  const codexPayload = JSON.stringify({
    hook_event_name: 'PreToolUse',
    session_id: 'coord-codex-1',
    cwd: path.join(projectsMe, 'ai-meta'),
    tool_name: 'Bash',
    tool_input: { command: `sed -i '' 's/a/b/' ${realInstr}` },
  });
  const codexStdout = execFileSync(process.execPath, [HOOK_SCRIPT, '--client', 'codex'], {
    input: codexPayload,
    encoding: 'utf8',
    env: { ...process.env, HOME: fakeHome, ROLLERSKATE_RUNTIME_DIR: runtimeDir },
  });
  const codexJson = JSON.parse(codexStdout);
  assert.equal(codexJson.hookSpecificOutput.hookEventName, 'PreToolUse');
  assert.equal(codexJson.hookSpecificOutput.permissionDecision, 'deny');
  assert.ok(codexJson.hookSpecificOutput.permissionDecisionReason.includes('amt:collab'));

  // 8b. Non-object / null JSON input fails safely without throwing
  assert.equal(evaluateToolUse(null, baseOpts), null);
  assert.equal(evaluateToolUse(undefined, baseOpts), null);
  assert.equal(evaluateToolUse([], baseOpts), null);
  const nullStdout = execFileSync(process.execPath, [HOOK_SCRIPT, '--client', 'codex'], {
    input: 'null\n',
    encoding: 'utf8',
    env: { ...process.env, HOME: fakeHome, ROLLERSKATE_RUNTIME_DIR: runtimeDir },
  });
  assert.equal(nullStdout, '');

  // Verify formatDenyOutput matches both schemas directly
  assert.equal(formatDenyOutput({ hookEventName: 'PreToolUse' }, 'x').decision, 'deny');
  assert.equal(formatDenyOutput({ hook_event_name: 'PreToolUse' }, 'x').hookSpecificOutput.permissionDecision, 'deny');

  console.log('test_coordinator_edit_guard: all passed');
} finally {
  fs.rmSync(tmpRoot, { recursive: true, force: true });
}
