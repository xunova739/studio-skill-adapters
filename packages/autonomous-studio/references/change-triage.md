# Change depth triage

Classify the requested outcome before selecting Lite, Standard, or a product
specification handoff. File count is only a size signal; it never overrides a
business-boundary change.

## 1. Lite bug fix

Use Lite only when all of these facts are explicit:

- expected behavior already has one authoritative answer;
- the change stays inside one business module and normally touches 1-3 files;
- it does not change roles, permissions, workflow states, product-data meaning,
  database schema/RPC contracts, audit/event/task/outbox effects, notifications,
  file lifecycle, or an external-system contract;
- no product tradeoff or historical-data decision remains;
- one focused regression test can prove the user-visible correction.

The execution shape is `reproduce -> trace -> regression test -> minimal fix ->
focused checks -> current-diff review`. Do not require a PRD. A configured
`ponytail-review` may check the finished diff for excess code, but it never
replaces correctness or security review.

## 2. Boundary bug / Mini Spec

Use Standard and write one short repair card when the request is still a bug but
touches any role/permission, state transition, product-data fact, history,
cross-page consumer, downstream task/notification, file lifecycle, concurrency,
or external integration. The card states:

1. current wrong business behavior;
2. correct observable result;
3. affected roles, entry points, and downstream consumers;
4. data/state/permission changes and explicit non-effects;
5. normal, forbidden, duplicate/concurrent, and recovery acceptance cases.

This card narrows the repair. It is not a full PRD and must not create a second
product authority.

## 3. Demand discovery

Route to `demand-discovery` before writing a PRD when the problem, target user,
responsibility, success result, workflow boundary, exception handling, business
object grain, or durable facts are unresolved. Questions such as whether many
tables should merge or split belong here first: table count and UI shape are not
product facts.

The output is a discovery brief with decisions, unknowns, business-fact cards,
and handoff readiness. It is not a PRD, physical schema, or implementation plan.

## 4. Full PM Spec

Route to `pm-spec` when the request introduces or changes product behavior,
role responsibility, workflow order, product-data semantics, lifecycle states,
notifications/files/external-system behavior, or has unresolved alternatives
that produce different business outcomes. Also use it when three or more
upstream/downstream nodes need coordinated product decisions.

## Dynamic escalation

Reclassify immediately when repository tracing contradicts the initial claim.
A Lite task becomes Standard before editing when it needs a second business
module or any boundary change. A Mini Spec becomes a full PM Spec when the
repair requires a new product decision whose business facts are already clear;
otherwise route through demand discovery first. Do not preserve a lighter label by
hiding files, bypassing shared code, or treating a contract change as an
implementation detail.
