#!/usr/bin/env node
'use strict';
// coordinator-edit-guard - PreToolUse hook for Antigravity, Claude Code, and Codex.
// Blocks front-stage Coordinator context sessions (identified via RS live-sessions context
// `amt:collab` / `gtd:next`, extensible via COORDINATOR_GUARD_ROUTES) from directly modifying
// code repos under ~/Documents/me/Projects/* or ~/Documents/projects/*.
// Execution sessions such as @antigravity / @codex-coordinator are NOT blocked unless they
// explicitly load a guarded coordinator context.
// Whitelist: /tmp/* (/private/tmp/*) and ~/.ai/contexts/*.
// Non-write calls and whitelisted paths short-circuit in <1ms without reading session state.

const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');

const DEFAULT_COORDINATOR_ROUTES = ['amt:collab', 'gtd:next'];
const FILE_EDIT_TOOLS = new Set([
  'edit_file',
  'write_file',
  'write_to_file',
  'replace_file_content',
  'multi_replace_file_content',
  'Write',
  'Edit',
  'MultiEdit',
  'NotebookEdit',
]);
const PATCH_TOOLS = new Set(['apply_patch', 'functions.apply_patch']);
const SHELL_TOOLS = new Set(['run_command', 'Bash', 'bash']);

const DIRECT_EDIT_ALLOW_RE = /(?:你直接改|你直接编辑|自己直接改|直接改代码|直接上手改|不用派.{0,16}直接改|别派.{0,16}直接改|允许直接改|COORDINATOR_ALLOW_DIRECT_EDIT)/i;
const DIRECT_EDIT_META_RE = /(?:禁止|严禁|不允许|不准|不得|不可|不许|勿|切勿|千万别|(?:不要|别(?!派)|不能|不该|不应|无需|不必|不同意|不希望|不想|不愿|反对|拒绝)[^，。！？；\n]{0,16}(?:直接|亲自|改|编辑|上手|允许)|(?:直接|亲自|改|编辑|上手)[^，。！？；\n]{0,8}(?:不行|不可|不对|禁止|违规|不允许|不合适|不可以)|防总控|拦截|红线|guard|hook|\b(?:disallow|forbid|prohibit)\b)/i;
const TRANSCRIPT_TAIL_BYTES = 256 * 1024;

function expandHome(raw, homeDir) {
  const value = String(raw || '').trim();
  if (!value) return '';
  if (value === '~') return homeDir;
  if (value.startsWith('~/')) return path.join(homeDir, value.slice(2));
  return value;
}

function resolveLogicalPath(raw, cwd, homeDir) {
  const expanded = expandHome(raw, homeDir);
  if (!expanded) return '';
  return path.resolve(cwd, expanded);
}

function resolveRealPath(targetPath, depth = 0) {
  if (!targetPath || depth > 40) return targetPath || '';
  const tail = [];
  let cur = path.resolve(targetPath);
  while (true) {
    let lstat = null;
    try {
      lstat = fs.lstatSync(cur);
    } catch (err) {
      if (err && (err.code === 'ENOENT' || err.code === 'ENOTDIR')) {
        const parent = path.dirname(cur);
        if (parent === cur) return targetPath;
        tail.push(path.basename(cur));
        cur = parent;
        continue;
      }
      return targetPath;
    }
    if (lstat.isSymbolicLink()) {
      try {
        const linkTarget = fs.readlinkSync(cur);
        let linkBase = path.dirname(cur);
        try {
          linkBase = fs.realpathSync(linkBase);
        } catch {
          // keep logical parent if realpath fails
        }
        const resolvedLink = path.resolve(linkBase, linkTarget);
        const nextPath = tail.length ? path.join(resolvedLink, ...tail.reverse()) : resolvedLink;
        return resolveRealPath(nextPath, depth + 1);
      } catch {
        return targetPath;
      }
    }
    try {
      const real = fs.realpathSync(cur);
      return tail.length ? path.join(real, ...tail.reverse()) : real;
    } catch {
      return targetPath;
    }
  }
}

function isWithinRoot(candidate, root) {
  if (!candidate || !root) return false;
  const normalizedRoot = path.resolve(root);
  const normalizedCandidate = path.resolve(candidate);
  return (
    normalizedCandidate === normalizedRoot ||
    normalizedCandidate.startsWith(normalizedRoot + path.sep)
  );
}

