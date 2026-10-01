# Studio Runner contract

## Purpose

Studio Runner is an explicit orchestration boundary for manual and autonomous
Full missions. It consumes frozen artifacts, selects one task per lane,
delegates execution to a Provider, and validates the evidence needed to plan
two commits. It is not a lifecycle Router, unbounded self-review loop, state
database, or Provider implementation.

## Authority and ownership

| Concern | Owner |
|---|---|
| Project lifecycle action | `autonomous-studio` Router and action engine |
| Frozen mission and task definitions | Project artifact contract |
| Run state, locking, events, review queue, processes | Configured Provider |
| One-task-per-lane selection and evidence validation | `studio-runner` contract |
| Product implementation and focused checks | Provider executor |
| Independent verdict | New-context read-only Validator |
| Authorized Git effects | Provider/coordinator adapter |

Never create a local substitute for Provider `RunStore`, `EventLog`, or
`ReviewQueue`. A Provider receipt or status projection may be read, but Studio
must not maintain a competing completion list.

## Frozen mission

A runnable mission must contain explicit authorization, Full mode, a Provider,
artifact-map/contract/engine/expected-HEAD hashes, and finite limits for rounds,
time, cost, allowed paths, network, and external writes. Network and external
writes are denied by the core runner contract; a separate adapter action owns
any exceptional capability.

Every Mission and Task also declares `executionRole`, `databaseMode`,
`databaseCapabilities`, `databaseScopes`, and `requiresApproval`.

| Role | Database mode | Mission capabilities | Task capabilities/scopes | Approval |
|---|---|---|---|---|
| `code-executor` | `none` | Exact nine-capability matrix, all `denied` | Both empty | false |
| `database-schema-executor` | `migration-provider` | Exact nine-capability matrix; only `denied`/`approval-required`, with at least one approval-required | Both non-empty | true |

The nine capability names are `tables`, `fields`, `indexes`, `constraints`,
`rls`, `rpc`, `triggers`, `views`, and `storagePolicies`. Never collapse them
into a single broad database-write flag.

The Schema Executor does not edit product code, connect directly to a live
database, approve its own work, or implement database runtime behavior. It
authors only the scoped declarative manifest. An authorized environment owner approves that
frozen manifest; the independent Database Migration Provider validates current
authorization and applies it; a fresh Validator checks the closed terminal
evidence. Provider-specific authorization remains separate from the core
mission's default network/external-write denial.

Mission validation is fail-closed. A missing field, zero/unbounded budget,
unsafe path, unsupported mode, or implicit authorization stops before Provider
execution.

### Manual versus autonomous

`controlMode` defaults to `manual` for existing Missions. Manual mode cannot
carry autonomy fields and never creates Main Seat or heartbeat runtime.

`controlMode=autonomous` requires `provider=studio-safe-runtime`, a current
`productHash`, the complete frozen `taskIds` set, and an `autonomyPolicy` that binds the exact Main Seat prompt,
Provider runtime version, finite retry/heartbeat limits, the complete decision
authority partition, forbidden capabilities, notification policy, and the
existing Skill-governance route. A separate run authorization binds the
Mission, prompt, Provider, run-id, grant window, actions, and false values for
network, external writes, database approval, and installation.

Main Seat is an internal decision role. It reads hash summaries and emits one
decision; it cannot execute tools directly. `auto`, `notify`, and
`approval-required` are disjoint machine policy classes. Confidence may make a
decision more conservative but cannot change its class. The Provider owns the
single snapshot, append-only hash-chained events, CAS revision, run/lane lease,
idempotent heartbeat, pause/stop/recovery, and prompt/invocation receipts.

The safe process adapter is shell-free, requires an exact executable hash, uses
a contained working directory and finite timeout, inherits no environment, and
retains only output hashes and the real exit code. It proves the local process
boundary; production Claude/Codex Agent adapters remain separately configured.
The audited Ralph run surface stays blocked while it retains unsafe permission
flags or automatic Git effects.

