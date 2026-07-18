<!-- generated projection; do not edit -->
# Autonomous Studio Refactor Tasks

Canonical source: contracts/tasks.json

This page contains stable definitions only. Attempt, status, retry, result, and commit state belong to the Provider run.

## RF-001

- Priority: 1
- Depends on: none
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: story
- Semantic conflict keys: derived
- Scope: tools/source_inventory.py, tools/safe_secret_scan.py, docs/evidence/, docs/security-and-source-baseline.md
- Definition hash: 63512d7cf917a1cbbe78631fb7596d69e47ac4756ee59266b13f4ed10f616701
- Acceptance:
  - Four read-only sources have deterministic baselines
  - Secret-risk output contains paths, categories, and counts only
  - The original donor and its history remain blocked; only a separately scanned clean bundle may later receive explicit local installation or publication authorization
- Checks:
  - python3 -m unittest discover -s tests -p 'test_source_inventory.py' -v
  - python3 -m unittest discover -s tests -p 'test_safe_secret_scan.py' -v

## RF-002

- Priority: 2
- Depends on: RF-001
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: story
- Semantic conflict keys: derived
- Scope: packages/autonomous-studio/, project-context/, adapters/claude-code/
- Definition hash: 9d993c5fd4bf7191f3e59f081752966992571d45d865e716f4206293759408a1
- Acceptance:
  - Router selects exactly one action and defaults to read-only inspect
  - Canonical project state has one atomic compare-and-swap writer
  - Project context preserves existing rules and Claude Hook uses official stdin JSON
- Checks:
  - python3 -m unittest discover -s tests -p 'test_action_engine.py' -v
  - python3 -m unittest discover -s tests -p 'test_context_bootstrap.py' -v
  - python3 -m unittest discover -s tests -p 'test_hook*.py' -v

## RF-003

- Priority: 3
- Depends on: RF-001
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: batch
- Semantic conflict keys: shared-type:runner-contract, state-transition:task-status
- Scope: packages/studio-runner/
- Definition hash: b5d998be9dd4c1ce5d4b803899011cdeb7c365ee310b68ab7049a092d4c1ab33
- Acceptance:
  - Runner requires an explicit bounded Full mission
  - One dependency-ready Task is selected and all evidence gates fail closed
  - Definition, product, diff, base, Validator, recovery, and two-commit bindings are enforced
- Checks:
  - python3 -m unittest discover -s tests -p 'test_runner_contract.py' -v
  - python3 -m unittest discover -s tests -p 'test_router_runner_integration.py' -v

## RF-004

- Priority: 4
- Depends on: RF-001
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: provider:ralph-harness
- Scope: integrations/ralph-harness/
- Definition hash: 04794c8aa26505776a7c22fc209c2d170a86ad3db97028113ca89dcb2d0939e6
- Acceptance:
  - Project Control is missing-only, idempotent, contained, and symlink-safe
  - Full staging uses a pinned 59-file manifest with denylist, rewrite, and conflict gates
  - Unsafe upstream run/resume stays blocked despite successful installation
- Checks:
  - python3 -m unittest discover -s tests -p 'test_provider_adapter.py' -v
  - python3 -m unittest discover -s tests -p 'test_provider_real_fixture.py' -v

## RF-005

- Priority: 8
- Depends on: RF-002, RF-003, RF-004, RF-008, RF-009, RF-010
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: state-transition:release-gate
- Scope: .gitignore, .studio/artifact-map.json, AGENTS.md, adapters/, contracts/, evals/, integrations/, packages/, project-context/, tests/, tools/, docs/ARCHITECTURE.md, docs/DATABASE-MIGRATION.md, docs/MIGRATION.md, docs/P0-EVIDENCE.md, docs/PRD.md, docs/PROVIDER-INTEGRATION.md, docs/TASKS.md, docs/TESTING.md, docs/refactor-plan.md, docs/security-and-source-baseline.md, docs/source-disposition.md
- Definition hash: b7f540a8d20b38c4df245347a8cb577fa714fb7137814cd549a5ff7f33e0cabd
- Acceptance:
  - Static expectations have an executable eval runner
  - Migration, source disposition, architecture, provider, safety, and testing contracts are self-contained
  - All Skills validate and all local references close
