# Studio pull protocol

## Purpose

The pull protocol gives Studio one neutral contract for asking a Provider what
can happen next and for receiving a bounded `StudioActionResult`. It is
Loom-inspired only in the sense that the next step is pulled from a structured
result; it remains Studio-native by keeping run state, queues, operations, and
ledger ownership inside the configured Provider.

The contract is pure:

- no runtime state is created;
- no second progress ledger is maintained;
- no dependency, adapter, or operation is invoked;
- `continue` and `submit` are the only action verbs.

## Action submission

`action-submission.schema.json` accepts exactly one user or runner intent:

- `continue`: ask for the next bounded Studio action;
- `submit`: submit the requested response or repaired field envelope.

Every submission binds `runId`, `taskId`, `expectedGitHead`, `contractHash`,
read sources, read delivery receipts, target delivery receipts, an opaque
payload object, and `submissionHash`.

`requestRef` proves which StudioActionResult the submission answers:

- `resultId`: the returned result identifier;
- `actionResultHash`: the exact `studioActionResultHash`.

An `actionId` alone is not enough to prove correspondence.

When validating against a result, the submission context must match the result
context exactly: `runId`, `taskId`, `expectedGitHead`, `contractHash`, and
`sources`. A correct `requestRef` hash cannot authorize a submission that has
swapped to a different run, task, commit, contract, or source set.

## StudioActionResult statuses

`StudioActionResult.status` is an exact enum:

- `next_action_ready`: includes `nextAction`, precise write targets, and a
  submission contract;
- `user_gate`: includes `userGate`;
- `active_operation`: includes Provider operation receipt identity;
- `repair_required`: includes the precise repair envelope;
- `deferred`: low-signal or temporarily ineligible, with `deferredReason`;
- `done`: current pull action is complete;
- `blocked`: actionable external blocker list only;
- `failed`: terminal failure details.

Low-signal output is not a blocker. If the result cannot name an actionable
target and next action, it must be returned as `deferred`.

## Read requirements

Structured contract artifacts may be read either in full or by field-level
`readGroups`. If `mustReadFull` is true, `readGroups` must be empty. If
`mustReadFull` is false, the required field groups must be listed.

Source files that can affect implementation behavior must be read in full:

- `code`
- `test`
- `dependency`

Those source kinds require `mustReadFull: true` and cannot use `readGroups`.

## Delivery receipts

Source requirements are not delivery evidence. A submission must separately
include `readReceipts`:

- full source kinds use `fullRead: true`;
- structured contract field reads use `deliveredGroupIds`;
- receipt path, source kind, and content hash must match the requested source.

For field reads, `deliveredGroupIds` must exactly equal the requested group IDs.
Extra undeclared groups are rejected because they silently widen pre-response
context.

For visible user gates, `validate_pre_response_delivery(result, submission)`
must pass before asking the visible question. It checks the user gate result
hash, the referenced result ID, and every required full read or read group.

## Write targets

`next_action_ready.nextAction` declares `writeTargets`. Each target has:

- `targetId`;
- repository-relative `path`;
- `mode`;
- `required`.

`nextAction.submissionContract.requiredTargetIds` must exactly match the
`targetId` values whose targets are marked `required`. Submissions then provide
`targetReceipts` that prove the required target IDs were submitted against the
same path and mode. Write target paths are unique.

## User gate

`user_gate` supports a pre-response read gate. When `gateKind` is
`pre_response_read`, the result must set both:

- `preResponseReadGate.required: true`
- `preResponseReadGate.readBeforeResponding: true`

The read gate carries the same source requirement shape as the main result.

## Repair envelope

`repair_required` must include:

- `fingerprint`: hash of the repair issue;
- `targetId`: exact target identifier to repair;
- `path`: repository-relative target path;
- `field`: exact field to repair;
- `writeScope`: repository paths and patch mode;
- `resubmit`: exact `continue` or `submit` action plus required fields.

Literal review-item-only patches are not enough. The target, field, write scope,
and resubmission requirements are part of the machine contract.
`result.action` must match `repair.resubmit.action`. The follow-up submission
must include a `targetReceipt` matching the repair `targetId`, `path`, and mode,
and its payload must contain every `resubmit.requiredFields` entry.

## Enforcement

The schemas describe closed structural JSON surfaces; they are not sufficient
semantic validators. Every Adapter must also invoke
`scripts/action_result_contract.py`, which is the machine enforcement layer: it
normalizes envelopes, rejects unknown fields, enforces status-specific
requirements, validates read policy, rejects low-signal blockers, and verifies
hash binding. It also validates result-bound submissions and pre-response
delivery before a user-facing question is shown.
