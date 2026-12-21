# Keystone

**An internal-only, enterprise AI app builder.** Employees describe what they need in chat and get a working, governed, hosted app: mostly **data apps** (dashboards and trend analysis over the firm's lakehouse and warehouses, with Airflow + Spark pipelines for heavy lifting) and **functional apps** (forms and input systems), rendered with **OpenUI** on a component catalog we own. All of it runs inside the firm's own tenant, on an **open-source stack**, with LLMs consumed as **managed APIs** (Azure AI Foundry, AWS Bedrock, OpenRouter for non-confidential work) behind a self-run LiteLLM gateway.

This repo is a **system design**, not an implementation: a take-home for a principal engineer role. It contains the design, the decisions behind it, the contracts a team would build against, a threat model, a runnable cost model and an eval suite.

> Infrastructure: **Azure**, with the AWS equivalent in brackets as `(AWS: …)`. Everything above the VM layer is open source and identical on both.

> 🔎 **[Explore the design interactively](https://akbarsha03.github.io/keystone/)**: start from 8 high-level concepts and zoom into components, then flows (data access, pipelines, retrieval, observability, publish pipeline, generation ladder, isolation layers, supply chain, rollout). The side panel explains whatever you select in plain English (green box), then the key point, numbers, stack and doc links. Builder platform → Builder UI + BFF has a live preview of the visual builder. Source: [prototype/keystone-explorer.html](prototype/keystone-explorer.html).

## The one idea

**The platform guarantees what the LLM can't be trusted to get right.**

| Concern | Guaranteed by the platform, not by generated code |
|---|---|
| Login | Envoy Gateway enforces OIDC (Keycloak, federated to Entra ID) before any request reaches an app |
| Warehouse data | Certified connectors + Cube semantic layer, queried **as the viewer** so the platform's own row and column policies apply; the model never sees the rows |
| App data (forms) | PostgREST + Postgres row-level security and column grants compiled from the app's entity spec |
| What the model writes | Views in OpenUI Lang, entity specs, pipeline specs and metric queries; trusted renderers and compilers turn them into what runs |
| Schema changes | Spec compiler + Atlas plan migrations; the LLM never writes DDL |
| Secrets | OpenBao injects at runtime; none in code, sandbox or prompts |
| Dependencies | Allowlisted Verdaccio registry only; no public npm, no CDN scripts |
| Running untrusted code | Custom-variant apps: Kata microVM per sandbox, Cilium egress to the registry only; pipelines: compiled DAGs on locked-down job clusters |
| Model data handling | Managed LLM APIs under the enterprise agreement, routed by data classification in LiteLLM; Confidential and PII never reach OpenRouter |

So a wrong LLM output stays a quality problem and never becomes a security incident, or a wrong number on a CFO's desk.

## System overview

```mermaid
flowchart TB
    U(["Employees · browser · corporate SSO"])

    subgraph GWL["Gateway layer"]
        direction LR
        ENV["Envoy Gateway<br/>OIDC · CSP · routing"]
        KC["Keycloak<br/>federated to Entra ID"]
    end

    subgraph PL["Platform layer"]
        direction LR
        BFF["Next.js BFF<br/>builder UI · SSE"]
        RT["App runtime<br/>OpenUI renderer · copilot"]
        TMP["Temporal workflows<br/>agent turn · publish · lifecycle"]
        SC["Spec compiler<br/>schema · RLS · grants"]
        OPA["OPA<br/>publish tiers"]
    end

    subgraph AIL["AI layer - managed APIs"]
        direction LR
        LIT["LiteLLM<br/>budgets · routing"]
        PROV["Azure AI Foundry (AWS: Bedrock)<br/>OpenRouter: non-confidential only"]
    end

    subgraph DAL["Data access layer"]
        direction LR
        CUBE["Cube<br/>metrics · cache · row security"]
        CONN["Connectors<br/>Trino · ADBC · MCP tools"]
        AF["Airflow<br/>pipeline spec → DAG"]
    end

    subgraph FDP["Firm data platforms - queried in place"]
        direction LR
        LAKE[("Databricks · Snowflake · Fabric<br/>(AWS: Redshift, EMR)")]
    end

    subgraph SBL["Untrusted layer - custom-app variant"]
        direction LR
        SBX["agent-sandbox + Kata<br/>microVM per project"]
    end

    subgraph DL["Data layer"]
        direction LR
        PG[("CloudNativePG<br/>+ PostgREST")]
        CEPH[("Ceph RGW<br/>apps · backups")]
        GIT[("Forgejo<br/>repo per app")]
        BAO[("OpenBao<br/>secrets")]
    end

    subgraph SHL["Supply chain + ship"]
        direction LR
        REG[("Verdaccio + Harbor<br/>allowlisted packages, images")]
        TEK["Tekton + Chains<br/>clean build · gates · sign"]
    end

    U -->|HTTPS| GWL
    GWL -->|"builder traffic"| PL
    GWL -->|"published apps · data API"| DL
    PL -->|"prompts, no secrets"| AIL
    PL -->|"files only"| SBL
    PL -->|"views · metric queries"| DAL
    DAL -->|"as the viewer · jobs as the app"| FDP
    PL -->|"versions · state"| DL
    SBL -->|"egress: registry only"| SHL
    SHL -->|"signed artifacts"| DL
```

| Layer | What it does |
|---|---|
| **Gateway** | Every request is authenticated (OIDC via Keycloak, federated to Entra ID) before it reaches the builder, a preview or a published app. CSP is set here. |
| **Platform** | The builder UI (Next.js), the app runtime that renders OpenUI views on `@corp/ui` (plus a CopilotKit copilot), Temporal workflows for agent turns, publish and app lifecycle, the spec compiler, and OPA tier policies. |
| **AI** | Router and coder models consumed as managed APIs (Azure AI Foundry; AWS: Bedrock; OpenRouter for non-confidential work), all through a self-run LiteLLM gateway that enforces budgets, failover and classification-based routing. |
| **Data access** | Cube semantic layer (certified metrics, cache, row security), certified connectors (Trino, ADBC, MCP tools), Airflow compiling pipeline specs to DAGs. |
| **Firm data platforms** | Databricks, Snowflake, Fabric (AWS: Redshift, EMR): queried in place as the viewer; heavy jobs run there as the app's service principal. |
| **Untrusted** | Only for the custom (Next.js) variant: generated code runs in a Kata microVM per project (agent-sandbox), with network egress to the internal registry only. |
| **Data** | CloudNativePG (platform DB and a schema per app), PostgREST data API with RLS, Ceph object storage, Forgejo repo per app, OpenBao secrets, Valkey streams. |
| **Supply chain + ship** | Allowlisted Verdaccio and Harbor registries; Tekton rebuilds every publish from source, runs the security gates and signs it (Chains + cosign). |

<details>
<summary><b>Detailed container view</b> (every service and how they connect)</summary>

```mermaid
flowchart LR
    subgraph Client["Browser - employee on corp network"]
        UI["Chat · preview iframe · code · history"]
        APPU["Published app"]
    end

    subgraph K8S["Kubernetes - AKS (AWS: EKS) - one stamp"]
        GW["Envoy Gateway<br/>OIDC via Keycloak, CSP"]
        KC["Keycloak<br/>federated to Entra ID"]
        BFF["Next.js BFF<br/>SSE relay"]
        TMP["Temporal<br/>workflows"]
        WRK["Temporal workers<br/>agent loop, publish, lifecycle"]
        OPA["OPA<br/>tier + approval policy"]
        LLMGW["LiteLLM gateway"]
        subgraph SBX["Sandbox node pool - Kata microVMs"]
            S1["agent-sandbox<br/>per project: files + Vite"]
        end
        RT["App runtime<br/>OpenUI renderer, CopilotKit"]
        CUBE["Cube<br/>semantic layer + cache"]
        CONN["Connectors<br/>Trino, ADBC, MCP tools"]
        AF["Airflow<br/>DAG factory"]
        SPK["Spark operator<br/>fallback compute"]
        PREV["Preview route<br/>*.keystone-preview.net<br/>ext_authz token check"]
        REST["PostgREST<br/>entity API"]
        VK[("Valkey<br/>progress streams")]
        PG[("CloudNativePG<br/>platform DB, Temporal DB")]
        APPDB[("CloudNativePG fleet<br/>schema per app")]
        GIT[("Forgejo<br/>repo per app")]
        CEPH[("Ceph RGW<br/>apps/{id}/{version}/, backups")]
        BAO[("OpenBao")]
        TEK["Tekton + Chains<br/>clean builds, provenance"]
        REG[("Verdaccio + Harbor<br/>allowlisted packages, images")]
    end

    subgraph FDP["Firm data platforms - queried in place"]
        LAKE[("Databricks, Snowflake, Fabric<br/>Unity Catalog, Purview<br/>(AWS: Redshift, EMR)")]
    end

    subgraph EXT["Managed LLM APIs - enterprise agreement"]
        PROV["Azure AI Foundry (AWS: Bedrock)<br/>OpenRouter: non-confidential only"]
    end

    UI --> GW --> BFF
    GW --- KC
    BFF --> TMP --> WRK
    WRK --> VK --> BFF
    WRK --> LLMGW -->|"private endpoint, routed by classification"| PROV
    WRK --> S1
    WRK --> OPA
    WRK --> PG
    WRK --> GIT
    WRK --> TEK
    S1 -->|"egress: registry only (Cilium)"| REG
    UI -->|"signed short-lived token"| PREV --> S1
    TEK --> REG
    TEK --> CEPH
    APPU --> GW
    GW --> CEPH
    GW --> REST --> APPDB
    GW --> RT --> CUBE --> CONN -->|"viewer's own token (OBO)"| LAKE
    WRK -->|"schemas, metric defs"| CONN
    WRK --> AF -->|"job as app principal"| LAKE
    AF --> SPK
    BAO --> GW
```

</details>

More: [request lifecycle](docs/design.md#request-lifecycle-one-prompt--updated-preview-durable) · [platform data model](docs/design.md#platform-data-model) · [deployment stamps](docs/design.md#deployment-stamps-residency) · [trust boundaries](docs/design.md#trust-boundaries) · [full design](docs/design.md)

## Diagram index

Every diagram in the repo (27), grouped by document. Links jump to the heading above each diagram; GitHub renders them all.

### System design

| # | Diagram | Section | Type | What it shows |
|---|---|---|---|---|
| 1 | [Core user journey](docs/design.md#core-user-journey) | [4. Product and users](docs/design.md#4-product-and-users) | Flowchart | From creating a project to a live, governed app and its lifecycle |
| 2 | [Layered overview](docs/design.md#layered-overview) | [5. Architecture](docs/design.md#5-architecture) | Flowchart | The six layers and what may cross between them (also in this README) |
| 3 | [Container view](docs/design.md#container-view) | [5. Architecture](docs/design.md#5-architecture) | Flowchart | Every service in a stamp and how they connect |
| 4 | [Request lifecycle: one prompt → updated preview (durable)](docs/design.md#request-lifecycle-one-prompt--updated-preview-durable) | [5. Architecture](docs/design.md#5-architecture) | Sequence | One chat message through BFF, Temporal, models, sandbox and git, with streaming |
| 5 | [Platform data model](docs/design.md#platform-data-model) | [5. Architecture](docs/design.md#5-architecture) | Entity-relationship | Users, projects, messages, versions, deployments, templates |
| 6 | [Deployment stamps (residency)](docs/design.md#deployment-stamps-residency) | [5. Architecture](docs/design.md#5-architecture) | Flowchart | One stamp per geography, global directory, warm DR stamp |
| 6a | [Retrieval (RAG)](docs/design.md#retrieval-rag-catalog-templates-and-documents) | [6. Agent and LLM pipeline](docs/design.md#6-agent-and-llm-pipeline) | Flowchart | Sources → chunk by structure → permission metadata → embed → pgvector → hybrid search with pre-filter → rerank → re-check → cited context |
| 7 | [Agent loop (a Temporal workflow)](docs/design.md#agent-loop-a-temporal-workflow) | [6. Agent and LLM pipeline](docs/design.md#6-agent-and-llm-pipeline) | Flowchart | Classify, pick a rung, tool calls, checks, retries, commit |
| 8 | [Failure path (non-technical user never sees a broken preview)](docs/design.md#failure-path-non-technical-user-never-sees-a-broken-preview) | [6. Agent and LLM pipeline](docs/design.md#6-agent-and-llm-pipeline) | Flowchart | Rollback, best-of-3 escalation, plain-language message, CoE failure queue |
| 9 | [LLM resilience](docs/design.md#llm-resilience) | [6. Agent and LLM pipeline](docs/design.md#6-agent-and-llm-pipeline) | Flowchart | What runs when the coder fleet is busy or down (degrade by rung) |
| 10 | [Preview path](docs/design.md#preview-path) | [7. Sandbox and preview](docs/design.md#7-sandbox-and-preview) | Sequence | Signed 60s token, Envoy ext_authz, separate preview domain |
| 11 | [How it fits together](docs/design.md#how-it-fits-together) | [8. Data access](docs/design.md#8-data-access) | Flowchart | Entity spec → spec compiler → schema, RLS, PostgREST, Atlas, generators |
| 12 | [Tenancy and API](docs/design.md#tenancy-and-api) | [8. Data access](docs/design.md#8-data-access) | Sequence | A published app reading data: gateway, PostgREST, role, RLS |
| 13 | [Schema changes on live data](docs/design.md#schema-changes-on-live-data) | [8. Data access](docs/design.md#8-data-access) | Flowchart | Spec diff → Atlas plan → confirm destructive changes → backup → apply |
| 13a | [Data app read path](docs/design.md#data-app-read-path) | [8. Data access](docs/design.md#8-data-access) | Sequence | Viewer → OpenUI runtime → Cube (cache, row security) → on-behalf-of token → Databricks / Snowflake / Fabric |
| 13b | [Pipelines](docs/design.md#pipelines-airflow-orchestrates-compute-runs-where-the-data-lives) | [8. Data access](docs/design.md#8-data-access) | Flowchart | Pipeline spec → validation → DAG factory → Airflow → Databricks Jobs / Spark → quality gates → lakehouse → Cube |
| 14 | [Trust boundaries](docs/design.md#trust-boundaries) | [9. Security](docs/design.md#9-security-containing-the-attack-vectors) | Flowchart | Trusted, model, untrusted, supply-chain and publish zones; what each may reach |
| 15 | [Supply chain pipeline (the internal-registry approach)](docs/design.md#supply-chain-pipeline-the-internal-registry-approach) | [9. Security](docs/design.md#9-security-containing-the-attack-vectors) | Flowchart | npm packages and model weights from ingest to signed, hosted artifact |
| 16 | [Generation ladder: stop at the cheapest rung that works](docs/design.md#generation-ladder-stop-at-the-cheapest-rung-that-works) | [10. Cost](docs/design.md#10-cost-template-first-generation) | Flowchart | Rungs 1-4 from template instantiation to from-scratch, with fix loop |
| 17 | [Rung 2 in detail: the model writes a spec, not code](docs/design.md#rung-2-in-detail-the-model-writes-a-spec-not-code) | [10. Cost](docs/design.md#10-cost-template-first-generation) | Sequence | Router emits a JSON spec, generators write ~80% of the code |
| 18 | [Convert any app into a template](docs/design.md#convert-any-app-into-a-template) | [10. Cost](docs/design.md#10-cost-template-first-generation) | Flowchart | Sanitize, parameterize, extract generators, gate, review, publish |
| 19 | [Prompt cache layout (order matters)](docs/design.md#prompt-cache-layout-order-matters) | [10. Cost](docs/design.md#10-cost-template-first-generation) | Flowchart | Prompt layers from most to least shared for vLLM prefix caching |
| 20 | [Publish pipeline (a Temporal workflow)](docs/design.md#publish-pipeline-a-temporal-workflow) | [11. Publish and app lifecycle](docs/design.md#11-publish-and-app-lifecycle) | Sequence | OPA tier, Tekton build and gates, approvals, migration, atomic route switch |
| 21 | [Lifecycle (Temporal schedules drive it)](docs/design.md#lifecycle-temporal-schedules-drive-it) | [11. Publish and app lifecycle](docs/design.md#11-publish-and-app-lifecycle) | State machine | Draft, published, flagged, archived, handover, ejected |
| 21a | [Alerting: who gets told, and how](docs/design.md#alerting-who-gets-told-and-how) | [12. Observability and SLOs](docs/design.md#12-observability-and-slos) | Flowchart | Signals → Alertmanager / notifier workflow → paging, Teams, email, ServiceNow, in-app; noisy-neighbour limits per shared resource |
| 22 | [Phases (gated on exit criteria, not dates)](docs/design.md#phases-gated-on-exit-criteria-not-dates) | [13. Rollout, team and phasing](docs/design.md#13-rollout-team-and-phasing) | Flowchart | Spike → pilot → expand → firm-wide, with exit criteria |

### Security

| # | Diagram | Section | Type | What it shows |
|---|---|---|---|---|
| 23 | [Trust boundaries](docs/threat-model.md#trust-boundaries) | [Trust boundaries](docs/threat-model.md#trust-boundaries) | Flowchart | The 8 boundaries (incl. firm data platforms and external clients) the STRIDE tables are organised by |

### Research (Lovable)

| # | Diagram | Section | Type | What it shows |
|---|---|---|---|---|
| 24 | [1. What Lovable offers](docs/research/lovable.md#1-what-lovable-offers) | [1. What Lovable offers](docs/research/lovable.md#1-what-lovable-offers) | Mind map | Lovable feature map |
| 25 | [Inferred high-level architecture](docs/research/lovable.md#inferred-high-level-architecture) | [2. How Lovable is likely built](docs/research/lovable.md#2-how-lovable-is-likely-built) | Flowchart | Lovable's likely architecture (Modal sandboxes, context selection, publish) |
| 26 | [Request lifecycle (one prompt → updated preview)](docs/research/lovable.md#request-lifecycle-one-prompt--updated-preview) | [2. How Lovable is likely built](docs/research/lovable.md#2-how-lovable-is-likely-built) | Sequence | Lovable's prompt-to-preview flow |
| 27 | [3. Scaling challenges and how they likely solved them](docs/research/lovable.md#3-scaling-challenges-and-how-they-likely-solved-them) | [3. Scaling challenges and how they likely solved them](docs/research/lovable.md#3-scaling-challenges-and-how-they-likely-solved-them) | Flowchart | Scaling challenges and the fixes Lovable used |

## Headline numbers

| | |
|---|---|
| Design point | 20k builders · 2k daily active · ~200 concurrent sessions · ~5k published apps (10× headroom) |
| LLM spend, year 1 | **~$0.08M/yr** as designed (OpenUI apps write views, not code: ~2.7× cheaper per turn); ~$0.8M at 10× |
| Warehouse compute, year 1 | **~$0.48M/yr** (pipelines ~$0.44M, dashboard queries ~$0.05M with an 80% Cube cache hit): **~6× the LLM bill**, so caching and pipeline budgets are the main levers |
| Custom variant alone | ~$0.17M/yr template-first vs ~$0.43M without; templates save ~$2.6M/yr at 10× |
| SLOs | Preview p50 < 10s on template paths · ≥ 90% generation success · 99.9% published apps |

All from [`cost-model/cost_model.py`](cost-model/cost_model.py). Change an assumption and rerun.

## How to read this repo

| If you have | Read |
|---|---|
| 5 minutes | This README + [design.md §0 Summary](docs/design.md#0-summary) (trade-off, decisions, OSS stack table) |
| 30 minutes | [docs/design.md](docs/design.md) §4-13 (architecture, agent, sandbox, data, security, cost, lifecycle, SLOs, rollout) |
| A security hat on | [docs/threat-model.md](docs/threat-model.md) (STRIDE per trust boundary) + design.md §9 |
| An architect hat on | [docs/adr/](docs/adr/README.md) (20 decisions, with superseded ones kept) + [contracts/](contracts/) |
| A finance hat on | `python3 cost-model/cost_model.py` |
| A preference for pictures | [Diagram index](#diagram-index): all 27 diagrams, one click each |
| A preference for clicking | [Interactive explorer](https://akbarsha03.github.io/keystone/): zoom from concepts to components to flows |

## Documentation index

Every page in the repo, with what you'll find there. Section links jump straight to the heading.

### System design ([docs/design.md](docs/design.md))

| Section | Overview |
|---|---|
| [0. Summary](docs/design.md#0-summary) | The one idea, principles, scale assumptions, the open-source trade-off, key decisions with rejected alternatives, full OSS stack table with Azure (AWS) equivalents |
| [4. Product and users](docs/design.md#4-product-and-users) | Personas and audiences, scope, the three app types (data, functional, custom), core user journey |
| [5. Architecture](docs/design.md#5-architecture) | Layered overview, container view, durable request lifecycle (Temporal), platform data model, deployment stamps |
| [6. Agent and LLM pipeline](docs/design.md#6-agent-and-llm-pipeline) | Router and coder models as managed APIs (Foundry, Bedrock, OpenRouter) behind LiteLLM, classification-based routing, retrieval (RAG) over catalog, templates and documents with a permission pre-filter on chunk metadata, agent loop, failure path, LLM resilience, promptfoo eval gate |
| [7. Sandbox and preview](docs/design.md#7-sandbox-and-preview) | agent-sandbox + Kata microVMs, warm pool sizing, Cilium egress, preview path on a separate domain |
| [8. Data access](docs/design.md#8-data-access) | Data apps: connector catalog, Cube semantic layer, viewer identity (on-behalf-of), Airflow + Spark pipelines, finance-grade numbers. Functional apps: PostgREST over schema per app, per-app token binding, RLS and column grants, spec compiler + Atlas migrations |
| [9. Security: containing the attack vectors](docs/design.md#9-security-containing-the-attack-vectors) | Trust boundaries, 27 attack vectors and controls (incl. generated queries, confused deputy, injection through data, export, small-cell inference, pipelines, cross-client, retrieval existence leaks and stale permissions), supply-chain pipeline |
| [10. Cost: template-first generation](docs/design.md#10-cost-template-first-generation) | Two running costs (LLM tokens, warehouse compute), generation ladder, template library, prompt-cache layout, cost levers, annual spend |
| [11. Publish and app lifecycle](docs/design.md#11-publish-and-app-lifecycle) | Publish tiers T0-T4 (OPA, incl. external clients and SOX maker-checker), publish workflow (Tekton + Chains), shared app host, app lifecycle and eject |
| [12. Observability and SLOs](docs/design.md#12-observability-and-slos) | SLOs, telemetry (OpenTelemetry, Prometheus, Jaeger, OpenSearch, Langfuse), noisy neighbours, alerting to on-call, app owners and business users (Alertmanager, Grafana, Teams, email, ServiceNow) |
| [13. Rollout, team and phasing](docs/design.md#13-rollout-team-and-phasing) | Spike, pilot, expand, firm-wide phases with exit criteria; team of ~12 + data stewards |
| [14. Risks and open questions](docs/design.md#14-risks-and-open-questions) | Risks with impact and mitigation |
| [15. Out of scope (v1)](docs/design.md#15-out-of-scope-v1) | What v1 deliberately leaves out |

### Security

| Page | Overview |
|---|---|
| [Threat model](docs/threat-model.md) | STRIDE analysis of Keystone, assuming the model and generated code are hostile |
| ↳ [Trust boundaries](docs/threat-model.md#trust-boundaries) | Diagram of the 6 trust boundaries |
| ↳ [Threats by boundary](docs/threat-model.md#threats-by-boundary) | Threat → control tables for each boundary, mapped to design §9 vectors |
| ↳ [Residual risks (accepted, monitored)](docs/threat-model.md#residual-risks-accepted-monitored) | Risks we accept and how we watch them |
| [9. Security: containing the attack vectors](docs/design.md#9-security-containing-the-attack-vectors) | Attack vectors V1-V16 and the supply-chain pipeline |

### Architecture decision records ([docs/adr/](docs/adr/README.md))

| ADR | Decision | Status |
|---|---|---|
| [0001](docs/adr/0001-self-host-on-azure.md) | Self-host Keystone in the firm's Azure tenant | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0002](docs/adr/0002-claude-via-microsoft-foundry.md) | Use Claude through Microsoft Foundry | Superseded by [ADR-0012](docs/adr/0012-self-hosted-open-weight-llm.md); intent revived in [ADR-0015](docs/adr/0015-managed-llm-apis.md) |
| [0003](docs/adr/0003-aca-dynamic-sessions-sandbox.md) | Run generated code in ACA dynamic sessions | Superseded by [ADR-0013](docs/adr/0013-agent-sandbox-kata.md) |
| [0004](docs/adr/0004-shared-data-service.md) | Shared data service: schema per app, entity API, RLS | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0005](docs/adr/0005-spec-driven-migrations.md) | Platform generates migrations from spec diffs | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0006](docs/adr/0006-publish-tiers.md) | Tiered publish governance (T0-T3) | Accepted |
| [0007](docs/adr/0007-shared-app-host.md) | One shared host for all published apps | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0008](docs/adr/0008-git-repo-per-app.md) | Version every app in its own git repo | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0009](docs/adr/0009-durable-agent-runs.md) | Run agent loops as durable queued jobs | Superseded by [ADR-0014](docs/adr/0014-temporal-durable-workflows.md) |
| [0010](docs/adr/0010-deployment-stamps.md) | One deployment stamp per geography | Amended by [ADR-0011](docs/adr/0011-open-source-first-stack.md) |
| [0011](docs/adr/0011-open-source-first-stack.md) | Open-source-first stack | Amended by [ADR-0015](docs/adr/0015-managed-llm-apis.md) (except the LLM) |
| [0012](docs/adr/0012-self-hosted-open-weight-llm.md) | Self-host open-weight models | Superseded by [ADR-0015](docs/adr/0015-managed-llm-apis.md) |
| [0013](docs/adr/0013-agent-sandbox-kata.md) | Run generated code in agent-sandbox + Kata microVMs | Accepted |
| [0014](docs/adr/0014-temporal-durable-workflows.md) | Temporal for durable agent runs, publish and lifecycle | Accepted |
| [0015](docs/adr/0015-managed-llm-apis.md) | Consume LLMs as managed APIs (Azure AI Foundry, AWS Bedrock, OpenRouter) behind LiteLLM | Accepted |
| [0016](docs/adr/0016-app-types-and-openui.md) | Two app types (data, functional), rendered with OpenUI by default; Next.js as the custom variant | Accepted |
| [0017](docs/adr/0017-data-connectivity-and-semantic-layer.md) | Query data in place through certified connectors and a Cube semantic layer, as the viewer | Accepted |
| [0018](docs/adr/0018-pipelines-airflow-spark.md) | Pipelines: our Airflow orchestrates, compute runs where the data lives | Accepted |
| [0019](docs/adr/0019-external-audience-tier.md) | T4 external tier for sharing data apps with clients | Accepted |
| [0020](docs/adr/0020-retrieval-and-permission-aware-rag.md) | Retrieval (RAG) over catalog, templates and documents: structure-aware chunks, pgvector + RLS permission pre-filter, re-check on read; OpenSearch k-NN at 10× | Accepted |

### Contracts, models and evals

| File | Overview |
|---|---|
| [contracts/entity-spec.schema.json](contracts/entity-spec.schema.json) | App data model (JSON Schema). Compiled into the Postgres schema, column grants, RLS policies, PostgREST config and Atlas desired state; drives the generators |
| [contracts/data-service.openapi.yaml](contracts/data-service.openapi.yaml) | PostgREST data API for the example app, including how a request is authorized end to end |
| [contracts/agent-tools.json](contracts/agent-tools.json) | The 13 tools the model can call (views, retrieval, metrics, datasets, pipeline spec, and file edits for the custom variant), with server-side validation rules |
| [contracts/pipeline-spec.schema.json](contracts/pipeline-spec.schema.json) | What the model may write for a pipeline: bound sources, SELECT or template transforms, checks, capped schedule and budget; output schema is server-derived |
| [contracts/sandbox.ts](contracts/sandbox.ts) | Thin sandbox interface over agent-sandbox + Kata (E2B fallback) |
| [contracts/template.schema.json](contracts/template.schema.json) | Template manifest (`template.json`) that drives matching, parameters and generators |
| [cost-model/cost_model.py](cost-model/cost_model.py) | Runnable model: scale → tokens per rung → $/year, with the value of templates and prompt caching; self-checking |
| [evals/promptfooconfig.yaml](evals/promptfooconfig.yaml) | promptfoo eval suite: template/rung, migrations, safety cases and the merge gate |
| [prototype/keystone-explorer.html](prototype/keystone-explorer.html) | Interactive zoomable system design, single HTML file; published at [akbarsha03.github.io/keystone/](https://akbarsha03.github.io/keystone/) |
| [prototype/zoom-explorer.html](prototype/zoom-explorer.html) | The same zoom UX on mock data, kept as the interaction prototype |
| [prototype/visual-builder.html](prototype/visual-builder.html) | The builder UX on mock data: chat, live OpenUI preview, visual edit with an inspector, OpenUI Lang and lineage views, for a data app and a functional app; embedded in the explorer under Builder platform → Builder UI + BFF |

### Research

| Page | Overview |
|---|---|
| [How Lovable works](docs/research/lovable.md) | Input to the design: what Lovable does, how it's built, how it scaled |
| ↳ [1. What Lovable offers](docs/research/lovable.md#1-what-lovable-offers) | Feature map |
| ↳ [2. How Lovable is likely built](docs/research/lovable.md#2-how-lovable-is-likely-built) | Public facts, inferred architecture, request lifecycle |
| ↳ [3. Scaling challenges and how they likely solved them](docs/research/lovable.md#3-scaling-challenges-and-how-they-likely-solved-them) | Challenges → fixes (sandboxes, cost, vendor risk, security) |
| ↳ [Sources](docs/research/lovable.md#sources) | Links to Lovable, Modal and other sources |

## What we build vs what we adopt

**Adopted (open source):** Kubernetes, Cilium, Envoy Gateway, Keycloak, LiteLLM, Temporal, Valkey, CloudNativePG, PostgREST, Atlas, OPA, agent-sandbox, Kata Containers, Rook-Ceph, OpenBao, Forgejo, Verdaccio, Harbor, Tekton + Chains, cosign, Semgrep, gitleaks, OSV-Scanner, GuardDog, Trivy, Syft/Grype, OpenTelemetry, Prometheus, Jaeger, OpenSearch, Grafana, Langfuse, promptfoo, Plop, ts-morph, Next.js, Argo CD, OpenTofu; for data: OpenUI, CopilotKit + AG-UI, pgvector, Docling, Cube, Trino, ADBC / Arrow, SQLGlot, OpenMetadata, Airflow, dbt Core, Spark operator, Delta Lake / Iceberg.

**Consumed as managed APIs (not self-run):** the LLMs: Azure AI Foundry, AWS Bedrock, OpenRouter (non-confidential only).

**Connected to, not replaced:** the firm's data platforms (Databricks, Snowflake, Fabric, Unity Catalog, Purview) and Entra ID.

**Built (the product):** Temporal workflows (agent turn, publish, lifecycle), the spec compiler, the agent tools, Rego policies, the template catalog with generators and context cards, the builder UI, the `@corp/ui` component catalog for OpenUI, the pipeline-spec → DAG factory, and the connector MCP servers.

## Validation

Everything here is checked, not just written:
- All Mermaid diagrams render (`@mermaid-js/mermaid-cli`).
- JSON Schemas are valid (Draft 2020-12), their examples validate, and negative cases are rejected (unknown field type, missing stable ID, missing classification, `npm:` aliases / git URLs / tarballs as dependency versions).
- OpenAPI lints clean with Redocly (only the license warning, as this is private).
- `sandbox.ts` type-checks under `tsc --strict`.
- `promptfoo validate` accepts the eval config.
- `cost_model.py` runs its own assertions before printing.

## Status

Design accepted for presentation (2026-12-21). Next: a ~4-week spike on the biggest risks (Kata + Cilium egress lockdown, PostgREST + RLS pen test, model bake-off across providers, provider quota and failover), then a pilot with one business unit, per [design.md §13](docs/design.md#13-rollout-team-and-phasing).
