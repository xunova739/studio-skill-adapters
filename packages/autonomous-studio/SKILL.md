---
name: autonomous-studio
description: >-
  Inspect an existing software project's lifecycle contracts and choose exactly one safe next action. Use when the user asks in Chinese or English what stage a project is in, what to do next, how to continue from an existing PRD or task set, or how to route a bounded development, verification, context-bootstrap, provider-bootstrap, or deployment request. This Skill is a read-first Router: it does not run or resume continuous automation, install hooks, modify global configuration, commit, push, merge, or deploy by default; explicit continuous run or run-id recovery belongs to studio-runner.
---

# Autonomous Studio Router

Treat this Skill as lifecycle navigation, not as a Worker, installer, daemon, or
project-status database.

## Invariants

- Default to `inspect`. Inspection must not create `docs/`, `.studio/`, hooks,
  branches, commits, processes, or network requests.
- Resolve the project's existing authority before proposing new files. Prefer
  established `.planning/` and `.specs/` contracts; never create a parallel
  `docs/` contract root merely because the recommended layout uses one.
- Select and validate exactly one action per turn.
- Keep task definition in one editable source. Reject competing editable task
  ledgers; allow only explicitly marked generated projections.
- Route execution to the owning Worker or Adapter. Do not copy its procedure
  into this Router.
- Treat missing, malformed, stale, or conflicting evidence as incomplete.

## Route one action

1. Read project `AGENTS.md` and its authority order when present.
2. Use `scripts/studio_action.py` to discover the artifact map. Do not create
   any proposed path during discovery.
3. Read [change depth triage](references/change-triage.md), then call
   `select_workflow_weight` with explicit scope, single-module, business-boundary,
   contract, risk, database, research-question, and continuous-run signals. Use
   the lightest sufficient Lite, Standard, or Full contract; this choice creates
   no runtime state.
4. Call `decide_action` with the user's single requested action. An absent
   action resolves to `inspect`.
5. Call `validate_action_request` before any handoff. Every action other than
   `inspect` requires an explicit user request.
6. Load only the reference needed for the selected action, then hand off to the
   existing Worker, Context Adapter, Provider Adapter, Validator, Coordinator,
   Deploy Adapter, or `studio-runner`.
7. Report the selected action, authority artifacts, unmet prerequisites, and
   the owner of the next step. Do not perform a second action in the same turn.

## Action ownership

| Action | Owner |
|---|---|
| `inspect` | This Router; read-only |
| `discover` | `demand-discovery`; clarify the problem, workflow, and business facts before PRD |
| `specify` | `pm-spec`; full-chain product decision and PRD Worker |
| `research` | Existing Researcher capability |
| `plan` | `spec-to-contract` for an approved PRD; otherwise the existing Planner |
| `prepare-change`, `finalize` | Coordinator |
| `execute-one` | Existing Executor capability |
| `verify` | Fresh isolated Validator |
| `bootstrap-context` | Context Adapter |
| `bootstrap-control`, `bootstrap-full`, `configure-agent-center` | Ralph Harness Provider Adapter |
| `deploy` | Deploy Adapter with explicit authority |
| `run`, `resume` | `$studio-runner`; explicit run or run-id only |

## Adjacent capability handoffs

Keep these capabilities independent; route to them instead of copying their
procedures into this Router:

- Route unclear problem ownership, user goals, workflow boundaries, exceptions,
  business-fact modeling, or table convergence to `demand-discovery`. It produces
  a discovery brief, not a PRD or physical database design. Once the material
  business ambiguities are resolved, hand the brief to `pm-spec`.
- Route repository/system mapping to `agents-map`. It must reconcile existing
  source, Migrations, SQL/RLS/RPC tests, build configuration, and authority
  documents before using task status; `pending` is not evidence that code is absent.
- Route an approved or explicitly current PRD that needs Story IDs, dependencies,
  `scopeFiles`, acceptance criteria, checks, environment modes, or a machine DAG
  to `spec-to-contract`. It compiles the one canonical task source; it does not
  implement product code or create a second runtime ledger.
- When normal, recovery/correction, and downstream flows share workflow task
  types, states, events, errors, or aggregate identities, require
  `spec-to-contract` to give them one semantic key and consumer-closure
  acceptance. During run/resume, `studio-runner` turns discovered value drift
  into a hash-bound cross-Lane event that blocks PASS until repaired and freshly
  validated; a chat warning is not sufficient evidence.
- Route long forms, auto-save, refresh/cross-device recovery, sensitive draft data,
  file restoration, or dual-layer draft decisions（长表单、双层草稿）to `pm-spec`
  before planning. The Router must not guess browser persistence, database draft
  lifecycle, conflict semantics, or cleanup rules; approved semantics then go to
  `spec-to-contract`.
- Route an approved OneDay/WebContainer/OneDay Cloud compatibility or company
  rollout request to `1d-platform-dev`. Local readiness and company execution
  remain separate actions, and missing company authority stays deferred.
- Route an explicit bounded request to iteratively improve an existing codebase
  or Skill against a confirmed sealed benchmark to `studio-self-improve`. It
  freezes finite experiment limits and uses `studio-runner`/Provider evidence;
  ordinary features, bug fixes, cleanup, or vague “keep optimizing” requests
  stay in their normal workflow.
- Route an optional explanatory flow or architecture visual to
  `excalidraw-diagram` when that project-local Skill is available. A diagram is
  a communication artifact and never a prerequisite for coding or verification.
- Route candidate-diff over-engineering review to `ponytail-review` when that
  independent capability is configured. It belongs after Builder focused checks
  and before the fresh Validator; `ponytail-audit` is a bounded phase-level audit,
  not a per-Story gate. Neither one reviews correctness or security.
- Route post-change security review to the configured security Reviewer. Prefer
  a change-scoped differential review with history/blast-radius evidence; use
  static analysis at high-risk phase/release gates rather than restarting a full
  repository audit after every Task.

An explicit “全自动执行/自动继续” request selects `run` only when it carries a
frozen bounded Mission; recovery selects `resume` only with a run-id. A vague
desire for automation remains `inspect` and reports the missing Mission or
authorization instead of starting a heartbeat, daemon, or Provider process.

## State boundary

`scripts/studio_action.py::write_project_state` is the sole writer of
`.studio/project-state.json`. It uses revision-checked compare-and-swap. Project
Control, Provider run state, Git, product contracts, and task definitions remain
separate facts and must not be copied into this cursor.

## References

- Read `references/action-contract.md` for action permissions, prerequisites,
  evidence invalidation, and handoff rules.
- Read `references/artifact-contracts.md` when an existing project has
  `.planning/`, `.specs/`, `docs/`, or machine task manifests that could conflict.
