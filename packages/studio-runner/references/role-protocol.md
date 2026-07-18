# Full single-model role protocol

## Business purpose

Full mode may use the same underlying model for several jobs, but it must not
give one context all powers at once. The contract separates who may define the
work, investigate an approved unknown, change the product, judge the result,
and close the record. Model identity is not the trust boundary; the frozen
artifact hash, context ID, path allowlist, machine checks, and event transition
are the trust boundary.

`scripts/role_protocol.py` is a pure contract module. It does not launch an
agent, create a branch, commit, publish, persist events, or create another
runtime ledger. The configured Provider owns contexts and append-only runtime
events; Studio Runner validates those events before accepting their projection.

## Workflow weight

- Lite and Standard return `roleEvents: []`. They do not create a role ritual,
  role runtime state, or a second ledger.
- Full emits a bounded role/action plan. Every planned handoff includes the
  exact `inputArtifactHash` and context ID supplied by the caller.
- Researcher exists only when at least one approved `researchQuestionId`
  exists. A Researcher context, output path, action, or input hash without that
  question contract fails closed.

## Permission matrix

| Role | Allowed action/output | Explicitly denied |
|---|---|---|
| Planner | `specify` and `freeze`; exact PRD, architecture, and task artifact paths | Product or test changes, verdicts, commits, finalization, publishing |
| Researcher | `research`; exact optional research artifact and exact approved question IDs | Product changes, unapproved/general research, verdicts, commits, finalization |
| Code Executor | `execute-one`; exact current code Task scope, with `databaseMode=none` | Schema/manifest changes, database capabilities, out-of-scope writes, `PASS`, commits, finalization, publishing |
| Database Schema Executor | `execute-one`; approved-root declarative manifest JSON only, with `databaseMode=migration-provider` | Product code, SQL files/commands, migration apply, credentials, self-approval, commits, `PASS`, finalization |
| Validator | `verify`; exact verdict path or disposable sandbox descendants | Product writes, product commits, fixes on behalf of Executor, same-context PASS |
| Coordinator | `prepare-change`, `commit-product`, `commit-metadata`, `finalize`; exact bound paths | Product implementation, self-validation, publishing |

`commit-product` authorizes the Coordinator to commit the already validated
Task scope; it does not authorize changing those files. `commit-metadata` and
`finalize` are Coordinator-exclusive and are limited to the declared metadata
paths. No role receives a publish/push action from this contract.

## Full handoff order

The initial plan is:

```text
Planner specify
→ Researcher research                 # only with researchQuestionIds
→ Planner freeze
→ Coordinator prepare-change
→ Code Executor or Database Schema Executor execute-one / candidate_ready
→ fresh Validator verify
→ Coordinator commit-product
→ Coordinator commit-metadata
→ Coordinator finalize
```

Validator `RETRY` returns to `Executor execute-one`. `DEFERRED` may resume at
Executor when the temporary condition clears. `BLOCKED` is terminal inside
this pure projection and requires an external boundary decision; it is not a
synonym for an implementation failure.

The state projector lists every legal edge. Unknown roles, unknown actions,
unknown statuses, out-of-order events, duplicate event IDs, and artifact-hash
drift are rejected. There is no fallback transition.

## Validator PASS gate

Before applying the gate, the Validator follows the evidence-led adversarial
review contract: it attempts counterexamples across logic, state, permissions,
concurrency, recovery and introduced architecture coupling, while treating
"bad code" only as a hypothesis. Findings without exact code evidence and a
reproducible or complete causal path are rejected as confirmation bias.

A Validator may return `PASS` only when all of the following are true:

1. its context ID is the contracted Validator context and differs from the
   Executor context;
2. `isolatedContext` and `productSourceReadOnly` are both true;
3. its writes are limited to the exact verdict path or a declared disposable
   sandbox root;
4. every required machine-check command is present in contract order, has a
   structured output hash, and exits zero;
5. tracked product hashes before and after validation are identical;
6. the event repeats the exact Task ID and role-input artifact hash.

Neither execution role has a legal `PASS` status. It can only produce a
`candidate_ready`, `DEFERRED`, or `BLOCKED` event. Consequently, missing checks,
same-context review, a non-zero command, product mutation, or a narrative claim
cannot be upgraded into PASS by model judgment.

## API surface

- `build_role_contract(...)`: normalizes a permission contract, including the
  frozen `executionRole`, `databaseMode`, capabilities, scopes, and approval
  requirement. Lite/Standard
  keep only the empty role projection; Full requires all path, context, check,
  question, and input-hash bindings.
- `plan_role_events(contract)`: returns the pure Full handoff projection and
  performs no persistence.
- `validate_role_action(...)`: checks role, action, context, path, and optional
  research-question authority without executing the action.
- `build_role_event(...)` / `validate_role_event(...)`: create or validate a
  strict event with no unknown fields.
- `transition_role_state(...)` / `validate_role_stream(...)`: project the
  ordered state machine. `require_complete=True` rejects an incomplete stream.

Every Full event repeats the five execution-role fields. A role/type drift is
rejected even when Task ID, context ID, and paths still match. Schema Executor
scope is limited to JSON under `db/manifests/`, `database/manifests/`, or
`.studio/database-manifests/`; its check contract rejects SQL clients and apply
commands. External approval and a Database Migration Provider remain separate
actors: the Schema Executor authors, the approver approves, the Provider checks
authorization and applies, and the fresh Validator accepts only closed evidence.

The Provider should store the validated event returned by this module, not the
untrusted input event. Product, verdict, and metadata hashes still remain bound
by the broader Runner review and two-commit contracts.

## Negative evidence covered

The table-driven fixture rejects Planner/Researcher product writes, Researcher
without questions, Executor out-of-scope writes/self-PASS/publish, Validator
same-context or mutable-product PASS, missing/non-zero checks, Validator product
writes, non-Coordinator finalize/commit attempts, metadata scope escape, input
hash drift, unknown status/action, duplicate event IDs, and out-of-order
transitions.
