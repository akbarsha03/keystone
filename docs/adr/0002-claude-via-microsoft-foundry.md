# ADR-0002: Use Claude through Microsoft Foundry

- **Status:** Superseded by [ADR-0012](0012-self-hosted-open-weight-llm.md); its intent is back, generalised to several providers, in [ADR-0015](0015-managed-llm-apis.md)
- **Date:** 2026-12-21

## Context

The coding model sees source code and prompts that may contain confidential material. It needs an enterprise contract, zero data retention, in-region processing and private networking.

## Options considered

1. **Public Anthropic API**: simplest; data leaves the tenant boundary and enterprise controls are weaker.
2. **Cross-cloud fallback to Bedrock**: more availability, but breaks residency and doubles the compliance surface.
3. **Microsoft Foundry** (AWS: Amazon Bedrock): Claude inside the Azure contract, private endpoint, zero retention.

## Decision

Claude via Microsoft Foundry. Sonnet 5.5 for code, Haiku 5.5 for classify/select/grade, Opus 5.5 for escalation only. Provisioned throughput for base load plus pay-as-you-go for bursts; failover to a second region in the same geography. No cross-cloud fallback.

## Consequences

- Model and quota availability per region must be verified (risk in design.md §14).
- Contract pricing replaces list prices in the cost model.
- Outages are absorbed by degrade-by-rung (ADR-0009), not by another cloud.
