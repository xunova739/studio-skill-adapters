---
name: studio-runner
description: Explicit-only Full mission runner for starting or resuming a bounded manual or autonomous run-id from frozen machine tasks through a configured Provider. Use only when the user explicitly asks to run, continue, pause, stop, or recover that run-id, including “全自动执行/自动继续” with a concrete Mission or run-id; never activate for ordinary Studio routing, planning, status questions, or implicit automation.
---

# Studio Runner

Run one dependency-ready machine task per lane at a time. Treat the Provider as the only owner of Wave planning, run persistence, isolation, and process execution.

## Required inputs
Require all of the following before execution:

- an explicit request to start or resume a specific `run-id`;
- a frozen Full mission with finite round, time, cost, path, network, and
  external-write limits;
- immutable artifact-map, contract, engine, product, diff, task-definition,
  and expected-Git-HEAD bindings;
- an explicit execution role and database capability/scope contract;
- a strict execution policy for finite batches, three-level checks, contract
  caching, bounded lanes, evidence replay, and local environment deferral;
- a configured Provider capable of isolated execution and state recovery.

Every Mission is manual unless it explicitly declares
`controlMode=autonomous`. Autonomous mode additionally requires a finite
run-authorization receipt, the current Main Seat prompt hash, the safe Provider
runtime version, product and Git bindings, a deterministic heartbeat policy,
and an action-by-action authority matrix. Missing any of them stops before run
state or a process is created.

Reject missing, stale, ambiguous, unbounded, or implicitly inferred inputs.

## Executor lanes
- `code-executor`: require `databaseMode=none`, an exact nine-capability Mission
  matrix with every capability denied, empty Task capabilities/scopes, and no
  approval requirement.
- `database-schema-executor`: require `databaseMode=migration-provider`,
  non-empty Task capabilities/scopes, an exact Mission capability matrix using
  only `denied` or `approval-required`, at least one approval-required
  capability, explicit approval, and Task scope containing only structured
  manifest JSON under an approved manifest directory.

The Schema Executor does not edit product code or apply a live schema directly.
It authors only the scoped declarative manifest. An authorized environment
owner approves that frozen manifest; the independent Database Migration
Provider validates the authorization and applies it; a fresh Validator verifies
the closed evidence.

## Execution contract
1. Read [references/runner-contract.md](references/runner-contract.md). For Full
   role handoffs, also read
   [references/role-protocol.md](references/role-protocol.md); for final A/B
   closure, read
   [references/release-receipt.md](references/release-receipt.md).
2. Validate the frozen mission with `scripts/runner_contract.py`.
3. Initialize one body-free Run Contract Bundle for the run. Cache only
   artifact/section identifiers and hashes plus Story-to-section references;
   invalidate drift instead of copying contract prose into another ledger.
4. Ask the Provider for the existing run state. Do not create a second state
   ledger.
5. For a direct lane, select at most one dependency-ready task. For a bounded
   Wave, give ready candidates to the Provider scheduler, which may select up
   to the Mission lane budget but still binds exactly one Task per lane. Never
   skip a failed dependency or execute `externalOnly` work locally. Missing a
   disposable database defers only affected Tasks and their dependents.
6. Produce the required Story/Batch/Phase check plan. The Runner itself never
   executes commands; a configured Provider may execute the plan only through
   its validated process and capability adapters.
   Story checks are focused, stable batches are finite, phase checks are full,
   and high-risk shared paths or a Task minimum can only upgrade the level.
7. Delegate each lane's Builder→focused checks→fresh Validator retry loop to
   the Provider. First apply the occupancy and 100%-delivery gates in
   [references/task-context-contract.md](references/task-context-contract.md),
   including its cross-Lane semantic compatibility and PASS-closure gate.
   A Wave defaults to two implementation lanes and may have
   three only when stable. Dependency, scope, semantic-key, or resource
   conflicts are never relaxed to fill capacity. `semanticConflictKeys` are
   validated here but may be derived only by the Provider when absent. A write
   lane must produce scoped product changes, focused-check evidence, and an
   acceptance matrix; a read-only audit alone never counts as prepared work.
8. Build an immutable review package. Bind different Executor/Validator context
   IDs, the Validator invocation, and equal before/after tracked-product hashes
   before accepting a new-context read-only verdict.
   Apply the evidence-led adversarial method in
   [references/evidence-led-adversarial-review.md](references/evidence-led-adversarial-review.md):
   actively try to falsify logic and architecture assumptions, but reject every
   finding that lacks exact code evidence and a reproducible or causal path.
   A database Task must also carry the Provider-built, closed and hash-bound
   `databaseValidationEvidence`; code Tasks must carry no database evidence.
9. Accept only a structured `PASS`, `RETRY`, `DEFERRED`, or `BLOCKED` verdict.
   Missing evidence, non-zero checks, mutable product access, prior commit, or
   any hash drift fails closed.
   Apply [the verdict-to-finalize recovery contract](references/verdict-finalize-recovery.md): persist
   verdicts, forbid open-ended stdin, isolate control/test writes, preserve attempts, and recover dead leases without repeating unchanged work.
10. Reconcile prior `passed`/`schema_verified` evidence only when definition,
    acceptance, ancestor commit, scope product, relevant contract sections, and
    zero-exit replayed checks all match. Existing code alone is never PASS.
11. On `PASS`, produce and validate the two-commit contract: Commit A must match
    the candidate product/diff; Commit B must be A's direct child, contain only
    metadata, and leave the product hash unchanged. This Skill performs no Git.
