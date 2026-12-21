# Keystone: System Design

> Take-home design for EY (principal engineer). **Keystone** is an internal-only, enterprise AI app builder in the style of Lovable: employees describe an internal tool in chat and get a working, governed, hosted app.
> Not public. **Open-source stack in the firm's own tenant; LLMs consumed as managed APIs** (Azure AI Foundry, AWS Bedrock, OpenRouter for non-confidential work) behind a self-run LiteLLM gateway.
> Date: 2026-12-21 · Infrastructure: **Azure**, with the AWS equivalent in brackets as `(AWS: …)` wherever a cloud resource is named. Everything above the VM layer is open source and identical on both; the LLM is a managed API on either.

---

## 0. Summary

### The one idea

**The platform guarantees what the LLM can't be trusted to get right.** Login is enforced at the gateway, data access through row-level security in Postgres, schema changes come from a spec diff, secrets come from the vault, and dependencies from an allowlisted registry. The LLM only writes UI and app logic inside those rails, so a wrong output stays a quality problem and never becomes a security incident.

### Design principles

1. **Model is untrusted, and so is the builder's judgment about code.** Builders are non-technical, so every safety property is enforced by the platform, never by review of generated code.
2. **Cheapest token is the one never generated.** Templates and deterministic generators first; LLM writes the delta. With per-token APIs every avoided token is money saved.
3. **Templates do four jobs:** lower cost, higher quality (tested base), resilience (rungs 1-2 work with no LLM) and a hedge against model and price changes (the more the generator writes, the less the model matters).
4. **Open source for what we run, managed APIs for what we can't; build only the product.** Every commodity layer we operate is a proven OSS project; models are consumed, never hosted. Custom code is limited to what makes Keystone Keystone: the orchestrator workflows, the spec compiler, the tools, the policies, the templates.
5. **Measured gates, not dates.** Rollout phases, model changes and template changes all pass numeric exit criteria.

### Scale assumptions (design point)

| Metric | Year-1 design point | Headroom |
|---|---|---|
| Builders (staff who create apps) | ~20k (5% of ~400k staff) | 10× |
| Daily active builders | ~2k | 10× |
| Concurrent generation sessions (peak) | ~200 | 10× |
| Published apps | ~5k | 10× |
| AI turns per day | ~16k (2k builders × ~8 turns) | 10× |

About 1% of Lovable's sandbox scale (20k concurrent). A modest warm pool and reserved API quota cover year 1.

### Open source for the platform, managed APIs for the model

We run every layer of the platform on open source. We do **not** run models: a GPU fleet (quota, serving, model bake-offs, an ML-infrastructure team) is not something we can operate, so the LLM is a managed per-token API behind our own LiteLLM gateway.

| We gain | We pay |
|---|---|
| **No GPU fleet**: ~$0.17M/yr of tokens in year 1 instead of a ~$0.95M/yr GPU floor, and no ML-infrastructure team | **A processor sees prompts and code**: covered by the enterprise agreement (no training on our data, private endpoints, region pinned); Confidential and PII never go to OpenRouter |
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
| SIEM | **OpenSearch Security Analytics**, forwarded to the firm's SOC | (AWS: Security Hub, if the SOC lives there) |
| LLM tracing | **Langfuse** (MIT core) | — |
| Evals | **promptfoo** (MIT) | — |
| Generators, AST edits | **Plop**, **ts-morph** (MIT) | — |
| Builder UI | **Next.js**, Monaco (MIT) | — |

**What stays custom (the product):** Temporal workflow and activity code (the agent loop, publish, lifecycle), the **spec compiler** (entity spec → SQL schema, RLS policies, grants, PostgREST config, Atlas desired state), the agent tools, Rego policies, the template catalog with its generators and context cards, and the builder UI.

**Not replaced:** the corporate identity provider (Entra ID). It is the firm's system of record for people; Keycloak federates to it.

**Not self-hosted:** the LLM. Models are managed APIs ([ADR-0015](adr/0015-managed-llm-apis.md)); LiteLLM is the only thing we run on that path.

