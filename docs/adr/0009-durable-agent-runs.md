# ADR-0009: Run agent loops as durable queued jobs

- **Status:** Superseded by [ADR-0014](0014-temporal-durable-workflows.md)
- **Date:** 2026-12-21

## Context

A from-scratch generation can take ~90s. Running the agent loop inside a Next.js request handler loses the work on pod restart or client disconnect.

## Options considered

1. **Agent loop in the route handler** (research prototype): simplest; fragile.
2. **Queue + workers with checkpoints** and resumable streaming.

## Decision

The BFF enqueues a job on Service Bus (AWS: SQS). Workers run the agent loop and checkpoint after every tool call (messages, applied ops, session ID) in Postgres. Progress goes through Redis (AWS: ElastiCache) to the BFF, which streams SSE with resumable event IDs. Per-user concurrency limits are enforced at the queue. During an LLM outage, rungs that don't need Sonnet keep working and chat edits queue (degrade-by-rung).

## Consequences

- One more service to run.
- Tool operations must be idempotent (keyed by op ID) so a redelivered job resumes safely.
