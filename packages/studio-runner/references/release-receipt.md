# Local release receipt gate

This gate proves one local refactor candidate; it does not authorize global
installation, sharing, publication, a Provider run, or a production database
operation.

## Business position

The gate runs after the independently reviewed product or migration artifact is
recorded as **Commit A**, and before the final Project Control metadata is
recorded as **Commit B**:

```text
frozen base
  -> candidate + fresh read-only Validator PASS
  -> Commit A (product or reviewed manifest only)
  -> release receipt verification (read-only)
  -> Commit B (receipt, verified Change, and bound evidence only)
```

Commit A is the implementation fact. The Validator verdict is the independent
acceptance fact. The receipt joins those facts with fresh checks, evals,
forward tests, and source-baseline verification. None can substitute for
another.

The same receipt is checked twice. The pre-B gate proves that the proposed
metadata set is the only worktree delta. After Commit B is created, a separate
read-only post-B gate proves the Git facts that could not exist before the
commit SHA and parent were real.

## Required bindings

`contracts/refactor-receipt.schema.json` and `tools/verify_release.py` require:

- frozen Task ID, canonical task-definition hash, and hashed Task machine-source
  file as it exists in Commit A;
- Change ID and the Change's preallocated Receipt ID;
- frozen base Git SHA and exact Commit A SHA;
- sorted, exact product paths changed by Commit A;
- reproducible candidate product hash and binary diff hash;
- a fresh immutable review-package reference plus Validator verdict path, file
  hashes, and literal `PASS`; the Runner contract revalidates definition,
  Task/base/product/diff, contexts, checks, acceptance coverage, read-only
  pre-commit policy, and any database verification envelope;
- one or more fresh, individually hashed artifacts for each of `checks`,
  `eval`, `forward`, and `sourceBaseline`;
- a verified Change file and hash;
- the exact post-A metadata path set; and
- an explicit blocked release decision.

Every evidence reference repeats the Task, base, Commit A, product hash, and
diff hash. Its observation timestamp must fall between `candidatePreparedAt`
and `issuedAt`; the whole evidence window is capped at seven days. Old evidence
cannot be relabelled as current merely because its command name still looks
right.

The Task hash is not accepted as a free-form receipt claim. The verifier reads
`taskDefinitionSource` from Commit A, requires exactly one matching Task ID,
removes only that Task's `definitionHash` field, recomputes canonical JSON
SHA-256, and requires both the source declaration and receipt hash to match.
Current Task source drift also fails.

### Source-baseline machine evidence

The outer evidence reference cannot turn an arbitrary JSON file into a source
PASS. Every `sourceBaseline` file is parsed by
`validate_release_source_evidence(...)` from `tools/source_inventory.py`.

- `installed-version`, `new-snapshot`, and `ralph-provider` are strict donors.
  Expected/actual aggregate SHA-256, file count, and total size must be equal.
- `recruiting-case` keeps `strictAggregateMatch=false`. When the frozen
  baseline has no per-file manifest, the evidence binds its origin commit and
  cutoff time, proves the current HEAD/reflog predate that cutoff, and compares
  a stable tracked Git tree instead of inventing a historical manifest.
- Recruiting HEAD and reflog-tip observations must remain stable; tracked
  worktree and index must both be clean. File mtimes newer than the baseline
  cutoff may have roots only under `.omc`/`.omx`.
- This fallback does not prove deletion of a historical untracked file, so it
  supports local product-integrity evidence only; formal release remains
  blocked pending the declared upstream history/security work.

A fake outer PASS, out-of-scope root, dirty Git state, or HEAD/reflog drift
fails. The report retains labels, hashes, counts, booleans, and drift-root
categories only—never source absolute paths or source contents.

## Commit A rules

The verifier reads Git directly and rejects unless:

1. `HEAD` is exactly Commit A.
2. Commit A has exactly one parent, equal to the frozen base.
3. Commit A changes exactly `productPaths`—no hidden metadata and no undeclared
   product file.