---

# Part A: Research

§1-3 (what Lovable offers, how it is likely built, how it scaled) live in [research/lovable.md](research/lovable.md).

# Part B: Keystone design

## 4. Product and users

### Who builds

**Primary persona: non-technical staff** (consultants, ops, HR, finance) building internal tools. They can describe what they want but can't review code. **Secondary: engineers**, who get "view code" and a one-way **eject** (§11).

Consequences of that choice:
- Every safety property is a platform guarantee (login, data access, secrets, dependencies).
- Failures are never shown raw: the user sees a working last version and a plain-language message (§6).
- Templates cover the ~10 recurring internal app types, which is what keeps token spend and quality under control (§10).

### Scope

In: **prompt → generated React app → live preview → iterate in chat → versions → governed publish → app lifecycle.**
Later (one line each in the deck): multiplayer editing, two-way git sync, chargeback billing, custom server-side functions, enterprise data connectors (SharePoint, Snowflake, read-only).

### Core user journey

```mermaid
flowchart LR
    A["Create project<br/>pick data classification"] --> B["Describe app in chat"]
    B --> C["Template match + generate<br/>preview in seconds"]
    C --> D["Iterate in chat<br/>or visual edit"]
    D --> C
    D --> E{"Publish tier<br/>T0-T3"}
    E --> F["Gates + approvals"]
    F --> G["Live on *.apps.keystone.corp<br/>behind SSO"]
    G --> H["Lifecycle: owner, upgrades,<br/>archive, eject"]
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
        TMP["Temporal workflows<br/>agent turn · publish · lifecycle"]
        SC["Spec compiler<br/>schema · RLS · grants"]
        OPA["OPA<br/>publish tiers"]
    end

    subgraph AIL["AI layer - managed APIs"]
        direction LR
        LIT["LiteLLM<br/>budgets · routing"]
        PROV["Azure AI Foundry (AWS: Bedrock)<br/>OpenRouter: non-confidential only"]
    end

    subgraph SBL["Untrusted layer"]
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
        L-->>W: tool call (edit_file / add_dependency / update_entity_spec / run_check)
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

    USER { uuid id string idp_subject string email }
    PROJECT { uuid id uuid owner_id uuid backup_owner_id string classification string tier string template_ref string git_repo string state }
    MESSAGE { uuid id uuid project_id string role text content jsonb tool_calls string workflow_id }
    VERSION { uuid id uuid project_id int number string commit_sha uuid message_id }
    DEPLOYMENT { uuid id uuid project_id uuid version_id string env string provenance_ref timestamp created_at }
    TEMPLATE { string id string version string registry_ref }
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

Edit protocol (tool calling, OpenAI-compatible): `write_file`, `edit_file` (search/replace), `delete_file`, `add_dependency` (allowlist-checked), `update_entity_spec` (data model changes go through the spec, never SQL), `run_check`. Definitions in [contracts/agent-tools.json](../contracts/agent-tools.json). Every argument is validated server-side.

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
- **Merge blocked on regression.** New model versions get a 5% canary via LiteLLM weighted routing, comparing success rate and cost per completed app before full rollout.
- Evals run nightly through the providers' **batch APIs** at a discount, so the suite can stay large.
- The failure queue feeds new eval cases, so every real failure becomes a regression test.

---

## 7. Sandbox and preview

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

~200 concurrent at peak + warm pool of ~50 (25%). Sandboxes idle out after 15 min; state is never lost because every turn is a git commit, so resume = new sandbox + checkout. Default limits: 2 vCPU, 4 GB RAM, 10 GB disk, 30 min max per exec. That is ~500 vCPU at peak: roughly 8-10 large nested-virt nodes with the warm pool.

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

## 8. App data service

Internal tools almost always need stored data and login. Generated apps get both from the platform, not from generated code. The data service is **PostgREST over a schema per app**, configured by our **spec compiler**.

### How it fits together

```mermaid
flowchart LR
    SPEC["Entity spec<br/>(contracts/entity-spec.schema.json)"] --> SC["Spec compiler<br/>(custom, small)"]
    SC --> SQL["Desired schema:<br/>tables, column grants,<br/>RLS policies WITH CHECK,<br/>owner defaults"]
    SQL --> ATLAS["Atlas<br/>diff vs live schema"]
    ATLAS --> MIG["Migration plan<br/>destructive changes flagged"]
    SC --> PRC["PostgREST config<br/>schema list reload"]
    SC --> GEN["Generators<br/>UI + typed client"]
