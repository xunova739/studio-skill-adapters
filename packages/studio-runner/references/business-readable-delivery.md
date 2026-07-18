# Business-readable delivery

Preserve exact technical evidence without making the business reviewer decode it.

## Order

Every candidate, retry, and final handoff starts with:

1. user-visible business result;
2. affected roles, pages/actions, and downstream outcomes;
3. changed data/state/permission behavior and explicit non-effects;
4. normal, forbidden, duplicate/concurrent, and recovery evidence;
5. technical files, checks, and hashes.

## File evidence

Never present a bare path as the explanation. Keep the exact path for developers
and machines, followed by a plain-language business label and this change's job:

```text
src/integrations/applications/supabaseAdapter.ts
(候选人申请数据接入：把供应商提交交给专用 RPC；本次防止重复申请)
```

Apply the same rule to SQL, migrations, RPCs, tables, adapters, tests, and review
items. Explain `before -> after -> business effect`; do not require the reviewer
to understand TypeScript, SQL, directory conventions, or a hash to approve the
business result.

Technical evidence remains exact and machine-verifiable. Plain language adds an
interpretation layer; it never replaces paths, line references, checks, or hashes.
