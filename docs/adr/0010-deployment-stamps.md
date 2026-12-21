# ADR-0010: One deployment stamp per geography

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): The stamp decision stands. Each stamp calls LLM deployments pinned to its region (Azure AI Foundry or AWS Bedrock, per [ADR-0015](0015-managed-llm-apis.md)), with cross-provider failover through LiteLLM.
- **Date:** 2026-12-21

## Context

The firm operates under data-residency rules across regions. v1 targets one geography.

## Options considered

1. **Global multi-region platform**: complex; data placement rules everywhere.
2. **Self-contained stamp per geography** with a thin global user directory.

## Decision

Each stamp holds the BFF, workers, data service, sandbox pool, Postgres, Blob and an LLM endpoint pinned to its region (with a same-geo failover region). Apps and their data never cross stamps. v1 ships one stamp; EU and APAC stamps follow the rollout.

## Consequences

- Residency is answered by construction, not by policy checks.
- Templates and the package allowlist are replicated to each stamp.
- Cross-stamp collaboration is out of scope.
