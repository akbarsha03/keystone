# ADR-0015: Consume LLMs as managed APIs behind LiteLLM

- **Status:** Accepted. Supersedes [ADR-0012](0012-self-hosted-open-weight-llm.md); amends [ADR-0011](0011-open-source-first-stack.md).
- **Date:** 2026-12-21

## Context

ADR-0012 self-hosted open-weight models on our own GPUs. Running a GPU fleet means H100-class quota per region, model bake-offs, quantization, serving upgrades and an ML-infrastructure team. The firm can't take that on: **we will not run models ourselves.** Everything else in ADR-0011 stays open source.

The coder model sees generated source code and prompts, which can include confidential material, so where a request goes must follow the project's data classification.

## Options considered

1. **Self-hosted open-weight models** (ADR-0012): no third-party processor; ~$0.95M/yr GPU floor, an ML-infra team, and open-weight quality risk. Rejected: we can't operate it.
2. **One provider, called directly**: simplest; lock-in, no failover, and provider SDKs leak into our code.
3. **Managed APIs from several providers behind a self-run LiteLLM gateway**: per-token cost, frontier quality, failover, one OpenAI-compatible API to our code.

## Decision

Option 3. Models are consumed per token from:

| Provider | Role | Data allowed |
|---|---|---|
| **Azure AI Foundry** (Azure OpenAI + partner models such as Claude) | Primary for an Azure stamp; private endpoint, in-region / data-zone deployment | All classifications |
| **AWS Bedrock** | Primary for an AWS stamp, failover for Azure (and the reverse); PrivateLink | All classifications |
| **OpenRouter** | Model bake-offs, evals, and T0-T1 work on Public / Internal data only; data collection denied, zero-data-retention endpoints only | Public, Internal |

- **LiteLLM** (open source, stateless, self-run) stays the only path to any model: aliases `keystone-coder` and `keystone-router`, per-user and per-route budgets, fallbacks across providers, request logs to Langfuse.
- **Routing follows classification:** the workflow passes the project's classification to LiteLLM; Confidential and PII / client-data projects can only reach Foundry or Bedrock deployments under the enterprise agreement (no training on our data, private networking, region pinned). An OPA policy decides the allowed provider set; LiteLLM enforces it per request.
- **Models are an eval decision:** a frontier coding model as coder and a small fast model as router, picked by the eval suite and pinned by provider model version. Escalation after two failed fixes goes to a stronger model tier.
- **No secrets in prompts** (unchanged), so a provider never sees credentials.

## Consequences

- Cost is usage, not capacity: ~$0.17M/yr in year 1 with templates vs ~$0.43M without; ~$1.7M vs ~$4.3M at 10× ([cost model](../../cost-model/cost_model.py)). Templates and prompt caching are now dollar levers.
- No GPU fleet, no model weights to scan or store, no ML-infrastructure team: the team drops by two.
- Prompts and code now go to a processor under the enterprise agreement. Data-protection review per provider; OpenRouter is barred from Confidential and above.
- Provider outages and rate limits are external: LiteLLM fails over Foundry ↔ Bedrock; rungs 1-2 and no-model actions keep working; quota is reserved per region (provisioned throughput if needed).
- Provider model deprecations force upgrades on their schedule: every model change still goes through the eval gate and a 5% canary.
- The stamp keeps an LLM endpoint pinned to its region, so residency still holds per stamp.
