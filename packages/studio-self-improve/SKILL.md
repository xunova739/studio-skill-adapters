---
name: studio-self-improve
description: >-
  Run bounded, benchmark-led iterative improvement for an existing codebase or Skill through Autonomous Studio. Use when the user explicitly asks to iteratively improve, benchmark, evolve, or optimize an implementation across competing hypotheses while preserving sealed tests and requiring fresh review. Do not use for ordinary feature work, one-off bug fixes, vague cleanup, or an unbounded autonomous loop.
---

# Studio Self Improve

Treat improvement as a finite experiment mission, not as permission to keep
rewriting a repository until a score happens to rise.

## Entry gate

1. Read the target repository's authority and current Git state.
2. Require an explicit improvement objective, one primary metric, its direction,
   a finite target or stop budget, mutable scope, and sealed evaluation files.
3. Require the user to have explicitly trusted the repository and confirmed the
   exact benchmark argv. Never execute a shell string.
4. Run the benchmark at least three times on the unchanged baseline. Record the
   values and variance; an unstable or failing benchmark blocks the loop.
5. Validate the frozen contract with
   `scripts/improvement_contract.py validate <contract.json>`.
6. Start or resume the bounded mission through `studio-runner` and its configured
   Provider. Do not create a second runtime ledger.

Read [the improvement contract](references/improvement-contract.md) before
creating hypotheses or worktrees. Start from
[the contract template](assets/improvement-contract.template.json).

## One iteration

1. Re-read the frozen contract, current accepted baseline, prior experiments,
   Provider occupancy, and stop conditions.
2. Produce at most the configured number of independent, single-hypothesis
   candidates. A hypothesis must name its expected mechanism, mutable files,
   focused checks, and predicted metric effect.
3. Reject duplicate approach families, edits to sealed files, scope overlap,
   hidden dependency installation, network access, or unrelated cleanup before
   implementation.
4. Give each accepted hypothesis a separate Provider-owned lane and worktree.
   The Builder changes only its mutable scope, runs focused checks, verifies the
   sealed snapshot, and executes the confirmed benchmark argv.
5. Give every candidate to a fresh read-only Validator. Candidate PASS means
   review-ready only; it does not modify the formal runtime or accepted branch.
6. Send PASS candidates to the single Integration Queue. Apply one candidate to
   the latest accepted head, replay focused checks and the benchmark, then use a
   fresh integration Validator.
7. Accept only a candidate that improves the primary metric in the configured
   direction and stays within every regression threshold. Otherwise preserve its
   evidence, reject the candidate, and leave the accepted head unchanged.
8. Record the hypothesis, diff hash, checks, benchmark samples, verdict, accepted
   head, and rejection reason in Provider evidence before starting another round.

## Stop conditions

Stop at the first satisfied condition: target reached, maximum iterations,
maximum duration, budget exhaustion, plateau window, circuit breaker, explicit
user stop, benchmark instability, sealed-file drift, or unrecoverable Provider
failure. A budget or circuit-breaker stop is not completion.

## Safety and publication

- Never use `git reset --hard`, force push, automatic PR creation, or automatic
  dependency installation as recovery shortcuts.
- Network, push, PR, deployment, database, and company-environment actions remain
  separately authorized Provider capabilities; this Skill grants none of them.
- Keep losing candidates as evidence or normal branches until their configured
  retention policy expires. Do not delete unknown worktrees.
- Report baseline, best score, variance, accepted candidates, rejected families,
  checks, stop reason, current branch, and remaining risk in business language.

## Provenance

This is a Studio-native adaptation of the bounded tournament ideas in
`oh-my-claudecode` 4.15.4's `self-improve` Skill. It does not copy OMC runtime
state or agent names. Read [the third-party notice](THIRD-PARTY-NOTICE.md).