```

### Tenancy and API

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

### Preview data vs live data

Each app has two schemas: **`app_x_dev`** (preview, filled with model-generated sample data) and **`app_x_prod`** (published). Preview can never touch live data. Copy-on-write branches of prod are on the roadmap only.

### Schema changes on live data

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

### Operations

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
| 8 | **Vulnerable generated code** (XSS, SQLi, broken auth, IDOR) | The app works but is exploitable | Publish gate: **Semgrep CE** + dependency scan + secret scan. Data access only via **PostgREST + RLS** (§8). Login enforced at the gateway. |
| 9 | **Preview hijack / cookie theft** | Preview JS reads platform cookies, or the URL is shared | Preview on a **separate registrable domain** (`*.keystone-preview.net`). `iframe sandbox`. **60s signed tokens** checked by Envoy ext_authz. |
| 10 | **Tampered build / poisoned artifact** | Compromised sandbox output gets shipped | **Never ship from the dev sandbox.** Tekton rebuilds from git commit + lockfile in a clean Kata pod; **Tekton Chains** signs (cosign) and records SLSA provenance; the gateway serves only verified versions. |
| 11 | **Data governance / LLM** | Confidential code or prompts retained, used for training, or processed out of region by a provider | Enterprise agreement with Foundry / Bedrock: no training on our data, private endpoints, deployments pinned to the stamp's region. **Classification-based routing**: Confidential and PII never reach OpenRouter (OPA policy, enforced in LiteLLM). No secrets in prompts. Prompts logged only to Langfuse inside the stamp, with retention limits. |
| 12 | **Access control** | Wrong people see or edit projects, or apps reach the internet | Keycloak federated to Entra ID (SSO + MFA), RBAC per project. Published apps **internal-only behind SSO**; external exposure is an approved exception. |
| 13 | **Abuse / cost DoS** | One user burns the token budget or fork-bombs sandboxes | LiteLLM per-user budgets and rate limits, Temporal concurrency limits, sandbox TTL + idle reclaim, per-request token caps. |
| 14 | **Non-repudiation** | Can't tell who built what | **Audit log** of every prompt, tool call, dependency added, version and publish to OpenSearch, forwarded to the SOC. |
| 15 | **Model provider change or compromise** | A provider silently changes model behaviour, or a model is steered to emit malicious code | Pinned model versions; every change through the eval suite (including safety cases) and a 5% canary. Generated code is untrusted anyway: sandbox, gates and signed clean builds still apply. |
| 16 | **Self-run platform components** | Unpatched Postgres, Ceph, OpenBao, Keycloak, LiteLLM | GitOps (Argo CD) + Renovate for version bumps, Trivy image scans in Harbor, monthly patch window, CIS benchmarks via Gatekeeper policies. |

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

From [`cost-model/cost_model.py`](../cost-model/cost_model.py): ~16k turns/day (4M a year), the token profile per rung above, an assumed $2 / $10 per 1M input / output tokens for the coder and $0.10 / $0.50 for the router, cached input at 5% of the input price. Replace with contract prices.

| | Year 1 (1×) | 10× scale |
|---|---|---|
| Template-first | **~$0.17M/yr** (~$0.04 per turn) | ~$1.7M/yr |
| No templates | ~$0.43M/yr | ~$4.3M/yr |
| Template-first, no prompt caching | ~$0.26M/yr | ~$2.6M/yr |
| Self-hosting open-weight models (road not taken, [ADR-0012](adr/0012-self-hosted-open-weight-llm.md)) | ~$0.95M/yr GPU floor + an ML-infra team | ~$3.0M/yr |

What the numbers say:
- **~$6.90 per daily-active builder per month** with templates and caching: cheap enough to offer firm-wide, with LiteLLM budgets stopping outliers.
- **Templates are the biggest lever:** 2.6× cheaper at any scale, ~$2.6M/yr saved at 10×.
- **Edits are 90% of turns and ~80% of spend**, so diff edits and context cards matter more than the new-app path.
- Every number is a parameter in the script. Change an assumption and rerun.

### Telemetry to prove it (for the EY demo)

- Per request (LiteLLM → Langfuse): provider, model, prompt tokens, cached tokens, output tokens, cost, rung, template, latency, outcome.
- Per provider (LiteLLM metrics in Prometheus): latency, error and rate-limit rates, failovers, spend against budget.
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

### Telemetry

- **Tracing:** OpenTelemetry across BFF → Temporal → worker → LiteLLM → provider → sandbox → PostgREST, into **Jaeger**; one trace per AI turn, linked to the Temporal workflow ID.
- **Metrics:** **Prometheus** (LiteLLM, Temporal, CloudNativePG, Ceph, Envoy and Cilium all export natively), dashboards and alerts in **Grafana**.
- **Logs:** **OpenSearch**.
- **LLM:** **Langfuse** for per-request prompts, tokens, latency and outcome, with retention limits.
- **Security:** audit events (prompts, tool calls, dependencies added, publishes, approvals) to **OpenSearch Security Analytics**, forwarded to the firm's SOC.

---

## 13. Rollout, team and phasing

### Phases (gated on exit criteria, not dates)

```mermaid
flowchart LR
    S0["Spike ~4 wks<br/>sandbox egress, RLS pen test,<br/>model bake-off + provider failover"] --> P1
    P1["Pilot ~3 mo<br/>1 BU, ~200 builders<br/>5 templates, T0-T1"] -->|"exit: ≥85% success,<br/>cost/app within model,<br/>zero gate escapes"| P2["Expand ~3 mo<br/>3-4 BUs, T2<br/>owner lifecycle, 10 templates"]
    P2 -->|"exit: ≥90% success,<br/>SLOs met 4 weeks,<br/>lifecycle exercised"| P3["Firm-wide<br/>one stamp, T3 with<br/>security sign-off,<br/>template harvesting"]
    P3 -.-> P4["Later: EU/APAC stamps,<br/>connectors, functions,<br/>multiplayer"]