## Long-chain execution policy

Every Mission contains one strict `executionPolicy`:

- `maxStoriesPerBatch` is finite from 1 through 5, and any `retry`, `deferred`,
  `blocked`, or `paused` outcome stops the current batch;
- checks have three layers: focused Story checks, stable-batch checks, and full
  Phase checks including security review;
- the contract cache key is exactly `artifactMapHash + contractHash`;
- implementation lanes default to 2 and never exceed 3; read-only lanes default
  to 3 and may be raised only to the safe hard limit of 8; overlapping writes
  are denied;
- evidence reuse requires identical definition and acceptance hashes, an
  ancestor commit, an unchanged scope-product hash, and successful replay of
  the original checks;
- a missing disposable database defers only Tasks that explicitly require it.

The Run Contract Bundle is initialized once per run. It contains only the five
contract artifact identifiers and hashes, their section identifiers/hashes, and
the Story-to-section index. It never copies PRD, architecture, permission, data,
or test prose. A matching cache key and bundle hash is a hit; artifact, contract,
section-map, or run-id drift invalidates the bundle rather than silently
reinitializing it.

The check planner is pure: it emits commands and level, but executes nothing.
Every Task gets its focused checks. A stable batch boundary adds Batch checks;
a phase boundary adds Batch plus Phase checks. A changed high-risk shared path
upgrades at least to Batch. Optional `minimumCheckLevel` is a floor and can
never be auto-downgraded.

### Wave handoff

The Runner may hand a bounded ready set to the Provider Wave Scheduler. The
Provider still assigns exactly one Task to each complete Builder→focused
checks→fresh Validator lane. Implementation lanes default to two and may reach
three only for a stable Wave; the number is a hard maximum, not a fill target.

Wave eligibility additionally requires non-overlapping `scopeFiles`, semantic
conflict keys, and resource locks. Candidate PASS verdicts cannot merge. A
single Provider Integration Queue merges one branch at a time in DAG order,
recomputes product/diff/semantic hashes, reruns affected checks, and invalidates
unmerged verdicts after integration-head drift. This Runner validates the
handoff fields but does not create worktrees, launch lanes, or perform merges.

When an official finalize advances the integration branch, the Provider emits
one hash-bound `integration_head_advanced` event containing old/new base and
integration HEADs, exact changed paths, semantic conflict keys, explicitly
affected downstream Tasks, and the official finalize receipt hash. This event
invalidates every unmerged candidate verdict but preserves candidate code.
Direct scope or semantic overlap is red and requires a merge audit; declared
downstream impact is yellow and requires the complete Story matrix plus affected
regressions; no declared impact is green and requires a head rebind plus focused
check replay. Every level still requires a fresh candidate Validator before the
candidate returns to the queue. Formal integration remains sequential while
these independent refreshes run in their own worktrees.

Git hooks are notification-only. They may wake a Provider after refs move, but
cannot manufacture an official-finalize receipt, change queue/runtime state, or
retain an old PASS. The deterministic Wave Scheduler only validates the event,
computes the impact/wakeup plan, and projects the refreshed queue; a configured
Provider owns persistence and real Agent dispatch.

A write lane is preparation only when it produces real scoped product changes,
an acceptance matrix that maps every criterion to code and tests, zero-exit
focused-check evidence, and a fresh read-only Validator verdict. A read-only
inventory may inform selection but never occupies an implementation lane or
qualifies as a prepared candidate.

The Provider refills a vacant implementation lane from a fresh dependency and
conflict projection as soon as the prior candidate is durably queued or its
retry handoff is recorded. It does not wait for every lane in the Wave to
finish. The one-Task-per-lane rule still applies, and a retry/deferred/blocked/
paused result stops the affected finite batch without discarding unrelated,
already queued candidates.

