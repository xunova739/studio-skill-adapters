# Review freeze without idle implementation lanes

A formal Validator review freezes the reviewed lane, not the whole run. Protect
the reviewed worktree path, its HEAD/base/candidate bindings, branch and tag
references, index and tracked-product snapshot, file hashes, review package, and
Validator invocation until the verdict is finalized. Any drift makes that
review stale.

Do not widen this protection into a global development pause. While the formal
lane is frozen, refill other implementation lanes from a fresh DAG/readiness and
conflict projection when all of the following are true:

- the lane uses an already-existing independent worktree;
- its Task dependencies are ready and its file, semantic, database-object, and
  resource locks do not conflict with the reviewed lane or another active lane;
- it stays on detached HEAD or its already-bound immutable base;
- it writes only its frozen Task scope and runs the Task's focused checks;
- it does not create commits, branches, tags, worktrees, or otherwise create or
  move Git references while the formal review is active.

This is real candidate preparation: implement code and tests, not only a
read-only audit. Keep the result uncommitted and label it `prepared`, never
runtime `passed`. Record the worktree, base HEAD, Task/revision, changed paths,
focused-check evidence, and conflict projection so the work can be rebound
without rediscovery.

After the formal lane finalizes, the Coordinator may use separate explicit Git
authority to create the prepared lane's candidate branch/commit. Recompute every
binding and use a fresh Validator; no review evidence created before rebinding
can prove the committed candidate.

If no pre-existing conflict-free worktree exists, keep the formal review intact.
Use the vacant capacity for bounded read-only preparation and report the missing
safe write surface; do not edit the reviewed worktree or create Git references
merely to fill a lane.