function defaultProtectedRoots(homeDir, env) {
  if (env.COORDINATOR_GUARD_REPO_ROOTS) {
    return env.COORDINATOR_GUARD_REPO_ROOTS
      .split(':')
      .map(s => expandHome(s, homeDir))
      .filter(Boolean)
      .map(p => path.resolve(p));
  }
  return [
    path.join(homeDir, 'Documents', 'me', 'Projects'),
    path.join(homeDir, 'Documents', 'projects'),
  ];
}

function defaultWhitelistRoots(homeDir) {
  return [
    '/tmp',
    '/private/tmp',
    path.join(homeDir, '.ai', 'contexts'),
  ];
}

function coordinatorRoutesFromEnv(env) {
  if (env.COORDINATOR_GUARD_ROUTES) {
    return new Set(
      env.COORDINATOR_GUARD_ROUTES
        .split(',')
        .map(s => s.trim())
        .filter(Boolean)
    );
  }
  return new Set(DEFAULT_COORDINATOR_ROUTES);
}

function extractInvocation(input) {
  if (!input || typeof input !== 'object') {
    return { isAntigravity: false, toolName: '', toolInput: {}, cwd: process.cwd() };
  }
  const isAntigravity = Boolean(input.hookEventName || input.toolCall || input.conversationId);
  const toolCall = input.toolCall && typeof input.toolCall === 'object' ? input.toolCall : null;
  const toolName = String(
    (toolCall && toolCall.name) ||
    input.tool_name ||
    input.toolName ||
    ''
  );
  const toolInput = (toolCall && toolCall.args) || input.tool_input || input.toolInput || {};
  const cwd = String(
    input.cwd ||
    (Array.isArray(input.workspacePaths) && input.workspacePaths[0]) ||
    process.cwd()
  );
  return { isAntigravity, toolName, toolInput, cwd };
}

function tokenizeSimple(segment) {
  const tokens = [];
  const re = /"([^"\\]*(?:\\.[^"\\]*)*)"|'([^']*)'|([^\s;&|<>()]+)/g;
  let m;
  while ((m = re.exec(segment)) !== null) {
    tokens.push(m[1] !== undefined ? m[1] : m[2] !== undefined ? m[2] : m[3]);
  }
  return tokens;
}

function looksLikePathToken(token) {
  if (!token || token.startsWith('-') || token.includes('=')) return false;
  if (token === '/dev/null' || token.startsWith('/dev/')) return false;
  if (/^&\d+$/.test(token) || token === '&-') return false;
  return true;
}

function splitShellSegments(cmd) {
  const segments = [];
  let current = '';
  let inSingle = false;
  let inDouble = false;
  for (let i = 0; i < cmd.length; i += 1) {
    const ch = cmd[i];
    if (inSingle) {
      current += ch;
      if (ch === "'") inSingle = false;
      continue;
    }
    if (inDouble) {
      current += ch;
      if (ch === '\\' && i + 1 < cmd.length) {
        current += cmd[i + 1];
        i += 1;
      } else if (ch === '"') {
        inDouble = false;
      }
      continue;
    }
    if (ch === '\\' && i + 1 < cmd.length) {
      current += ch + cmd[i + 1];
      i += 1;
      continue;
    }
    if (ch === "'") {
      inSingle = true;
      current += ch;
      continue;
    }
    if (ch === '"') {
      inDouble = true;
      current += ch;
      continue;
    }
    const next = cmd[i + 1];
    if ((ch === '&' && next === '&') || (ch === '|' && next === '|')) {
      segments.push({ text: current, sep: ch + next });
      current = '';
      i += 1;
      continue;
    }
    if (ch === ';' || ch === '\n') {
      segments.push({ text: current, sep: ch });
      current = '';
      continue;
    }
    if (ch === '|' && cmd[i - 1] !== '>') {
      segments.push({ text: current, sep: '|' });
      current = '';
      continue;
    }
    current += ch;
  }
  if (current) segments.push({ text: current, sep: '' });
  return segments;
}

