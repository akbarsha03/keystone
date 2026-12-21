# ADR-0014: Temporal for durable agent runs, publish and lifecycle

- **Status:** Accepted
- **Date:** 2026-12-21

## Context

Supersedes ADR-0009 under ADR-0011. Agent turns run ~90s and must survive crashes; T2/T3 approvals wait hours or days; lifecycle needs schedules (90/180-day checks).

## Options considered

1. **Queue + hand-written checkpoints** (ADR-0009): works; we own resume, retry and timer code.
2. **Postgres-backed queue** (pg-boss): fewest systems; still custom checkpointing and approval state.
3. **Temporal**: durable workflows with event history, retries, signals, timers and schedules.

## Decision

Temporal on CloudNativePG. AgentTurn, Publish and Lifecycle are workflows; each tool call and gate is an activity. Approvals are signals; inactivity checks are schedules. Progress streams to the browser through Valkey + SSE with resumable event IDs.

## Consequences

- Checkpoint and resume code is deleted; the platform schema loses its job and checkpoint tables.
- One more stateful system to run (Temporal server + its Postgres).
- Activities must be idempotent, keyed by op ID.
