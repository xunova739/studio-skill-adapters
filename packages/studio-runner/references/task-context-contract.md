# Task context and occupancy contract

## Why this contract exists

`scopeFiles` is a write allowlist, not a complete reading list. A Builder may
search the repository read-only, but it must not infer that the files it may
write are the only files it needs to understand. This separation prevents both
under-reading and uncontrolled writes.

The existing project `bootstrap-context` action remains responsible for thin
resident `AGENTS.md` and optional platform deltas. It does not compile per-Task
source context. Per-Task context is a Runner/Provider execution concern.

## Preflight order

Before a Provider claims or starts a Builder lane:

1. Refresh the dependency-ready projection and the Provider-owned Task
   occupancy projection.
2. Reconcile active claims, prepared/candidate envelopes, shared Git worktree
   observations, and candidate commits. A worktree name is discovery evidence,
   not proof of completion; inspect or explicitly take over stale work instead
   of silently duplicating it.
3. Bind the frozen Task ID/definition hash, expected HEAD, repository snapshot,
   and unchanged `scopeFiles` into a sidecar Task context plan.
4. Use deterministic import/export, reverse-consumer, route/test, SQL/RPC/RLS,
   and semantic-symbol discovery first. A model may propose extra candidates,
   but the Provider resolves every path against the repository before use.
5. Classify files as `mustReadFull` or `mustInspect`. Every write target, direct
   dependency/consumer, governing contract/type, and focused test belongs in
   `mustReadFull`. A file promoted to a write target must be promoted to full
   read before editing.
6. Select a model capability profile by context/tool capability, never by a
   hard-coded vendor name. If full-read content exceeds the declared source
   budget, stop with `context_overflow`; split or re-scope the Task rather than
   truncate required files.
7. The Provider records the actual path, content hash, total lines, delivered
   lines, and delivery mode for the Builder context. A narrative claim that a
   file was read is not evidence.
8. Enter `building` only when full-read coverage is exactly 100%, no required
   file is missing/truncated, all hashes still match, and the occupancy claim
   belongs to this lane.

## Hash gate ownership

The Provider, not the model, reads repository bytes and computes source hashes.
It builds the exact ephemeral source payload sent to each role and persists only
the plan, delivery receipt, and payload hash; source bodies do not become a new
runtime ledger. Model-authored or self-reported hashes are not accepted.

Run a fresh role-specific gate at `builder-start` and `validator-start`, then
recalculate the Validator plan and delivery receipt at `finalize`. Candidate
PASS and Merge Queue evidence bind `validatorContextPlanHash`,
`validatorDeliveryReceiptHash`, and `validatorHashGateReceiptHash`; missing or
changed bindings reject the candidate. A Builder receipt never substitutes for
the fresh Validator's receipt because intentional implementation changes make
their source snapshots different.

## Scope gaps

Read-only discovery may widen at any time without changing the frozen Task.
This never changes `definitionHash` and never invalidates prior `passed`
Stories. If implementation needs a write outside `scopeFiles`, emit a
hash-bound scope-gap artifact with the exact path, reason, and acceptance
references. Pause that lane for Coordinator scope review; do not work around
the missing file and do not mutate the Task/runtime ledger by hand.

Before requesting an amendment, resolve the gap against the canonical DAG. If
an incomplete downstream Task already owns the path, leave the connection to
that Task and record the ownership evidence. If a `passed` Task owns it but the
gap still exists, reconcile that Task's code/evidence instead of reopening or
silently expanding the current Task. Request one minimal amendment only when
no canonical Task owns the path and the current Task's acceptance criteria
truly require the change; otherwise leave it explicitly out of scope. Use
`resolve_scope_gap_ownership` so this choice is machine-derived, not improvised.

After an approved scope amendment, rebuild the context plan and delivery
receipt. Preserve existing product work and review items when their hashes
still bind; do not restart the Story merely because its read set expanded.

## Occupancy and preparation

The Provider run state/event chain owns active Task claims and leases. The
occupancy projection is derived evidence, not a second editable task ledger.
It combines:

- active lane claims and lease expiry;
- existing worktrees observed from the shared Git registry;
- prepared candidate envelopes;
- candidate commits and Integration Queue entries.

States are `free`, `observed-worktree`, `claimed`, `prepared`, or `candidate`.
Only `free`, or an unexpired claim already owned by the requesting context, may
start directly. Every other state requires inspection, explicit takeover, or
continued ownership. An expired claim does not erase its worktree or candidate
evidence.

