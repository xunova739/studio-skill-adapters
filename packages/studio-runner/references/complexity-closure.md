# Minimal-complexity closure

Use a configured `ponytail-review` capability after the Builder's focused checks
and before the fresh Validator. It reviews only the current candidate diff for
over-engineering and returns a delete/shrink/reuse list; it does not modify code,
prove correctness, inspect security, or replace acceptance review.

Review findings in this order:

1. reuse an existing project helper or pattern;
2. use a standard-library or native platform capability;
3. remove speculative abstractions, dead flexibility, wrappers, and dependencies;
4. shrink equivalent logic without weakening readability or the frozen contract.

Accept a finding only when it stays inside Task scope and preserves product,
security, accessibility, data-loss prevention, error handling, observability,
and test obligations. Do not remove a dedicated RPC, RLS boundary, idempotency,
concurrency guard, audit/event/task/outbox effect, private-file rule, or recovery
path merely because fewer lines look simpler.

If an accepted finding changes product code, the Builder applies the minimal
change, reruns affected focused checks, refreshes the acceptance-to-evidence
matrix, and only then sends the candidate to a fresh Validator. A pre-change
verdict is stale.

`ponytail-audit` is a whole-repository complexity report. Run it only at a
bounded Batch/Phase/release checkpoint or when measured code growth suggests
systemic over-engineering. It is never a per-Story prerequisite, never applies
fixes automatically, and never reopens unrelated passed Stories by itself.

If Ponytail is not installed, use an equivalent configured complexity Reviewer
or record the optional gate as unavailable. Do not install lifecycle hooks or
global plugins from inside a Studio run.

Ponytail is an independent global capability, not a copied Studio package. It
may be triggered directly in ordinary coding sessions. Studio invokes the same
configured `ponytail-review` after focused checks and uses `ponytail-audit` only
at bounded phase/release checkpoints; installing or upgrading it remains an
explicit action outside the active run.