Every prepared-candidate envelope binds Task/revision, base HEAD, branch,
worktree, exact changed paths, definition/scope/semantic/resource hashes,
Builder and Validator context IDs, acceptance evidence, checks, review package,
and tracked product snapshot. Reusing a worktree requires all bindings to match
and no out-of-scope changes. A mismatch is preserved and reported for boundary
review; it is never silently cleaned, deleted, or treated as current.

Candidate validation is pre-commit. Under separate explicit Git authority, the
Provider may then create one branch-local transport commit whose parent and tree
reproduce the reviewed candidate exactly. That commit is a durable transport
artifact, not PASS or merge authority. The Integration Queue applies it without
creating the official product commit, recomputes hashes, reruns affected checks,
and obtains a fresh integration Validator verdict before finalization. GitHub
push or draft PR is optional publication owned by the Local Workspace Provider;
local branch/worktree preparation never depends on a remote.

## Machine task

Each task binds:

- a stable ID and definition hash;
- explicit dependency IDs;
- exact product scope files;
- observable acceptance criteria;
- focused check commands;
- an external-only flag;
- an optional deterministic priority.
- optional `minimumCheckLevel`, `environmentRequirements`, and up to 16 bounded
  `semanticConflictKeys`.
- an optional `architectureContract` produced by the compiler, not by Runner.

`definitionHash` is the canonical SHA-256 of all declared task fields except the
hash field itself, including the optional long-chain fields when present.
Runtime status never belongs in the task definition. When conflict keys are
absent, only the Provider may derive them; Runner does not create a competing
semantic-conflict algorithm.

The immutable review package carries the complete `frozenTask` snapshot whose
`definitionHash` is recomputed before validation. When that task carries an
applicable `architectureContract`, Runner treats it as frozen upstream truth and
binds it into the package as `architectureReviewBinding`. The binding includes
stable PAGE/CAP/FLOW/INV IDs, the architecture contract hash, page ownership
hash, entrypoint hash, capability boundary hash, invariant IDs, and exact
positive/negative check receipts. Package validation recomputes this binding
from `frozenTask + checks + consecutiveRetryCount` and rejects self-consistent
forgeries that merely rewrite the binding and package hashes. Runner does not
infer routes, merge pages, rename capabilities, or derive product ownership
from implementation files.

The Validator verdict must repeat `architectureReviewBinding` exactly. A PASS
cannot omit the binding, alter its hashes, skip a PAGE/CAP/FLOW/INV stable ID,
or rely on retry closure instead of first-review positive and negative invariant
receipts. Legacy tasks without an architecture contract use
`legacy-omitted`; explicit non-UI tasks use `not-applicable` with a reason and
empty ownership/check fields. This is a generic Studio contract, not a
recruitment route table and not a second progress ledger.

Schema Executor `scopeFiles` are stricter than ordinary code Tasks: every path
must be a JSON manifest under `db/manifests/`, `database/manifests/`, or
`.studio/database-manifests/`. Product source paths, raw SQL files, migrations,
and paths outside those manifest roots fail closed.

The per-lane selector returns no more than one task; the Wave Scheduler composes
multiple non-conflicting per-lane selections without weakening this rule. It considers only `retry`, `pending`,
or `deferred`; all dependencies must be `passed` (or `schema_verified` for a
completed database migration). Retry work is selected before new pending work.
External-only, blocked, paused, active, and passed tasks are not locally
selected.

The Provider-owned database states `migration_authored`, `validated`,
`awaiting_approval`, `schema_applied`, and `schema_verified` are known stable
states, not ordinary ready states. They are never selected by the pending/retry/
deferred task selector.

Environment projection is non-persistent. If `disposable-database` is missing,
only Tasks declaring that requirement are projected as environment-blocked
`deferred`; a dependent Task remains ineligible, while unrelated ready work can
still be selected. Once available, the environment blocker is removed and the
Provider-owned deferred state can re-enter normal selection.

## Evidence reconciliation and inheritance

