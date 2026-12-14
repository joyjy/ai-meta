# Challenge Review

Run one evidence-backed pass after implementation checks. Treat the current evidence as potentially validating the implementation's own abstraction rather than the user-visible outcome. Challenge the proof boundary in the real consumer path. This is not hostile roleplay, a second design phase, or a replacement for ordinary code, security, document, or architecture review.

## Inputs

- The user-visible goal and acceptance criteria.
- The fixed review target and affected runtime or consumer path.
- The checks already run and the evidence they actually produced.
- Any generated, installed, copied, configured, or deployed artifact used by the change.

## Review Prior And Questions

Trace each affected real consumer from entry to the claimed outcome. List every implicit precondition, postcondition, or invariant the outcome materially depends on. State when each condition must hold and what would break if it failed. If direct evidence already covers every such condition, report that without inventing a proof gap.

Then select one or two lenses that can materially change readiness:

1. What familiar last-mile failure remains possible across the real invocation, installed/generated artifact, permissions, dependencies, lifecycle, deployment, or first use?
2. Which claim still relies on source structure, a mock, fixture, convention, inference, or a constrained environment instead of direct observation?
3. Which result depends on human perception, business judgment, real credentials, production state, or an irreversible action that the agent cannot safely prove?
4. Did the change fix the owning source or contract with the simplest in-scope solution instead of patching a downstream symptom or adding speculative compatibility or process?

Try to disprove each claim with a concrete, reachable input, state, dependency failure, or event order. To prove an invariant over changing state, state the allowed initial states and transitions, then show that it holds initially and that each allowed transition preserves it. Exhaustive checking of a finite model can establish the invariant within that model. State the assumptions that connect the proof to the reviewed implementation.

Record each claim as `proved` with the argument and its scope, `disproved` with the counterexample, or `unverified` with the missing evidence. A passing example establishes what held on that run. An invariant supported only by passing examples remains `unverified`.

The invariant check is adapted from [Lauren Tan's prompt](https://x.com/poteto/status/2126754224843473374).

## Proof Boundary

Report the material proof boundary:

- `agent proved`: conclusions supported by direct evidence from this run;
- `agent did not prove`: remaining inference, constrained coverage, unavailable state, or judgment;
- `human verification before readiness`: exact action, expected signal, and why the agent cannot perform it, or `none` with direct evidence;
- `human verification after submission`: the same details for a non-blocking real-environment check, or `none`.

Do not write generic `manual testing recommended`. Do not delegate a check the agent can perform with available tools and authorization. If unperformed human verification determines an acceptance claim, report a `blocking challenge`.

## Findings

- `blocking challenge`: an acceptance, safety, data, integration, or real-consumer gap changes readiness.
- `current-scope improvement`: a small attributable correction strengthens the current result without changing goal or acceptance.
- `inspiration`: a useful improvement expands current scope and is advisory only.

Run one pass with the selected lenses. Merge duplicate symptoms into their underlying finding and omit immaterial concerns; do not hide a material finding to meet a count target. End with `next_review.strategy: none` unless another atomic strategy has a concrete unresolved question; challenge never recommends itself.
