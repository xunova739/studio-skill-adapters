# Action contract

## Selection

The Router returns one canonical action. No requested action means `inspect`.
Unknown, compound, or conflicting action names fail closed.

Before action selection, `select_workflow_weight` chooses the lightest contract
from explicit task-shape facts:

- Lite: an authoritative small bug/direct change in one business module and 1-3
  scoped files, with `businessBoundaryChange=false`, and no contract change,
  high risk, database change, research question, or continuous run.
- Standard: a boundary bug requiring a Mini Spec, new requirement, contract
  change, missing authority, cross-module work, or any shape not proven safe
  for Lite.
- Full: explicit continuous run, database Schema change, high-risk work, or an
  approved research-question ID. Researcher is present only for the last case.

This classification does not create role events or a run store. Long-chain
contract caching, batch gates, parallel read-only lanes, and metrics remain in
Runner/Provider, never in the Router.

Every non-inspection action requires `explicit: true`. Validation authorizes a
handoff; it does not execute the action and does not grant the downstream owner
more permissions than its own contract allows.

Before classifying, read `change-triage.md`. File count cannot make a permission,
state, data-semantic, RPC, notification, file-lifecycle, or external-system
change Lite. If tracing reveals one of those facts after selection, stop and
reclassify before editing.

## Permissions and prerequisites

| Action | Minimum prerequisite | Handoff |
|---|---|---|
| `inspect` | None | Router, read-only |
| `discover` | Explicit request or unresolved business boundary | `demand-discovery` |
| `specify` | Explicit PRD request or completed discovery brief | `pm-spec` |
| `research` | Approved research-question ID | Researcher |
| `plan` | Explicit request and authoritative spec | Planner |
| `prepare-change` | One Task-ID | Coordinator |
| `execute-one` | One Task-ID | Executor |
| `verify` | Immutable review package | Fresh isolated Validator |
| `finalize` | Fresh structured PASS evidence | Coordinator |
| `bootstrap-context` | Explicit preview/apply request | Context Adapter |
| `bootstrap-control` | Explicit preview/apply request | Provider Adapter |
| `bootstrap-full` | Explicit staging preview/apply request | Provider Adapter |
| `configure-agent-center` | Separate explicit request | Provider Adapter |
| `deploy` | Explicit external authority | Deploy Adapter |
| `run` | Explicit bounded mission | `studio-runner` |
| `resume` | Explicit run-id | `studio-runner` |

## Finalize evidence

Finalization requires a PASS from an isolated Validator that kept product source
read-only and did not commit. Evidence binds Task-ID, definition hash, product
hash, exact diff hash, verdict hash, and at least one fresh machine check. Each
check records command exit code `0`, check time, and output hash. Missing fields
or any nonzero check fail closed.

Definition, artifact, product-scope, or diff drift invalidates downstream PASS
state. Retry returns to the Executor; a user pause or cancellation never changes
an incomplete task into PASS.

## State cursor

`.studio/project-state.json` is a small Router cursor, not a task ledger or run
store. Only `write_project_state` may write it. First creation uses revision `0`
and no expected hash. Later writes provide the SHA-256 of the exact current file
and advance the revision by exactly one.
