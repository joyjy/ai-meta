# loop-ledger-runtime-control-gates

Read this reference only after the main skill's compile or goal-admission fast path is rejected, or for recovery, human/safety gates, and non-ordinary state correction or transition. Do not load it before a successful compile, initial dispatch, or ordinary turn. The single session file remains the runtime source of truth.

## final-form-compilation

Write `{"ff": <authorized sparse final-form>}` plus optional `id`, `project_abbr`, `project_root`, `gitlab_flow`, and `authorization_source` metadata to a short temporary JSON file, then run `~/.ai/scripts/ll-compile <exact-path> --input <ff.json>`. When `id` is absent the compiler derives it from the final-form revision hash. Do not copy or hand-edit `base_ll_contract.json`; the compiler owns fixed authorization, knowledge, linttest, blocker, provenance, and call-user controls. It maps:

- goal -> target outcome and runtime objective;
- include/exclude scope -> required artifacts and out-of-scope boundaries;
- acceptance plus verification-loop stop conditions -> done_when and runtime stop conditions;
- checks -> commands, state checks, or substitute evidence;
- constraints -> allowed side effects, ask-before, and call-user conditions;
- blocking question -> `needs_human` before execution;
- retained verification artifacts -> required artifacts, substitute evidence, or appended evidence events.

Existing capability inventory maps into the loop-ledger target. Important done conditions must carry provenance such as existing script, runtime state, runtime integration, domain model, user feedback, fixture, test, or explicitly supported inference. Missing coverage is an acceptance gap.

The compiler always sets the runtime adapter to `codex_goal`. The value also binds Claude Code `/goal` and Antigravity `/goal` runs, because all three hosts need the same goal authorization and amendment guards. For a displayed final-form, preserve its confirmed goal verbatim and bind authorization to that revision. For an explicit loop-ledger invocation with a task, compile sparse final-form fields internally from that exact request plus visible context and bind authorization source `user_request`; do not introduce a second confirmation boundary. The current loop-ledger workflow does not dispatch manual or GTD runtimes.

Before writing, the compiler binds new runs to `runtime_binding.hot_packet` protocol `ll-turn@2`, normalizes whitespace, removes exact duplicate scope / acceptance items, and preflights the complete eight-line packet against a 1200-character soft target and 1800-character hard limit. The budget includes prefixes and fixed protocol text; fields share one pool rather than receiving independent limits. A normal compile returns the total and per-field contributions with the output path. Use `ll-compile <exact-path> --input <ff.json> --preflight` for the same JSON report without creating the ledger. If the packet remains over the hard limit, revise the largest source contribution or fixed protocol text; never truncate or drop scope and acceptance to make it fit. Existing `ll-turn@1` contracts keep their rendering and have no acceptance gate. Existing `800/1200` contracts remain readable and keep enforcing their embedded legacy budget; contracts without a packet policy remain readable but do not gain a bounded-budget claim.

The compiler initializes and verifies `~/.ai/loop/<session>.ll` (or `<appDataDir>/brain/<conversation-id>/scratch/<slug>.ll` on Antigravity so the ledger file itself stays sandbox-native and persistent across compaction in any workspace; `~/.ai/loop/` remains compatible when writable); remove the temporary final-form input afterward. Do not create a separate brief, state, trajectory, or evidence file for the run; append those records to the ledger block. Existing legacy sidecars may be read during migration but are not the new write target.

## Appended Events

Use a short JSON event file and `ll-ledger append <exact-path> --event-file <file>`. Supported event types are:

- `checkpoint`: checkpoint id, new status, and optional evidence;
- `evidence`: evidence payload without control-state mutation;
- `exit`: state, next action, and relevant remote-write fields;
- `feedback`: one validated feedback item;
- `contract_patch`: a rare explicit correction to scope, acceptance, authorization, or runtime binding;
- `focus_added`, `focus_activated`, `focus_completed`, and `focus_superseded`: the bounded focus queue;
- `reply_compiled`: a structured turn result, optional `acceptance_met`, and optional next focus;
- `hot_rejected`, `human_decision`, `root_amendment`, and `session_rebind`: human-control and session transitions.