```

The spike answers the four biggest risks before any user sees Keystone: Kata + Cilium egress lockdown, PostgREST + RLS under a pen test, **the model bake-off on the eval suite** across Foundry, Bedrock and OpenRouter, and **provider quota and failover in our region** (LiteLLM Foundry ↔ Bedrock under load).

### Team (~10 + CoE)

| Role | Count | Owns |
|---|---|---|
| Platform / backend | 2 | BFF, Temporal workflows, spec compiler, tools |
| Sandbox / Kubernetes | 2 | agent-sandbox, Kata, Cilium, Envoy, stamps, GitOps |
| **Data platform / SRE** | 2 | CloudNativePG, Ceph, OpenBao, Keycloak, backups, DR, patching |
| AI / eval | 1 | Prompts, LiteLLM routing and providers, promptfoo suite, Langfuse |
| Security engineer | 1 | Threat model, gates, registry, OPA policies, pen tests |
| Product designer | 1 | Builder UX for non-technical users |
| CoE template curators | 2 (from the business) | Template catalog, failure-queue triage |

Running the open-source platform adds about two engineers (data platform/SRE) compared with a managed-services design. Consuming the LLM as an API keeps an ML-infrastructure team off the plan ([ADR-0015](adr/0015-managed-llm-apis.md)).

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

---

## 15. Out of scope (v1)

- Multiplayer editing (realtime service later, as Lovable did).
- Two-way git sync (one-way eject only).
- Chargeback billing (usage is already metered per BU in LiteLLM, so this is a reporting job later).
- Custom server-side functions and enterprise data connectors (roadmap after the data service is proven).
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
