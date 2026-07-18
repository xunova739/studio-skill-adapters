---
name: 1d-platform-dev
description: >-
  Audit and adapt an existing application for Alibaba OneDay/1d WebContainer and OneDay Cloud without weakening the project's product, data, permission, or release contracts. Use when the user mentions OneDay, 1d platform, WebContainer, @ali/oneday-frontend-sdk, OneDay Cloud, BUC/JWKS, company Supabase, private Storage, OneDay migration, or a company-only rollout checklist. This Skill inspects first, produces a compatibility gap report, and executes company-environment actions only with explicit environment-owner authority; it does not replace product development, invent platform facts, or auto-connect to company systems.
---

# OneDay Platform Adaptation

Treat OneDay as a deployment and capability environment, not as permission to
rewrite the product architecture or bypass its business contracts.

## Authority and safety

Apply this precedence:

1. the target project's current product, security, data, and execution contracts;
2. fresh OneDay documentation or environment evidence supplied by the owner;
3. this Skill's generic compatibility guidance.

Start with `inspect`. Do not connect to OneDay, BUC, company databases, Storage,
Bot, calendars, or internal services during inspection. Never copy credentials,
project URLs, bucket locators, tokens, Claim samples, or production data into a
repository or review package.

Platform examples are not product authorization. A generic SDK method may exist
while the project still requires a dedicated RPC, RLS check, audit event, task,
notification, idempotency key, or expected version.

## Adaptation workflow

1. Read project authority and identify its local/company boundary.
2. Inventory the build, router, assets, runtime mode, dependency policy, company
   composition root, data ports, database client, identity, files, external
   integrations, and release evidence.
3. Read [the compatibility checklist](references/compatibility-checklist.md).
4. Classify each item as `compatible`, `local-gap`, `company-only`, `conflict`,
   or `unknown`. Bind every conclusion to a file, command, document, or fresh
   environment receipt.
5. Produce one ordered gap plan. Repair local gaps through the project's normal
   scoped development and review process. Do not mix company execution into the
   local implementation run.
6. When local evidence is closed, produce the company rollout checklist from
   [the rollout gate](references/company-rollout-gate.md).
7. Execute a company action only after the user explicitly names the environment,
   action, approved artifact, authority, and rollback boundary. Missing authority
   leaves that item `company-only`; it does not block unrelated local completion.

## Architecture rules

- Keep React pages dependent on product Query/Command/Storage contracts. Inject
  the OneDay SDK at a company composition root or Adapter boundary.
- Use the platform-supported OneDay SDK rather than adding a second generic
  Supabase client. Verify the current package/version and injection contract from
  fresh platform evidence instead of hard-coding an old version.
- Core writes use dedicated business commands/RPCs. Direct table CRUD is allowed
  only for a project contract that explicitly proves it is safe and complete.
- Keep files private. Persist opaque attachment facts, mint short-lived authorized
  URLs on demand, and never expose a permanent or public Storage URL.
- Do not add a resident Node/Java backend merely because a template contains one.
  Add a server or cloud function only when a confirmed capability cannot be met by
  the approved frontend, RPC, Storage, workflow, or external-service boundary.
- Treat ports, SDK globals, externals syntax, iframe injection, asset handling,
  upload limits, and auth Claims as version-sensitive facts that require current
  verification.

## Prohibited legacy shortcuts

- deleting or regenerating an existing Migration history to make Cloud setup pass;
- using `getPublicUrl` or storing a signed URL as a durable business fact;
- placing credentials, service-role keys, Claim values, bucket paths, or company
  endpoints in source control;
- assuming one fixed development port, SDK version, JWT shape, or runtime global;
- importing the company SDK throughout pages or exposing a general-purpose client;
- treating a successful local Mock, build, or static SQL check as company rollout;
- silently falling back from company mode to local fixtures when injection fails.

## Output

Return:

1. compatibility summary in business language;
2. evidence table with `compatible/local-gap/company-only/conflict/unknown`;
3. minimal local change set and explicit non-goals;
4. company-only action list with owner, prerequisite, evidence, rollback, and stop
   condition;
5. unresolved version-sensitive facts that must be checked in OneDay;
6. final statement separating local readiness from company deployment status.
