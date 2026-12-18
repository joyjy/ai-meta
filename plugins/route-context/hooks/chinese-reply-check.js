#!/usr/bin/env node
'use strict';
// chinese-reply-check - Claude Code Stop and UserPromptSubmit hook. The rules say replies are in Chinese, yet
// English harness prompts and tool output pull progress lines into English (85 of 666 turns over three days).
// Stop: when the turn's final text has no Chinese and an English paragraph, block once and ask for it in Chinese.
// UserPromptSubmit: when the previous turn had English progress lines, remind the agent with examples.
// Code, commands, paths and links are not prose, nor is the loop-ledger status line a goal reply must repeat verbatim.

const fs = require('node:fs');

const CJK = /[㐀-鿿]/u;
const MIN_WORDS = 6;
const LEDGER_STATUS = /^LL: \S+ \| status=\S+ \| hot=\S+$/gm;
const TAIL_BYTES = 4 * 1024 * 1024;

function readTail(file) {
  const fd = fs.openSync(file, 'r');
  try {
    const size = fs.fstatSync(fd).size;
    const start = Math.max(0, size - TAIL_BYTES);
    const buffer = Buffer.alloc(size - start);
    fs.readSync(fd, buffer, 0, buffer.length, start);
    return buffer.toString('utf8').split('\n').slice(start ? 1 : 0);
  } finally { fs.closeSync(fd); }
}

// Assistant text of the last turn that has any, where a turn starts at a message the user typed. At
// UserPromptSubmit the new prompt may already be recorded; its empty turn is skipped.
function turnText(lines) {
  let current = [];
  let last = [];
  for (const line of lines) {
    let item;
    try { item = JSON.parse(line); } catch (_error) { continue; }
    if (item.type === 'user' && item.turnOrigin === 'human' && !item.isMeta) {
      if (current.length) last = current;
      current = [];
    }
    if (item.type !== 'assistant') continue;
    for (const part of item.message?.content || []) if (part.type === 'text') current.push(part.text);
  }
  return current.length ? current : last;
}

// A text that switched to English has no Chinese at all; one Chinese character anywhere means it did not, so
// English terms, quoted output or machine lines inside a Chinese reply never count.
function englishParagraphs(text) {
  const prose = text.replace(LEDGER_STATUS, ' ').replace(/```[\s\S]*?```/g, '\n\n').replace(/`[^`\n]*`/g, ' ').replace(/https?:\/\/\S+/g, ' ');
  if (CJK.test(prose)) return [];
  return prose.split(/\n\s*\n/).map(p => p.trim())
    .filter(p => p && (p.match(/[A-Za-z]{2,}/g) || []).length >= MIN_WORDS);
}

function sample(paragraphs) {
  return paragraphs.slice(0, 3).map(p => `- ${p.slice(0, 160)}`).join('\n');
}

function chineseReplyCheck(input) {
  const event = input?.hook_event_name;
  if (!input?.transcript_path || (event !== 'Stop' && event !== 'UserPromptSubmit')) return {};
  let texts;
  try { texts = turnText(readTail(input.transcript_path)); } catch (_error) { return {}; }
  if (event === 'Stop') {
    if (input.stop_hook_active || !texts.length) return {};
    const english = englishParagraphs(texts[texts.length - 1]);
    if (!english.length) return {};
    return {
      decision: 'block',
      reason: `答复里有英文段落，用户要求用中文。用中文重写这次答复，不要道歉或解释：\n${sample(english)}`,
    };
  }
  const english = texts.flatMap(englishParagraphs);
  if (!english.length) return {};
  return {
    hookSpecificOutput: {
      hookEventName: 'UserPromptSubmit',
      additionalContext: `上一回合有英文过程说明，用户要求用中文。本回合所有给用户看的文字，包括工具调用之间的过程说明，都用中文：\n${sample(english)}`,
    },
  };
}

if (require.main === module) {
  let raw = '';
  process.stdin.setEncoding('utf8');
  process.stdin.on('data', chunk => { raw += chunk; });
  process.stdin.on('end', () => {
    try { process.stdout.write(JSON.stringify(chineseReplyCheck(JSON.parse(raw || '{}')))); }
    catch (error) {
      process.stderr.write(`chinese-reply-check: ${error.message}\n`);
      process.stdout.write('{}');
    }
  });
}

module.exports = { chineseReplyCheck, englishParagraphs };
