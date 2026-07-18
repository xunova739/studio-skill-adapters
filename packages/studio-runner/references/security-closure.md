# Differential security closure

Keep product acceptance review and security review separate. The fresh
Validator covers the whole Task acceptance chain; a security Reviewer examines
trust boundaries and unsafe effects instead of repeating product requirements.

After focused checks pass, run a change-scoped differential review when the
configured capability exists. Bind the reviewed diff/base, relevant Git history,
blast radius, and finding disposition to the candidate. Trail of Bits
`differential-review` is a suitable implementation, not a hard dependency; use
the configured equivalent when it is unavailable.

Run static analysis such as CodeQL/Semgrep at high-risk Batch/Phase/release gates
or when the changed language is supported. Do not pay the full-repository scan
cost after every narrow Story unless its risk or shared-path impact requires it.

For database/RLS/RPC work, generic OWASP review is insufficient. Also verify:

- role and tenant isolation;
- dedicated-command write boundaries;
- idempotency and optimistic concurrency;
- audit, event, task, notification, and outbox effects;
- private-file locators and short-lived access;
- Migration ordering, backfill, rollback, and forward-fix safety.

A security finding is a review item on the same candidate. Repair all findings
in scope, scan for the same pattern across the Task, rerun affected checks, and
obtain a fresh verdict. Do not restart unrelated completed development or
silently widen scope.