12. On interruption, preserve changed paths and review items in a recovery
    envelope. Recover to `deferred` only when Git HEAD and scope still match;
    otherwise recover to `paused` for explicit boundary review.
13. A lane's candidate PASS has no merge authority. With separate explicit Git
    authority, the Provider may create one branch-local transport commit whose
    tree exactly matches the reviewed candidate. Give that hash-bound candidate
    to the Provider Integration Queue for one-at-a-time DAG-order integration.
    Apply transport commits without creating the official product commit, then
    rerun affected checks and a fresh integration Validator before finalization.
    Every integration-head change invalidates stale verdicts, not the candidate
    code; the Provider refreshes the candidate against the new head.

## Rolling preparation and retry discipline
Read [references/review-freeze-parallelism.md](references/review-freeze-parallelism.md)
whenever one lane is under formal review. Freeze that review lane's evidence and
Git bindings without turning the freeze into a run-wide development pause.

- Keep one coordinator-owned integration lane and refill vacant implementation
  lanes from a fresh DAG/readiness projection. Refill only after a candidate is
  durably queued or a retry handoff is recorded; never wait for the whole Wave
  when another conflict-free lane is ready. When none is free, apply the
  no-idle predecessor/candidate fallback in the Task context contract; only a
  proved `resource-saturated` state permits bounded read-only preparation.
- A prepared lane binds Task/revision, base HEAD, branch/worktree, exact changed
  paths, scope/semantic/resource hashes, acceptance-to-code/test evidence,
  focused checks, Builder context, fresh Validator context, and review package.
  It is a candidate, never a runtime `passed` projection.
- Reuse a worktree only when its base HEAD, Task definition, scope, and tracked
  snapshot still match and it has no out-of-scope changes. Preserve and report
  mismatched worktrees; do not silently clean, delete, or treat them as current.
- A Validator reviews every acceptance criterion in one pass even when the
  verdict is `RETRY`. After the first retry, the Builder repairs all review
  items and scans the whole Task for the same failure pattern. After the second
  consecutive retry, apply [the root-cause closure gate](references/retry-root-cause-closure.md)
  and require a root-cause audit, full acceptance matrix, business-entry trace,
  role-state matrix, same-pattern scan, and all review-item repairs before another
  Validator invocation; rejected preflight does not consume an attempt.
- Local worktrees and branches do not require GitHub. Push and draft PR remain
  separate explicit Local Workspace Provider actions and never become a run
  prerequisite or automatic side effect.

## Complexity, security, and closure
After Builder focused checks, read
[references/complexity-closure.md](references/complexity-closure.md) before the
fresh Validator. After acceptance closes, read
[references/security-closure.md](references/security-closure.md). Complexity,
correctness, and security are independent gates and cannot stand in for one another. Before reporting a candidate, retry, or final result, read [the business-readable handoff](references/business-readable-delivery.md).

## Manual and autonomous control

- Manual mode returns each safe next decision to the user and starts no Main
  Seat heartbeat.
- Autonomous mode loads
  [references/main-seat-protocol.md](references/main-seat-protocol.md), verifies
  its hash against the Mission and authorization, then asks the Provider to
  maintain the single run state, lease, event chain, and bounded Main Seat
  decision ticks.
- Main Seat only emits a structured decision. It cannot edit, validate, merge,
  approve a database, install a Skill, change a frozen Mission, or bypass the
  Runner/Provider gates.
- Process heartbeat is deterministic and invokes no model. A state-change or
  bounded idle tick may request a fresh Main Seat context; duplicate event IDs
  are idempotent. Expired leases pause, and recovery requires unchanged Git,
  product, Mission, authorization, Provider, and prompt bindings.
- Pause and stop outrank every Main Seat decision. Stop is terminal for the
  watchdog. Budget exhaustion stops without being reported as completion.
- Skill-authoring work routes through `skill-governance-router` →
  `skill-creator` → official validation → optional `luban` → fresh Validator.
  Installation remains a separate explicit adapter action.

Database states `migration_authored`, `validated`, `awaiting_approval`,
`schema_applied`, and `schema_verified` are Provider-owned projections. They
are recognized for status/recovery but are never selected as ordinary ready
work by this Runner.

## Provider boundary

Delegate Wave conflict graphs, branch/worktree isolation, Builder/Validator
contexts, Integration Queue, run creation, locking, persistence, events,
process execution, and recovery to the configured Provider. Do not implement
or emulate `RunStore`, `EventLog`, `ReviewQueue`, or merge scheduling here.

Do not install a Provider, write global configuration, connect external
services, commit, push, deploy, or start an unbounded background loop. The
project-scoped safe runtime may write only its ignored Provider run state after
explicit autonomous authorization. Any other side effect requires a separate
adapter action.

For this personal distribution, Feishu and GitHub belong to the separate Local
Workspace Provider. It routes verified `lark-cli` capabilities to `lark-doc`,
`lark-base`, `lark-sheets`, `lark-drive`, and `lark-im`. User-resource authentication
and bot-message capability evidence are independent; either missing evidence blocks
only its own routes. An available bot message route still requires explicit recipient,
content, and identity authorization. GitHub publication is limited to the configured
repository through an explicit demand branch and draft PR. These routes do not
grant automatic external writes and never move into the Router.
## Resources
- `scripts/runner_contract.py`: pure validation and planning APIs.
- `scripts/task_context_contract.py`: sidecar context/occupancy/handoff gates.
- `schemas/`: machine-readable mission, review, verdict, commit and autonomy contracts.
- `assets/`: copyable mission and Validator verdict starting points.
