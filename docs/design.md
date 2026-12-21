# Keystone: System Design

> Take-home design for EY (principal engineer). **Keystone** is an internal-only, enterprise AI app builder in the style of Lovable: employees describe what they need in chat and get a working, governed, hosted app. Most of what they build are **data apps** (dashboards and trend analysis over the firm's lakehouse and warehouses) and **functional apps** (forms and input systems); audiences include finance heads and, later, their clients.
> Not public. **Open-source stack in the firm's own tenant; LLMs consumed as managed APIs** (Azure AI Foundry, AWS Bedrock, OpenRouter for non-confidential work) behind a self-run LiteLLM gateway.
> Date: 2026-12-21 · Infrastructure: **Azure**, with the AWS equivalent in brackets as `(AWS: …)` wherever a cloud resource is named. Everything above the VM layer is open source and identical on both; the LLM is a managed API on either.

---

## 0. Summary

### The one idea

**The platform guarantees what the LLM can't be trusted to get right.** Login is enforced at the gateway; warehouse data is read **as the viewer** through certified connectors and governed metrics; app data goes through row-level security in Postgres; schema changes come from a spec diff, pipelines from a pipeline spec, secrets from the vault, and dependencies from an allowlisted registry. The LLM writes **views, specs and metric queries** inside those rails, renders only components we own, and never handles the numbers, so a wrong output stays a quality problem and never becomes a security incident or a wrong figure on a CFO's desk.

### Design principles

1. **Model is untrusted, and so is the builder's judgment about code.** Builders are non-technical, so every safety property is enforced by the platform, never by review of generated code.
2. **Cheapest token is the one never generated.** Templates and deterministic generators first; LLM writes the delta. With per-token APIs every avoided token is money saved.
3. **Templates do four jobs:** lower cost, higher quality (tested base), resilience (rungs 1-2 work with no LLM) and a hedge against model and price changes (the more the generator writes, the less the model matters).
4. **Open source for what we run, managed APIs for what we can't; build only the product.** Every commodity layer we operate is a proven OSS project; models are consumed, never hosted. Custom code is limited to what makes Keystone Keystone: the orchestrator workflows, the spec compiler, the tools, the policies, the templates.
5. **Measured gates, not dates.** Rollout phases, model changes and template changes all pass numeric exit criteria.
6. **Specs, not code; metrics, not SQL.** The model describes views (OpenUI Lang), entities, pipelines and metric queries; trusted compilers and renderers turn them into what runs. Every number on screen traces to a certified metric, a query, a source and an as-of time.
7. **Query data where it lives, as the person looking.** No copies of finance data in Keystone; the warehouse's own row and column policies decide what each viewer sees.

### Scale assumptions (design point)

| Metric | Year-1 design point | Headroom |
|---|---|---|
| Builders (staff who create apps) | ~20k (5% of ~400k staff) | 10× |
| Daily active builders | ~2k | 10× |
| Concurrent generation sessions (peak) | ~200 | 10× |
| Published apps | ~5k | 10× |
| AI turns per day | ~16k (2k builders × ~8 turns); ~90% on OpenUI apps | 10× |
| Dashboard views per day | ~15k, ~6 queries each, ~80% served from the semantic-layer cache | 10× |
| Scheduled pipelines | ~600 daily (about 20% of data apps) | 10× |

About 1% of Lovable's sandbox scale (20k concurrent). A modest warm pool and reserved API quota cover year 1.

### Open source for the platform, managed APIs for the model

We run every layer of the platform on open source. We do **not** run models: a GPU fleet (quota, serving, model bake-offs, an ML-infrastructure team) is not something we can operate, so the LLM is a managed per-token API behind our own LiteLLM gateway.

| We gain | We pay |
|---|---|
| **No GPU fleet**: ~$0.08M/yr of tokens in year 1 (OpenUI apps; ~$0.17M if every app were generated Next.js) instead of a ~$0.95M/yr GPU floor, and no ML-infrastructure team | **A processor sees prompts and code**: covered by the enterprise agreement (no training on our data, private endpoints, region pinned); Confidential and PII never go to OpenRouter |
| **Frontier model quality** on long multi-file edits, and new models as soon as providers ship them | **Provider dependence**: outages, rate limits and deprecations on their schedule; LiteLLM fails over Foundry ↔ Bedrock |
| **Pay per use**: cost follows turns, and every token a template avoids is money saved | **Cost scales with usage**: LiteLLM budgets per user, route and BU; templates and prompt caching are the main levers (§10) |
| **Portability kept**: one OpenAI-compatible API through LiteLLM; switching provider is config | **We still run stateful systems** (Postgres, object storage, secrets, workflows): +2 engineers (§13) |

Decision owner: product. Recorded in [ADR-0011](adr/0011-open-source-first-stack.md) and [ADR-0015](adr/0015-managed-llm-apis.md), which supersedes the earlier self-hosted plan ([ADR-0012](adr/0012-self-hosted-open-weight-llm.md)).

### Key decisions and alternatives rejected

| Area | Decision | Rejected | Why |
|---|---|---|---|
| Stack | **Open source on Kubernetes**; Azure supplies VMs, disks, network (AWS: same) | Managed PaaS per layer | Portability and no per-layer lock-in, chosen over lower ops load |
| LLM | **Managed APIs**: Azure AI Foundry primary, AWS Bedrock failover, OpenRouter for non-confidential work, all behind self-run LiteLLM | Self-hosted open-weight models (ADR-0012); one provider called directly | We can't operate a GPU fleet; frontier quality, per-token cost, cross-provider failover (§6) |
| Sandbox | **agent-sandbox + Kata Containers** (microVM per sandbox) | ACA dynamic sessions (managed); self-hosted E2B (fallback) | K8s-native, portable, OSS; E2B self-host is GCP/AWS-first |
| Agent runtime | **Temporal** durable workflows | Queue + hand-written checkpoints; agent loop in route handlers | Resume, retries, timers and multi-day approvals for free |
| App data API | **PostgREST**: schema per app, JWT claims → Postgres roles → RLS | Custom data service; DB per app; shared tables | Exactly the pattern we designed, already built and battle-tested |
| Schema change | **Atlas** declarative diff, driven by our spec compiler | LLM writes SQL; hand-written diff engine | Deterministic, destructive-change aware |
| Policy | **OPA** (Rego) for tiers and approvals | `if` statements in services | Versioned, testable, auditable policy |
| Gateway | **Envoy Gateway** with OIDC (Keycloak, federated to Entra ID) | Cloud app gateway; per-app login code | Login and CSP are platform guarantees |
| Publish host | **Ceph RGW (S3 API)** behind Envoy, version folders | Static site per app | One host for 5k apps, instant rollback |
| Build + provenance | **Tekton + Tekton Chains** (SLSA provenance, cosign) | Custom build service | Signed artifacts without custom code |
| Versions | **Forgejo**, one git repo per app | JSON snapshots | Template upgrades become merges; eject = clone; tamper-evident |
| Eject | One-way into the normal SDLC | Two-way sync | Off-platform edits break every platform guarantee |
| Residency | One self-contained **deployment stamp** per geography | Global multi-region | Apps, data and models never cross a stamp |
| App rendering | **OpenUI Lang** on our `@corp/ui` catalog by default; CopilotKit + AG-UI copilot; Next.js generation as the custom variant ([ADR-0016](adr/0016-app-types-and-openui.md)) | Generate React for every app; buy a BI copilot | No generated code in most apps, ~2.7× fewer tokens per turn, covers input apps too |
| Data access | **Query in place** through certified connectors (Trino, ADBC) and the **Cube** semantic layer, as the viewer ([ADR-0017](adr/0017-data-connectivity-and-semantic-layer.md)) | Copy data into Keystone; LLM writes raw SQL anywhere | One metric definition, warehouse policies apply, no duplicated regulated data |
| Pipelines | **Our Airflow** compiles pipeline specs to DAGs; compute runs on Databricks / Fabric (AWS: EMR); Spark operator only as fallback ([ADR-0018](adr/0018-pipelines-airflow-spark.md)) | Our Spark for everything; each platform's scheduler | Data never leaves its platform; one approval and audit model |
| External audience | **T4 tier**: read-only data apps, Entra External ID, per-client row security ([ADR-0019](adr/0019-external-audience-tier.md)) | Copy dashboards into a client portal | Same governance, shipped after the internal pilot |

### Open-source stack and infrastructure glossary

Everything in the first two columns is identical on any cloud; only the last column changes.

| Role | Open-source component (license) | Runs on Azure (AWS equivalent) |
|---|---|---|
| Kubernetes | Upstream Kubernetes, Helm, **Argo CD** (Apache-2) GitOps | AKS control plane (AWS: EKS) |
| Infrastructure as code | **OpenTofu** (MPL-2) | Azure provider (AWS provider) |
| Network policy, egress | **Cilium** (Apache-2) FQDN egress policies, Hubble | VNet + NSGs (AWS: VPC + security groups) |
| Gateway, ingress | **Envoy Gateway** (Apache-2), Gateway API | Internal Load Balancer (AWS: internal NLB) |
| Identity broker | **Keycloak** (Apache-2), federated to the corporate IdP | Entra ID upstream (AWS: IAM Identity Center) |
| LLM providers (managed, not self-run) | Consumed as APIs; **OpenRouter** for non-confidential work and bake-offs | Azure AI Foundry, private endpoint (AWS: Bedrock, PrivateLink) |
| LLM gateway | **LiteLLM** (MIT core) | — |
| Models | Frontier coding model + small fast router model, chosen by the eval suite, pinned by provider model version | Deployed in the stamp's region / data zone |
| Durable workflows | **Temporal** (MIT) | on CloudNativePG |
| Streaming | **Valkey** (BSD) streams | — |
| Postgres | **CloudNativePG** (Apache-2), Barman backups + PITR | Premium SSD v2 disks (AWS: gp3/io2 EBS) |
| App data API | **PostgREST** (MIT), postgrest-js client | — |
| Migrations | **Atlas** Community (Apache-2); fallback pg-schema-diff (MIT) | — |
| Policy | **OPA** + Gatekeeper (Apache-2) | — |
| Sandboxes | **agent-sandbox** (kubernetes-sigs, Apache-2) + **Kata Containers** (Apache-2) | Nested-virt VMs, Dv5/Ev5 (AWS: `.metal` instances) |
| Object storage | **Rook-Ceph** RGW, S3 API (Apache-2 / LGPL) | Managed disks (AWS: EBS) |
| Secrets | **OpenBao** (MPL-2) + External Secrets Operator | Unseal via HSM (optional: Key Vault / AWS KMS) |
| Git | **Forgejo** (GPL-3) | — |
| npm registry | **Verdaccio** (MIT) + allowlist plugin | — |
| Container registry | **Harbor** (Apache-2) with Trivy | — |
| Build, provenance | **Tekton Pipelines + Chains** (Apache-2), **cosign** | — |
| Security gates | Semgrep CE, gitleaks, OSV-Scanner, GuardDog, Trivy, Syft/Grype | — |
| Metrics, traces, logs | **OpenTelemetry**, Prometheus, Jaeger, OpenSearch (Apache-2); Grafana (AGPL, unmodified) | — |
| Alerting | **Prometheus Alertmanager** (Apache-2) for routing; notifier workflow on Temporal | Paging via the firm's ITSM (ServiceNow / PagerDuty); Teams and email via Microsoft Graph (AWS: SNS / SES if the stamp runs there) |
| SIEM | **OpenSearch Security Analytics**, forwarded to the firm's SOC | (AWS: Security Hub, if the SOC lives there) |
| LLM tracing | **Langfuse** (MIT core) | — |
| Evals | **promptfoo** (MIT) | — |
| Generators, AST edits | **Plop**, **ts-morph** (MIT) | — |
| Generative UI | **OpenUI Lang** + renderer (Thesys, open source; licence to confirm with OSPO) on `@corp/ui`; **CopilotKit** + **AG-UI** (MIT) for in-app copilots | — |
| Semantic layer | **Cube** core (Apache-2): metrics, caching, pre-aggregations, row security | Cube Store on managed disks |
| Query federation, drivers | **Trino** (Apache-2); **ADBC / Arrow Flight SQL** (Apache-2); **SQLGlot** (MIT) for SQL validation | Databricks SQL, Snowflake, Fabric / Synapse (AWS: Redshift, Athena) |
| Catalog, lineage | **OpenMetadata** (Apache-2), synced from Unity Catalog / Purview | Microsoft Purview (AWS: DataZone / Glue Catalog) |
| Orchestration | **Apache Airflow** (Apache-2), **dbt Core** (Apache-2) | Metadata DB on CloudNativePG |
| Spark | Databricks Jobs / Fabric Spark first; **Spark operator** (Apache-2) as fallback | Azure Databricks (AWS: EMR) |
| Lakehouse tables | **Delta Lake** / **Apache Iceberg** (Apache-2) | ADLS Gen2 (AWS: S3) |
| Retrieval (RAG) | **pgvector** (PostgreSQL licence) on CloudNativePG + Postgres full-text; **Docling** (MIT) document parsing; **OpenSearch k-NN** at 10× | Embeddings via LiteLLM: Azure AI Foundry (AWS: Bedrock) |
| Builder UI | **Next.js**, Monaco (MIT) | — |

**What stays custom (the product):** Temporal workflow and activity code (the agent loop, publish, lifecycle), the **spec compiler** (entity spec → SQL schema, RLS policies, grants, PostgREST config, Atlas desired state), the agent tools, Rego policies, the template catalog with its generators and context cards, the builder UI, the **`@corp/ui` component catalog** that OpenUI renders, the **pipeline-spec → DAG factory**, the **connector MCP servers**, and the metric certification workflow.

**Not replaced:** the corporate identity provider (Entra ID), and the firm's **data platforms** (Databricks, Snowflake, Fabric, Purview / Unity Catalog). Keystone connects to them; it does not become a second data platform.

**Not self-hosted:** the LLM. Models are managed APIs ([ADR-0015](adr/0015-managed-llm-apis.md)); LiteLLM is the only thing we run on that path.

---

# Part A: Research

§1-3 (what Lovable offers, how it is likely built, how it scaled) live in [research/lovable.md](research/lovable.md).

# Part B: Keystone design

## 4. Product and users

### Who builds

**Primary persona: non-technical staff** (finance, consultants, ops, HR) building dashboards, trend analyses and input apps; **audiences** are their teams, finance heads and, through the T4 tier, the firm's clients. They can describe what they want but can't review code. **Secondary: engineers**, who get "view code" and a one-way **eject** (§11).

Consequences of that choice:
- Every safety property is a platform guarantee (login, data access, secrets, dependencies).
- Failures are never shown raw: the user sees a working last version and a plain-language message (§6).
- Templates cover the ~10 recurring internal app types, which is what keeps token spend and quality under control (§10).

### Scope

In: **prompt → data app or functional app on certified data → live preview → iterate in chat → versions → governed publish → schedules, alerts and exports → app lifecycle.**
Later (one line each in the deck): multiplayer editing, two-way git sync, chargeback billing, write-back to ERP / HR systems, builder-added connectors.

### App types

| | **Data app** | **Functional app** | **Custom app** (variant) |
|---|---|---|---|
| What it is | Dashboards, trend analysis, variance and KPI reports | Input systems: forms, data capture, approvals, trackers | Anything the component catalog can't express |
| Data | Firm's lakehouse / warehouse, queried in place via the semantic layer (§8) | Keystone Postgres via PostgREST, synced to the lakehouse (§8) | Either |
| Heavy processing | Airflow pipeline → Spark / SQL on the data platform | — | — |
| The model writes | OpenUI Lang view + metric queries (+ pipeline spec) | OpenUI Lang view + entity spec | React code (Next.js template ladder, §10) |
| Runs as | Trusted renderer, no generated code | Trusted renderer, no generated code | Signed build of generated code (§7, §11) |
| Share of apps (assumption) | ~60% | ~30% | ~10% |

### Core user journey

```mermaid
flowchart LR
    A["Create project<br/>app type + data classification"] --> A2["Bind certified data<br/>metrics, datasets or forms"] --> B["Describe app in chat"]
    B --> C["Template match + generate<br/>preview in seconds"]
    C --> D["Iterate in chat<br/>or visual edit"]
    D --> C
    D --> E{"Publish tier<br/>T0-T4"}
    E --> F["Gates + approvals"]
    F --> G["Live on *.apps.keystone.corp<br/>behind SSO"]
    G --> H["Lifecycle: owner, schedules,<br/>alerts, exports, archive"]
```

---

## 5. Architecture

### Layered overview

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

### Container view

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

### Request lifecycle: one prompt → updated preview (durable)

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as BFF (Next.js)
    participant T as Temporal
    participant W as Worker (activities)
    participant V as Valkey
    participant L as LiteLLM → provider API
    participant S as Sandbox (Kata)
    participant G as Postgres + Forgejo

    U->>B: POST /chat "add a renewal reminder"
    B->>B: OIDC session, quota check (OPA)
    B->>T: start workflow AgentTurn(project, message)
    B-->>U: 202 + workflowId, open SSE (Last-Event-ID)
    T->>W: activity: acquire sandbox (warm pool) or resume
    W->>L: router model: classify + select files
    loop agent loop (each tool call = one activity, retried by Temporal)
        W->>L: coder model stream (shared prefix hits the provider prompt cache)
        L-->>W: tool call (write_view / query_metric / edit_file / update_entity_spec / ...)
        W->>W: validate args (path, size, allowlist, spec semantics)
        W->>S: apply
        W->>V: progress event
        V-->>B: event
        B-->>U: SSE event (preview HMR-updates)
    end
    W->>S: tsc + lint + build check
    W->>G: git commit (prompt as message) + version row
    T-->>B: workflow complete
```

**OpenUI apps skip the sandbox:** the apply step writes the view file to the repo and the builder UI re-renders it in the trusted runtime, with live data through the same Cube path a viewer uses (the builder's own identity, row-limited). The sandbox steps apply to the custom-app variant only.

**Failure handling comes from Temporal:** every tool call is an activity with its event history, so a crashed worker's workflow resumes on another worker at the last completed step; activities are idempotent, keyed by op ID. Per-user concurrency limits are Temporal task-queue and workflow-ID rules. A user who reconnects sends `Last-Event-ID` and gets missed events from the Valkey stream.

### Platform data model

Job state and checkpoints live in Temporal's event history, so the platform schema stays small.

```mermaid
erDiagram
    USER ||--o{ PROJECT : owns
    PROJECT ||--o{ MESSAGE : has
    PROJECT ||--o{ VERSION : has
    MESSAGE ||--o| VERSION : produces
    PROJECT ||--o{ DEPLOYMENT : publishes
    PROJECT }o--|| TEMPLATE : "built from"
    PROJECT ||--o{ DATA_BINDING : reads
    DATA_BINDING }o--|| CONNECTOR : "through"
    PROJECT ||--o{ PIPELINE : schedules

    USER { uuid id string idp_subject string email }
    PROJECT { uuid id uuid owner_id uuid backup_owner_id string app_type string classification string tier string template_ref string git_repo string state }
    MESSAGE { uuid id uuid project_id string role text content jsonb tool_calls string workflow_id }
    VERSION { uuid id uuid project_id int number string commit_sha uuid message_id }
    DEPLOYMENT { uuid id uuid project_id uuid version_id string env string provenance_ref timestamp created_at }
    TEMPLATE { string id string version string registry_ref }
    DATA_BINDING { uuid id uuid project_id string connector_id string dataset_or_metric string access_mode }
    CONNECTOR { string id string platform string owner string certified_by string secret_ref }
    PIPELINE { uuid id uuid project_id string spec_ref string schedule string service_principal decimal budget_usd }
```

### Deployment stamps (residency)

One stamp = the whole stack above in one region, calling **LLM deployments pinned to the same region or data zone** (Azure AI Foundry; AWS: Bedrock). Apps, data and prompts never cross stamps. v1 ships one stamp; EU/APAC stamps follow the rollout. A thin global directory maps users to their home stamp. LLM outages are handled inside the stamp: LiteLLM fails over Foundry ↔ Bedrock in the same geography. Disaster recovery is a whole-stamp decision (warm standby stamp in a paired region, Postgres replicas + Ceph multisite).

```mermaid
flowchart TB
    DIR["Global directory<br/>user → home stamp"]
    DIR --> US["Stamp: Americas<br/>v1"]
    DIR -.-> EU["Stamp: EU<br/>later"]
    DIR -.-> AP["Stamp: APAC<br/>later"]
    US -.->|"Postgres replicas,<br/>Ceph multisite"| DR["Warm standby stamp<br/>paired region"]
```

---

## 6. Agent and LLM pipeline

### Models and providers

| Job | Model | LiteLLM alias |
|---|---|---|
| Classify prompt, extract spec, pick template, select files, write titles, grade evals | **Router**: small, fast, cheap model | `keystone-router` |
| Write and edit code | **Coder**: frontier coding model | `keystone-coder` |
| Escalation after 2 failed fixes | **Stronger model tier** (or a higher reasoning budget), one attempt | `keystone-escalate` |

| Provider | Use | Data allowed |
|---|---|---|
| **Azure AI Foundry** (Azure OpenAI + partner models such as Claude) | Primary: private endpoint, deployment pinned to the stamp's region / data zone | All classifications |
| **AWS Bedrock** | Failover from Foundry (and primary for an AWS stamp); PrivateLink | All classifications |
| **OpenRouter** | Model bake-offs, evals, and T0-T1 work on Public / Internal data; data collection denied, zero-data-retention endpoints only | Public, Internal |

**Routing follows data classification.** Every request carries the project's classification; an OPA policy maps it to the allowed providers and LiteLLM enforces that per request. Confidential and PII / client-data projects can only reach Foundry or Bedrock under the enterprise agreement (no training on our data, private networking, region pinned).

**Model selection is an eval decision, not a brand decision.** Candidate models run the full eval suite; the winner is pinned by provider model version. Provider deprecations follow the same path: new version → eval suite → 5% canary → rollout.

**LiteLLM** (self-run, stateless) is the only path to any model: one OpenAI-compatible API, model aliases, per-user, per-route and per-BU budgets, fallbacks across providers, and request logs to Langfuse. Swapping a model or provider is a config change plus an eval run.

**Prompt caching** is done by the provider: cached input is billed at a fraction of the input price, so the shared prefix layers (§10) are paid in full once per cache lifetime instead of on every request.

### What the agent writes, per app type

| App type | Agent output | Compiled or rendered by |
|---|---|---|
| Data app | OpenUI Lang view + `query_metric` references (+ pipeline spec) | `@corp/ui` renderer, Cube, DAG factory |
| Functional app | OpenUI Lang view + entity spec | `@corp/ui` renderer, spec compiler, PostgREST |
| Custom app | React / TypeScript files | Sandbox, then the clean Tekton build |

**The model reasons over metadata, not rows.** Data tools give it metric and dataset descriptions, column types, owners and PII tags (from Cube and OpenMetadata) and at most a few sample rows where the classification allows. Query results flow straight from Cube to the renderer; the model chooses *which* metric and chart, never the values.

Data tools: `search_knowledge` (permission-filtered retrieval, below), `list_metrics`, `describe_dataset`, `query_metric` (Cube query, row-limited), `preview_sql` (T0-T1 only: SQLGlot-validated, SELECT only, allowlisted tables, LIMIT, EXPLAIN cost cap), `update_pipeline_spec` (validated against [contracts/pipeline-spec.schema.json](../contracts/pipeline-spec.schema.json)), `write_view`. Data tools return metadata, shapes and errors to the model; rows go only to the preview. Served by the connector MCP servers through the worker, never directly by the model.

### Retrieval (RAG): catalog, templates and documents

The agent, the in-app copilot and document-grounded apps retrieve from three corpora ([ADR-0020](adr/0020-retrieval-and-permission-aware-rag.md)):

| Corpus | Chunk = | Used for | Size |
|---|---|---|---|
| **Data catalog** (OpenMetadata, Cube) | One metric, glossary term or dataset; columns in groups of ≤ 40 with the table description | Grounding prompts in the right certified metric | ~1-5M chunks |
| **Templates and components** | One template context card or `@corp/ui` component doc | Template match, writing views | ~1k |
| **Documents** (certified collections: finance policies, accounting manuals, board-pack commentary, engagement deliverables on SharePoint / OneDrive) | A heading section of ~500-800 tokens, ~10% overlap, tables kept whole, heading path kept (layout-aware parsing with **Docling**) | Copilot explanations with citations; document-grounded apps ("what does our policy say about…") | Grows with collections |

```mermaid
flowchart LR
    subgraph SRC["Sources (certified catalog)"]
        OMD["OpenMetadata + Cube<br/>metrics, datasets, glossary"]
        SP["SharePoint / OneDrive<br/>document collections"]
        TPL["Templates + @corp/ui docs"]
    end

    subgraph IDX["Indexer (Airflow, in the stamp)"]
        CH["Chunk by structure<br/>Docling for documents"]
        META["Attach metadata<br/>allowed_principals[] from source ACL,<br/>classification, label, stamp, acl_version"]
        EMB["Embed via LiteLLM<br/>routed by classification"]
    end

    subgraph STORE["pgvector on CloudNativePG<br/>(OpenSearch k-NN at 10×)"]
        CK[("chunks + embeddings<br/>full-text index<br/>RLS on principals, class, stamp")]
    end

    subgraph Q["Query (agent, copilot, app)"]
        RW["Rewrite query<br/>router model"]
        HY["Hybrid search<br/>BM25 + vector,<br/>permission pre-filter"]
        RR["Fuse (RRF) + rerank"]
        RC["Re-check access<br/>at the source for top-k"]
        CTX["Fenced context<br/>with citations"]
    end

    OMD --> CH
    SP --> CH
    TPL --> CH
    CH --> META --> EMB --> CK
    RW --> HY --> RR --> RC --> CTX
    CK --> HY
```

**Permission filter on chunk metadata.** Every chunk carries `allowed_principals[]` copied from its source's ACL (Unity Catalog grants, Snowflake roles, SharePoint item permissions), its classification and Purview label, the stamp and an `acl_version`. Row-level security on the chunk table applies `allowed_principals && caller_principals`, the classification ceiling and the stamp **inside the search**, so forbidden chunks are never candidates. Filtering after the search is rejected: it loses recall and leaks existence through counts and timing.

- **Caller principals** come from the token's Entra groups; past the token's group limit they are fetched from Microsoft Graph and cached for minutes, keyed per user.
- **Scope:** the agent inside a project searches only the project's bound sources and collections; catalog discovery searches what the builder may access; the copilot searches as the viewer.
- **Freshness:** change notifications (OpenMetadata events, Microsoft Graph for SharePoint) re-index within minutes; a nightly reconciliation catches missed events; the **final top-k are re-checked against the source** before use, which closes the sync-lag window.
- **Document text does reach the model** (warehouse rows don't): only text the caller may read, routed to providers by its classification, fenced as untrusted data. Documents with encryption-based protection (Purview "restricted") are not indexed.
- **Embeddings are classified like their source**, stay in the stamp, and are deleted with it on erasure requests or source deletion.
- **Model and scale:** the embedding model is pinned; a change rebuilds into a new index and switches over. pgvector (filtered HNSW with iterative scans) covers year 1; at 10× (~50M chunks) the path is **OpenSearch k-NN** with document-level security, which we already run.
- **Evals:** recall@10 on golden questions, groundedness of cited answers, and **permission-leak cases that fail the build** if a forbidden chunk is ever returned.

Edit protocol for the custom variant (tool calling, OpenAI-compatible): `write_file`, `edit_file` (search/replace), `delete_file`, `add_dependency` (allowlist-checked), `update_entity_spec` (data model changes go through the spec, never SQL), `run_check`. Definitions in [contracts/agent-tools.json](../contracts/agent-tools.json). Every argument is validated server-side.

### Agent loop (a Temporal workflow)

```mermaid
flowchart TD
    A[User prompt] --> B["Router: classify + extract spec"]
    B --> C{"Generation rung<br/>(§10)"}
    C --> D["Acquire / resume sandbox"]
    D --> E["Build prompt<br/>shared prefix + selected files"]
    E --> F[Coder stream]
    F --> G{Tool call?}
    G -- "write / edit / delete / add_dependency" --> H["Validate + apply<br/>(activity)"]
    H --> F
    G -- run_check --> I["tsc + lint errors"] --> F
    G -- end_turn --> J{"Final build check"}
    J -- "errors, deterministic fix?" --> K["eslint --fix, auto-import"] --> J
    J -- "errors, retries < 2" --> E
    J -- "errors, retries = 2" --> X["Failure path"]
    J -- clean --> L["Git commit + version"]
```

### Failure path (non-technical user never sees a broken preview)

```mermaid
flowchart LR
    F["2 fix retries failed"] --> R["Silently roll back<br/>to last green version"]
    R --> O{"Escalate to a stronger<br/>model, one attempt"}
    O -- fixed --> OK["Commit, continue"]
    O -- "still failing" --> M["Plain-language message:<br/>what failed, what still works,<br/>suggested rephrase"]
    M --> Q["Failure queue<br/>prompt + template + errors"]
    Q --> CoE["CoE weekly triage"]
    CoE --> KF["Knowledge-file entry<br/>or template fix"]
```

This is the in-house version of Lovable's internal "Stack Overflow" of problems and fixes, which cut its stuck-user rate by ~5%.

### LLM resilience

Models are external services, so their failure modes are the provider's; our job is to route around them:

| Failure | Response |
|---|---|
| A provider or region degrades | LiteLLM fails over Foundry ↔ Bedrock (same model family where possible, otherwise the next model on the eval leaderboard); Temporal retries the activity |
| Rate limit or quota exhausted | Reserved quota or provisioned throughput per region; requests queue in LiteLLM with an honest ETA; rungs 1-2 skip the coder entirely |
| Model deprecated, or a bad new version | Model versions are pinned; rollback is a config change; upgrades are canaried (below) |
| Whole stamp down | Stamp-level DR (§5) |

**Degrade by rung:** rung 1 (instantiate), generators, visual edits, restore and publish need no coder model and keep working whenever the coder model is rate-limited or down.

```mermaid
flowchart LR
    REQ[Request] --> N{"Needs the coder?"}
    N -- "no: rung 1-2, visual edit,<br/>restore, publish" --> RUN["Runs on router + generators"]
    N -- yes --> C{"Coder provider<br/>available?"}
    C -- yes --> CODE["LiteLLM → primary provider,<br/>fallback on error"]
    C -- no --> Q["Queue in LiteLLM,<br/>tell user ETA"]
```

### Quality: eval suite before every change

- ~200 sanitized real prompts across the template catalog plus from-scratch cases, run with **promptfoo** ([evals/promptfooconfig.yaml](../evals/promptfooconfig.yaml)).
- Runs in CI on every change to a prompt, knowledge file, template, tool schema, **model version or provider**.
- Scores: build passes, gates pass, spec match (router-model rubric grader), tokens per app, latency.
- **Data-app cases** check correctness, not just rendering: ~100 golden finance questions against a fixture semantic layer, each with the expected metric, filters, grain and value; the eval fails if the chosen metric or filter is wrong even when the chart renders.
- **Merge blocked on regression.** New model versions get a 5% canary via LiteLLM weighted routing, comparing success rate and cost per completed app before full rollout.
- Evals run nightly through the providers' **batch APIs** at a discount, so the suite can stay large.
- The failure queue feeds new eval cases, so every real failure becomes a regression test.

---

## 7. Sandbox and preview

**Scope:** sandboxes run the **custom-app variant** (~10% of turns). OpenUI data and functional apps contain no generated code and preview in the trusted runtime (§5). Generated pipeline transforms never run here either: they run on the data platform's locked-down job clusters (§8).

### Runtime choice

**kubernetes-sigs/agent-sandbox + Kata Containers.** Each project gets a `Sandbox` custom resource whose pod runs in its own Kata microVM (Cloud Hypervisor), with its own kernel. agent-sandbox provides `SandboxTemplate` (the pre-baked template image), `SandboxWarmPool` (pre-booted sandboxes) and `SandboxClaim` (assign one to a project), so we don't write a pool scheduler. Kata needs nested virtualization: Azure Dv5/Ev5 node pools (AWS: `.metal` instances).

It sits behind the thin sandbox interface ([contracts/sandbox.ts](../contracts/sandbox.ts)):

```ts
interface Sandbox {
  boot(project, templateRef, limits?): Promise<SessionId>   // SandboxClaim from the warm pool
  resume(project, commitSha): Promise<SessionId>
  writeFile / readFile / deleteFile(...)                     // inside /workspace only
  exec(id, cmd: AllowedCommand): Promise<ExecResult>         // allowlisted commands only
  previewUrl(id, user): Promise<SignedUrl>
  snapshot(id, message): Promise<{ commitSha }>              // git commit is the durable snapshot
}
```

**Fallback:** self-hosted **E2B** (Apache-2, Firecracker) behind the same interface, if agent-sandbox (young project) falls short in the spike.

**Egress:** Cilium network policy on the sandbox namespace allows DNS and the internal registry FQDNs only; metadata IP, RFC1918 ranges and other sandboxes are denied. Proven in the spike before pilot.

### Sizing

Sized for the custom variant: ~20-40 concurrent at peak + warm pool of ~10. Sandboxes idle out after 15 min; state is never lost because every turn is a git commit, so resume = new sandbox + checkout. Default limits: 2 vCPU, 4 GB RAM, 10 GB disk, 30 min max per exec. That is ~100 vCPU at peak: 2-3 nested-virt nodes with the warm pool, scaling with custom-app demand.

### Preview path

```mermaid
sequenceDiagram
    autonumber
    participant UI as Builder UI (keystone.corp)
    participant BFF as BFF
    participant GW as Envoy Gateway (*.keystone-preview.net)
    participant S as Sandbox (Kata)

    UI->>BFF: request preview URL
    BFF->>BFF: check session + project RBAC
    BFF-->>UI: https://p-{project}.keystone-preview.net/?t=signed-60s-token
    UI->>GW: iframe load (sandbox attr)
    GW->>GW: ext_authz verifies token → preview-only cookie
    GW->>S: route to the project's sandbox service
    S-->>GW: Vite dev server response + HMR websocket
    GW-->>UI: preview
```

The preview lives on a **separate registrable domain**, so preview JavaScript can never read platform or SSO cookies (§9 vector #9). Sandboxes accept traffic only from the gateway (Cilium policy).

---

## 8. Data access

Two data paths, one rule: **generated apps never hold credentials and never decide who sees what.**

| | Data apps: read the firm's data | Functional apps: capture new data |
|---|---|---|
| Where data lives | Databricks, Snowflake, Fabric, SQL replicas, uploads: **queried in place** | Keystone Postgres, schema per app |
| Query path | `@corp/ui` → **Cube** (metrics, cache) → **Trino / ADBC** → platform | `@corp/data-client` → **PostgREST** → RLS |
| Who decides access | The platform's own policies (Unity Catalog, Snowflake, Fabric), applied to **the viewer's identity** | RLS compiled from the entity spec |
| Heavy work | **Airflow** pipeline → Spark / SQL on the data platform | — |
| Decisions | [ADR-0017](adr/0017-data-connectivity-and-semantic-layer.md), [ADR-0018](adr/0018-pipelines-airflow-spark.md) | [ADR-0004](adr/0004-shared-data-service.md) |

### Data app read path

```mermaid
sequenceDiagram
    autonumber
    actor V as Viewer
    participant GW as Envoy Gateway
    participant RT as App runtime (OpenUI)
    participant KC as Keycloak
    participant CB as Cube (semantic layer)
    participant TR as Trino / ADBC connector
    participant DP as Databricks / Snowflake / Fabric

    V->>GW: open dashboard (SSO session)
    GW->>RT: route + verified token (aud = app)
    RT->>CB: metric query (revenue by region, FY26 Q3)
    CB->>CB: security context from token, small-cell rules, cache lookup
    alt cache or pre-aggregation hit
        CB-->>RT: result + as-of time
    else miss
        CB->>KC: token exchange: viewer's on-behalf-of token for the platform
        CB->>TR: generated SQL with viewer token
        TR->>DP: query (statement timeout, query tag = app id)
        DP-->>TR: rows the viewer is entitled to
        TR-->>CB: Arrow result
        CB-->>RT: result + as-of time
    end
    RT-->>V: chart with lineage: metric, query, source, as-of
```

### Connector catalog

Connectors are a **certified catalog** owned by the data platform team; builders pick from it and can't add their own. Each connector = driver (**Trino** connector or **ADBC / Arrow Flight SQL**) + credentials in **OpenBao** + an **MCP server** exposing read-only, row-limited, cost-checked tools to the agent.

| Kind | Why | v1 | Later |
|---|---|---|---|
| **Data platforms** | Where the numbers live | Databricks (Unity Catalog, SQL warehouses), Snowflake, Fabric / Synapse, SQL Server / Postgres read replicas | BigQuery, Oracle, (AWS: Redshift, Athena) |
| **Semantic layer** | One definition per metric | Cube, importing dbt / Databricks metric definitions | — |
| **Catalog and lineage** | The agent's map of what exists, who owns it, what is PII | OpenMetadata synced from Unity Catalog / Purview | Collibra |
| **Identity** | Viewer-level entitlements on the platform | Keycloak token exchange to Entra-backed platform OAuth; per-app service principals | — |
| **Compute** | Heavy transforms | Databricks Jobs, Fabric Spark; Spark operator fallback | (AWS: EMR) |
| **Documents** | Policies and commentary explain the numbers | Certified SharePoint / OneDrive collections, indexed with their permissions for retrieval (§6) | Confluence, ServiceNow knowledge |
| **Files** | Finance runs on Excel | Excel / CSV upload, SharePoint / OneDrive pick, loaded by a pipeline into the app's lakehouse schema | — |
| **Business systems** | Data not yet in the lake | Read via the lakehouse only | SAP, Workday, Oracle Fusion, Anaplan, Salesforce, ServiceNow via **dlt** loaders; write-back later |
| **Reference data** | Shared finance dimensions | Fiscal calendar, FX rates, chart of accounts, org hierarchy as certified datasets | Licensed market data (Bloomberg, LSEG) under its licence terms |
| **Distribution** | Audiences read PDFs and slides | Scheduled PDF / Excel / PowerPoint snapshots to email and Teams; embed in Teams / SharePoint | — |
| **Actions and alerts** | A number should trigger work | Threshold alerts, approval steps, Teams messages, ServiceNow tickets via Temporal | Jira, Slack |
| **Cost** | Warehouse spend per app | Query tags + platform billing exports → showback per app and BU | Chargeback |

### Semantic layer: metrics, not SQL

- **Cube** holds every metric, dimension and join, defined once and certified by **finance data stewards**; published apps query metrics only. A dashboard and a copilot answer can't disagree about "revenue".
- **Certification has states:** draft (builder's T0-T1 apps only) → certified (reviewed, tested, owned) → deprecated. Promoting an app to T2+ means every metric it uses is certified.
- **Caching and pre-aggregations** absorb dashboard traffic: ~80% of queries never reach the warehouse (cost model). Cache keys include the security context, so one viewer's result never serves another.
- **Raw SQL** exists only at T0-T1 for exploration, validated by SQLGlot (SELECT only, allowlisted tables, LIMIT, EXPLAIN cost cap). It is the on-ramp to a new metric, not a publishing path.
- **Small-cell suppression:** measures tagged PII or HR-sensitive return nothing for groups under a minimum size (default 10), so aggregates can't reveal one person's pay.

### Identity: the viewer's own access

- **Interactive queries run as the viewer.** Keycloak exchanges the viewer's token for an on-behalf-of token to Databricks, Snowflake or Fabric, so Unity Catalog, Snowflake row access policies and Fabric security apply unchanged; Keystone adds nothing it would have to keep in sync.
- **Scheduled pipelines and cache warm-ups run as the app's own service principal**, one per app, granted only the datasets the app binds, approved at publish and re-certified quarterly.
- **Where on-behalf-of isn't available** for a platform, the app's service principal plus Cube row security is used and the app is capped at T1 until the platform supports it.

### Pipelines: Airflow orchestrates, compute runs where the data lives

```mermaid
flowchart LR
    AG["Agent<br/>update_pipeline_spec"] --> PS["Pipeline spec<br/>sources · SQL / dbt · schedule · outputs · budget"]
    PS --> VAL["Validate<br/>SQLGlot, allowlists,<br/>dry run on a sample"]
    VAL --> F["DAG factory<br/>(custom, small)"]
    F --> AF["Airflow<br/>in the stamp"]
    AF -->|"job as app principal"| JOB["Databricks Jobs / Fabric Spark<br/>(AWS: EMR) on policy-locked clusters"]
    AF -.->|"no platform compute"| SPK["Spark operator<br/>in the stamp"]
    JOB --> DQ{"dbt tests +<br/>reconciliation"}
    SPK --> DQ
    DQ -- pass --> OUT[("Delta / Iceberg<br/>app schema in the lakehouse")]
    DQ -- fail --> STALE["Keep last good data,<br/>staleness banner, alert owner"]
    OUT --> CUBE["Registered in Cube<br/>+ OpenMetadata lineage"]
```

- The model writes a **pipeline spec**, never DAG code; the DAG factory compiles it, the same pattern as the entity spec.
- Transforms are **SQL first** (Spark SQL, dbt models); PySpark steps come only from CoE-reviewed templates.
- Outputs land in a **per-app schema** in the firm's lakehouse; the job can write nowhere else.
- Each run has a **cost budget** and a timeout; scheduled runs at T2+ need approval; job clusters have no internet egress.

### Finance-grade numbers

| Requirement | How |
|---|---|
| Every number is explainable | Each tile shows metric, filters, query, source tables, lineage link and **as-of** time |
| Totals reconcile | Pipelines carry reconciliation checks (row counts, control totals against the source) before publishing |
| Freshness is visible | Per-app freshness target; stale data is shown with a banner, never silently |
| Period close | Fiscal calendar dataset; snapshots frozen at close so reported periods don't move |
| Currency and rounding | Certified FX dataset and rounding rules in the semantic layer, not per app |
| Exact exports | Excel exports carry raw values and number formats, not rounded display strings |
| Financial-reporting apps (SOX) | Flagged at publish: maker-checker approval, change records, evidence retained (§11) |

### Functional apps: the app data service

Input apps need stored data and login. Generated apps get both from the platform, not from generated code. The data service is **PostgREST over a schema per app**, configured by our **spec compiler**. Submissions reach the lakehouse through a nightly Airflow export into the app's Delta / Iceberg schema, so data apps can analyse them (change-data capture later if freshness demands it).

#### How it fits together

```mermaid
flowchart LR
    SPEC["Entity spec<br/>(contracts/entity-spec.schema.json)"] --> SC["Spec compiler<br/>(custom, small)"]
    SC --> SQL["Desired schema:<br/>tables, column grants,<br/>RLS policies WITH CHECK,<br/>owner defaults"]
    SQL --> ATLAS["Atlas<br/>diff vs live schema"]
    ATLAS --> MIG["Migration plan<br/>destructive changes flagged"]
    SC --> PRC["PostgREST config<br/>schema list reload"]
    SC --> GEN["Generators<br/>UI + typed client"]
```

#### Tenancy and API

- **Schema per app and environment** (`app_x_dev`, `app_x_prod`) in **CloudNativePG** clusters, packed ~500 schemas per cluster, separate from the platform DB. One PostgREST deployment per cluster serves its schemas; the app picks its schema with the `Accept-Profile` / `Content-Profile` header.
- **API surface is PostgREST's**: `GET /{entity}?renewalDate=lt.2027-01-31&order=renewalDate.desc&limit=50`, `POST`, `PATCH`, `DELETE`. PostgREST validates column names against its schema cache and binds all values, so filter and sort injection is closed by construction. PostgREST also generates the OpenAPI for each app schema.
- Generated code only ever calls **`@corp/data-client`**, a thin wrapper over **postgrest-js** that attaches the user's token. **No database credentials exist anywhere in generated code.**
- **One app per token, route and role.** Each app is its own Keycloak client: tokens carry `aud` = the app ID and a role claim (`app_x_user`) set by a Keycloak mapper. The Envoy route for the app's host requires that audience, **strips any client-supplied profile header and sets the schema from the route**. A PostgREST `db-pre-request` check rejects tokens whose audience doesn't match the schema, and each app role is granted its own schemas only. A token for app A can't read app B, even if three of the four layers fail.
- **Identity → role → RLS:** PostgREST verifies the JWT, switches to the app's role, and exposes the claims to SQL. RLS policies compiled from the spec (e.g. `owner = current_setting('request.jwt.claims')::json->>'sub'`, or role checks) decide which rows the user sees.
- **Authorization is compiled and validated, not trusted.** The spec compiler rejects specs where `ownerField` is not a `user` field of the same entity or a rule names an undeclared role. Owner columns get `DEFAULT` = the caller's subject and are excluded from `UPDATE` grants unless a role allows it; every RLS policy carries `WITH CHECK`, so a written row must still satisfy the rule. Columns above a role's clearance are not granted at all, so they never appear in responses.
- **Widening access is destructive.** Classification downgrades and access-rule changes that widen who can read or write need the user's confirmation and, at T2+, re-approval, exactly like a column drop.
- Ceiling: no custom server-side logic in v1. A later "functions" tier adds it.

```mermaid
sequenceDiagram
    autonumber
    participant App as Published app (browser)
    participant GW as Envoy Gateway (OIDC)
    participant PR as PostgREST
    participant PG as CloudNativePG (schema app_x_prod)

    App->>GW: GET /data/Contract?renewalDate=lt.2027-01-31 (Accept-Profile: app_x_prod)
    GW->>GW: session valid? attach user JWT
    GW->>PR: forward + JWT
    PR->>PR: verify JWT, check column names vs schema cache
    PR->>PG: SET LOCAL ROLE app_x_user + request.jwt.claims, then parameterized SELECT
    PG->>PG: column grants + RLS policy filter rows
    PG-->>PR: rows
    PR-->>App: JSON
```

#### Preview data vs live data

Each app has two schemas: **`app_x_dev`** (preview, filled with model-generated sample data) and **`app_x_prod`** (published). Preview can never touch live data. Copy-on-write branches of prod are on the roadmap only.

#### Schema changes on live data

The LLM never writes SQL. It edits the entity spec (`update_entity_spec`). The spec compiler produces the desired schema; **Atlas** diffs it against the live schema and plans the migration; Atlas's destructive-change analysis plus our stable-ID rename detection classify each change.

```mermaid
flowchart TD
    A["LLM: update_entity_spec"] --> B["Spec compiler validates semantics,<br/>maps renames by stable field IDs"]
    B --> C["Atlas: plan desired vs live schema"]
    C --> D{"Change type"}
    D -- "additive: new field / entity" --> E["Apply to dev now;<br/>to prod on publish, automatic"]
    D -- "destructive: drop / rename / type change,<br/>classification downgrade, access widening" --> F["Plain-English impact:<br/>'Deletes Owner for 1,240 records'"]
    F --> G{"User confirms?<br/>(+ re-approval at T2+)"}
    G -- no --> H[Revert spec change]
    G -- yes --> I["Backup (CloudNativePG)"]
    I --> J["Apply on publish;<br/>dropped data soft-kept 30 days"]
```

#### Operations

- CloudNativePG: streaming replicas, continuous WAL archive to Ceph via Barman, point-in-time restore per cluster; per-app logical export for archive and eject.
- Per-app quotas (rows, storage, requests/min) via Envoy rate limits and Postgres statement timeouts.
- Fields tagged by classification (PII, Confidential) in the spec; the tag drives tier checks (§11), column grants and audit.
- PostgREST + CloudNativePG are on the critical path of **every** published app, so they carry the 99.9% SLO (§12).

---

## 9. Security: containing the attack vectors

Rule: **treat everything the LLM writes as untrusted code from an unknown author.** The user is trusted, but the model is not. The model can be steered by prompt injection, it can make up package names, and it copies insecure patterns. Every control below assumes generated code is hostile. Full STRIDE analysis: [threat-model.md](threat-model.md).

### Trust boundaries

```mermaid
flowchart LR
    subgraph Corp["Corporate network - trusted"]
        USER["Employee<br/>Entra SSO + MFA via Keycloak"]
        PLAT["Keystone platform<br/>BFF + Temporal workers"]
        VAULT[("OpenBao")]
        AUDIT[("Audit log<br/>OpenSearch → SOC")]
    end

    subgraph AIB["Model boundary - external processor, enterprise agreement"]
        LLM["Azure AI Foundry · Bedrock<br/>via LiteLLM, private endpoints"]
    end

    subgraph DATAB["Firm data platforms - their policies decide access"]
        LAKE[("Databricks · Snowflake · Fabric")]
    end

    subgraph UNTRUSTED["Untrusted zone - generated code runs here"]
        SBX["Sandbox: Kata microVM<br/>agent-sandbox"]
    end

    subgraph SUPPLY["Controlled supply chain"]
        REG["Verdaccio (npm) + Harbor<br/>(images)"]
        UI_LIB["@corp/ui design system"]
    end

    subgraph SHIP["Publish zone"]
        BUILDER["Tekton clean builder<br/>+ Chains provenance"]
        HOST["Ceph RGW behind<br/>Envoy Gateway + SSO"]
    end

    USER -->|prompt| PLAT
    PLAT -->|"prompt, no secrets"| LLM
    LLM -->|"tool calls only"| PLAT
    PLAT -->|"files only"| SBX
    SBX -->|"egress: registry ONLY (Cilium)"| REG
    UI_LIB --> REG
    SBX -. "blocked: internet, metadata IP,<br/>corp network, other sandboxes, LLM endpoints" .-x X((deny))
    PLAT -->|"source + lockfile, not sandbox image"| BUILDER
    BUILDER --> REG
    BUILDER -->|"signed artifact after gates"| HOST
    VAULT -->|"runtime injection only"| HOST
    PLAT --> AUDIT
    PLAT -->|"metric queries as the viewer (OBO);<br/>rows never go to the model"| LAKE
```

### Attack vectors and controls

| # | Vector | What can go wrong | Controls |
|---|---|---|---|
| 1 | **Supply chain: malicious package** | Typosquat or compromised npm package runs code at install or runtime | Sandbox and builder reach **only Verdaccio**; public npm is proxied through it. **Allowlist** of vetted packages. `npm ci --ignore-scripts`. Lockfile with integrity hashes required, all entries resolving to the internal registry. **14-day quarantine** for new versions. OSV-Scanner + **GuardDog** malware heuristics on ingest; continuous re-scan. |
| 2 | **Slopsquatting** (LLM invents a package name) | `npm install react-auth-helperz` pulls malware | No raw `npm install`; `add_dependency` tool checks the allowlist; version restricted to semver (no `npm:` aliases, git URLs, tarballs). Prefer `@corp/ui` + a fixed template. |
| 3 | **CDN / remote script injection** | `<script src="https://unpkg.com/...">` bypasses the registry | Lint rejects external URLs in imports and `<script>`. Strict **CSP** (`script-src 'self'`) set at Envoy Gateway. Builder bundles everything. |
| 4 | **Sandbox escape** | Generated code breaks out to the host | **Kata microVM per sandbox** (own kernel), not plain containers. Non-root, read-only rootfs except `/workspace`, seccomp, resource limits. One sandbox per project, never shared. Sandbox node pool separate from platform nodes. |
| 5 | **Network exfiltration / SSRF** | Code calls internal services, metadata (`169.254.169.254`), or posts data out | **Default-deny egress** with Cilium FQDN policies: DNS + registry only. Metadata IP and RFC1918 blocked. No route to corp or to other namespaces. |
| 6 | **Prompt injection** | Malicious text in a prompt, document, file, package README or data row steers the agent | Tools only touch the project's sandbox; no shell, network, SQL or cross-project tool. **No secrets in the model context.** Tool args validated server-side; spec changes semantically validated; access widening needs user confirmation. Human approves publish. |
| 7 | **Secrets leakage** | Keys hardcoded in generated code or committed | Secrets never enter the sandbox or prompts. Apps reference `env.X`; **OpenBao injects at runtime** (External Secrets) into published apps only. **gitleaks** on every version; publish blocked on a hit. |
| 8 | **Vulnerable generated code** (XSS, SQLi, broken auth, IDOR) | The app works but is exploitable | Publish gate: **Semgrep CE** + dependency scan + secret scan. Data access only via **PostgREST + RLS** or **Cube as the viewer** (§8). Login enforced at the gateway. |
| 9 | **Preview hijack / cookie theft** | Preview JS reads platform cookies, or the URL is shared | Preview on a **separate registrable domain** (`*.keystone-preview.net`). `iframe sandbox`. **60s signed tokens** checked by Envoy ext_authz. |
| 10 | **Tampered build / poisoned artifact** | Compromised sandbox output gets shipped | **Never ship from the dev sandbox.** Tekton rebuilds from git commit + lockfile in a clean Kata pod; **Tekton Chains** signs (cosign) and records SLSA provenance; the gateway serves only verified versions. |
| 11 | **Data governance / LLM** | Confidential code or prompts retained, used for training, or processed out of region by a provider | Enterprise agreement with Foundry / Bedrock: no training on our data, private endpoints, deployments pinned to the stamp's region. **Classification-based routing**: Confidential and PII never reach OpenRouter (OPA policy, enforced in LiteLLM). No secrets in prompts. Prompts logged only to Langfuse inside the stamp, with retention limits. |
| 12 | **Access control** | Wrong people see or edit projects, or apps reach the internet | Keycloak federated to Entra ID (SSO + MFA), RBAC per project. Published apps **internal-only behind SSO**; client access only through the **T4 tier** (Entra External ID, per-client row security, separate gateway host). |
| 13 | **Abuse / cost DoS** | One user burns the token budget or fork-bombs sandboxes | LiteLLM per-user budgets and rate limits, Temporal concurrency limits, sandbox TTL + idle reclaim, per-request token caps. |
| 14 | **Non-repudiation** | Can't tell who built what | **Audit log** of every prompt, tool call, dependency added, version and publish to OpenSearch, forwarded to the SOC. |
| 15 | **Model provider change or compromise** | A provider silently changes model behaviour, or a model is steered to emit malicious code | Pinned model versions; every change through the eval suite (including safety cases) and a 5% canary. Generated code is untrusted anyway: sandbox, gates and signed clean builds still apply. |
| 17 | **Generated query abuse** | A query reads beyond its intent, injects SQL, or runs up warehouse cost | Published apps query **certified metrics** through Cube only; raw SQL at T0-T1 parsed by SQLGlot (SELECT only, allowlisted tables, LIMIT, EXPLAIN cost cap); statement timeouts; per-connector concurrency queues protect the firm's warehouses |
| 18 | **Over-broad access (confused deputy)** | An app's service principal shows a viewer data they aren't entitled to | Interactive queries **as the viewer** (on-behalf-of); per-app service principals granted only bound datasets, approved at publish, re-certified quarterly; no shared principals |
| 19 | **Prompt injection through data** | A cell value or column comment steers the agent or the in-app copilot | The model sees metadata, not rows; sample rows only where classification allows, fenced as data; copilot tools are read-only metric queries in the viewer's identity; results go to the renderer, not back through the model |
| 20 | **Exfiltration by export or share** | Client data exported to CSV or forwarded outside the firm | Export row limits per tier; **Purview sensitivity labels** and watermarks on PDF / Excel / PowerPoint; DLP on email and Teams delivery; every export audited |
| 21 | **Inference from aggregates** | Small groups reveal one person's pay or rating | Small-cell suppression on PII / HR measures (min group 10); no row-level drill on PII datasets |
| 22 | **Pipeline abuse** | A generated transform overwrites shared tables, burns compute, or exfiltrates | DAGs compiled from specs; writes only to the app's schema; cluster policies with no internet egress; budget and timeout per run; approval at T2+ |
| 23 | **Cross-client leakage (T4)** | One client sees another client's rows | Per-client security context in Cube from the token claim, per-client extract schemas, automated cross-tenant tests before every T4 publish, independence check |
| 24 | **Retrieval existence leak** | A search result reveals that a confidential table or document exists | Permission **pre-filter** inside the search via RLS on chunk metadata; no counts or facets over forbidden chunks; agent scoped to the project's bound sources |
| 25 | **Stale permissions in the index** | Access removed at the source still returns chunks | Change notifications re-index within minutes; nightly reconciliation; final top-k re-checked against the source |
| 26 | **Injection through retrieved text** | A document instructs the agent or copilot | Retrieved text fenced as untrusted data; read-only tools in the caller's identity; no tool accepts instructions from content |
| 27 | **Embedding and cache leakage** | Embeddings inverted to text; a cached answer served across users | Embeddings classified like the source and kept in the stamp; retrieval and answer caches keyed by the caller's principal set |
| 16 | **Self-run platform components** | Unpatched Postgres, Ceph, OpenBao, Keycloak, LiteLLM, Cube, Trino, Airflow | GitOps (Argo CD) + Renovate for version bumps, Trivy image scans in Harbor, monthly patch window, CIS benchmarks via Gatekeeper policies. |

### Supply chain pipeline (the internal-registry approach)

```mermaid
flowchart TD
    NPM[Public npm] -->|"proxy, pull only"| INGEST[Verdaccio ingest]
    INGEST --> AGE{"Version older<br/>than 14 days?"}
    AGE -- no --> HOLD[Quarantine]
    AGE -- yes --> SCAN{"OSV-Scanner + GuardDog<br/>malware heuristics"}
    SCAN -- fail --> BLOCK[Blocked + alert]
    SCAN -- pass --> ALLOW{"On curated<br/>allowlist?"}
    ALLOW -- no --> REQ[Request review by<br/>platform security team]
    ALLOW -- yes --> REG[(Internal registry)]
    CORP["@corp/ui, @corp/data-client<br/>internal packages, signed"] --> REG

    REG --> TEMPLATE[Pre-baked template image<br/>node_modules pre-installed]
    TEMPLATE --> HARBOR[(Harbor<br/>images)]
    HARBOR --> SBX[Dev sandbox]
    SBX -->|"add_dependency tool<br/>allowlist check"| REG
    REG --> BUILD[Tekton clean builder<br/>npm ci --ignore-scripts]
    BUILD --> GATE{"Semgrep + gitleaks<br/>+ Syft SBOM + lint"}
    GATE -- fail --> FIX[Back to agent self-fix]
    GATE -- pass --> SIGN["Tekton Chains:<br/>cosign + SLSA provenance"]
    SIGN --> HOST[Ceph RGW behind SSO]
```

### What the internal registry covers, and what it doesn't alone

- **It covers:** typosquats, slopsquatting, compromised new releases (via quarantine), install-script malware, and upstream outages or deletions.
- **It doesn't cover by itself:** a package that is already allowlisted and later turns malicious (needs continuous re-scan), code loaded at runtime from CDNs (needs CSP + lint), or a vulnerability in *our own* generated code (needs SAST). That's why it's paired with network deny and build gates.
- **Bonus:** an internal **`@corp/ui`** design system + **`@corp/data-client`** (postgrest-js wrapper, §8) shrink the attack surface *and* improve output quality. The model reaches for vetted building blocks instead of assembling unknown packages.

---

## 10. Cost: template-first generation

Two running costs: **LLM tokens**, and **warehouse compute** on the firm's data platforms, which is the bigger one for data apps. OpenUI apps (90% of turns) cost ~2.7× less per turn than generated Next.js, because the model writes a short view instead of code. The template ladder below applies in full to the custom variant; for OpenUI apps, templates are starter dashboards and forms with metric bindings.

**Principle: the cheapest token is the one never generated.** We pay per token, so every token we avoid is money saved, at every scale. Most internal asks fall into ~10 recurring app types, so we keep **tested templates** for each, and the model only writes the **delta**.

### Generation ladder: stop at the cheapest rung that works

```mermaid
flowchart TD
    P[User prompt] --> CLS["Router model: classify + extract spec<br/>(structured output, ~2k tokens in)"]
    CLS --> M{"Template match?<br/>(embedding + tags)"}

    M -- "exact + params only" --> R1["Rung 1: Instantiate template<br/>fill placeholders<br/>≈ 0 code tokens"]
    M -- "match + new entities/pages" --> R2["Rung 2: Template + deterministic generators<br/>model emits small JSON spec,<br/>code generated from it<br/>≈ 3k output tokens"]
    M -- "match, custom logic" --> R3["Rung 3: Template + model diff<br/>coder edit_file on a few files,<br/>context card in shared prefix<br/>≈ 5k output tokens"]
    M -- "no match" --> R4["Rung 4: From scratch on base template<br/>full agent loop<br/>≈ 45k output tokens"]

    R1 --> V[Build + tsc + lint]
    R2 --> V
    R3 --> V
    R4 --> V
    V -- errors --> FIX{"Deterministic fix?<br/>eslint --fix, auto-import"}
    FIX -- yes --> V
    FIX -- no --> LLMFIX["Model fix pass<br/>(errors + touched files only, max 2)"] --> V
    V -- clean --> DONE[Preview ready]
    R4 -. "popular? harvest" .-> T2T[Convert to template]
```

### Template library: what a template is

A template is more than a code folder. It is a **versioned package in the internal registry** (`@corp/tpl-crud-admin@2.3.0`) with four parts:

| Part | Purpose | Token impact |
|---|---|---|
| **Code** | Working, tested app built on `@corp/ui` | Never re-generated by the model |
| **`template.json` manifest** ([schema](../contracts/template.schema.json)) | ID, tags, description, parameters, entity slots, extension points | Drives matching and placeholder filling without the model |
| **AI context card** (`AI_CONTEXT.md`, ~1-2k tokens) | Short map: architecture, key files, where to add a page/entity/API, conventions | The model reads the card, not 50 files. Stays hot in the prefix cache, **shared by every user** of the template |
| **Generators** (Plop recipes + ts-morph transforms) | `entity`, `page`, `form`, `chart` turn a JSON spec into files | Code with no model output tokens |

Starter catalog for an internal platform:

| Template | Typical asks |
|---|---|
| CRUD admin / registry | "Track our vendor contracts", "asset register" |
| Approval workflow | "Leave / expense / access request with manager approval" |
| Data dashboard | "KPIs from this table with filters and charts" |
| Form + submissions | Surveys, intake forms, feedback |
| Kanban / tracker | Task, pipeline, engagement tracking |
| Document / knowledge portal | Policies, FAQs, searchable docs |
| AI assistant over data | Chat over internal docs (calls the platform's LiteLLM gateway) |
| Microsite / landing | Event pages, team pages |

### Rung 2 in detail: the model writes a spec, not code

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant R as Router model
    participant G as Generators (Plop + ts-morph)
    participant C as Coder model
    participant SB as Sandbox

    U->>R: "Vendor contract tracker with renewal dates and owner"
    R-->>G: {template: crud-admin, entities: [{name: Contract, fields: [vendor, value, renewalDate, owner:User]}], pages: [list, detail, calendar]}
    G->>SB: instantiate @corp/tpl-crud-admin + run entity/page generators
    Note over G,SB: ~0 model output tokens for ~80% of the code
    G->>C: context card (prefix-cached) + spec + "add renewal-reminder badge"
    C-->>SB: 1-2 small edit_file calls
    SB-->>U: preview (HMR)
```

### Convert any app into a template

```mermaid
flowchart LR
    A["App marked 'Save as template'<br/>(user or auto-suggested:<br/>N similar from-scratch builds)"] --> B[Snapshot version]
    B --> C["Sanitize<br/>strip secrets, data, PII,<br/>env values (gitleaks)"]
    C --> D["Parameterize<br/>router model proposes placeholders:<br/>app name, brand, entity names"]
    D --> E["Extract generators<br/>repeated entity/page patterns<br/>→ Plop recipes"]
    E --> F["Generate metadata<br/>template.json + AI_CONTEXT.md<br/>+ embedding (batch API)"]
    F --> G{"Quality gate<br/>build, tests, SAST,<br/>dependency allowlist,<br/>instantiate-from-scratch test"}
    G -- fail --> D
    G -- pass --> H["Owner review<br/>(platform / CoE team)"]
    H --> I[("Publish to internal registry<br/>@corp/tpl-*@semver")]
    I --> J[Template catalog + vector index]
    J --> K["Track: usage, edits-after-instantiate,<br/>tokens per app → retire or improve"]
```

- **Scope:** templates are private to a team by default and promoted org-wide only after review.
- **Versioning:** apps record `templateId@version`. A template fix can be offered as an upgrade merge request to apps built from it.
- **Fitness metric:** *median follow-up edits after instantiation*. A template that needs many follow-up edits is a bad template.

### Prompt cache layout (order matters)

Provider prompt caching reuses any identical prompt prefix and bills cached input at a fraction of the input price (5% in the cost model; use the contract rate), with a faster first token. Like any prefix cache, changing one byte invalidates everything after it, so order the prompt from most shared to least shared:

```mermaid
flowchart TD
    L1["1. Tool definitions<br/>(identical for all users)"] --> L2["2. System prompt + @corp/ui docs + security rules<br/>(identical for all users)"]
    L2 --> L3["3. Template context card<br/>(shared by all users of this template)"]
    L3 --> L4["4. Project file summaries + selected files<br/>(per project)"]
    L4 --> L5["5. Conversation tail<br/>(grows each turn)"]
    L5 --> L6["6. New user message<br/>(never cached)"]
```

- Layers 1-3 are shared **across users**, so with steady traffic they stay warm in the provider's cache.
- Never put timestamps, user names or request IDs above layer 4, because that silently busts the cache. Watch the cached-token ratio per request in Langfuse.

### All cost levers, ranked

| # | Lever | Saves | Notes |
|---|---|---|---|
| 1 | **Template-first + generators** | Output tokens, the most expensive kind (5× the input price) | Rungs 1-2; 2.6× cheaper, ~$2.6M/yr saved at 10× |
| 2 | **Diff edits** (`edit_file`), never full rewrites | Output tokens on edits, which are ~80% of turns | |
| 3 | **Prompt caching** (provider) | Input cost of the shared layers, time to first token | Layered prompt above; ~$92k/yr in year 1 |
| 4 | **Context selection** (router picks files; summaries, not full files) | Prefill tokens | |
| 5 | **Model routing**: router model for classify/extract/title/grade; coder only for code | Coder tokens (~20× the router's price) | Measure quality per route |
| 6 | **Batch APIs** for evals, context cards, embeddings, template harvesting | ~Half price on offline work | Never on the interactive path |
| 7 | **No-model paths**: visual edits via ts-morph AST, undo/restore, renames | 100% on those actions | |
| 8 | **Deterministic fixes before the model**: `eslint --fix`, auto-import; cap model retries at 2 | Loop tokens | |
| 9 | **History compaction**: summarize old turns, drop stale tool results | Prefill on long chats | |
| 10 | **Negotiated prices or provisioned throughput** | Unit price at volume | Revisit once real usage is measured |
| 11 | **Budgets**: LiteLLM per-user and per-route limits | Caps runaway spend | Alerts per BU |

### Annual cost

**Keystone as designed** (90% OpenUI turns, 10% custom, plus ~5k in-app copilot questions a day):

| | Year 1 (1×) | 10× scale |
|---|---|---|
| LLM tokens | **~$0.08M/yr** | ~$0.8M/yr |
| Warehouse: dashboard queries (80% cache hit) | ~$0.05M/yr (~$0.23M with no cache) | ~$0.45M/yr |
| Warehouse: scheduled pipelines (~600 daily) | ~$0.44M/yr | ~$4.4M/yr |

**Warehouse compute is ~6× the LLM bill**, so the levers that matter most for data apps are Cube caching and pre-aggregations, pipeline budgets and schedules limited per tier (daily by default, hourly needs approval), incremental models, and showback per app and BU. Warehouse figures are assumptions to replace with metering in the pilot; they are often already paid for under the platform's commit.

**The custom variant alone** (the template ladder) from [`cost-model/cost_model.py`](../cost-model/cost_model.py): ~16k turns/day (4M a year), the token profile per rung above, an assumed $2 / $10 per 1M input / output tokens for the coder and $0.10 / $0.50 for the router, cached input at 5% of the input price. Replace with contract prices.

| | Year 1 (1×) | 10× scale |
|---|---|---|
| Template-first | **~$0.17M/yr** (~$0.04 per turn) | ~$1.7M/yr |
| No templates | ~$0.43M/yr | ~$4.3M/yr |
| Template-first, no prompt caching | ~$0.26M/yr | ~$2.6M/yr |
| Self-hosting open-weight models (road not taken, [ADR-0012](adr/0012-self-hosted-open-weight-llm.md)) | ~$0.95M/yr GPU floor + an ML-infra team | ~$3.0M/yr |

What the numbers say:
- **~$6.90 per daily-active builder per month** if every app were custom, with templates and caching: cheap enough to offer firm-wide, with LiteLLM budgets stopping outliers.
- **Templates are the biggest lever:** 2.6× cheaper at any scale, ~$2.6M/yr saved at 10×.
- **Edits are 90% of turns and ~80% of spend**, so diff edits and context cards matter more than the new-app path.
- Every number is a parameter in the script. Change an assumption and rerun.

### Telemetry to prove it (for the EY demo)

- Per request (LiteLLM → Langfuse): provider, model, prompt tokens, cached tokens, output tokens, cost, rung, template, latency, outcome.
- Per provider (LiteLLM metrics in Prometheus): latency, error and rate-limit rates, failovers, spend against budget.
- Warehouse (query tags + platform billing exports): cost per app, per dashboard view and per pipeline run; cache hit rate.
- Dashboard: **cost per completed app**, % of turns on rungs 1-2, cached-token ratio, spend per BU, top from-scratch prompts (next templates to harvest).

---

## 11. Publish and app lifecycle

### Publish tiers

The builder declares a data classification at project creation; Keystone enforces it. Tier rules are **OPA policies** (Rego), versioned and unit-tested. A T1 app can't add a field tagged PII without moving to T2.

| Tier | When | Gate |
|---|---|---|
| **T0** | Private to the builder | None |
| **T1** | Shared with own team; Public or Internal data only | Automatic gates (SAST, secrets, dependencies, build) |
| **T2** | Business-unit-wide, or Confidential data | Gates + named owner and backup owner + manager approval |
| **T3** | Client data or PII, or firm-wide | Gates + security/CoE review + data-protection sign-off |
| **T4** | Shared with the firm's clients: read-only data apps ([ADR-0019](adr/0019-external-audience-tier.md)) | T3 + engagement partner and data owner sign-off, independence check, cross-tenant tests, quarterly recertification |

Extra rules for data apps: T2+ apps use **certified metrics only**; scheduled pipelines at T2+ need approval; an app flagged as **used in financial reporting** gets maker-checker (the builder can't approve their own publish), a change record per version and retained evidence for SOX testing.

### Publish pipeline (a Temporal workflow)

```mermaid
sequenceDiagram
    autonumber
    actor U as Builder
    participant WF as Publish workflow (Temporal)
    participant OPA as OPA
    participant TK as Tekton + Chains
    participant APR as Approvers
    participant AT as Atlas
    participant C as Ceph RGW
    participant GW as Envoy Gateway

    U->>WF: publish version N
    WF->>OPA: tier for classification + audience + spec
    WF->>TK: build from Forgejo commit + lockfile (not the dev sandbox)
    TK->>TK: npm ci --ignore-scripts, vite build
    TK->>TK: gates: Semgrep, gitleaks, Syft SBOM, allowlist, lint, CSP check
    TK-->>WF: artifact + cosign signature + SLSA provenance (Chains)
    alt T2 / T3
        WF->>APR: approval request (diff, scan report, data impact)
        Note over WF,APR: workflow waits durably (hours or days)
        APR-->>WF: approved (signal)
    end
    WF->>AT: apply confirmed migration to app_x_prod
    WF->>C: upload apps/x/vN/
    WF->>GW: update HTTPRoute: app x → vN (atomic)
    WF->>WF: audit event → OpenSearch
```

**Rollback** = point the route back to `v(N-1)`. Instant, because old version folders are kept.

### Shared app host

All published apps are served from **Ceph RGW** (S3 API) through **Envoy Gateway** on `*.apps.keystone.corp`:
- **OIDC login (Keycloak → Entra ID) before any request reaches the app.** Apps contain no login code.
- Strict **CSP** (`script-src 'self'`) set at the gateway.
- Runtime config and secrets injected from OpenBao (External Secrets) at the edge, never baked into the bundle.
- Private network only; any external exposure is an explicit exception.

### Lifecycle (Temporal schedules drive it)

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Published: publish (tier gates)
    Published --> Published: new version / template upgrade
    Published --> Flagged: 90 days no traffic
    Flagged --> Published: owner confirms in use
    Flagged --> Archived: 180 days
    Published --> Handover: owner leaves (IdP leaver event)
    Handover --> Published: manager accepts
    Handover --> Archived: manager archives
    Published --> Ejected: engineer ejects
    Archived --> [*]: retention period ends
    Ejected --> [*]
```

- **Owners:** every T2+ app has an owner and a backup owner. When the owner leaves (leaver event from Entra ID via Keycloak; AWS: IAM Identity Center SCIM), ownership moves to their manager, who accepts or archives.
- **Archived:** app offline, data read-only for the retention period, then deleted.
- **Template upgrades:** apps record `templateId@version`. Template fixes become merge requests on each app's Forgejo repo. **Critical security fixes auto-apply to T2+** and re-run the gates.
- **Eject (one-way):** the engineer clones the repo into the firm's normal SDLC. Keystone marks the app read-only with a pointer to the new repo. It may keep using PostgREST as a registered client. Two-way sync is "later, if demand proves it".

Ownerless apps are the year-2 problem of every citizen-developer platform (see SharePoint and Power Apps sprawl). Lifecycle is designed in from day one.

---

## 12. Observability and SLOs

### SLOs

| SLI | Target |
|---|---|
| Time to first preview, template paths (rungs 1-2) | p50 < 10s, p95 < 30s |
| Time to first preview, from scratch (rung 4) | p95 < 90s |
| Generation success (completed, no unrecovered error) | ≥ 90% |
| Builder platform availability (business hours) | 99.5% |
| Published apps (gateway + Ceph + PostgREST + Postgres) | **99.9%** |
| LLM provider error and rate-limit rate | Alert above 2% (check quota, fail over) |
| Cost per completed app | Alert at > 2× the cost-model baseline |
| Dashboard load, cached / uncached | p95 < 2s / < 10s |
| Pipeline runs succeeding (excluding source outages) | ≥ 99% |
| Data freshness | Within each app's declared target; breach shown on the app and alerted |
| Warehouse cost per app | Alert at > 2× its budget |

### Telemetry

- **Tracing:** OpenTelemetry across BFF → Temporal → worker → LiteLLM → provider → sandbox → PostgREST / Cube → connector, into **Jaeger**; one trace per AI turn, linked to the Temporal workflow ID.
- **Metrics:** **Prometheus** (LiteLLM, Temporal, CloudNativePG, Ceph, Envoy, Cilium, Cube, Trino and Airflow all export natively), dashboards in **Grafana**, alert rules in Prometheus, routing in **Alertmanager**.
- **Warehouse usage:** a small exporter reads the platforms' query history and billing tables (Databricks system tables, Snowflake query history; AWS: Redshift system views) every few minutes and publishes per-app metrics, joined on the `app_id` query tag.
- **Logs:** **OpenSearch**.
- **LLM:** **Langfuse** for per-request prompts, tokens, latency and outcome, with retention limits.
- **Security:** audit events (prompts, tool calls, dependencies added, publishes, approvals) to **OpenSearch Security Analytics**, forwarded to the firm's SOC.

### Noisy neighbours

Keystone shares capacity with others in both directions: thousands of apps share our clusters, and our dashboards share the firm's warehouses with everyone else's workloads. Each shared resource gets a signal, an automatic limit, and a named person who is told.

| Shared resource | Signal | Automatic response | Who is told |
|---|---|---|---|
| **The firm's warehouse** (Databricks SQL warehouse, Snowflake warehouse) | Per-connector queue depth and wait time (ours, real time); platform queue time and concurrency; Keystone's share of warehouse time per app | Per-app concurrency limit in Cube; per-connector queue with a circuit breaker; shed background work first (cache warm-ups, then pipelines) before interactive queries | Data platform on-call; the platform's owner; owners of the top apps by warehouse time |
| **Warehouse budget** | Spend per app and BU from the billing tables (lags by hours, so it drives budgets, not live throttling) | Pause the app's scheduled refreshes at 100% of budget; interactive queries keep running from the cache | App owner; BU budget holder |
| **One app on a shared Postgres cluster** | Requests/min, statement time, rows and storage per schema | Envoy rate limit per app, statement timeout, quota on rows and storage | App owner; Keystone on-call if the cluster SLO is at risk |
| **Cube and Trino** | Query latency and pool saturation per app | Per-app concurrency, pre-aggregation suggested for the heaviest queries | Keystone on-call |
| **LLM quota** | LiteLLM rate-limit and queue metrics per user and BU | Per-user and per-BU budgets; queue with an honest ETA | Keystone on-call; BU budget holder |
| **Sandbox nodes** | Warm-pool depth, per-sandbox CPU | Kubernetes quotas, sandbox TTL, idle reclaim | Keystone on-call |

**Live throttling uses our own connector-side metrics, never the billing tables,** because billing data is too late to protect the warehouse from a burst.

### Alerting: who gets told, and how

```mermaid
flowchart LR
    subgraph SIG["Signals"]
        PM["Prometheus rules<br/>SLOs, saturation, budgets"]
        WH["Warehouse exporter<br/>queue time, spend per app"]
        AFE["Airflow + dbt<br/>run failed, checks failed"]
        OM["OpenMetadata<br/>upstream schema change"]
        BIZ["Data-app thresholds<br/>e.g. 'margin < 12%'"]
    end

    subgraph ROUTE["Routing"]
        AM["Alertmanager<br/>group · dedupe · silence"]
        NT["Notifier workflow<br/>(Temporal)"]
    end

    subgraph DEST["Connectors to people"]
        PAGE["Firm paging / ITSM<br/>ServiceNow incident (or PagerDuty)"]
        TEAMS["Microsoft Teams<br/>channel or chat"]
        MAIL["Email<br/>Microsoft Graph"]
        SNOW["ServiceNow ticket<br/>for app owners"]
        INAPP["In-app banner<br/>+ builder inbox"]
    end

    PM --> AM
    WH --> AM
    AM -->|"platform: P1-P2"| PAGE
    AM -->|"platform: warnings"| TEAMS
    AM -->|"app-scoped labels"| NT
    AFE --> NT
    OM --> NT
    BIZ --> NT
    NT --> TEAMS
    NT --> MAIL
    NT --> SNOW
    NT --> INAPP
```

| Audience | What they hear about | Channel | Tool |
|---|---|---|---|
| **Keystone on-call** (platform team) | SLO burn, saturation, noisy neighbours, provider failover, security gates | Page for P1-P2 through the firm's ITSM; Teams channel for warnings | Prometheus rules → **Alertmanager** (native email, webhook, Teams and PagerDuty receivers) |
| **Data platform on-call** (owner of Databricks / Snowflake) | Keystone's load on their warehouse, circuit breaker open | Their own ITSM queue + Teams | Alertmanager route by `connector` label |
| **App owners** (builders) | Pipeline failed, data-quality check failed, freshness breached, budget at 80% / 100%, upstream schema change, app idle and due for archive | Teams chat + email digest + in-app inbox; ServiceNow ticket at T2+ | **Notifier workflow** in Temporal: looks up the owner and backup owner, dedupes, respects quiet hours, escalates to the backup owner when unacknowledged |
| **App users** (finance heads, analysts) | Business thresholds they subscribe to ("revenue below plan"), scheduled report delivery | Teams or email, with a link to the tile and its as-of time | Same notifier, evaluated after each refresh against certified metrics, as the subscriber's own identity |
| **Security / SOC** | Gate escapes, audit anomalies | SOC tooling | OpenSearch Security Analytics → firm SIEM |

- **Grafana** is for dashboards: the platform view, per-connector warehouse load, and a per-app health page that owners can open. Alert rules live in Prometheus and route through Alertmanager, so there's one routing tree with grouping, deduplication, silences and inhibition (a stamp outage suppresses the thousand app-level alerts underneath it).
- **No separate on-call product.** Paging goes to the firm's existing ITSM (ServiceNow, or PagerDuty if that's what the firm uses) through Alertmanager receivers, so Keystone joins existing rotas instead of adding a new tool.
- **Business alerts never contain the numbers for people who can't see them:** each subscriber's threshold is evaluated with their own identity, and the message carries the tile link and as-of time; values appear only where the classification allows them in email or Teams.
- Notification connectors (Teams, email, ServiceNow) are part of the certified connector catalog (§8), with credentials in OpenBao.

---

## 13. Rollout, team and phasing

### Phases (gated on exit criteria, not dates)

```mermaid
flowchart LR
    S0["Spike ~4 wks<br/>OBO auth to Databricks + Snowflake,<br/>Cube on the lakehouse, OpenUI catalog,<br/>model bake-off + failover"] --> P1
    P1["Pilot ~3 mo<br/>1 finance team, ~200 builders<br/>5 dashboard + 3 form templates, T0-T1"] -->|"exit: ≥85% success,<br/>cost/app within model,<br/>zero gate escapes"| P2["Expand ~3 mo<br/>3-4 BUs, T2<br/>owner lifecycle, 10 templates"]
    P2 -->|"exit: ≥90% success,<br/>SLOs met 4 weeks,<br/>lifecycle exercised"| P3["Firm-wide<br/>one stamp, T3 with<br/>security sign-off,<br/>template harvesting"]
    P3 -.-> P4["Later: T4 for clients,<br/>EU/APAC stamps,<br/>ERP write-back, multiplayer"]
```

The spike answers the biggest risks before any user sees Keystone: **on-behalf-of identity to Databricks and Snowflake** (does the viewer's policy really apply?), **Cube on the firm's lakehouse** at dashboard concurrency, the **OpenUI component catalog** rendering ten real finance dashboards, PostgREST + RLS under a pen test, **the model bake-off on the eval suite** across Foundry, Bedrock and OpenRouter, and **provider quota and failover in our region** (LiteLLM Foundry ↔ Bedrock under load).

### Team (~12 + CoE and data stewards)

| Role | Count | Owns |
|---|---|---|
| Platform / backend | 2 | BFF, Temporal workflows, spec compiler, tools |
| Sandbox / Kubernetes | 2 | agent-sandbox, Kata, Cilium, Envoy, stamps, GitOps |
| **Data platform / SRE** | 2 | CloudNativePG, Ceph, OpenBao, Keycloak, backups, DR, patching |
| AI / eval | 1 | Prompts, LiteLLM routing and providers, promptfoo suite, Langfuse |
| Security engineer | 1 | Threat model, gates, registry, OPA policies, pen tests |
| Product designer | 1 | Builder UX for non-technical users |
| **Data apps / analytics engineering** | 2 | Connector catalog and MCP servers, Cube, Airflow DAG factory, `@corp/ui` data components |
| CoE template curators | 2 (from the business) | Template catalog, failure-queue triage |
| Finance data stewards | Part-time, from finance | Certify metrics, own reconciliation rules |

Data apps add two analytics engineers; the metric definitions stay owned by finance, not by the platform team. Running the open-source platform adds about two engineers (data platform/SRE) compared with a managed-services design. Consuming the LLM as an API keeps an ML-infrastructure team off the plan ([ADR-0015](adr/0015-managed-llm-apis.md)).

---

## 14. Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| **Model behaviour or provider changes** (silent shifts, deprecations) | Lower success rate, forced upgrades | Pinned versions; eval suite gates every change; 5% canary; template-first keeps most work deterministic; LiteLLM makes swapping a config change |
| **Provider quota or outage** in our region | Slow or failed turns at peak | Reserved quota or provisioned throughput; Foundry ↔ Bedrock failover; rungs 1-2 work without the coder |
| **Token spend above the model** (longer prompts, more rung-4 turns) | Budget overrun | LiteLLM budgets per BU, cost-per-app alert, harvest templates from top from-scratch prompts |
| **Data-protection sign-off** for a processor that sees code and prompts | Blocks Confidential / PII tiers | Enterprise agreements, private endpoints, region pinning; OpenRouter barred above Internal; DPIA before T2 |
| **Stateful ops burden** (Postgres, Ceph, OpenBao, Keycloak) | Outages, data loss | Mature operators (CloudNativePG, Rook), GitOps, tested restores every quarter, dedicated SRE |
| **agent-sandbox maturity** (young project) | Pool or lifecycle bugs | Thin interface; self-hosted E2B fallback |
| Kata + Cilium can't enforce registry-only egress as designed | Exfiltration path | Spike first; deny-all + explicit FQDN allowlist tested with an attack script |
| PostgREST with ~500 schemas per instance | Slow schema-cache reloads on publish | Shard: one PostgREST per cluster, more clusters if reloads exceed target |
| RLS policy or spec-compiler bug | Cross-user data exposure | Policies generated, not hand-written; property tests; pen test before T2 |
| **Licences**: Grafana (AGPL), Forgejo (GPL-3) | OSPO rejection | Use unmodified; swap to permissive alternatives if required |
| Template catalog doesn't cover real demand | More rung-4 turns, higher spend | Harvest from top from-scratch prompts; CoE owns the catalog |
| App sprawl and ownerless apps | Unsupported apps holding firm data | Owner lifecycle, inactivity archive, tiered publish |
| **A wrong number reaches a finance head** | Loss of trust, bad decisions, audit finding | Certified metrics only at T2+; lineage and as-of on every tile; reconciliation checks; golden-question evals |
| **Warehouse cost above plan** | The firm's Databricks / Snowflake bill grows with every dashboard | Cube cache and pre-aggregations, pipeline budgets, schedule limits per tier, showback per app |
| **Noisy neighbour on the firm's warehouses** | Keystone dashboards slow down other workloads | Dedicated SQL warehouses or resource monitors for Keystone, per-connector concurrency queues |
| **On-behalf-of not available** on a platform | Viewer-level policy can't apply | Per-app principal + Cube row security, capped at T1 |
| **Upstream schema drift** | Dashboards and pipelines break silently | OpenMetadata change events → impacted-app alerts; contract tests on bound datasets |
| **No metric owners** | Certification stalls, everything stays T1 | Finance data stewards named in the pilot exit criteria |
| **Overlap with Power BI** and existing BI | Duplicate dashboards, confused users | Position Keystone for apps BI can't do quickly (input + analysis, bespoke flows); embed both in Teams; publish guidance on which to use |
| **Component catalog too narrow** | Users fall back to the custom variant (cost, risk) | Track fallbacks by missing component; catalog roadmap driven by that list |

### Open questions a principal engineer would push on

1. **Which numbers are financial reporting?** Anything feeding statutory or SOX-scoped reporting needs ITGC controls; decide with internal audit which apps can be in that scope at all.
2. **Independence and client confidentiality:** which client data may combine in one app, and how ethical walls map to datasets and Keycloak groups.
3. **Data residency across platforms:** if the lakehouse for a client sits in another region, the query is served by that region's stamp, never pulled across.
4. **Who owns a published dashboard when its builder leaves** and its pipeline keeps spending money?
5. **Records and retention for functional-app submissions:** retention schedules, legal hold, data-subject requests on form data.
6. **Licences:** OpenUI's licence and any Thesys hosted dependency; Cube core vs Cube Cloud features we must not rely on.
7. **Is Keystone the place for planning and forecasting input** (budgets, forecasts), or does that stay in Anaplan with Keystone reading it?

---

## 15. Out of scope (v1)

- Multiplayer editing (realtime service later, as Lovable did).
- Two-way git sync (one-way eject only).
- Chargeback billing (usage is already metered per BU in LiteLLM, so this is a reporting job later).
- Custom server-side functions; builder-added connectors (catalog only); write-back to SAP, Workday or other systems of record.
- Real-time streaming dashboards (sub-minute freshness), offline / mobile data capture.
- T4 external sharing until after the internal pilot; custom-variant apps and copilots never at T4 in v1.
- Fine-tuning or hosting our own models (out of scope by decision: [ADR-0015](adr/0015-managed-llm-apis.md)).

---

## Sources

- [How we built Lovable and why we keep rebuilding it](https://lovable.dev/blog/how-we-built-lovable-and-why-we-keep-rebuilding-it)
- [Modal: Lovable case study](https://modal.com/blog/lovable-case-study)
- [Faster previews, powered by OJ](https://lovable.dev/blog/faster-previews-oj)
- [Lovable docs](https://docs.lovable.dev/llms.txt) · [Changelog](https://docs.lovable.dev/changelog.md) · [Lovable Cloud](https://docs.lovable.dev/integrations/cloud.md)
- [AI Agent Index: Lovable](https://theaiagentindex.com/agents/lovable)
- [Lovable review 2026 (DEV)](https://dev.to/jovan_chan_9500711396d4e6/lovable-review-2026-full-stack-react-apps-the-20-plan-and-why-credits-go-faster-than-you-think-2dcm)
- [Build your own AI app builder (freeCodeCamp)](https://www.freecodecamp.org/news/build-your-own-ai-app-builder-with-next-js-aws-and-sandboxes/)
- [Build your own Lovable on Upstash Box](https://upstash.com/blog/build-your-own-lovable)
