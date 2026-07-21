# Improvement contract

## Why this is a separate Skill

Ordinary product work starts from acceptance criteria and proves a requested
business result. Self-improvement starts from an already working baseline and
tests competing explanations for a measurable improvement. Mixing the two lets
benchmark movement silently replace product correctness.

`studio-self-improve` owns only the experiment method. `studio-runner` and the
configured Provider continue to own the run-id, lanes, worktrees, processes,
fresh Validators, Integration Queue, retry evidence, and stop/recovery state.

## Frozen inputs

The contract must bind:

- `runId` and `topicId`;
- one objective and one primary metric;
- `higher-is-better` or `lower-is-better`;
- exact benchmark argv and at least three unchanged-baseline samples;
- a confirmed repository trust decision and benchmark decision;
- sorted, unique mutable scopes and sealed files with SHA-256 hashes;
- focused check argv lists;
- target value and explicit regression thresholds;
- finite iteration, candidate, plateau, circuit-breaker, duration, and retention
  limits;
- all external side effects disabled.

Changing any frozen input invalidates previous candidate verdicts. Preserve the
candidate code, rebind it to the new contract, and review again.

## Hypothesis quality

Each candidate states exactly one causal hypothesis:

`change X -> mechanism Y -> expected metric effect Z`

It also declares one approach family, expected files, focused checks, and a
falsification condition. Do not accept generic plans such as “clean up code” or
“try optimizations.” Candidates in one round must be independent in files and
semantic effects; otherwise schedule them serially.

## Benchmark integrity

- Run argv directly without a shell.
- Hash sealed files before and after every Builder and Validator phase.
- Re-run the confirmed benchmark on the integrated candidate; a worktree-only
  result is insufficient.
- Compare distributions, not just the best sample. Report all samples, median,
  mean, spread, and the configured decision rule.
- Reject improvement that crosses a regression threshold even when the primary
  score rises.
- Benchmark or evaluator changes are separate contract amendments, never normal
  candidates in the same tournament.

## Git and evidence

Builders never merge. A fresh read-only candidate Validator may permit a
transport commit, but only the single Integration Queue can apply it to the
latest accepted head. Integration replays checks and benchmark before a second
fresh verdict. Rejection leaves the accepted head unchanged; use normal revert
or branch preservation, never destructive reset of unknown user work.

Provider evidence records IDs, hashes, numeric samples, exit codes, timings,
verdicts, and rejection reasons. It does not copy source contracts, credentials,
raw private output, or a second Story ledger into the repository.
