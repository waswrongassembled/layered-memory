# ADR-0008: Scopes with hierarchy, edges only upward

Status: accepted (2026-12-01)

## Context
A shared, growing memory must not make knowledge from project A visible in
project B. At the same time, everyone should build on shared, public
knowledge.

## Decision
- `scopes` as a tree, e.g. `public` → `org:x` → `project:y` / `user:z`.
- Every row has `scope_id`. Reading via row-level security only in the own
  scope and in ancestors.
- Edges may only point to the same scope or ancestors (trigger). A project
  may use public knowledge, never the reverse, never sideways.
- Passing project knowledge upward only as a new proposal with its own
  validation, never by moving it.

## Consequences
+ No leak via graph, search or cache.
+ Public knowledge is a shared foundation.