- Checks:
  - python3 -m unittest discover -s tests -v
  - python3 -m unittest discover -s tests -p 'test_official_skill_validation.py' -v
  - python3 evals/run_evals.py
  - python3 tools/check_distribution.py .

## RF-006

- Priority: 9
- Depends on: RF-005
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: story
- Semantic conflict keys: derived
- Scope: docs/evidence/checks-summary.json, docs/evidence/eval-results.json, docs/evidence/final-security-scan.json, docs/evidence/forward-tests.json, docs/evidence/independent-validator.json, docs/evidence/refactor-receipt.json, docs/evidence/source-baseline-verify.json, .project-control/changes/CHG-20260712-001.md
- Definition hash: 85962bf8bed56551f2cb484379630516a0b68ed385a1664116a90b311c8d6ed7
- Acceptance:
  - Fresh minimal-context forward tests cover Router and Runner
  - An independent read-only Validator returns PASS or actionable RETRY
  - Final receipt binds checks, source baselines, branch, commits, and remaining risks
- Checks:
  - python3 tools/verify_release.py
  - git diff --check

## RF-007

- Priority: 10
- Depends on: none
- External only: true
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: story
- Semantic conflict keys: derived
- Scope: external/upstream-security
- Definition hash: 47f2000f438568ef091f15dcb1c46e0e82dd4c3336ed0567d8b6f0a850680421
- Acceptance:
  - Suspected real credentials are rotated or revoked
  - Upstream history, large files, and binaries receive full security review
  - A fresh scan clears the formal installation and publication block
- Checks:
  - external security owner receipt

## RF-008

- Priority: 5
- Depends on: RF-003
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: permission-role:database-schema-executor, provider:database-migration
- Scope: packages/studio-runner/, integrations/database-migration/, tests/test_database_migration_contract.py
- Definition hash: 637f8f214ed343c6693704ecf8de66b550a11e6c63289605d56d4603a363e46e
- Acceptance:
  - Task and Mission definitions bind execution role, database mode, capabilities, scopes, approval, and evidence contracts
  - Database Schema Executor can use only a reviewed, hash-bound, environment-owner-approved declarative manifest through the independent Migration Provider
  - Tables, fields, indexes, constraints, RLS, RPC, triggers, views, and storage policies are verified independently without partial-completion claims
- Checks:
  - python3 -m unittest discover -s tests -p 'test_database_migration_contract.py' -v
  - python3 -m unittest discover -s tests -p 'test_runner_contract.py' -v

## RF-009

- Priority: 6
- Depends on: RF-003, RF-004, RF-008
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: provider:ralph-harness, shared-type:runner-execution-policy, state-transition:wave-integration
- Scope: packages/studio-runner/, integrations/ralph-harness/, integrations/database-migration/, tests/test_runner_execution_policy.py, tests/test_provider_execution_policy.py, tests/test_database_migration_contract.py
- Definition hash: c5a14fface60b2729472a405447439693f07e5773c2f44d4e3ef73e1c6b056fc
- Acceptance:
  - Run Contract Bundle caches only immutable hashes and Story-to-section references without copying contract bodies
  - Story, Batch, and Phase gates avoid repeated full checks while escalating shared high-risk changes
  - Provider denies overlapping writes, limits read-only parallelism, stops bounded batches on abnormal states, and records sanitized bottleneck metrics
  - Evidence reuse and environment deferral remain fail-closed and affect only eligible independent Tasks
- Checks:
  - python3 -m unittest discover -s tests -p 'test_runner_execution_policy.py' -v
  - python3 -m unittest discover -s tests -p 'test_provider_execution_policy.py' -v
  - python3 -m unittest discover -s tests -p 'test_database_migration_contract.py' -v

## RF-010

- Priority: 7
- Depends on: RF-009
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: provider:ralph-harness, state-transition:wave-integration, task-side-effect:merge-queue
- Scope: integrations/ralph-harness/wave-scheduler-contract.json, integrations/ralph-harness/scripts/wave_scheduler.py, integrations/ralph-harness/schemas/, tests/test_wave_scheduler.py, tests/test_full_role_isolation.py, tests/test_two_commit_git_fixture.py
- Definition hash: 0b2497dd41d836734dd1b31077f8970ce776d8963600499173af971fd89ad385
- Acceptance:
  - A Wave selects at most three complete isolated Builder-to-fresh-Validator loops and never fills capacity by relaxing dependency, scope, semantic, or resource conflicts
  - Each candidate PASS has no merge authority; one topology-aware Integration Queue merges into one branch and reruns affected checks after every merge
  - Integration head, product, diff, or semantic drift invalidates stale queued verdicts; database migration apply concurrency remains one while Ralph run/resume remains blocked