Prior evidence may inherit across runs only from the role-appropriate terminal
state: `passed` for code or `schema_verified` for database schema. The prior
PASS must bind the exact definition hash, acceptance hash, scope-product hash,
relevant Story section-reference hash, ancestor commit, and original check
commands. The current run must replay every check with exit code zero. Any
drift produces an explicit `invalidated` decision and returns the Task to
pending; existing code or an old PASS claim alone never qualifies.

## Immutable review package

The runner builds a package containing task ID, definition hash, base SHA,
product hash, diff hash, exact scope, indexed acceptance criteria, and
structured check evidence. Check evidence contains command, integer exit code,
timestamp, and output hash; raw stdout/stderr is not an acceptance artifact.

The package carries its own canonical hash and requires a Validator that is:

- in a new isolated context;
- read-only over product sources;
- reviewing before a product commit exists.

The package additionally binds distinct `executorContextId` and
`validatorContextId`, the tracked product hash before invocation, and a
canonical `validatorInvocationHash`. The verdict must repeat those bindings and
report the same tracked product hash after validation. These checks prevent
same-context or mutation claims from satisfying the local contract, but the
external Provider remains responsible for real process isolation and read-only
enforcement.

The verdict must repeat every binding. Current product hash must still match the
package. A `PASS` covers every acceptance criterion exactly once, cites known
evidence, has no review items, and cannot override a non-zero check. `RETRY`
contains a failed criterion and at least one actionable review item. `DEFERRED`
has a temporary reason but no hard-blocker claim. `BLOCKED` identifies a real
hard-blocker category and reason.

`ReviewGateDecision` is the only local completion authority facade. The
`can-complete`, `can-commit`, and `can-finalize` projections all reuse
`validate_review_package` and `validate_verdict`, then bind the same
decision hash. Missing verdicts, unavailable reviewers, raw check output,
same-context validation, mutable product access, non-zero checks, open review
items, and product/hash drift all deny the gate. This facade does not persist
state, start an Agent, operate Git, or enable an unconfigured production Agent
adapter; it only makes the Provider-supplied evidence fail closed before
completion, commit planning, or finalize handoff.

Lifecycle hook events are review-gate relevant but not review authority:
`TaskCompleted`, `Stop`, `SubagentStart`, `SubagentStop`, and `ConfigChange`
must all route through the same evidence gate. `TaskCompleted` without a PASS
verdict must block; `Stop` without a PASS verdict must block; direct status
completion or a direct status write must be rejected before it can complete or
finalize a task. `SubagentStart` dispatches fresh reviewer context with
task/source/product hashes and the frozen task; `SubagentStop` binds reviewer
evidence, verdict hash, and review-package hash. `ConfigChange` is review
policy relevant: disabling the review gate, reviewer dispatch, or hook
enforcement by config is forbidden and must fail closed; disable review gate
requests reject, and disabled reviewer dispatch requests reject. Provider configuration
drift or policy hash drift invalidates review rather than preserving an old
PASS.

When the provider reviewer is absent, the provider cannot synthesize PASS
without reviewer evidence. A local fixture cannot imply production reviewer
authority, and completion APIs must expose the reviewer absence reason. The
unconfigured production Agent adapter remains unavailable even if local fixture
checks pass.

Provider without reviewer PASS reject is the required behavior, and reviewer
unavailable reason diagnostics must be visible on the completion facade.

The Validator evaluates every acceptance criterion in one pass even when one
criterion already fails; it must not use early return to reveal one issue per
attempt. On the first consecutive `RETRY`, the next Builder submission includes
all review-item repairs plus a whole-Task scan for the same failure pattern. On
the second consecutive `RETRY`, the Provider applies
[the root-cause closure gate](retry-root-cause-closure.md). The next immutable
package must bind the root-cause audit, rebuilt full acceptance matrix, real
business-entry trace, role-state-permission matrix, same-pattern scan, all
review-item repairs, and residual risks. Missing or incomplete closure evidence
fails before Validator invocation and does not consume another formal attempt.
This escalation prevents literal one-item patch loops while preserving the
original frozen acceptance standard.

## Recovery