Events are append-only. The verifier derives the effective contract by applying them in order. Use contract patches only after user corrections or evidence-backed gate changes; ordinary progress uses checkpoint/evidence/exit events.

## Acceptance And Decisions

These rules apply to `ll-turn@2` contracts.

- `acceptance_met[]` items are `{index, evidence}`. `index` is the 1-based position in Root `done_when`, shown as `[n]` in the Root `Local done` line. Claims accumulate across replies.
- While a child Focus is active, `Local done` shows the child's items and `Root open=[...]`. The item text returns when Root becomes active.
- The state projection refuses to close Root while any item is open. The gate covers `compile-reply` with `completed`, `complete-focus`, `supersede-focus`, and an `exit` event with state `done`. A refused event leaves the ledger unchanged.
- The gate proves that every item was claimed with evidence. It does not prove that the evidence is true.
- The `Decisions:` line shows whole `human_decision` texts, newest first, and never cuts one mid-text. When the packet budget cannot hold them all, the line ends with `+N more in ledger`.

## Goal Gate

The current loop-ledger adapter dispatches only host goals: a Codex goal, a Claude Code `/goal`, or an Antigravity `/goal`. Legacy contracts for other adapters may remain verifier-compatible, but loop-ledger does not dispatch them. Automatic selection follows the main skill’s Admission rules and never substitutes for platform-required explicit goal authorization. A Codex goal requires:

- unchanged authorized scope and acceptance, from either the explicit loop-ledger request or confirmed final-form;
- no blocking question;
- effective exit state `active` with next action `continue`;
- goal authorization source `user_request` or `user_confirmation` and objective source `verified_contract`;
- a passing exact file;
- callable create/get/update goal tools.

Render the goal with `ll-goal-objective`; render each automatic turn with `ll-hot-block` and compile its result with `ll-turn`. The renderer deterministically projects the append-only events into one active focus while preserving Root as final completion authority. Recovery and state transitions verify the file and inspect relevant tail events. Goal liveness never overrides contract scope or completion authority.

If the bound Codex goal is paused or blocked and the callable goal tools do not expose a resume transition, do not call `create_goal` to replace it or keep retrying permission variants. Preserve the verified loop-ledger file as `needs_human`, tell the user to run `/goal resume` in the same task, and continue from the projected hot block only after the goal becomes active again. A resumed goal does not grant new scope or authorization.

## Claude Code Goal

`ll-goal-objective <exact-path> --host claude` prints one `/goal` line. Use it unchanged. Hand-written conditions lose the gate rule below.

- On each not-met stop the model receives `[<condition>]: <evaluator reason>`, so the condition is the per-turn injection. Repeats truncate it to 500 characters, and the renderer refuses a longer condition.
- A separate evaluator reads only the recent conversation. It cannot run commands or read files.
- The evaluator can return not met when the reply already meets the condition. If a continuation arrives while the ledger is not `active`, run `ll-hot-block` again, quote its first line, and end the turn. Do not append events.
- The model cannot clear a goal. The condition therefore counts `completed`, `needs_human`, `blocked`, and `hot_rejected` as met, and Claude Code shows "Goal achieved" at a human gate. The ledger status remains the authority for completion.
- After the user decides at a gate, record the decision with `human-decision`. The user then pastes the same `/goal` line to continue.
- If no hot block can be produced, ask the user to run `/goal clear`.
- Whether an active `/goal` survives compaction or `/resume` is unverified. If the continuation stops arriving while the ledger is `active`, give the user the line again.

## Antigravity Goal

`ll-goal-objective <exact-path> --host antigravity` prints one single-line `/goal` command without Claude Code's 500-character truncation limit. Hand it to the user unchanged to start.