4. The candidate product and binary diff hashes reproduce from Git.
5. Current product files still reproduce the Commit A product hash.
6. Git's parsed Lore trailer block contains exactly one matching line for each
   of:

   ```text
   Task-ID: <taskId>
   Change-ID: <changeId>
   Receipt-ID: <preallocated receiptId>
   Verdict-Hash: <sha256 of Validator verdict file>
   ```

These are parsed as Git trailers, not accepted merely because similar text
appears in a commit body.

Product hashing uses a canonical sorted list of path, Git file mode, and
SHA-256 content digest. Candidate diff hashing uses Git binary/full-index diff
output with rename detection disabled. Receipt producers should call
`compute_candidate_bindings(...)` from `tools/verify_release.py` instead of
inventing a second hash format.

## Commit B staging boundary

Before Commit B, every non-ignored tracked or untracked worktree change must be
one of:

- the receipt itself;
- the verified Change;
- the bound Validator review package and verdict; or
- a bound checks/eval/forward/source-baseline evidence file; or
- an optional, hashed `project-control-index` entry in
  `supplementalMetadata`.

`metadataPaths` must equal that referenced set exactly. Listing an extra
"allowed" path without binding it to evidence fails, and an unexpected file in
the worktree also fails. Supplemental metadata is an exact, default-empty
allowlist with one purpose only; it is not a generic escape hatch. Commit B may
be created only after this gate returns `PASS`; it should contain exactly those
metadata paths and be the direct child of Commit A.

## Post-Commit-B gate

With Commit B at `HEAD`, the post gate independently requires:

1. Commit B is the direct, single-parent child of Commit A.
2. `A..B` changes exactly `metadataPaths`.
3. Commit B has exactly one matching `Commit-A`, `Task-ID`, `Change-ID`,
   `Receipt-ID`, and `Verdict-Hash` Git trailer.
4. Commit B and the clean worktree preserve the candidate product hash.
5. No non-ignored tracked or untracked delta remains after B.

The fixed `postCommitBPolicy` makes these requirements visible in the receipt
schema, but the verifier recomputes them from Git; receipt booleans never prove
their own truth.

Checks, eval, and forward-test files are also closed machine contracts. The
gate requires named zero-exit checks, internally consistent all-pass eval
counts with mandatory cases, and exactly two fresh minimal-context Router and
Runner receipts. Rehashing an incomplete inner file cannot turn it into PASS.

## Mandatory release block

This local refactor receipt must keep all three facts explicit:

```json
{
  "releaseBlocked": true,
  "installationAllowed": false,
  "publicationAllowed": false
}
```

`releaseBlockers` must include both
`credential-rotation-incomplete` and
`upstream-history-scan-incomplete`. It may also record the bounded large-file,
binary-review, or external-security-owner blockers declared by the schema.
Removing either mandatory blocker or claiming install/publication readiness is
a verification failure, even when every local test passes.

## Run the read-only gate

From the refactor repository, with `HEAD` at Commit A and only the planned
metadata files present:

```bash
python3 tools/verify_release.py \
  --repo . \
  --receipt docs/evidence/refactor-receipt.json
```

Exit code `0` and JSON `status: PASS` authorize only the local Commit B step.
Any malformed field, missing file, hash drift, non-PASS evidence, Git mismatch,
product drift, metadata overreach, or weakened release blocker exits non-zero.
The verifier never edits Git, the receipt, Project Control, or evidence.

After Commit B is created, run the second read-only gate:

```bash
python3 tools/verify_release.py \
  --repo . \
  --receipt docs/evidence/refactor-receipt.json \
  --post-commit-b
```

This PASS confirms only the local A/B integrity chain. It does not clear
`releaseBlocked`, permit installation/publication, authorize push, or run a
Provider.

## Verification fixture

`tests/test_release_verification.py` creates real temporary Git repositories.
It proves both positive gates and rejects tampered A/B topology, wrong Lore
bindings, extra B metadata, B product changes, a Validator changed to RETRY even
after its receipt hash is updated, undeclared A paths, post-A drift, an inner
fake source PASS, and attempts to clear installation/publication blockers.
