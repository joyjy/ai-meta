---
name: save-context
description: "Save unfinished work into the project's central `~/.ai/contexts/<project>.md` and refresh the current task title from its substantive goal. Use only when the user explicitly invokes $save-context to save, pause, hand off, or preserve the session."
disable-model-invocation: true
---

# save-context

Save unfinished work only on explicit request. Keep snapshots private and outside Git. Store durable facts in authoritative project documentation or flag a pending durable home.

## Target

Run `~/.ai/scripts/load-context select [PROJECT[:STREAM]]` from the working directory. Explicit IDs win; otherwise use the nearest registered ancestor, stopping at unregistered Git roots. Inspect `~/.ai/projects/index.yaml` for IDs and absolute roots. Ask if ambiguous. For a clear new project use `~/.ai/scripts/save-context PROJECT --register [ABSOLUTE_ROOT ...]` then select again. Omit roots for an explicit-only project.

Keep the returned revision and context_path. For a complete rewrite read the whole source document, including unselected routes and shared notes. A projection alone cannot reconstruct it. Only `context_missing` permits creation with revision `new`.

## Snapshot Contract

Default to one mainline per project. Save only a concrete unfinished goal that another session needs to resume. Routine development steps, discussions, investigations, ideas, optional checks, and individual bugs within a goal do not earn separate entries. Fold relevant details into the existing goal's next step or blockers. Skip the write when nothing changed. If no work remains, use `mainline.state: idle` with empty lists and `workstreams: {}`; never create a placeholder.

Open a workstream only when a separate goal is already being pursued in parallel, can resume independently, and would otherwise lose essential state. Reuse a matching ID first. A new conversation, file, repository, or subtask alone never qualifies. Keep the mainline stable across side tasks. When it closes, promote the most relevant remaining stream without changing its ID.

Use the upstream [context.v3 and context.workstream.v1 schemas](references/context-schema.md). Keep the route index synchronized. For a paused mainline keep state active and mark the pause in its summary. Park paused workstreams. Preserve relevant paths and stable identifiers in route details, and shared notes under `## Notes`. Redact private data.

## Task Title

- After the snapshot verifies, refresh the current task title through the client's native task-title or rename capability. On Claude Code or Antigravity, use the installed `~/.ai/scripts/claude-session-title` or `~/.ai/scripts/antigravity-session-title` helper respectively with `set --title '<title>'` for the current session when available. Do not edit client databases or indexes directly.
- Derive a concise, distinctive title from the session's primary substantive user goal. Ignore control-only invocations such as `$load-context`, `$engineering-exit`, and `$save-context`, plus injected skill or environment blocks; never collapse unrelated tasks to the command name.
- Keep an already specific and accurate user title when it can be determined. Otherwise prefer the user's language and describe the actual work rather than its workflow stage.
- Title refresh is non-blocking, but it is never silent: report the old and new title when observable, unchanged when already accurate, or the exact skip/failure reason when the client exposes no rename capability.

## Workflow

1. Resolve the project and retain the revision from the read command.
2. Read the existing snapshot when present. Preserve still-valid goals from earlier sessions; do not replace it with only the current conversation.
3. Before a routine save, finish authorized work and required checks that can be completed in this turn. If the user explicitly asks to pause or hand off unfinished work, save the current state directly. Record remaining work only when resuming it requires an actual action or a missing prerequisite. Omit optional user verification from goals, blockers, and next steps, and do not wait for it. Omit completed details already represented by source artifacts.
4. Separate durable facts from recovery state. Update an existing authoritative durable destination only when that edit is already within the user's request; otherwise keep a concise `pending durable home` note.
5. Update the existing mainline or matching stream in place. Remove completed goals and explicitly discarded ones. Ask only if ambiguity would lose work.
6. Pipe the complete v3 document into `~/.ai/scripts/save-context PROJECT --context-stdin --expected REVISION --skip-timeline`. For an isolated stream update pass `PROJECT:STREAM` with a workstream payload instead. Specify `--open-stream ID` for each genuinely new stream and `--close ID` for each removed stream (including promotion). Use `--close mainline` when becoming idle. Never add flags just to bypass a rejection. On conflict read again and merge. Verify via select. Do not use orchestration, audit, or Daily Note writes for routine saves.
7. Refresh the current task title according to **Task Title**.
8. Report the exact path, mainline, changed streams, title result, and anything intentionally excluded or awaiting a durable home.

## Completion Standard

- `~/.ai/contexts/<project>.md` is sufficient to resume without rereading the full conversation.
- No unfinished existing goal is silently lost, and no completed transcript detail bloats the snapshot.
- Durable facts are referenced or routed, not copied as a second source of truth.
- The current task title reflects the substantive work, or an explicit rename skip/failure is reported.
- Saving context does not create a commit, push, journal entry, remote audit, or authorization to continue stored next steps.