- **Ledger path**: default to `<appDataDir>/brain/<conversation-id>/scratch/<slug>.ll` so the ledger file itself is natively readable/writable in the standard sandbox and persists across compaction in any workspace (`~/.ai/loop/` remains compatible when writable). Still pass the exact ledger path to `engineering-exit` and `save-context`.
- **Cross-workspace script sandbox**: `~/.ai/scripts/ll-*` symlinks resolve to `/Users/example/Documents/me/<maintenance-checkout>/scripts/`. When an Antigravity workspace is outside `Documents/me` (e.g. `Documents/projects`) and the user has not globally whitelisted read access to `ai-meta/scripts`, standard sandbox execution of `~/.ai/scripts/ll-*` can still fail with `Operation not permitted` even though the scratch ledger itself is natively accessible. When blocked, retry **only that single** `ll-*` command with `BypassSandbox: true` in a strictly prefix-matchable shape (no `&&`, `;`, `$(...)`, or wrapper scripts); one "Always allow" or read-only whitelist of `ai-meta/scripts` keeps subsequent `ll-hot-block` / `ll-turn` calls uninterrupted.
- **Per-turn protocol**: run `ll-hot-block <exact-path>` first (or `ll-brief <exact-path>` after compaction), submit Focus boundaries via `ll-turn compile-reply`, and record user decisions via `ll-turn human-decision`.
- **Completion marker**: emit `<!-- GOAL_COMPLETE -->` with the verbatim `ll-hot-block` first line only when `ll-hot-block` reports `status=completed` (every Root `done_when` has external evidence).
- **Gate exit (anti-spin)**: at any gate (`needs_human`, `blocked`, or `hot_rejected`), quote the `ll-hot-block` first line, clearly state what needs the user's decision, append the resume `/goal` line from `ll-goal-objective --host antigravity <exact-path>`, and **must emit `<!-- GOAL_COMPLETE -->`** so Antigravity exits auto-continuation cleanly instead of spinning. After the user decides, record `human-decision` and let the user paste the `/goal` line to resume.
- **Cancellation marker**: emit `<!-- GOAL_CANCELLED -->` only when the user explicitly cancels the goal.

## Recovery And Human Gates

Recover in this order: exact path already bound to the session/dispatch/handoff, explicit loop-ledger request, visible confirmed final-form, context final-form, then return to final-form. Never scan for newest.

On resume after compaction or a terminal-ready user confirmation:

1. render the current hot block;
2. verify the single file;
3. read the latest relevant appended events;
4. continue the same scope when the user did not change it.

Ask only when an unresolved decision or missing authority affects scope, destructive or remote action, acceptance, business judgment, validation cost, or execution risk. Reuse still-valid authorization for the exact action. A correction that changes goal, scope, acceptance, authorization, architecture, or continuation semantics creates a new final-form revision. One exception: when the user explicitly drops or defers one `done_when` item and the remaining work is unchanged, record that with `human-decision` and cite the decision as the item's `acceptance_met` evidence. A goal-bound loop-ledger cannot be structurally rebound through `human_decision`, `root_amendment`, or `contract_patch`; initialize a new loop-ledger and bind a new goal. Legacy non-goal adapters may append a verified contract patch.

A loop-ledger whose runtime projection is already `completed` is terminal and cannot be amended or reopened. If the user requests another loop-ledger run after completion, compile that request as a new final-form, initialize a new loop-ledger, and bind a new goal. An ordinary follow-up returns to the caller workflow unless the main skill’s Admission rules select controlled execution and the required goal authority is present. Do not append ordinary feedback, `root_amendment`, or `contract_patch` events to make the completed run active again. `root_amendment` remains only for non-terminal legacy adapters without a bound goal and cannot carry structural fields.

For explicit focus transitions, hot rejection, human decisions, session rebinding, or a user-authorized Root amendment, use the corresponding `ll-turn` subcommand.