This makes rolling lanes coordinate through machine evidence instead of
conversation memory. Agents may still notice a conflicting worktree by
inspection, but the safe path must not depend on that moment of intelligence.

## Cross-Lane semantic compatibility

File and semantic-key overlap prevent unsafe concurrency, but they do not prove
that two implementations use the same concrete business vocabulary. For every
shared workflow task type, state, event, error code, or aggregate identity, the
Provider must compare three surfaces when they exist:

1. the normal producer or governing implementation;
2. recovery, correction, replay, or compensation producers;
3. the downstream command/RPC/worker that consumes the value.

Bind both sides to repository paths and content hashes with
`build_semantic_compatibility_event`. Exact value drift produces
`status=mismatch` and `blocksPass=true`. The Provider appends the event to its
single event chain and uses `route_semantic_compatibility_event`; the finding
must not remain only in a lane transcript or conversation handoff.

Routing is deterministic: building/retrying targets receive a review item;
validating targets invalidate the current Validator context before repair;
passed targets enter evidence reconciliation; pending/prepared/candidate
targets receive a preflight blocker. These helpers return actions and hashes but
never mutate runtime directly.

A repair is closed only by `build_semantic_compatibility_resolution` with fresh
target-file evidence whose concrete values equal the authority values.
`assert_semantic_compatibility_closed` runs before candidate PASS and again at
finalize. An unresolved event rejects PASS even when focused tests, typecheck,
or the current Task's local assertions pass.

## No-idle fallback ladder

An empty ready lane triggers a fresh DAG plus occupancy calculation, not a
wait loop. Apply this order without skipping dependencies:

1. Continue a valid lane already owned by this context.
2. Inspect and rebase a prepared/candidate result onto the current formal HEAD;
   do not rebuild it from zero or call it current before replayed checks pass.
3. If the preferred Task is blocked, walk to its nearest unfinished dependency.
   When that dependency is locally eligible, dependency-ready, and free, run it
   first; if it has a candidate, take over that candidate instead.
4. Try another conflict-free, locally eligible DAG chain.
5. Only when every actionable chain is occupied or externally blocked may the
   lane enter bounded read-only preparation. Report `resource-saturated` and
   the blocking evidence; read-only activity is not development or a candidate.

Use `select_no_idle_action` for the deterministic choice. It never relaxes a
dependency, duplicates another owner's claim, treats a worktree as PASS, or
executes company-only work locally.

## Handoff

A cross-session handoff stores only pointers and hashes: run ID, Task ID,
definition/HEAD binding, context-plan hash, delivery-receipt hash, open review
items, and next safe action. It does not copy source bodies, PRD prose, or
runtime state.

A fresh Agent verifies the pointer against current Provider/Git state, reloads
changed required files, and receives a new role-specific delivery receipt.
Builder and Validator contexts remain different. A Builder receipt cannot prove
that the fresh Validator read its immutable review package.

## Failure classes

- `task_occupied`: another lane or prepared/candidate artifact already owns the
  Task; inspect or take over explicitly.
- `context_missing`: a required full-read file was not delivered.
- `context_truncated`: a required full-read file was only partially delivered.
- `context_stale`: a delivered file no longer matches the plan hash.
- `context_overflow`: the model profile cannot hold the mandatory source set.
- `scope_gap`: implementation needs an unapproved write path.
- `resource_saturated`: all locally actionable chains are occupied or blocked;
  refresh/reuse/take over before bounded read-only preparation.
- `unsupported_discovery`: deterministic discovery cannot cover the language or
  repository shape; require bounded manual mapping rather than guessing.
- `semantic_contract_mismatch`: a normal producer, recovery/compensation
  producer, or downstream consumer uses incompatible concrete values; route the
  hash-bound event and block PASS until fresh repair evidence closes it.

These are lane preflight conditions. They must not be rewritten as `PASS`, and
they do not make unrelated ready Tasks fail.

## Evidence and metrics

Track necessary-file recall on fixtures, irrelevant-file ratio, scope gaps found
before the first write, out-of-scope write attempts, context tokens, Validator
retry count, and handoff recovery success. Cache only hash-bound discovery
results. A cache hit may save repeated analysis, but a fresh model context still
needs proof that its mandatory source was delivered.
