# Architecture decision records

Each ADR records one decision from the [design](../design.md): context, options considered, decision, consequences. Superseded ADRs are kept, not rewritten, so the history of the design stays visible.

| # | Decision | Status |
|---|---|---|
| [0001](0001-self-host-on-azure.md) | Self-host Keystone in the firm's Azure tenant | Amended |
| [0002](0002-claude-via-microsoft-foundry.md) | Use Claude through Microsoft Foundry | Superseded |
| [0003](0003-aca-dynamic-sessions-sandbox.md) | Run generated code in ACA dynamic sessions | Superseded |
| [0004](0004-shared-data-service.md) | Shared data service: schema per app, entity API, RLS | Amended |
| [0005](0005-spec-driven-migrations.md) | Platform generates migrations from spec diffs | Amended |
| [0006](0006-publish-tiers.md) | Tiered publish governance (T0-T3) | Accepted |
| [0007](0007-shared-app-host.md) | One shared host for all published apps | Amended |
| [0008](0008-git-repo-per-app.md) | Version every app in its own git repo | Amended |
| [0009](0009-durable-agent-runs.md) | Run agent loops as durable queued jobs | Superseded |
| [0010](0010-deployment-stamps.md) | One deployment stamp per geography | Amended |
| [0011](0011-open-source-first-stack.md) | Open-source-first stack | Amended |
| [0012](0012-self-hosted-open-weight-llm.md) | Self-host open-weight models | Superseded |
| [0013](0013-agent-sandbox-kata.md) | Run generated code in agent-sandbox + Kata microVMs | Accepted |
| [0014](0014-temporal-durable-workflows.md) | Temporal for durable agent runs, publish and lifecycle | Accepted |
| [0015](0015-managed-llm-apis.md) | Consume LLMs as managed APIs (Azure AI Foundry, AWS Bedrock, OpenRouter) behind LiteLLM | Accepted |
