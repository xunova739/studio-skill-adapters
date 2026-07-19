# Validator verdict and finalize recovery

## Purpose

Prevent a run from remaining visibly `validating` after the Validator or
finalizer process has exited. The safety boundary stays fail-closed: recovery
never invents a verdict, weakens a hash binding, or marks a Task passed.

This contract governs the handoff between an immutable review package, a fresh
read-only Validator verdict, and official finalization. The configured Provider
owns persistence and process control; Studio Runner validates the receipts and
chooses the safe recovery stage. It does not create a second run ledger.

## Required stage projection

The Provider must expose these stages, or an equivalent projection backed by
the same durable receipts:

1. `review_ready`: the immutable review package exists and its bindings match.
2. `validator_running`: a fresh read-only Validator holds a finite lease.
3. `verdict_recorded`: a complete structured verdict is durably stored and
   hash-bound to the review package.
4. `finalizing`: official finalization holds a finite lease and consumes the
   recorded verdict.
5. `passed`, `retry`, `deferred`, or `blocked`: a terminal verdict and its
   official receipt have been recorded.

A legacy Provider may continue to display a broad `validating` status, but its
events and receipts must still distinguish these stages. A bare status string
is never evidence that a Validator or finalizer is alive.

## Verdict handoff

- The Validator result must be written to a bounded, hash-bound result artifact
  before finalization starts. Chat text alone is not a durable handoff.
- Finalization consumes that exact artifact or a closed pipe/file descriptor.
  It must never start with an interactive, open-ended stdin waiting for a human
  or Main Seat to paste JSON.
- Missing input, malformed JSON, premature EOF, verdict/package mismatch, or
  hash drift exits non-zero before any passed state or Git effect.
- A valid verdict artifact is immutable. Replaying the same artifact is
  idempotent: it either resumes the unfinished finalization or returns the
  already-recorded terminal receipt.
- A `PASS` artifact grants no authority until official finalization validates
  every binding and records its receipt.

## Lease and failure reconciliation

Both `validator_running` and `finalizing` require a finite lease, process or
invocation identity, start time, and heartbeat/expiry policy. Status inspection
must reconcile the lease against real process state.

When a process exits or its lease expires:

| Durable evidence | Safe projection | Next action |
|---|---|---|
| review package only | `review_ready` | start one fresh Validator |
| Validator invoked, no complete verdict | `review_ready` | preserve package; retry fresh Validator |
| complete bound verdict, no finalize receipt | `verdict_recorded` | replay idempotent finalization |
| finalizer started, no terminal receipt | `verdict_recorded` | record failure diagnostics; replay finalization |
| terminal receipt exists | terminal receipt status | return the receipt; do not repeat work |

The Provider must record the non-zero exit, timeout, malformed input, or missing
receipt as an actionable event. It must not leave a dead process projected as
`validator_running`, `finalizing`, or an undifferentiated active `validating`.

## Evidence-preserving recovery

Before reusing the review package, recompute the official Git-entry snapshot
algorithm documented by that package. If expected HEAD, Task definition,
scope, review-package hash, runtime security bindings, and changed snapshot all
match:

- do not modify product files;
- do not rerun Builder development;
- do not regenerate the machine PRD or Task;
- do not repeat already successful checks solely because verdict transport or
  finalization failed;
- restart only the missing Validator or finalization stage.

Any binding drift invalidates the affected verdict/package and routes through
normal recovery. Drift never authorizes silently rebinding an old PASS.

## Formal workspace and test isolation

The Provider must keep control-plane state from becoming product evidence.
Provider session files, model memory, leases, heartbeats, logs, browser
profiles, transpiled tests, and other generated runtime files belong outside
the formal product worktree, or under paths that were explicitly ignored and
hash-bound before the Task started. Adding those paths to a Story `scopeFiles`
list merely to silence drift is forbidden.

The formal integration worktree has one writer lease. Candidate lanes use
independent worktrees, and a read-only Validator uses an immutable checkout or
snapshot that no Builder, candidate lane, test command, hook, or session
bootstrap can mutate. Review freeze therefore protects both product files and
the package-bound test inputs.

Every command that creates derived test output receives an invocation-specific
temporary directory. Two commands must never concurrently delete, compile
into, or run browser fixtures from the same `.test-build`, coverage directory,
browser profile, port allocation, or equivalent mutable resource. Resource
leases are part of scheduler conflict detection, not an after-the-fact retry.

If a known Provider-owned file nevertheless appears outside Story scope, treat
it as control-plane contamination rather than a product requirement:

1. stop new writers and preserve diagnostics;
2. prove the file was generated by the Provider and contains no product work;
3. quarantine it outside the product worktree through the Provider recovery
   path;
4. recompute the official snapshot; and
5. resume the same Task and run-id when all frozen bindings still match.

Do not amend the product PRD, add a new run-id, reset the Task, or consume a
formal review attempt solely because Provider-owned metadata polluted the
worktree. A genuine out-of-scope product edit still follows the normal paused
boundary and amendment rules.

## Monotonic attempt and invocation history

Manual requeue, pause recovery, lease expiry, or process restart must not reset
historical counters. Preserve a monotonically increasing invocation sequence
and the prior verdict-bearing attempt history for each Task revision. A
preflight rejection may remain excluded from the formal retry escalation count,
but it still receives a durable invocation/event identity for diagnosis.

Status and handoff reports show both the current stage and cumulative history.
They must not relabel a fourth Validator invocation as `attempt 1` after a
requeue, because that hides repeated failures and defeats the root-cause gate.

## Provider conformance gate

This reference is a contract, not an implementation. Updating or installing
the Skill does not retrofit a running Provider. A Provider may claim this
failure class fixed only after its executable implementation and automated
tests prove all of the following:

- atomic verdict persistence before Validator exit;
- finite validator/finalizer leases and dead-process reconciliation;
- idempotent verdict replay into finalization;
- formal-worktree, control-plane, test-output, and browser-resource isolation;
- one-writer enforcement for the integration worktree; and
- monotonic attempt/invocation history across pause and requeue.

Until that conformance evidence exists, report `contract updated; Provider
upgrade pending` rather than claiming the active run is protected. Existing
runs use the explicit recovery table above and must not be assumed to inherit
new behavior from Skill installation alone.

## Status reporting

Business-readable status must state the actual stage and missing receipt, for
example: `review package ready; no Validator verdict recorded` or `PASS verdict
recorded; finalize receipt missing`. It must not say only `validating` when no
relevant process or lease is alive.
