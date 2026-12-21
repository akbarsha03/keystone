# ADR-0003: Run generated code in ACA dynamic sessions

- **Status:** Superseded by [ADR-0013](0013-agent-sandbox-kata.md)
- **Date:** 2026-12-21

## Context

Every project needs an isolated environment running LLM-written code with a live dev server. Peak is ~200 concurrent sessions (design.md §0).

## Options considered

1. **Plain Docker on AKS**: shared kernel; not acceptable for untrusted code.
2. **Kata Containers on a dedicated AKS node pool** (AWS: Kata/Firecracker on EKS): full egress control; we build and run the pool scheduler, hibernation and scaling.
3. **ACA dynamic sessions, custom container** (AWS: Fargate / Firecracker microVMs; no 1:1 managed equivalent): Hyper-V isolation, managed warm pool and idle timeout.

## Decision

ACA dynamic sessions behind the thin Sandbox interface (contracts/sandbox.ts). Kata on AKS is the documented fallback behind the same interface.

## Consequences

- **Spike first:** prove custom-container sessions can be limited to egress to the internal registry only. If not, switch to Kata.
- The browser never talks to the session pool; a preview proxy on a separate domain holds the identity.
- Durable state is git, so losing a session loses nothing.
