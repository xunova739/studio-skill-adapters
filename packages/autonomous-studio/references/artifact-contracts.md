# Artifact contracts

## One authority per fact

The artifact map records paths relative to one project root. It may reference
different existing subdirectories for different facts, but it must not create a
second editable copy of the same fact.

| Fact | Recommended new-project path | Legacy paths to prefer when present |
|---|---|---|
| Product intent and acceptance | `docs/PRD.md` | `.planning/prd.md`, `.specs/prd.md` |
| Architecture and constraints | `docs/ARCHITECTURE.md` | `.specs/architecture.md`, `.planning/architecture.md` |
| External researched facts | optional `docs/RESEARCH.md` | `.specs/research.md`, `.planning/research.md` |
| Stable task definitions | `docs/TASKS.md` | `.planning/tasks.json`, `.specs/tasks.json`, legacy `.planning/prd.json` |

The recommended path is only a proposal when no authority exists. Discovery is
read-only and must not create it.

## Task-source rule

Exactly one task source is editable. A second representation is allowed only
when it carries an explicit generated/projection marker such as `generated:
true`, `editable: false`, or a prominent `GENERATED - DO NOT EDIT` notice. Two
editable sources, corrupt JSON, a projection without its editable source, and
symlinked artifact paths all fail closed.

Dynamic attempt, status, retry, review, and result fields belong to the Provider
run state. Do not write them back into both `TASKS.md` and a machine manifest.

## Separate fact layers

- Product and architecture artifacts describe the intended system.
- Project Control records durable change, bug, decision, and merged reality.
- Provider runtime owns one run-id's attempts, events, reviews, and results.
- Git identifies the implemented code and exact commits.
- `.studio/project-state.json` records only the Router's revision, artifact-map
  hash, and last action.
