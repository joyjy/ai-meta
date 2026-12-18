#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const { evaluateCommand } = require('../hooks/git-flow-guard.js');

// 1. Non-git command short-circuits
assert.equal(evaluateCommand({ tool_name: 'Bash', tool_input: { command: 'ls -la' } }), null);

// 2. Force push blocked regardless of flow
const forceRes = evaluateCommand(
  { tool_name: 'Bash', tool_input: { command: 'git push --force origin feat-a' } },
  { repoRoot: '/tmp/r', branch: 'feat-a', defaultBranch: 'main', flow: 'l3' }
);
assert.ok(forceRes && forceRes.includes('force push'));

// 3. l2 on default branch blocked
const l2Res = evaluateCommand(
  { tool_name: 'Bash', tool_input: { command: 'git commit -m "x"' } },
  { repoRoot: '/tmp/r', branch: 'main', defaultBranch: 'main', flow: 'l2' }
);
assert.ok(l2Res && l2Res.includes('gitlab.flow=l2'));

// 4. l3 on default branch allowed
assert.equal(
  evaluateCommand(
    { tool_name: 'Bash', tool_input: { command: 'git commit -m "x"' } },
    { repoRoot: '/tmp/r', branch: 'master', defaultBranch: 'master', flow: 'l3' }
  ),
  null
);

// 5. l2 on feature branch allowed
assert.equal(
  evaluateCommand(
    { tool_name: 'Bash', tool_input: { command: 'git push origin feat-x' } },
    { repoRoot: '/tmp/r', branch: 'feat-x', defaultBranch: 'main', flow: 'l2' }
  ),
  null
);

// 6. Detached HEAD blocked
const detachedRes = evaluateCommand(
  { tool_name: 'Bash', tool_input: { command: 'git commit -m "x"' } },
  { repoRoot: '/tmp/r', branch: '', defaultBranch: 'main', flow: 'l3' }
);
assert.ok(detachedRes && detachedRes.includes('detached HEAD'));

console.log('test_git_flow_guard: all passed');
