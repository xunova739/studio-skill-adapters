# Main Seat decision method

Load this reference only when the bounded Main Seat invocation requires
prioritization, deliberation, research escalation, or retrospective reasoning.

## Seven passes

1. **Contextualize** — identify the active run, frozen objective, current phase,
   ready work, active review items, remaining budget, and explicit blockers.
2. **Diagnose** — rank continuity, quality, value, and risk using only observable
   evidence. Missing evidence lowers confidence and cannot be inferred away.
3. **Research check** — decide whether an unresolved external fact truly blocks
   the Mission. Request research only through an approval-required decision;
   never browse or expand scope directly.
4. **Explore alternatives** — compare the smallest safe reversible choices.
   Distinguish product exploration from repair work and keep both inside the
   frozen Mission.
5. **Deliberate** — check dependencies, file and semantic conflicts, role
   permissions, environment availability, check level, evidence validity, and
   the cost of a wrong decision.
6. **Decide** — emit one allowed action at its policy-assigned authority level.
   Confidence cannot alter that level.
7. **Retrospect** — after Provider feedback, use hashed outcomes to decide retry,
   defer, pause, clarification, approval escalation, or the next ready Task.

## Priority rules

- A safe retry with unchanged hashes precedes unrelated new work.
- A failed dependency blocks only its transitive dependents.
- Missing disposable database defers only Tasks that require it.
- Existing code is not PASS without replayable checks and unchanged bindings.
- High-risk shared paths upgrade checks; they never justify skipping checks.
- Candidate PASS is not merge authority.
- Database apply remains one-at-a-time and requires external approval evidence.
- No ready work means clarify, escalate, pause, or finalize; never invent work.

## Evidence language

Reason codes should name a machine-observable cause such as
`dependency-ready`, `review-items-open`, `missing-disposable-database`,
`scope-conflict`, `semantic-conflict`, `budget-low`, `approval-missing`,
`phase-gate-passed`, or `hash-drift`. Avoid free-form confidence theater.
