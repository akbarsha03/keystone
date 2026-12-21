# ADR-0005: Platform generates migrations from spec diffs

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): The spec-diff decision stands; Atlas plans the diff from the compiled desired schema.
- **Date:** 2026-12-21

## Context

Users change data models in chat on apps that already hold live data. LLM-written SQL on production data is unacceptable.

## Options considered

1. **LLM writes SQL migrations**: flexible; non-deterministic and unreviewable by non-technical users.
2. **Platform diffs entity specs by stable IDs** and generates the migration.

## Decision

The LLM edits the spec via update_entity_spec. The platform diffs old vs new spec by stable field/entity IDs. Additive changes apply automatically on publish. Destructive changes (drop, rename, type change) are shown in plain English with record counts, need explicit confirmation, take an automatic backup, and keep dropped data 30 days.

## Consequences

- Stable IDs make renames detectable, which naive name-diffing gets wrong.
- Complex data transformations are out of scope for v1.