function extractSegmentRedirections(seg, effectiveCwd, homeDir, subshellStack = []) {
  const targets = [];
  let stripped = '';
  let inSingle = false;
  let inDouble = false;
  let i = 0;
  const len = seg.length;
  let redirCwd = effectiveCwd;
  const localStack = subshellStack.slice();

  while (i < len) {
    const ch = seg[i];
    if (inSingle) {
      stripped += ch;
      if (ch === "'") inSingle = false;
      i += 1;
      continue;
    }
    if (inDouble) {
      stripped += ch;
      if (ch === '\\' && i + 1 < len) {
        stripped += seg[i + 1];
        i += 2;
        continue;
      }
      if (ch === '"') inDouble = false;
      i += 1;
      continue;
    }
    if (ch === '\\' && i + 1 < len) {
      stripped += ch + seg[i + 1];
      i += 2;
      continue;
    }
    if (ch === "'") {
      inSingle = true;
      stripped += ch;
      i += 1;
      continue;
    }
    if (ch === '"') {
      inDouble = true;
      stripped += ch;
      i += 1;
      continue;
    }
    if (ch === ')' && localStack.length > 0) {
      // Closing a subshell restores the parent shell's cwd for trailing redirections such as (cd /tmp && echo ok)>file
      redirCwd = localStack.pop();
      stripped += ch;
      i += 1;
      continue;
    }

    let opEnd = -1;
    if (ch === '&' && seg[i + 1] === '>') {
      opEnd = i + 2;
      if (seg[opEnd] === '>') opEnd += 1;
    } else if (/[0-9]/.test(ch) && seg[i + 1] === '>' && (i === 0 || /[\s(]/.test(seg[i - 1]))) {
      opEnd = i + 2;
      if (seg[opEnd] === '>' || seg[opEnd] === '|') opEnd += 1;
    } else if (ch === '>') {
      if (seg[i + 1] === '(') {
        // Process substitution >(...) is not a file redirection
        stripped += '>(';
        i += 2;
        continue;
      }
      opEnd = i + 1;
      if (seg[opEnd] === '>' || seg[opEnd] === '|') opEnd += 1;
    }

    if (opEnd === -1) {
      stripped += ch;
      i += 1;
      continue;
    }

    // Handle fd duplication/close such as 2>&1, >&2, >&-
    if (seg[opEnd] === '&') {
      const fdMatch = seg.slice(opEnd).match(/^&(?:\d+|-)/);
      if (fdMatch) {
        stripped += ' ';
        i = opEnd + fdMatch[0].length;
        continue;
      }
    }

    // Skip horizontal whitespace between operator and target
    let j = opEnd;
    while (j < len && (seg[j] === ' ' || seg[j] === '\t')) j += 1;

    // Read one shell word as the redirection target
    let token = '';
    while (j < len) {
      const c = seg[j];
      if (/[\s;&|<>()]/.test(c)) break;
      if (c === "'") {
        j += 1;
        while (j < len && seg[j] !== "'") {
          token += seg[j];
          j += 1;
        }
        if (j < len) j += 1;
      } else if (c === '"') {
        j += 1;
        while (j < len && seg[j] !== '"') {
          if (seg[j] === '\\' && j + 1 < len) {
            token += seg[j + 1];
            j += 2;
          } else {
            token += seg[j];
            j += 1;
          }
        }
        if (j < len) j += 1;
      } else if (c === '\\' && j + 1 < len) {
        token += seg[j + 1];
        j += 2;
      } else {
        token += c;
        j += 1;
      }
    }

    if (looksLikePathToken(token)) {
      targets.push(resolveLogicalPath(token, redirCwd, homeDir));
    }
    stripped += ' ';
    i = j;
  }

  return { targets, stripped };
}

const GIT_GLOBAL_OPTS_WITH_ARG = new Set([
  '-c',
  '--git-dir',
  '--work-tree',
  '--namespace',
  '--super-prefix',
  '--config-env',
  '--exec-path',
]);
const GIT_MUTATING_SUBCMDS = new Set([
  'commit',
  'apply',
  'restore',
  'cherry-pick',
  'merge',
  'rebase',
  'am',
  'revert',
  'pull',
  'rm',
  'mv',
  'checkout',
  'switch',
  'reset',
]);

function stripLeadingEnvWrappers(tokens) {
  let idx = 0;
  while (idx < tokens.length) {
    const tok = tokens[idx];
    if (tok === 'env' || tok === 'command' || tok === 'builtin') {
      idx += 1;
      while (idx < tokens.length && (tokens[idx].startsWith('-') || /^[A-Za-z_][A-Za-z0-9_]*=/.test(tokens[idx]))) {
        if (tok === 'env' && (tokens[idx] === '-u' || tokens[idx] === '-C') && idx + 1 < tokens.length) {
          idx += 2;
        } else {
          idx += 1;
        }
      }
      continue;
    }
    if (/^[A-Za-z_][A-Za-z0-9_]*=/.test(tok)) {
      idx += 1;
      continue;
    }
    break;
  }
  return tokens.slice(idx);
}

function parseMutatingGitDir(tokens, effectiveCwd, homeDir) {
  const cmdTokens = stripLeadingEnvWrappers(tokens);
  if (!cmdTokens.length) return null;
  const bin = path.basename(cmdTokens[0]);
  if (bin !== 'git') return null;

  let gitDir = path.resolve(effectiveCwd);
  let i = 1;
  let subcmd = '';
  while (i < cmdTokens.length) {
    const tok = cmdTokens[i];
    if (tok === '-C' && i + 1 < cmdTokens.length) {
      gitDir = resolveLogicalPath(cmdTokens[i + 1], gitDir, homeDir);
      i += 2;
      continue;
    }
    if (tok.startsWith('-C') && tok.length > 2) {
      gitDir = resolveLogicalPath(tok.slice(2), gitDir, homeDir);
      i += 1;
      continue;
    }
    if (GIT_GLOBAL_OPTS_WITH_ARG.has(tok) && i + 1 < cmdTokens.length) {
      i += 2;
      continue;
    }
    if (tok.startsWith('-')) {
      i += 1;
      continue;
    }
    subcmd = tok;
    i += 1;
    break;
  }
  if (!subcmd) return null;
  const subArgs = cmdTokens.slice(i);
  if (GIT_MUTATING_SUBCMDS.has(subcmd)) return gitDir;
  if (subcmd === 'clean') {
    let isDryRun = false;
    for (let k = 0; k < subArgs.length; k += 1) {
      const arg = subArgs[k];
      if (arg === '--') break;
      if (arg === '-e' || arg === '--exclude') {
        k += 1;
        continue;
      }
      if (arg === '--dry-run' || /^-[dfiqxXn]*n[dfiqxXn]*$/.test(arg)) {
        isDryRun = true;
        break;
      }
    }
    return isDryRun ? null : gitDir;
  }
  if (subcmd === 'stash') {
    const stashOp = subArgs.find(a => !a.startsWith('-')) || '';
    return stashOp === 'list' || stashOp === 'show' ? null : gitDir;
  }
  return null;
}

function countUnquotedParens(seg) {
  let opens = 0;
  let closes = 0;
  let inSingle = false;
  let inDouble = false;
  for (let i = 0; i < seg.length; i += 1) {
    const ch = seg[i];
    if (inSingle) {
      if (ch === "'") inSingle = false;
      continue;
    }
    if (inDouble) {
      if (ch === '\\') { i += 1; continue; }
      if (ch === '"') inDouble = false;
      continue;
    }
    if (ch === '\\') { i += 1; continue; }
    if (ch === "'") { inSingle = true; continue; }
    if (ch === '"') { inDouble = true; continue; }
    if (ch === '(') opens += 1;
    else if (ch === ')') closes += 1;
  }
  return { opens, closes };
}

function extractShellWriteTargets(cmd, cwd, homeDir) {
  if (!cmd || /\bALLOW_COORDINATOR_EDIT=1\b/.test(cmd)) {
    return { paths: [], bypassed: /\bALLOW_COORDINATOR_EDIT=1\b/.test(cmd || '') };
  }

  const targets = new Set();
  const segments = splitShellSegments(cmd);
  let effectiveCwd = path.resolve(cwd);
  let prevCwd = effectiveCwd;
  const subshellStack = [];
  let inPipeline = false;
  let prePipelineCwd = effectiveCwd;

  for (const { text: rawSeg, sep } of segments) {
    const seg = rawSeg.trim();
    if (!seg) {
      if (sep !== '|' && inPipeline) {
        effectiveCwd = prePipelineCwd;
        inPipeline = false;
      }
      continue;
    }

    if (sep === '|' && !inPipeline) {
      prePipelineCwd = effectiveCwd;
      inPipeline = true;
    }

    const { opens, closes } = countUnquotedParens(seg);
    for (let k = 0; k < opens; k += 1) subshellStack.push(effectiveCwd);

    // 1. Extract shell output redirections (with or without space before >) using effectiveCwd
    const { targets: redirTargets, stripped } = extractSegmentRedirections(seg, effectiveCwd, homeDir, subshellStack);
    for (const t of redirTargets) targets.add(t);

    const cleanSeg = stripped.trim();
    const tokens = tokenizeSimple(cleanSeg);
    const cmdTokens = stripLeadingEnvWrappers(tokens);
    const firstCmd = cmdTokens[0] || '';

    // 2. Track cd / pushd for subsequent segments (ignore inside pipelines where cd runs in a subshell)
    if ((firstCmd === 'cd' || firstCmd === 'pushd') && !inPipeline && sep !== '|') {
      const cdArgs = cmdTokens.slice(1);
      let idx = 0;
      while (idx < cdArgs.length && cdArgs[idx].startsWith('-') && cdArgs[idx] !== '-') {
        const flag = cdArgs[idx];
        idx += 1;
        if (flag === '--') break;
      }
      const dirArg = cdArgs[idx];
      if (!dirArg) {
        if (firstCmd === 'cd') {
          prevCwd = effectiveCwd;
          effectiveCwd = path.resolve(homeDir);
        }
      } else if (dirArg === '-') {
        const nextCwd = prevCwd;
        prevCwd = effectiveCwd;
        effectiveCwd = nextCwd;
      } else {
        prevCwd = effectiveCwd;
        effectiveCwd = resolveLogicalPath(dirArg, effectiveCwd, homeDir);
      }
    } else if (firstCmd === 'tee') {
      // tee [-a] <file...>
      for (const tok of cmdTokens.slice(1)) {
        if (looksLikePathToken(tok)) targets.add(resolveLogicalPath(tok, effectiveCwd, homeDir));
      }
    } else if (firstCmd === 'sed' || firstCmd === 'gsed') {
      // sed -i ... <file...>
      const argStr = cmdTokens.slice(1).join(' ');
      if (/(?:^|\s)-(?:[a-zA-Z]*i|-[a-z]*in-place)/.test(argStr)) {
        const rest = cmdTokens.slice(1);
        for (let i = rest.length - 1; i >= 0; i -= 1) {
          const tok = rest[i];
          if (!tok || tok.startsWith('-')) break;
          if (tok.includes('/') || /\.[a-zA-Z0-9]+$/.test(tok)) {
            targets.add(resolveLogicalPath(tok, effectiveCwd, homeDir));
          }
        }
      }
    } else if (firstCmd === 'perl') {
      // perl -i / -pi ... <file...>
      const argStr = cmdTokens.slice(1).join(' ');
      if (/(?:^|\s)-[a-zA-Z]*i/.test(argStr)) {
        const rest = cmdTokens.slice(1);
        for (let i = rest.length - 1; i >= 0; i -= 1) {
          const tok = rest[i];
          if (!tok || tok.startsWith('-')) break;
          if (tok.includes('/') || /\.[a-zA-Z0-9]+$/.test(tok)) {
            targets.add(resolveLogicalPath(tok, effectiveCwd, homeDir));
          }
        }
      }
    } else if (firstCmd === 'rm' || firstCmd === 'mv' || firstCmd === 'cp' || firstCmd === 'touch' || firstCmd === 'truncate' || firstCmd === 'install') {
      // rm / touch / truncate / mv / cp / install
      const args = cmdTokens.slice(1).filter(tok => looksLikePathToken(tok));
      if (firstCmd === 'cp' || firstCmd === 'install') {
        if (args.length >= 2) targets.add(resolveLogicalPath(args[args.length - 1], effectiveCwd, homeDir));
      } else {
        for (const arg of args) {
          targets.add(resolveLogicalPath(arg, effectiveCwd, homeDir));
        }
      }
    } else if (path.basename(firstCmd) === 'git') {
      // git repo-mutating subcommands (strict subcommand position)
      const gitDir = parseMutatingGitDir(tokens, effectiveCwd, homeDir);
      if (gitDir) targets.add(gitDir);
    } else if (firstCmd === 'patch') {
      // patch command
      const dirMatch = cleanSeg.match(/(?:^|\s)-d\s+(?:"([^"]+)"|'([^']+)'|(\S+))/);
      const patchDir = dirMatch
        ? resolveLogicalPath(dirMatch[1] || dirMatch[2] || dirMatch[3], effectiveCwd, homeDir)
        : effectiveCwd;
      targets.add(patchDir);
    } else if (/\b(?:python3?|node)\b/.test(cleanSeg) &&
        /(?:\.write_text|\.write_bytes|writeFileSync|appendFileSync|fs\.write|open\([^)]*['"][wa])/.test(cleanSeg)) {
      // Inline python / node file writes
      const pathLitRe = /["']((?:~\/|\/|\.\.?\/)[^"'\n]+)["']/g;
      let foundExplicit = false;
      let lit;
      while ((lit = pathLitRe.exec(cleanSeg)) !== null) {
        foundExplicit = true;
        targets.add(resolveLogicalPath(lit[1], effectiveCwd, homeDir));
      }
      if (!foundExplicit) {
        targets.add(effectiveCwd);
      }
    }

    for (let k = 0; k < closes && subshellStack.length > 0; k += 1) {
      effectiveCwd = subshellStack.pop();
    }
    if (sep !== '|' && inPipeline) {
      effectiveCwd = prePipelineCwd;
      inPipeline = false;
    }
  }

  return { paths: [...targets], bypassed: false };
}

function extractPatchTargets(toolInput, cwd, homeDir) {
  const raw = typeof toolInput === 'string'
    ? toolInput
    : String(toolInput.input || toolInput.patch || toolInput.raw || '');
  const targets = [];
  const re = /^\*\*\* (?:Update File|Add File|Delete File|Move to):\s*(.+)$/gm;
  let m;
  while ((m = re.exec(raw)) !== null) {
    const file = m[1].trim();
    if (file) targets.push(resolveLogicalPath(file, cwd, homeDir));
  }
  return targets;
}

function extractTargetPaths(toolName, toolInput, cwd, homeDir) {
  if (FILE_EDIT_TOOLS.has(toolName)) {
    const raw =
      (toolInput && (toolInput.Path || toolInput.TargetFile || toolInput.file_path || toolInput.notebook_path || toolInput.path)) ||
      '';
    if (!raw) return { paths: [], bypassed: false };
    return { paths: [resolveLogicalPath(raw, cwd, homeDir)], bypassed: false };
  }
  if (PATCH_TOOLS.has(toolName)) {
    return { paths: extractPatchTargets(toolInput, cwd, homeDir), bypassed: false };
  }
  if (SHELL_TOOLS.has(toolName)) {
    const cmd = String((toolInput && (toolInput.CommandLine || toolInput.command)) || '');
    return extractShellWriteTargets(cmd, cwd, homeDir);
  }
  return { paths: [], bypassed: false };
}

function expandRoots(roots) {
  const expanded = new Set();
  for (const root of roots) {
    if (!root) continue;
    const logical = path.resolve(root);
    expanded.add(logical);
    const real = resolveRealPath(logical);
    if (real) expanded.add(real);
  }
  return [...expanded];
}

function findProtectedTargets(candidatePaths, protectedRoots, whitelistRoots) {
  const expandedProtected = expandRoots(protectedRoots);
  const expandedWhitelist = expandRoots(whitelistRoots);
  const hits = [];
  for (const logical of candidatePaths) {
    const real = resolveRealPath(logical);
    const logicalProtected = expandedProtected.some(root => isWithinRoot(logical, root));
    const realProtected = expandedProtected.some(root => isWithinRoot(real, root));
    if (!logicalProtected && !realProtected) continue;
    // Only exempt when the resolved destination itself is whitelisted and outside protected roots.
    if (!realProtected) {
      const logicalWhitelisted = expandedWhitelist.some(root => isWithinRoot(logical, root));
      const realWhitelisted = expandedWhitelist.some(root => isWithinRoot(real, root));
      if (logicalWhitelisted && realWhitelisted) continue;
    }
    hits.push(logical);
  }
  return hits;
}

function liveSessionRecordPath(runtimeDir, client, sessionId) {
  const digest = crypto
    .createHash('sha256')
    .update(`${client}\0${sessionId}`)
    .digest('hex');
  return path.join(runtimeDir, 'live-sessions', `${digest}.json`);
}

function readLiveSessionContext(runtimeDir, client, sessionId) {
  const file = liveSessionRecordPath(runtimeDir, client, sessionId);
  try {
    if (!fs.existsSync(file)) return null;
    const lstat = fs.lstatSync(file);
    if (lstat.isSymbolicLink() || !lstat.isFile()) return null;
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (parsed && typeof parsed.context === 'string' && parsed.context.trim()) {
      return parsed.context.trim();
    }
  } catch {
    // ignore malformed or unreadable live session file
  }
  return null;
}

function inferClientsAndSession(input, opts, env) {
  const isAntigravity = Boolean(input.hookEventName || input.toolCall || input.conversationId);
  const explicitClient = opts.client || null;
  let clients;
  if (explicitClient) {
    clients = [explicitClient];
  } else if (isAntigravity) {
    clients = ['antigravity'];
  } else if (env.CODEX_THREAD_ID && !env.CLAUDE_CODE_SESSION_ID) {
    clients = ['codex'];
  } else if (env.CLAUDE_CODE_SESSION_ID && !env.CODEX_THREAD_ID) {
    clients = ['claude'];
  } else if (typeof input.transcript_path === 'string' && input.transcript_path.includes('/.codex/')) {
    clients = ['codex'];
  } else if (typeof input.transcript_path === 'string' && input.transcript_path.includes('/.claude/')) {
    clients = ['claude'];
  } else {
    clients = ['claude', 'codex'];
  }

  const sessionId = String(
    input.conversationId ||
    input.session_id ||
    (clients.includes('antigravity') ? env.ANTIGRAVITY_CONVERSATION_ID : '') ||
    (clients.includes('claude') ? env.CLAUDE_CODE_SESSION_ID : '') ||
    (clients.includes('codex') ? env.CODEX_THREAD_ID : '') ||
    ''
  ).trim();

  return { clients, sessionId, isAntigravity };
}

function detectCoordinator(input, opts = {}) {
  // Delegated subagents are allowed to edit code repos.
  if (input.agent_id || input.agent_type || input.subagent_id) return null;

  const env = opts.env || process.env;
  if (env.ALLOW_COORDINATOR_EDIT === '1' || env.COORDINATOR_GUARD_OFF === '1') return null;

  const homeDir = opts.homeDir || os.homedir();
  const runtimeDir = opts.runtimeDir || env.ROLLERSKATE_RUNTIME_DIR || path.join(homeDir, '.rollerskate');
  const routes = opts.coordinatorRoutes || coordinatorRoutesFromEnv(env);
  const { clients, sessionId } = inferClientsAndSession(input, opts, env);
  if (!sessionId) return null;

  const checkLiveContext = opts.readLiveSessionContext || readLiveSessionContext;

  for (const client of clients) {
    const context = checkLiveContext(runtimeDir, client, sessionId);
    if (context && routes.has(context)) {
      return { source: 'context', detail: context, client, sessionId };
    }
  }
  return null;
}

function extractTextFromMessageContent(content) {
  if (typeof content === 'string') return content;
  if (!Array.isArray(content)) return '';
  return content
    .map(part => (typeof part === 'string' ? part : (part && typeof part.text === 'string' ? part.text : '')))
    .join('\n');
}

function lastClaudeHumanText(transcriptPath) {
  if (!transcriptPath) return '';
  try {
    const size = fs.statSync(transcriptPath).size;
    const start = Math.max(0, size - TRANSCRIPT_TAIL_BYTES);
    const buf = Buffer.alloc(size - start);
    const fd = fs.openSync(transcriptPath, 'r');
    try {
      fs.readSync(fd, buf, 0, buf.length, start);
    } finally {
      fs.closeSync(fd);
    }
    const lines = buf.toString('utf8').split('\n');
    for (let i = lines.length - 1; i >= 0; i -= 1) {
      const line = lines[i].trim();
      if (!line) continue;
      let item;
      try {
        item = JSON.parse(line);
      } catch {
        continue;
      }
      if (item.type === 'user' && item.turnOrigin === 'human' && !item.isMeta) {
        return extractTextFromMessageContent(item.message && item.message.content);
      }
    }
  } catch {
    return '';
  }
  return '';
}

function isExplicitDirectEditPrompt(text) {
  const trimmed = String(text || '').trim();
  if (!trimmed) return false;
  return DIRECT_EDIT_ALLOW_RE.test(trimmed) && !DIRECT_EDIT_META_RE.test(trimmed);
}

function hasExplicitUserOverride(input) {
  if (typeof input.lastUserInput === 'string' && isExplicitDirectEditPrompt(input.lastUserInput)) {
    return true;
  }
  if (typeof input.transcript_path === 'string') {
    const text = lastClaudeHumanText(input.transcript_path);
    if (isExplicitDirectEditPrompt(text)) return true;
  }
  return false;
}

function evaluateToolUse(input, opts = {}) {
  if (!input || typeof input !== 'object' || Array.isArray(input)) return null;
  const env = opts.env || process.env;
  if (env.ALLOW_COORDINATOR_EDIT === '1' || env.COORDINATOR_GUARD_OFF === '1') return null;

  const homeDir = opts.homeDir || os.homedir();
  const protectedRoots = opts.protectedRoots || defaultProtectedRoots(homeDir, env);
  const whitelistRoots = opts.whitelistRoots || defaultWhitelistRoots(homeDir);
  const { toolName, toolInput, cwd } = extractInvocation(input);
  if (!toolName) return null;

  const { paths: candidatePaths, bypassed } = extractTargetPaths(toolName, toolInput, cwd, homeDir);
  if (bypassed || !candidatePaths.length) return null;

  const protectedHits = findProtectedTargets(candidatePaths, protectedRoots, whitelistRoots);
  if (!protectedHits.length) return null;

  const coordinator = detectCoordinator(input, opts);
  if (!coordinator) return null;

  if (hasExplicitUserOverride(input)) return null;

  const targetSummary = protectedHits.slice(0, 3).join(', ');
  return (
    `coordinator-edit-guard: 当前会话为 Coordinator（${coordinator.detail}），` +
    `禁止直接修改代码仓路径 ${targetSummary}（白名单仅限 /tmp/*、~/.ai/contexts/*）。` +
    `请以最小范围派给对应仓会话、@antigravity 或 subagent 执行；` +
    `仅当用户明确要求“你直接改”时（或命令显式附带 ALLOW_COORDINATOR_EDIT=1）才可放行。`
  );
}

function formatDenyOutput(input, reason, opts = {}) {
  const isAntigravity = opts.client === 'antigravity' || Boolean(input.hookEventName || input.toolCall || input.conversationId);
  if (isAntigravity) {
    return { decision: 'deny', reason };
  }
  return {
    hookSpecificOutput: {
      hookEventName: 'PreToolUse',
      permissionDecision: 'deny',
      permissionDecisionReason: reason,
    },
  };
}

function parseCliArgs(argv) {
  let client = null;
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--client' && argv[i + 1]) {
      client = argv[i + 1];
      i += 1;
    }
  }
  return { client };
}

function main() {
  const { client } = parseCliArgs(process.argv.slice(2));
  let raw = '';
  try {
    raw = fs.readFileSync(0, 'utf8');
  } catch {
    return;
  }
  if (!raw.trim()) return;
  let input;
  try {
    input = JSON.parse(raw.replace(/^\uFEFF/, ''));
  } catch {
    return;
  }
  if (!input || typeof input !== 'object' || Array.isArray(input)) return;
  const reason = evaluateToolUse(input, { client });
  if (!reason) return;
  process.stdout.write(JSON.stringify(formatDenyOutput(input, reason, { client })) + '\n');
}

if (require.main === module) {
  main();
}

module.exports = {
  evaluateToolUse,
  detectCoordinator,
  extractTargetPaths,
  extractShellWriteTargets,
  findProtectedTargets,
  formatDenyOutput,
  isExplicitDirectEditPrompt,
  liveSessionRecordPath,
};
