# ADR-0012: Self-host open-weight models

- **Status:** Superseded by [ADR-0015](0015-managed-llm-apis.md): we won't run models ourselves
- **Date:** 2026-12-21

## Context

ADR-0011 extends sovereignty to the model. The coder model sees all generated source code and prompts.

## Options considered

1. **Claude via Microsoft Foundry** (AWS: Bedrock), per-token: best quality, ~$0.17M/yr at year-1 volume; a third-party processor.
2. **Self-hosted open-weight models** on vLLM: no third-party processor, pinned weights; ~$0.95M/yr GPU floor in year 1, quality risk.

## Decision

Self-host open-weight models: a large coding model and a small router model, chosen by the eval suite, pinned by weight hash, served by vLLM with llm-d prefix-cache-aware routing on H100-class GPU nodes (Azure ND H100 v5; AWS: p5), behind LiteLLM. Two replicas minimum per model. Escalation is best-of-3 on the coder instead of a larger proprietary model.

## Consequences

- Cost is capacity, not tokens: ~$0.95M/yr in year 1 (HA floor), ~$3.0M/yr at 10× scale with templates vs ~$7.3M without (cost-model).
- Break-even with a per-token API needs ~11,500 output tokens/s per coder replica; benchmarked in the spike.
- Model quality is the top risk: model bake-off on the eval suite before pilot; templates keep most output deterministic.
- Weights: safetensors only, ModelScan, licence review, stored in Harbor.
- Swapping models is a LiteLLM config change plus an eval run.
