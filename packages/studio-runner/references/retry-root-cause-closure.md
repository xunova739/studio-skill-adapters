# Consecutive retry root-cause closure

## Why this gate exists

Repeated review failure usually means the acceptance model is incomplete, not
that the last patch was too small. A sequence such as data repair, state repair,
production-entry repair, and role-permission repair is one systemic miss when
those surfaces belong to the same user journey. Consuming another Validator
attempt without rebuilding that model wastes the finite review budget.

This gate applies before the next review package after two consecutive
`RETRY` verdicts. It is a preflight: a rejected closure does not invoke a
Validator and therefore does not consume another formal attempt.

## Required closure

The Provider supplies `consecutiveRetryCount` and a hash-bound `retryClosure` to
`build_review_package`. At count two or greater, the package is rejected unless
the closure contains all of the following:

Start from `assets/retry-closure.template.json`; expand the acceptance matrix to
the exact frozen criterion count and replace every placeholder with real evidence.

1. **Root-cause audit** — identify the shared failure pattern, its root causes,
   why earlier review missed it, and the systemic repair. Do not restate the
   latest review item as the root cause.
2. **Complete acceptance matrix** — map every frozen acceptance criterion once
   to implementation references and successful check IDs. Partial matrices and
   unknown checks fail closed.
3. **Business-entry trace** — trace the real caller or user entry through state,
   data, task, notification, and observable result. If the Task truly has no
   business entry, mark it not applicable with a concrete reason.
4. **Role-state matrix** — cover the roles, scopes, states, actions, and expected
   outcomes affected by the Task. Include allowed, denied, cross-scope, missing-
   identity, replay, and stale-version behavior when applicable.
5. **Same-pattern scan** — list adjacent callers, consumers, RPCs, state
   transitions, permissions, and tests inspected for the same defect class.
   Every item must be either repaired or evidenced clear before resubmission.
6. **Review-item repairs** — bind every prior actionable item to repair evidence.
7. **Remaining risks** — disclose bounded residual risk; an empty array means no
   known residual risk, not that the repository is globally ideal.

`scopeFiles` remains the write boundary, never the read boundary. A missing
write path follows the scope-gap/amendment contract; it must not be hidden by
declaring an upstream or downstream surface out of scope for understanding.

## Applicability discipline

`businessEntryTrace` and `roleStateMatrix` may be `not-applicable` only with a
specific reason and no fabricated entries. The fresh Validator challenges that
claim against the Task, direct callers, consumers, permissions, and contracts.
For B-end workflow, database, RPC, UI command, or notification Tasks, these
dimensions are normally applicable.

## Validator handoff

The fresh Validator receives the closure inside the immutable review package.
It still independently evaluates every acceptance criterion and may reject an
unsupported closure. The closure is Builder/Provider evidence, not a PASS and
not permission to weaken the frozen acceptance standard.

## Failure pattern example

A restore RPC can be internally correct yet still fail the Task when:

- the production upload/command entry never calls it;
- restored state and downstream task type disagree;
- one authorized role is missing while an administrator path works;
- cross-scope actors gain access;
- replay or stale-version paths leave partial facts.

After two retries these are one end-to-end acceptance problem. The next
submission must trace the whole journey and role-state matrix together rather
than waiting for separate Validator attempts to reveal each surface.
