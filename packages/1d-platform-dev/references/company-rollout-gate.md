# Company rollout gate

Company actions are a separate, explicit phase. Keep each row independently
deferrable so a missing external dependency does not erase local readiness.

## Required row fields

- action ID and business purpose;
- target environment and owner;
- approved immutable artifact/hash;
- prerequisite local checks and dependency receipts;
- least-privilege capability and credential source;
- exact action with no hidden destructive default;
- expected observable result;
- sanitized evidence location;
- rollback or compensation procedure;
- stop condition and escalation owner.

## Recommended order

1. Freeze real identity/Claim mapping without committing sensitive values.
2. Back up and preflight the target schema.
3. Apply approved append-only Migrations in a grey environment.
4. Verify identity, RLS, views, RPCs, idempotency, concurrency, and audit.
5. Create and verify private Storage policies.
6. Wire file processing, AI, Bot, calendar, workflow, and scheduling capabilities.
7. Generate types from the applied schema and rebuild the approved artifact.
8. Import controlled master data and permissions.
9. Grey a bounded business slice; reconcile business facts, events, tasks,
   notifications, files, and external receipts.
10. Exercise rollback, freeze the release, publish, and run post-release smoke.

No step may report the product online merely because the previous step passed.
Final status requires the project's own release and smoke evidence.