- Checks:
  - python3 -m unittest discover -s tests -p 'test_wave_scheduler.py' -v
  - python3 -m unittest discover -s tests -p 'test_full_role_isolation.py' -v
  - python3 -m unittest discover -s tests -p 'test_two_commit_git_fixture.py' -v

## RF-011

- Priority: 11
- Depends on: RF-003, RF-004, RF-009, RF-010
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: permission-role:main-seat, provider:studio-safe-runtime, state-transition:autonomous-run
- Scope: packages/autonomous-studio/SKILL.md, packages/studio-runner/, integrations/ralph-harness/, tests/test_main_seat_contract.py, tests/test_provider_runtime.py, tests/test_provider_process.py, evals/, docs/
- Definition hash: 97d9758d4776ed453b9c19a04bb78de561157c8a46dffaaab909b117e2522a18
- Acceptance:
  - Manual mode remains backward compatible while autonomous mode requires a finite explicit authorization bound to the frozen Mission, product, runtime version, and exact Main Seat prompt hash
  - The Main Seat may select and request the next authorized action but cannot edit product code, validate its own work, merge, approve or apply database changes, install Skills, change global configuration, read credentials, or expand Mission scope
  - Provider lifecycle, heartbeat, lease expiry, pause, stop, recovery, retry, budget, and completion transitions are compare-and-swap, append-only, idempotent where required, and do not spend model calls for idle heartbeats
  - The local process boundary is shell-free, executable-hash bound, contained, empty-environment, finite-timeout, preserves real exit codes, and retains only output hashes
  - Production Agent launch and upstream Ralph run/resume remain blocked until a separately reviewed adapter is configured; local control-plane fixtures never imply production autonomy
- Checks:
  - python3 -m unittest discover -s tests -p 'test_main_seat_contract.py' -v
  - python3 -m unittest discover -s tests -p 'test_provider_runtime.py' -v
  - python3 -m unittest discover -s tests -p 'test_provider_process.py' -v
  - python3 evals/run_evals.py

## RF-012

- Priority: 12
- Depends on: RF-005, RF-011
- External only: false
- Execution role: code-executor
- Database mode: none
- Database capabilities: none
- Database scopes: none
- Requires approval: false
- Environment requirements: none
- Minimum check level: phase
- Semantic conflict keys: provider:local-workspace, shared-type:skill-installation, task-side-effect:github-publication
- Scope: AGENTS.md, adapters/, contracts/tasks.json, docs/, integrations/local-workspace/, packages/studio-runner/, tests/test_local_skill_install.py, tests/test_local_workspace_provider.py, tools/install_local_studio.py
- Definition hash: 7118c2ba09ee56acbd6ec77f68fb2c6b7bfd8d5359408b7f795d1f0be378730b
- Acceptance:
  - The complete verified refactor is installed as one content-addressed local bundle while Codex and Claude discover only autonomous-studio and studio-runner from that same bundle
  - The legacy company bundle is moved without copying into a non-discovery archive, and its nested studio Router, credential-shaped history, DingTalk MCP bundle, and internal platform adapters are never copied into the local or GitHub distribution
  - A separate Local Workspace Provider routes documents, Base, sheets, and drive through verified lark-cli user sessions while messages use independently verified bot capability evidence; either side fails closed without erasing the other or exposing credentials
  - GitHub publication is bound to xunova739/studio-skill-adapters through an explicit demand-branch/draft-PR policy with auto-push disabled and no repository metadata added to Skill frontmatter
  - Legacy company-only wording is generalized to external environment ownership while production Agent, database connection, migration apply, worktree, and merge execution remain unconfigured
- Checks:
  - python3 -m unittest discover -s tests -p 'test_local_skill_install.py' -v
  - python3 -m unittest discover -s tests -p 'test_local_workspace_provider.py' -v
  - python3 -m unittest discover -s tests -v
  - python3 evals/run_evals.py
  - python3 tools/check_distribution.py .
