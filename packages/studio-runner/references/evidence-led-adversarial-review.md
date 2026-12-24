# Evidence-led adversarial review

## Purpose

A fresh Validator should actively try to falsify the candidate's correctness,
not merely confirm that the Builder followed the happy path. This is the useful
part of prompts such as "treat this as a legacy mess": they raise search effort.
The label itself is not evidence and creates confirmation bias, so the review
contract uses an evidence-led adversarial posture instead.

## Required posture

- Begin with the hypothesis that a hidden defect may exist, then try to disprove
  the candidate across the complete Task. Do not begin with the conclusion that
  the code is bad.
- Read the complete Validator context plan. `scopeFiles` is the write boundary,
  not the read boundary; inspect direct callers, consumers, shared contracts,
  state/data/permission paths, tests, and relevant migration/RPC/RLS evidence.
- Sweep every acceptance criterion in one pass even after finding a defect.
- Trace at least one real business or caller entry to the observable result, and
  challenge the role-state-permission matrix: allowed actor, denied actor,
  cross-scope actor, missing identity, replay, stale version, and rollback when
  those dimensions apply. An administrator-only happy path is not role coverage.
- Separately challenge logic, state transitions, permissions, concurrency,
  idempotency, failure recovery, external boundaries, data leakage, refresh,
  partial success, and architecture coupling introduced by the candidate.
- Attempt at least one counterexample for every non-trivial invariant. Prefer a
  focused executable check; when execution is impossible, give a bounded causal
  trace from input and state to the incorrect observable result.
- For tasks with an applicable architecture contract, inspect every
  PAGE/CAP/FLOW/INV stable ID before PASS. Confirm page ownership, independent
  entrypoints, required/auxiliary/forbidden capability boundaries, and both the
  positive and negative invariant checks named by the review package.
- For every created or restored workflow task/state/event, trace one complete
  producer-to-consumer path. Creating a row is insufficient evidence: prove the
  normal downstream command recognizes the exact type, aggregate identity, and
  state and can complete it without a translation-only dead end.

## Finding evidence gate

Every review item must contain:

1. an exact file and line when the defect is in product source, or an explicit
   cross-file boundary when one line cannot represent it;
2. `codeEvidence`: a short factual description of the relevant implementation,
   without inventing runtime behavior;
3. `reproductionOrReasoning`: the triggering input/state and the observable
   failure, or a complete causal trace;
4. at least one bound check/evidence reference;
5. user or system impact, a bounded fix direction, and an exact recheck.

Do not report a style preference, hypothetical redesign, generic "architecture
is poor" claim, or unproven risk as a defect. If the hypothesis cannot be tied
to the candidate diff or its proven blast radius, omit it or record it as a
non-blocking future observation outside the verdict.

## PASS and RETRY

`RETRY` contains all evidence-backed findings from the complete sweep, not only
the first failure. `PASS` means the Validator attempted the adversarial sweep,
found no evidence-backed blocking defect, every acceptance criterion passed,
all required checks exited zero, any applicable architecture positive/negative
invariant receipts exited zero, and the product hash remained unchanged. Retry
closure can prove a repaired retry loop, but it does not replace the first
review sweep over the architecture binding. PASS does not mean the repository
is globally clean or ideally designed.