Interrupted `building` or `validating` work becomes `deferred` only if both
expected Git HEAD and scope still match. Any drift becomes `paused`; never infer
that partial work passed. Other stable statuses remain unchanged.

The broad runtime status is not sufficient to recover the Validator/finalizer
handoff. Apply [the verdict-to-finalize recovery contract](verdict-finalize-recovery.md).
The Provider must distinguish `review_ready`, `validator_running`,
`verdict_recorded`, and `finalizing` using durable receipts and finite leases.
A dead Validator with no verdict returns to `review_ready`; a recorded verdict
with no terminal finalize receipt returns to `verdict_recorded`. Finalization
must consume a persisted verdict artifact or closed pipe, never interactive
open-ended stdin. Replaying the same bound verdict is idempotent.

When the official Git-entry snapshot and every frozen binding still match, a
verdict-transport or finalize failure does not invalidate Builder work or
successful checks. Resume only the missing stage. Binding drift still fails
closed and follows normal package invalidation.

The recovery envelope binds expected/current HEAD and scope hashes and preserves
the exact changed paths and review items. Recovery therefore resumes known work
instead of discarding the Validator's previous findings or guessing from a bare
status string.

Recovery also preserves monotonic attempt and invocation history. Pause,
manual requeue, lease expiry, or a dead Validator never resets the previous
attempts or relabels a later invocation as attempt 1. Preflight failures may be
excluded from retry escalation, but remain durable diagnostic events.

The Provider keeps its control plane and every mutable test derivative outside
the formal product evidence surface. Provider-owned `.omc`/`.omx` session
metadata, leases, logs, browser profiles, and transpiled test output do not
authorize a product amendment. Candidate lanes never write the formal
worktree; Validator input is immutable; each test invocation gets a unique
output directory and resource lease. Concurrent commands may not share a
deletable `.test-build`, browser profile, or port allocation.

Skill text alone does not implement these guarantees. Provider conformance
requires executable lease, receipt, isolation, monotonic-history, and recovery
tests. Until those pass, status reports distinguish `contract updated` from
`Provider implementation active` and never claim the failure class fixed.

Provider-specific requeue, reconcile, inherit, or event commands stay behind
the Provider adapter. The runner may validate a bridge request but does not
persist it.

## Two-commit path

Only a structured literal `PASS` may produce this plan; `RETRY`, `DEFERRED`,
`BLOCKED`, and `PAUSED` never create Commit A/B authority. After that `PASS`,
the commit plan uses the review gate decision and plans exactly two disjoint
commits:

1. Commit A contains the sorted exact candidate files, each proven equal to or
   below one declared Task `scopeFiles` entry; directory scopes authorize their
   descendants but are never copied into the Git path plan as placeholders. It
   binds the review-package/verdict hashes, frozen base, candidate product hash,
   and candidate diff hash. Its Lore
   message must carry exact Task-ID, Change-ID, preallocated Receipt-ID, and
   Verdict-Hash lines. For a Schema Executor it is labeled
   `migration-artifact`, not product.
2. Commit B contains only control metadata/receipt paths, depends on Commit A,
   and binds the same receipt and verdict. Its message names Commit A, and the
   final receipt repeats Commit A SHA plus the frozen Task, Change, receipt,
   verdict, candidate-product, and candidate-diff bindings.

Post-commit evidence is validated without changing Git: Commit A must be based
on the frozen base and reproduce the candidate product/diff; Commit B must be
the direct child of A, contain exactly the planned metadata paths, and preserve
the candidate product hash. A verdict-hash mismatch or any product mutation
between A and B fails closed.

The plan performs no Git operation. Path overlap fails closed. The Provider or
coordinator applies the plan only under separate explicit Git authorization.

Role-protocol checks sequence who may request Builder, Validator, Coordinator,
commit, and finalize actions. They are not completion authority; every such
action must still consume the shared `ReviewGateDecision` facade before it can
claim candidate completion, commit readiness, or finalize readiness.
