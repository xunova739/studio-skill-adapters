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

## Status reporting

Business-readable status must state the actual stage and missing receipt, for
example: `review package ready; no Validator verdict recorded` or `PASS verdict
recorded; finalize receipt missing`. It must not say only `validating` when no
relevant process or lease is alive.

