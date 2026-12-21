# Keystone: System Design

> Take-home design for EY (principal engineer). **Keystone** is an internal-only, enterprise AI app builder in the style of Lovable: employees describe an internal tool in chat and get a working, governed, hosted app.
> Not public. Runs inside the firm's own cloud tenant.
> Date: 2026-12-21 · Cloud: **Azure**, with the AWS equivalent in brackets as `(AWS: …)` wherever a cloud service is named.

---

## 0. Summary

### The one idea

**The platform guarantees what the LLM can't be trusted to get right.** Login is enforced at the ingress, data access through row-level security in the data service, schema changes come from a spec diff, secrets come from the vault, and dependencies from an allowlisted registry. The LLM only writes UI and app logic inside those rails, so a wrong output stays a quality problem and never becomes a security incident.

### Design principles

1. **Model is untrusted, and so is the builder's judgment about code.** Builders are non-technical, so every safety property is enforced by the platform, never by review of generated code.
2. **Cheapest token is the one never generated.** Templates and deterministic generators first; LLM writes the delta.
3. **Templates do triple duty:** lower cost, higher quality (tested base), and resilience (rungs 1-2 work during an LLM outage).
4. **Managed over self-run where we have no edge.** We run the product logic, not a sandbox fleet.
5. **Measured gates, not dates.** Rollout phases, model changes and template changes all pass numeric exit criteria.

### Scale assumptions (design point)

| Metric | Year-1 design point | Headroom |
|---|---|---|
| Builders (staff who create apps) | ~20k (5% of ~400k staff) | 10× |
| Daily active builders | ~2k | 10× |
| Concurrent generation sessions (peak) | ~200 | 10× |
| Published apps | ~5k | 10× |
| AI turns per day | ~16k (2k builders × ~8 turns) | 10× |

About 1% of Lovable's sandbox scale (20k concurrent). We don't need Modal-scale infrastructure: a modest warm pool covers peak.

### Key decisions and alternatives rejected

| Area | Decision | Rejected | Why |
|---|---|---|---|
| Hosting | Self-hosted in the firm's Azure tenant | Managed SaaS (E2B, Supabase, Vercel) | Client data and code can't leave the tenant |
| LLM | Claude via **Microsoft Foundry** (AWS: Amazon Bedrock), zero data retention | Public Anthropic API; cross-cloud fallback | Data residency, enterprise contract, private networking |
| Sandbox | **ACA dynamic sessions**, Hyper-V isolated (AWS: Fargate / Firecracker microVMs) | Self-run Kata pool on AKS (kept as fallback) | Lovable cut orchestration ~15k → 700 LOC going managed |
| App data | Shared **data service**: schema per app, generic entity API, RLS | DB per app; shared tables keyed by `app_id` | 5k DBs is ops pain; shared tables put isolation on one `WHERE` clause |
| Schema change | Platform diffs the spec and generates migrations | LLM writes SQL | Destructive changes on live data need determinism and a confirm |
| Publish host | One shared host: Blob + private ingress with Entra login (AWS: S3 + internal ALB with OIDC) | One Static Web App per app | 5k resources, quota limits, login would be per-app |
| Versions | Git repo per app, one commit per AI turn | JSON snapshots in Postgres | Template upgrades become merges; eject = clone; tamper-evident audit |
| Eject | One-way into the normal SDLC | Two-way sync (Lovable ↔ GitHub) | Off-platform edits break every platform guarantee |
| Agent runtime | Queue + workers with checkpoints | Agent loop inside Next.js route handlers | A 90s generation must survive pod restarts and laptop Wi-Fi drops |
| Residency | One self-contained **deployment stamp** per geography | Global multi-region | Apps and data never cross a stamp; add EU/APAC stamps as rollout grows |

### Azure ↔ AWS glossary

| Role | Azure (chosen) | AWS equivalent |
|---|---|---|
| Kubernetes | AKS | EKS |
| LLM endpoint (Claude) | Microsoft Foundry | Amazon Bedrock |
| LLM reserved capacity | Foundry provisioned throughput | Bedrock Provisioned Throughput |
| Batch LLM jobs | Foundry batch | Bedrock batch inference |
| Sandboxes | Azure Container Apps (ACA) dynamic sessions | Fargate tasks / Firecracker microVMs (no 1:1 managed equivalent) |
| Fallback sandbox | Kata Containers on AKS node pool | Kata / Firecracker on EKS |
| Identity / SSO | Microsoft Entra ID | IAM Identity Center (or Entra federated into AWS) |
| Workload identity | Managed identity / workload identity | IAM roles for service accounts (IRSA) |
| Relational DB | Azure Database for PostgreSQL Flexible Server | Amazon RDS / Aurora PostgreSQL |
| Object storage | Blob Storage | S3 |
| Private ingress | Application Gateway (internal) + Front Door Premium w/ Private Link | Internal ALB (+ CloudFront w/ VPC origins) |
| Queue | Service Bus | SQS |
| Cache / pub-sub | Azure Cache for Redis | ElastiCache for Redis |
| Secrets | Key Vault | Secrets Manager |
| Egress control | Azure Firewall + NSGs | AWS Network Firewall + security groups |
| Private networking | VNet + Private Link | VPC + PrivateLink |
| Container registry | Azure Container Registry | ECR |
| Package registry | Azure Artifacts / Artifactory | CodeArtifact / Artifactory |
| Git hosting | Azure DevOps Repos (or self-hosted Gitea) | GitLab / Gitea on EKS (CodeCommit is closed to new customers) |
| Monitoring / tracing | Azure Monitor + Application Insights | CloudWatch + X-Ray |
| SIEM | Microsoft Sentinel | Security Hub + OpenSearch SIEM |
| Container threat detection | Defender for Containers | GuardDuty + Inspector |
| Policy guardrails | Azure Policy | AWS Config + SCPs |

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
- Templates cover the ~10 recurring internal app types, which is what makes the cost model work (§10).

### Scope

In: **prompt → generated React app → live preview → iterate in chat → versions → governed publish → app lifecycle.**
Later (one line each in the deck): multiplayer editing, two-way GitHub sync, chargeback billing, custom server-side functions, enterprise data connectors (SharePoint, Snowflake, read-only).

### Core user journey

```mermaid
flowchart LR
    A["Create project<br/>pick data classification"] --> B["Describe app in chat"]
    B --> C["Template match + generate<br/>preview in seconds"]
    C --> D["Iterate in chat<br/>or visual edit"]
    D --> C
    D --> E{"Publish tier<br/>T0-T3"}
    E --> F["Gates + approvals"]
    F --> G["Live on *.apps.keystone.corp<br/>behind Entra login"]
    G --> H["Lifecycle: owner, upgrades,<br/>archive, eject"]
```

---

## 5. Architecture (Azure)

### Stack

| Layer | Choice | AWS equivalent | Why |
|---|---|---|---|
| Builder UI + BFF | Next.js (App Router) + Tailwind + shadcn/ui on AKS | Same, on EKS | Thin layer: UI, auth, SSE relay. Same stack we generate |
| Orchestrator | Worker service on AKS consuming **Service Bus** jobs | Workers on EKS consuming SQS | Durable, resumable agent runs (see lifecycle below) |
| Streaming | Redis pub/sub → BFF → browser **SSE** with resumable event IDs | ElastiCache | Reconnect replays missed events |
| LLM | Claude via **Microsoft Foundry**: Sonnet 5.5 (code), Haiku 5.5 (classify, select, grade), Opus 5.5 (escalation only) | Amazon Bedrock | Private endpoint, zero retention, in-region |
| Sandbox | **ACA dynamic sessions** (custom container, Hyper-V isolation), fallback Kata on AKS | Fargate / Firecracker; Kata on EKS | Managed warm pool + idle timeout |
| Template image | Vite + React + TS + Tailwind + `@corp/ui`, `node_modules` pre-installed, in ACR | ECR | Cold start in seconds |
| Platform DB | PostgreSQL Flexible Server: users, projects, messages, jobs, checkpoints, version metadata | RDS / Aurora PostgreSQL | |
| App data | **Keystone data service** (§8) on a separate Postgres Flexible fleet | RDS / Aurora fleet | Isolated from platform DB |
| Versions | **Git repo per app** in Azure DevOps Repos / Gitea | GitLab / Gitea | One commit per AI turn |
| Publish host | Blob Storage + private ingress with Entra login + CSP | S3 + internal ALB (OIDC auth) | One host for all apps |
| Identity | Entra ID (SSO + MFA), RBAC per workspace/project | IAM Identity Center | |
| Secrets | Key Vault, injected at runtime into published apps only | Secrets Manager | Never in sandbox or prompts |
| Packages | Internal registry (Azure Artifacts / Artifactory) with allowlist | CodeArtifact / Artifactory | §9 supply chain |

### Container view

```mermaid
flowchart LR
    subgraph Client["Browser - employee on corp network"]
        UI["Chat · preview iframe · code · history"]
    end

    subgraph Stamp["Deployment stamp - one per geography"]
        subgraph AKS["AKS (AWS: EKS) - platform VNet"]
            BFF["Next.js BFF<br/>Entra auth, SSE relay"]
            WRK["Orchestrator workers<br/>agent loop, checkpoints"]
            PUB["Publish service<br/>gates, sign, deploy"]
            DATA["Data service<br/>entity API + migrations"]
            PROXY["Preview proxy<br/>*.keystone-preview.net"]
        end

        SB[["Service Bus (AWS: SQS)<br/>generation jobs"]]
        RDS[("Redis (AWS: ElastiCache)<br/>progress pub/sub")]
        PG[("Platform Postgres (AWS: RDS)")]
        APPDB[("App data Postgres fleet<br/>schema per app")]
        GIT[("Git repos<br/>one per app")]
        BLOB[("Blob (AWS: S3)<br/>apps/{id}/{version}/")]
        KV[("Key Vault (AWS: Secrets Manager)")]

        subgraph SBX["ACA dynamic sessions (AWS: Fargate/Firecracker) - isolated VNet"]
            S1["Sandbox per project<br/>files + Vite dev server"]
        end

        ING["Private ingress<br/>Entra login + CSP<br/>*.apps.keystone.corp"]
        REG[("Internal npm registry<br/>allowlist")]
    end

    FOUNDRY["Microsoft Foundry - Claude<br/>(AWS: Bedrock)<br/>private endpoint, ZDR"]

    UI -->|"HTTPS + SSE"| BFF
    BFF --> SB --> WRK
    WRK --> RDS --> BFF
    WRK --> FOUNDRY
    WRK -->|"files only"| S1
    WRK --> PG
    WRK --> GIT
    S1 -->|"egress: registry only"| REG
    UI -->|"signed short-lived token"| PROXY --> S1
    BFF --> PUB
    PUB --> GIT
    PUB --> BLOB
    PUB --> DATA
    UI --> ING --> BLOB
    ING --> DATA --> APPDB
    KV --> ING
```

### Request lifecycle: one prompt → updated preview (durable)

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant B as BFF (Next.js)
    participant Q as Service Bus (AWS: SQS)
    participant W as Worker
    participant R as Redis (AWS: ElastiCache)
    participant L as Foundry Claude (AWS: Bedrock)
    participant S as Sandbox (ACA session)
    participant P as Postgres + Git

    U->>B: POST /chat "add a renewal reminder"
    B->>B: Entra auth, quota + concurrency check
    B->>Q: enqueue job {project, message}
    B-->>U: 202 + jobId, open SSE (Last-Event-ID)
    Q->>W: deliver job (per-user concurrency enforced here)
    W->>S: acquire session (warm pool) or resume
    W->>L: Haiku: classify + select files
    loop agent loop
        W->>L: Sonnet stream (cached prefix)
        L-->>W: tool call (edit_file / add_dependency / run_check)
        W->>W: validate args (path in /workspace, size, allowlist)
        W->>S: apply
        W->>P: checkpoint (messages, applied ops, session id)
        W->>R: publish progress event
        R-->>B: event
        B-->>U: SSE event (preview HMR-updates)
    end
    W->>S: tsc + lint + build check
    W->>P: git commit (prompt as message) + version row
    W->>R: done
```

**Failure handling:** a crashed worker's job lock expires, Service Bus redelivers, and the new worker resumes from the last checkpoint (applied ops are idempotent, keyed by op ID). A user who reconnects sends `Last-Event-ID` and gets missed events from Redis Streams.

### Platform data model

```mermaid
erDiagram
    USER ||--o{ PROJECT : owns
    PROJECT ||--o{ MESSAGE : has
    PROJECT ||--o{ VERSION : has
    PROJECT ||--o{ JOB : runs
    JOB ||--o{ CHECKPOINT : writes
    MESSAGE ||--o| VERSION : produces
    PROJECT ||--o{ DEPLOYMENT : publishes
    PROJECT }o--|| TEMPLATE : "built from"

    USER { uuid id string entra_oid string email }
    PROJECT { uuid id uuid owner_id uuid backup_owner_id string classification string tier string template_ref string git_repo string state }
    MESSAGE { uuid id uuid project_id string role text content jsonb tool_calls }
    VERSION { uuid id uuid project_id int number string commit_sha uuid message_id }
    JOB { uuid id uuid project_id string status int attempt }
    CHECKPOINT { uuid id uuid job_id int seq jsonb state }
    DEPLOYMENT { uuid id uuid project_id uuid version_id string env string signature timestamp created_at }
    TEMPLATE { string id string version string registry_ref }
```

### Deployment stamps (residency)

One stamp = BFF + workers + data service + sandbox pool + Postgres + Blob + LLM endpoint pinned to the stamp's region (with a same-geo failover region for the LLM, §6). Apps and data never cross stamps. v1 ships one stamp; EU/APAC stamps follow the rollout. A thin global directory maps users to their home stamp.

```mermaid
flowchart TB
    DIR["Global directory<br/>user → home stamp"]
    DIR --> US["Stamp: Americas<br/>v1"]
    DIR -.-> EU["Stamp: EU<br/>later"]
    DIR -.-> AP["Stamp: APAC<br/>later"]
```

---

## 6. Agent and LLM pipeline

### Model routing

| Job | Model | Why |
|---|---|---|
| Classify prompt, extract spec, pick template, select files, write titles, grade evals | Haiku 5.5 | ~20× cheaper than Sonnet; structured output |
| Write and edit code | Sonnet 5.5 | Main coding model; one warm cache namespace |
| Escalation after 2 failed fixes | Opus 5.5 | Rare; only on the failure path |

Edit protocol (Claude tool use): `write_file`, `edit_file` (search/replace), `delete_file`, `add_dependency` (allowlist-checked), `update_entity_spec` (data model changes go through the spec, never SQL), `run_check`. Every tool argument is validated server-side.

### Agent loop

```mermaid
flowchart TD
    A[User prompt] --> B["Haiku: classify + extract spec"]
    B --> C{"Generation rung<br/>(§10)"}
    C --> D["Acquire / resume sandbox"]
    D --> E["Build prompt<br/>cached layers + selected files"]
    E --> F[Sonnet stream]
    F --> G{Tool call?}
    G -- "write / edit / delete / add_dependency" --> H["Validate + apply + checkpoint"]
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
    R --> O{"One Opus 5.5 escalation<br/>with full error context"}
    O -- fixed --> OK["Commit, continue"]
    O -- "still failing" --> M["Plain-language message:<br/>what failed, what still works,<br/>suggested rephrase"]
    M --> Q["Failure queue<br/>prompt + template + errors"]
    Q --> CoE["CoE weekly triage"]
    CoE --> KF["Knowledge-file entry<br/>or template fix"]
```

This is the in-house version of Lovable's internal "Stack Overflow" of problems and fixes, which cut its stuck-user rate by ~5%.

### LLM resilience (outage, quota)

- **Capacity:** Foundry provisioned throughput for base load (AWS: Bedrock Provisioned Throughput) + pay-as-you-go for bursts.
- **Failover:** second Azure region in the **same geography**. No cross-cloud fallback, which would break residency.
- **Degrade by rung during an outage:** rung 1 (instantiate), generators, visual edits, restore and publish need no Sonnet and keep working. Free-form chat edits queue with an honest ETA.

```mermaid
flowchart LR
    REQ[Request] --> P{"Primary region<br/>healthy + in quota?"}
    P -- yes --> PR["Primary Foundry endpoint"]
    P -- no --> S{"Secondary region<br/>same geo?"}
    S -- yes --> SR["Secondary Foundry endpoint"]
    S -- no --> D{"Needs Sonnet?"}
    D -- "no: rung 1-2, visual edit,<br/>restore, publish" --> RUN["Runs normally"]
    D -- yes --> QUEUE["Queue + tell user ETA"]
```

### Quality: eval suite before every change

- ~200 sanitized real prompts across the template catalog plus from-scratch cases.
- Run in CI on every change to a prompt, knowledge file, template, tool schema or model version.
- Scores: build passes, gates pass, spec match (Haiku rubric grader), tokens per app, latency.
- **Merge blocked on regression.** New model versions are canaried on 5% of traffic, comparing success rate and cost per completed app before full rollout.
- The failure queue feeds new eval cases, so every real failure becomes a regression test.

---

## 7. Sandbox and preview

### Runtime choice

**ACA dynamic sessions, custom container** (AWS: Fargate tasks on Firecracker microVMs; no 1:1 managed equivalent). Each session is Hyper-V isolated, drawn from a pre-warmed pool and reclaimed after an idle timeout. It sits behind the thin sandbox interface:

```ts
interface Sandbox {
  boot(templateRef: string): Promise<SessionId>
  writeFile(id: SessionId, path: string, content: string): Promise<void>
  exec(id: SessionId, cmd: AllowedCommand): Promise<ExecResult>   // allowlisted commands only
  previewUrl(id: SessionId, user: UserId): Promise<SignedUrl>
  snapshot(id: SessionId): Promise<SnapshotRef>                  // git commit is the durable snapshot
}
```

**Fallback:** Kata Containers on a dedicated AKS node pool (AWS: Kata/Firecracker on EKS), same interface. We switch if the spike below fails.

**Open risk to spike first:** confirm custom-container sessions can be locked to *egress to the internal registry only* (§9 vector #5). If not, use the Kata fallback, where Azure Firewall + NetworkPolicy give full egress control.

### Sizing

~200 concurrent at peak + warm pool of ~50 (25%). Sessions idle out after 15 min; state is never lost because every turn is a git commit, so resume = new session + checkout. Default limits: 2 vCPU, 4 GB RAM, 10 GB disk, 30 min max per exec.

### Preview path

```mermaid
sequenceDiagram
    autonumber
    participant UI as Builder UI (keystone.corp)
    participant BFF as BFF
    participant PX as Preview proxy (*.keystone-preview.net)
    participant S as Sandbox session

    UI->>BFF: request preview URL
    BFF->>BFF: check Entra session + project RBAC
    BFF-->>UI: https://p-{project}.keystone-preview.net/?t=signed-60s-token
    UI->>PX: iframe load (sandbox attr)
    PX->>PX: verify token → set preview-only cookie
    PX->>S: forward via session pool endpoint (proxy holds the managed identity)
    S-->>PX: Vite dev server response + HMR websocket
    PX-->>UI: preview
```

The preview lives on a **separate registrable domain**, so preview JavaScript can never read platform or SSO cookies (§9 vector #9). The browser never holds a credential to the sandbox pool; only the proxy does.

---

## 8. App data service

Internal tools almost always need stored data and login. Generated apps get both from the platform, not from generated code.

### Tenancy and API

- **Schema per app** in shared PostgreSQL Flexible Server clusters (AWS: RDS / Aurora PostgreSQL), packed ~500 schemas per cluster, separate from the platform DB.
- **Generic entity API** driven by the same JSON entity spec the rung-2 generator emits: `GET/POST/PATCH/DELETE /apps/{appId}/entities/{entity}` with filter, sort, page.
- Generated code only ever calls **`@corp/data-client`**. It sends the user's Entra token. **No database credentials exist anywhere in generated code.**
- The data service validates the token, sets the user's claims on the connection, and Postgres **RLS** policies (generated from the spec, e.g. `owner = current_user_oid()`, or role-based) decide what rows they see.
- **Authorization is validated, not trusted.** The spec's `appId` is ignored and pinned to the session's project. `ownerField` must point at a `user` field of the same entity; every rule role must be declared in the spec. Owner fields are server-controlled (set to the caller on create), and RLS policies carry `WITH CHECK` so a written row must still satisfy the rule. Sort and filter fields map to identifiers from the spec, never from raw input.
- **Widening access is destructive.** Classification downgrades and access-rule changes that widen who can read or write need the user's confirmation and, at T2+, re-approval, like a column drop.
- Ceiling: no custom server-side logic in v1. A later "functions" tier adds it.

```mermaid
sequenceDiagram
    autonumber
    participant App as Published app (browser)
    participant ING as Ingress (Entra login)
    participant DS as Data service
    participant PG as App Postgres (schema app_x_prod)

    App->>ING: GET /apps/x/entities/Contract?renewal_lt=2027-01-31
    ING->>ING: Entra session valid? attach user token
    ING->>DS: forward + token
    DS->>DS: validate token, check app RBAC, validate query against spec
    DS->>PG: SET LOCAL keystone.user_oid, keystone.roles, then parameterized SELECT
    PG->>PG: RLS policy filters rows
    PG-->>DS: rows
    DS-->>App: JSON (fields filtered by classification tags)
```

### Preview data vs live data

Each app has two schemas: **`app_x_dev`** (preview, filled with model-generated sample data) and **`app_x_prod`** (published). Preview can never touch live data. Copy-on-write branches of prod for testing are on the roadmap only, because Azure Postgres has no native branching.

### Schema changes on live data

The LLM never writes SQL. It edits the entity spec (`update_entity_spec`). The platform diffs old vs new spec and generates the migration. Fields carry **stable IDs**, so a rename is detected as a rename, not a drop + add.

```mermaid
flowchart TD
    A["LLM: update_entity_spec"] --> B["Diff spec v(n) vs v(n+1)<br/>by stable field IDs"]
    B --> C{"Change type"}
    C -- "additive: new field / entity" --> D["Apply to dev now;<br/>to prod on publish, automatic"]
    C -- "destructive: drop / rename /<br/>type change" --> E["Plain-English impact:<br/>'Deletes Owner for 1,240 records'"]
    E --> F{"User confirms?"}
    F -- no --> G[Revert spec change]
    F -- yes --> H["Automatic backup"]
    H --> I["Apply on publish;<br/>dropped data soft-kept 30 days"]
```

### Operations

- Point-in-time restore on every cluster; per-app logical export for archive and eject.
- Per-app quotas (rows, storage, requests/min) to stop one app starving a cluster.
- Fields tagged by classification (PII, Confidential) in the spec; the tag drives tier checks (§11), response filtering and audit.
- The data API is on the critical path of **every** published app, so it carries the 99.9% SLO (§12): it is the most operationally important service, more than the builder.

---

## 9. Security: containing the attack vectors

Rule: **treat everything the LLM writes as untrusted code from an unknown author.** The user is trusted, but the model is not. The model can be steered by prompt injection, it can make up package names, and it copies insecure patterns. Every control below assumes generated code is hostile.

### Trust boundaries

```mermaid
flowchart LR
    subgraph Corp[Corporate network - trusted]
        USER[Employee<br/>SSO + MFA]
        PLAT[Builder platform<br/>API + orchestrator]
        VAULT[(Key Vault<br/>AWS: Secrets Manager)]
        AUDIT[(Audit log / Sentinel<br/>AWS: Security Hub)]
    end

    subgraph AIB[LLM boundary]
        LLM["Claude via Microsoft Foundry<br/>(AWS: Bedrock), zero retention"]
    end

    subgraph UNTRUSTED[Untrusted zone - generated code runs here]
        SBX[Sandbox: ACA session, Hyper-V<br/>AWS: Firecracker microVM]
    end

    subgraph SUPPLY[Controlled supply chain]
        REG[Internal registry<br/>Azure Artifacts / Artifactory<br/>AWS: CodeArtifact]
        UI_LIB["@corp/ui design system"]
    end

    subgraph SHIP[Publish zone]
        BUILDER[Clean ephemeral builder]
        HOST[Internal hosting<br/>behind SSO]
    end

    USER -->|prompt| PLAT
    PLAT -->|"prompt, no secrets"| LLM
    LLM -->|"tool calls only"| PLAT
    PLAT -->|"files only"| SBX
    SBX -->|"egress: registry ONLY"| REG
    UI_LIB --> REG
    SBX -. "blocked: internet, metadata IP,<br/>corp network, other sandboxes" .-x X((deny))
    PLAT -->|"source + lockfile, not sandbox image"| BUILDER
    BUILDER --> REG
    BUILDER -->|"signed artifact after gates"| HOST
    VAULT -->|"runtime injection only"| HOST
    PLAT --> AUDIT
```

### Attack vectors and controls

| # | Vector | What can go wrong | Controls |
|---|---|---|---|
| 1 | **Supply chain: malicious package** | Typosquat or compromised npm package runs code at install or runtime | Sandbox and builder reach **only the internal registry**; public npm is proxied through it. **Allowlist** of vetted packages (curated, not the whole mirror). `npm ci --ignore-scripts` (no postinstall). Lockfile with integrity hashes is required. **Quarantine new versions** (e.g. 14-day minimum age before the mirror serves them). SCA scan (OSV / Snyk / Xray) on every mirror ingest. |
| 2 | **Slopsquatting** (LLM invents a package name an attacker then registers) | `npm install react-auth-helperz` pulls malware | Agent can't run raw `npm install`; it gets an `add_dependency` tool that **checks the allowlist** and refuses anything else. Knowledge files tell the model which packages exist. Prefer `@corp/ui` + a fixed template so the model rarely needs a new dependency. |
| 3 | **CDN / remote script injection** | Generated code adds `<script src="https://unpkg.com/...">` and bypasses the registry | Lint rule rejects external URLs in imports and `<script>`. Published apps get a strict **CSP** (`script-src 'self'`). Builder bundles everything, with no runtime fetches from public CDNs. |
| 4 | **Sandbox escape** | Generated code breaks out of the container to the host | **Hyper-V-isolated ACA sessions** (AWS: Firecracker microVMs), not plain Docker. Non-root user, read-only rootfs except `/workspace`, seccomp, no privileged mode, CPU/RAM/disk/time limits. One sandbox per project, never shared. |
| 5 | **Network exfiltration / SSRF** | Code calls internal services, cloud metadata (`169.254.169.254`), or posts data out | **Default-deny egress.** Only the internal registry is allowed. Metadata IP and RFC1918 ranges blocked. Sandboxes run in an isolated VNet (AWS: VPC) behind Azure Firewall (AWS: Network Firewall) with no route to corp. |
| 6 | **Prompt injection** | Malicious text in a prompt, pasted doc, file, or package README makes the agent do harmful things | The agent's tools only touch the project's sandbox; there is no tool that reaches other projects, the platform DB, or the internet. **No secrets in the LLM context**, so there is nothing to leak. Tool args are validated server-side (path stays inside `/workspace`, size limits). Human approves publish. |
| 7 | **Secrets leakage** | Keys hardcoded in generated code or committed in versions | Secrets never enter the sandbox or prompts. Apps reference `env.X`, and the **vault injects values at runtime** into published apps only. **Secret scanning** (gitleaks) on every version, and the publish is blocked on a hit. |
| 8 | **Vulnerable generated code** (XSS, SQLi, broken auth, IDOR) | The app works but is exploitable | Publish gate: **SAST (Semgrep)** + dependency scan + secret scan. Data access goes through the **Keystone data service** (§8) with row-level security, not raw DB creds. Security knowledge files are in every prompt. |
| 9 | **Preview hijack / cookie theft** | Preview JS reads platform session cookies, or the preview URL is shared outside | Preview on a **separate registrable domain** (e.g. `*.keystone-preview.net`), never a subdomain of the platform or SSO domain. `iframe sandbox` attribute. Preview gated by **short-lived signed tokens** tied to the user's SSO session. |
| 10 | **Tampered build / poisoned artifact** | Dev sandbox was compromised and its output gets shipped | **Never ship from the dev sandbox.** Publish rebuilds from source + lockfile in a **clean ephemeral builder**, then signs (cosign) and records provenance (SLSA/SBOM). Host only runs signed artifacts. |
| 11 | **Data governance / LLM provider** | Confidential code or prompts retained or used for training | Claude via Microsoft Foundry (AWS: Bedrock) in an approved region, zero data retention, no public API keys. Optional DLP filter on prompts (PII, client names). |
| 12 | **Access control** | Wrong people see or edit projects, or published apps are reachable from the internet | SSO (Entra ID) + MFA, RBAC per workspace/project. Published apps are **internal-only behind SSO by default**; any external exposure needs explicit approval. |
| 13 | **Abuse / cost DoS** | One user burns GPU and LLM budget, or fork-bombs sandboxes | Per-user quotas, concurrent-job limits, sandbox TTL + idle hibernate, token budget per request. |
| 14 | **Non-repudiation** | Can't tell who built what | **Audit log** of every prompt, tool call, dependency added, version and publish, sent to the SIEM. |

### Supply chain pipeline (the internal-registry approach)

```mermaid
flowchart TD
    NPM[Public npm] -->|"proxy, pull only"| INGEST[Mirror ingest]
    INGEST --> AGE{"Version older<br/>than 14 days?"}
    AGE -- no --> HOLD[Quarantine]
    AGE -- yes --> SCAN{"SCA + malware scan<br/>OSV / Snyk / Xray"}
    SCAN -- fail --> BLOCK[Blocked + alert]
    SCAN -- pass --> ALLOW{"On curated<br/>allowlist?"}
    ALLOW -- no --> REQ[Request review by<br/>platform security team]
    ALLOW -- yes --> REG[(Internal registry)]
    CORP["@corp/ui, @corp/data-client<br/>internal packages, signed"] --> REG

    REG --> TEMPLATE[Pre-baked template image<br/>node_modules pre-installed]
    TEMPLATE --> SBX[Dev sandbox]
    SBX -->|"add_dependency tool<br/>allowlist check"| REG
    REG --> BUILD[Clean builder<br/>npm ci --ignore-scripts]
    BUILD --> GATE{"SAST + secret scan<br/>+ SBOM + lint"}
    GATE -- fail --> FIX[Back to agent self-fix]
    GATE -- pass --> SIGN[Sign artifact - cosign]
    SIGN --> HOST[Internal hosting behind SSO]
```

### Why the internal registry is the right base, and what it doesn't cover alone

- **It covers:** typosquats, slopsquatting, compromised new releases (via quarantine), install-script malware, and outages or deletions upstream on npm.
- **It doesn't cover by itself:** a package that is already allowlisted and later turns malicious (needs continuous re-scan + quarantine), code loaded at runtime from CDNs (needs CSP + lint), or a vulnerability in *our own* generated code (needs SAST). That's why it's paired with network deny and build gates.
- **Bonus:** an internal **`@corp/ui`** design system + **`@corp/data-client`** (auth-aware, RLS-enforced data access, §8) shrink the attack surface *and* improve output quality. The model reaches for vetted building blocks instead of assembling unknown packages.

## 10. Token cost: template-first generation

**Principle: the cheapest token is the one never generated.** Output tokens cost **5× input** (Sonnet 5.5: $2 in / $10 out per 1M). Writing a 20k-token app from scratch is mostly paying the model to retype boilerplate that already exists. Most of what an internal user asks for falls into ~10 recurring app types, so we keep **tested templates** for each type, and the LLM only writes the **delta**.

### Generation ladder: stop at the cheapest rung that works

```mermaid
flowchart TD
    P[User prompt] --> CLS["Haiku 5.5: classify + extract spec<br/>(structured output, ~2k tokens in)"]
    CLS --> M{"Template match?<br/>(embedding + tags)"}

    M -- "exact + params only" --> R1["Rung 1: Instantiate template<br/>fill placeholders<br/>≈ 0 code tokens"]
    M -- "match + new entities/pages" --> R2["Rung 2: Template + deterministic generators<br/>LLM emits small JSON spec,<br/>code generated from it<br/>≈ 1k output tokens"]
    M -- "match, custom logic" --> R3["Rung 3: Template + LLM diff<br/>Sonnet 5.5 edit_file on a few files,<br/>template context card cached<br/>≈ 3-5k output tokens"]
    M -- "no match" --> R4["Rung 4: From scratch on base template<br/>full agent loop<br/>≈ 20-40k output tokens"]

    R1 --> V[Build + tsc + lint]
    R2 --> V
    R3 --> V
    R4 --> V
    V -- errors --> FIX{"Deterministic fix?<br/>eslint --fix, auto-import"}
    FIX -- yes --> V
    FIX -- no --> LLMFIX["LLM fix pass<br/>(errors + touched files only, max 2)"] --> V
    V -- clean --> DONE[Preview ready]
    R4 -. "popular? harvest" .-> T2T[Convert to template]
```

### Template library: what a template is

A template is more than a code folder. It is a **versioned package in the internal registry** (`@corp/tpl-crud-admin@2.3.0`) with four parts:

| Part | Purpose | Token impact |
|---|---|---|
| **Code** | Working, tested app built on `@corp/ui` | Never re-generated by the LLM |
| **`template.json` manifest** | ID, tags, description, parameters, entity slots, extension points | Drives matching and placeholder filling without the LLM |
| **AI context card** (`AI_CONTEXT.md`, ~1-2k tokens) | Short map: architecture, key files, where to add a page/entity/API, conventions | The LLM reads the card, not 50 files. Cached and **shared by every user** of the template |
| **Generators** | Code generators (e.g. `entity`, `page`, `form`, `chart`) that turn a JSON spec into files | Code with no LLM output tokens |

Starter catalog for an internal platform:

| Template | Typical asks |
|---|---|
| CRUD admin / registry | "Track our vendor contracts", "asset register" |
| Approval workflow | "Leave / expense / access request with manager approval" |
| Data dashboard | "KPIs from this table with filters and charts" |
| Form + submissions | Surveys, intake forms, feedback |
| Kanban / tracker | Task, pipeline, engagement tracking |
| Document / knowledge portal | Policies, FAQs, searchable docs |
| AI assistant over data | Chat over internal docs (calls the platform's LLM gateway) |
| Microsite / landing | Event pages, team pages |

Example manifest:

```json
{
  "id": "crud-admin",
  "version": "2.3.0",
  "tags": ["crud", "table", "admin", "registry", "inventory"],
  "description": "List/detail/edit admin for one or more entities with search, filters, CSV export, RBAC.",
  "params": {
    "appName": { "type": "string" },
    "primaryColor": { "type": "color", "default": "#0f62fe" }
  },
  "entities": { "min": 1, "generator": "entity" },
  "generators": ["entity", "page", "form", "chart"],
  "extensionPoints": ["src/pages/*", "src/entities/*", "src/routes.tsx"],
  "contextCard": "AI_CONTEXT.md",
  "quality": { "buildPasses": true, "testsPass": true, "securityScan": "clean" }
}
```

### Rung 2 in detail: the LLM writes a spec, not code

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant H as Haiku 5.5
    participant G as Generator engine
    participant S as Sonnet 5.5
    participant SB as Sandbox

    U->>H: "Vendor contract tracker with renewal dates and owner"
    H-->>G: {template: crud-admin, entities: [{name: Contract, fields: [vendor, value, renewalDate, owner:User]}], pages: [list, detail, calendar]}
    G->>SB: instantiate @corp/tpl-crud-admin + run entity/page generators
    Note over G,SB: ~0 LLM output tokens for ~80% of the code
    G->>S: context card (cached) + spec + "add renewal-reminder badge"
    S-->>SB: 1-2 small edit_file calls
    SB-->>U: preview (HMR)
```

### Convert any app into a template

Successful apps are the best source of new templates. Pipeline:

```mermaid
flowchart LR
    A["App marked 'Save as template'<br/>(user or auto-suggested:<br/>N similar from-scratch builds)"] --> B[Snapshot version]
    B --> C["Sanitize<br/>strip secrets, data, PII,<br/>env values (gitleaks)"]
    C --> D["Parameterize<br/>Haiku proposes placeholders:<br/>app name, brand, entity names"]
    D --> E["Extract generators<br/>repeated entity/page patterns<br/>→ generator recipes"]
    E --> F["Generate metadata<br/>template.json + AI_CONTEXT.md<br/>+ embedding (Batch API, 50% off)"]
    F --> G{"Quality gate<br/>build, tests, SAST,<br/>dependency allowlist,<br/>instantiate-from-scratch test"}
    G -- fail --> D
    G -- pass --> H["Owner review<br/>(platform / CoE team)"]
    H --> I[("Publish to internal registry<br/>@corp/tpl-*@semver")]
    I --> J[Template catalog + vector index]
    J --> K["Track: usage, edits-after-instantiate,<br/>tokens per app → retire or improve"]
```

Design points:
- **Scope:** templates are private to a team by default and promoted to org-wide only after review. That gives a governance step and fits the supply-chain controls in §9.
- **Versioning:** apps record `templateId@version`. A template fix can be offered as an upgrade PR to apps built from it.
- **Fitness metric:** *median follow-up edits after instantiation*. A template that needs many follow-up edits is a bad template, so improve it or retire it.

### Prompt cache layout (order matters)

Prompt caching is a **prefix match**: changing any byte invalidates everything after it. Order the prompt from most shared to least shared:

```mermaid
flowchart TD
    L1["1. Tool definitions<br/>(identical for all users)"] --> L2["2. System prompt + @corp/ui docs + security rules<br/>(identical for all users)<br/>── cache breakpoint ──"]
    L2 --> L3["3. Template context card<br/>(shared by all users of this template)<br/>── cache breakpoint ──"]
    L3 --> L4["4. Project file summaries + selected files<br/>(per project)<br/>── cache breakpoint ──"]
    L4 --> L5["5. Conversation tail<br/>(auto-cache, grows each turn)"]
    L5 --> L6["6. New user message<br/>(uncached)"]
```

- Cache reads cost **0.05× input on Sonnet 5.5** ($0.10 vs $2 per 1M). Writes cost 1.25× (5-min TTL) or 2× (1-hour TTL), so two requests sharing a prefix already break even.
- Layers 1-3 are shared **across users**, so with steady traffic they stay warm all day.
- Never put timestamps, user names or request IDs above a breakpoint, because that silently busts the cache. Watch `usage.cache_read_input_tokens` on a dashboard.
- Caches are per model, so a single main coding model (Sonnet 5.5) keeps one warm cache namespace.

### All cost levers, ranked

| # | Lever | Saves | Notes |
|---|---|---|---|
| 1 | **Template-first + generators** | Largest: removes most output tokens | Rungs 1-2 above |
| 2 | **Prompt caching** (layered as above) | Repeated input cut by ~95% on cache hits | Free win |
| 3 | **Diff edits** (`edit_file` search/replace), never full-file rewrites | Output tokens on edits | Output = 5× input price |
| 4 | **Context selection** (Haiku picks files; send file summaries, not full files) | Input tokens | Lovable does the same |
| 5 | **Model routing**: Haiku 5.5 ($0.10/$0.50) for classify, extract, title, summarize; Sonnet 5.5 for code; Opus 5.5 only as escalation after 2 failed fixes | 20× price gap between Haiku and Sonnet | Measure quality per route |
| 6 | **Effort tuning**: `low` for small edits, `medium` default, higher only for from-scratch builds | Thinking tokens | Tune per route, not globally |
| 7 | **No-LLM paths**: visual edits (text, colour, spacing) applied via AST; undo/restore; renames | 100% on those actions | Lovable's visual edit works this way |
| 8 | **Deterministic fixes before the LLM**: `eslint --fix`, auto-import, `tsc` quick-fixes; cap LLM fix retries at 2 | Loop tokens | Stops runaway loops |
| 9 | **History trimming / compaction**: summarize old turns; drop stale tool results | Input on long chats | |
| 10 | **Batch API (50% off; Foundry batch, AWS: Bedrock batch inference)** for offline work: context cards, template embeddings, nightly re-scans | 50% on that work | Not for interactive paths |
| 11 | **Budgets + quotas**: per-request token cap, per-user daily quota, alerts | Caps worst-case spend | |

### Illustrative cost per new app (Sonnet 5.5 list price, estimates)

| Path | Input | Output | Approx. cost |
|---|---|---|---|
| From scratch, plus 2 fix loops | ~90k (partly cached) | ~45k | **~$0.55-0.65** |
| Template + generators + small diff | ~10k (8k cache read) | ~3k | **~$0.04** |
| Template instantiate only | ~2k on Haiku | ~0.5k | **< $0.001** |

So a template path costs roughly **15× less than from scratch** (about **6.5× less on the blended rung mix**, per the cost model), and it also produces fewer broken builds because the base code is already tested. These are estimates to validate with real `usage` logs in the pilot. The key metric is **cost per *successfully completed* app**, not cost per request. Prices are Anthropic first-party list prices; Microsoft Foundry (AWS: Bedrock) pricing differs.

### Telemetry to prove it (for the EY demo)

- Per request: `model`, `input_tokens`, `cache_read_input_tokens`, `cache_creation_input_tokens`, `output_tokens`, rung used, template ID.
- Dashboard: tokens per completed app, cache-hit ratio, % of requests served by rungs 1-2, top from-scratch prompts (these are the next templates to harvest).

### Annual LLM budget at our scale

From [`cost-model/cost_model.py`](../cost-model/cost_model.py) at the §0 design point: ~16k AI turns/day × 250 working days = **4M turns/year**, 10% of them new apps and 90% edits to existing apps.

| | Template-first | No templates |
|---|---|---|
| Blended new app | $0.080 | $0.519 |
| Edit turn | $0.037 | $0.062 |
| **Per year** | **~$166k** | **~$431k** |

**Templates save ~$265k/year (2.6×).** The model also shows the less obvious point: **edit turns are ~80% of spend**, because users build an app once and then iterate many times. So the per-edit levers (cached context card instead of raw files, diff edits, context selection) matter as much as the new-app ladder. Numbers use Anthropic list prices; Foundry (AWS: Bedrock) contract prices replace them, and pilot `usage` logs replace the token profiles. Change any assumption in the script and rerun.

---

## 11. Publish and app lifecycle

### Publish tiers

The builder declares a data classification at project creation; Keystone enforces it. A T1 app can't add a field tagged PII without moving to T2.

| Tier | When | Gate |
|---|---|---|
| **T0** | Private to the builder | None |
| **T1** | Shared with own team; Public or Internal data only | Automatic gates (SAST, secrets, dependencies, build) |
| **T2** | Business-unit-wide, or Confidential data | Gates + named owner and backup owner + manager approval |
| **T3** | Client data or PII, or firm-wide | Gates + security/CoE review + data-protection sign-off |

### Publish pipeline

```mermaid
sequenceDiagram
    autonumber
    actor U as Builder
    participant PUB as Publish service
    participant G as Git
    participant BLD as Clean builder (ACA job, AWS: CodeBuild)
    participant APR as Approvers
    participant DS as Data service
    participant BL as Blob (AWS: S3)
    participant ING as Ingress

    U->>PUB: publish version N
    PUB->>PUB: compute tier from classification + audience
    PUB->>BLD: build from git commit + lockfile (not the dev sandbox)
    BLD->>BLD: npm ci --ignore-scripts, vite build
    BLD->>BLD: gates: SAST, secrets, SBOM, allowlist, lint, CSP check
    BLD-->>PUB: signed artifact (cosign) + provenance
    alt T2 / T3
        PUB->>APR: approval request (diff, scan report, data impact)
        APR-->>PUB: approved
    end
    PUB->>DS: migrate app_x_prod (confirmed changes only)
    PUB->>BL: upload apps/x/vN/
    PUB->>ING: point app x → vN (atomic)
    PUB->>PUB: audit event → SIEM
```

**Rollback** = point the app back to `v(N-1)`. Instant, because old version folders are kept.

### Shared app host

All published apps are served from Blob (AWS: S3) through **one private ingress** on `*.apps.keystone.corp`:
- **Entra login before any request reaches the app** (AWS: internal ALB with OIDC authentication). Apps contain no login code.
- Strict **CSP** (`script-src 'self'`) set at the ingress.
- Runtime config and secrets injected from Key Vault (AWS: Secrets Manager) at the edge, never baked into the bundle.
- Private network only; any external exposure is an explicit exception.

### Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Draft
    Draft --> Published: publish (tier gates)
    Published --> Published: new version / template upgrade
    Published --> Flagged: 90 days no traffic
    Flagged --> Published: owner confirms in use
    Flagged --> Archived: 180 days
    Published --> Handover: owner leaves (Entra HR feed)
    Handover --> Published: manager accepts
    Handover --> Archived: manager archives
    Published --> Ejected: engineer ejects
    Archived --> [*]: retention period ends
    Ejected --> [*]
```

- **Owners:** every T2+ app has an owner and a backup owner. When the owner leaves (Entra HR feed; AWS: IAM Identity Center via SCIM), ownership moves to their manager, who accepts or archives.
- **Archived:** app offline, data read-only for the retention period, then deleted.
- **Template upgrades:** apps record `templateId@version`. Template fixes become merge requests on each app's git repo. **Critical security fixes auto-apply to T2+** and re-run the gates.
- **Eject (one-way):** the engineer clones the repo into the firm's normal SDLC (own CI/CD, hosting, AppSec review). Keystone marks the app read-only with a pointer to the new repo. It may keep using the data API as a registered client. Two-way sync is "later, if demand proves it" because off-platform edits break every platform guarantee.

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
| Published apps (static + data API) | **99.9%** |
| Cost per successfully completed app | Alert at > 2× the §10 estimate |

### Telemetry

- **Tracing:** OpenTelemetry across BFF → queue → worker → LLM → sandbox → data service; exported to Azure Monitor + Application Insights (AWS: CloudWatch + X-Ray). One trace per AI turn.
- **LLM usage per request:** model, input, cache read, cache write, output tokens, rung, template, latency, outcome.
- **Dashboards:** tokens and $ per completed app, cache-hit ratio, % of turns on rungs 1-2, failure-queue volume by template, top from-scratch prompts (next templates to harvest), sandbox pool utilisation, data API latency/error budget.
- **Security:** audit events (prompts, tool calls, dependencies added, publishes, approvals) to Microsoft Sentinel (AWS: Security Hub + OpenSearch SIEM).

---

## 13. Rollout, team and phasing

### Phases (gated on exit criteria, not dates)

```mermaid
flowchart LR
    P1["Pilot ~3 mo<br/>1 BU, ~200 builders<br/>5 templates, T0-T1"] -->|"exit: ≥85% success,<br/>cost/app within estimate,<br/>zero gate escapes"| P2["Expand ~3 mo<br/>3-4 BUs, T2<br/>owner lifecycle, 10 templates"]
    P2 -->|"exit: ≥90% success,<br/>SLOs met 4 weeks,<br/>lifecycle exercised"| P3["Firm-wide<br/>one stamp, T3 with<br/>security sign-off,<br/>template harvesting"]
    P3 -.-> P4["Later: EU/APAC stamps,<br/>connectors, functions,<br/>multiplayer"]
```

Before the pilot: a 2-week **spike** on the two biggest risks: ACA session egress lockdown, and RLS + entity API correctness under a pen test.

### Team (~8-10 + CoE)

| Role | Count | Owns |
|---|---|---|
| Platform / backend | 2 | BFF, orchestrator, publish, data service |
| Sandbox / infrastructure | 2 | Sessions, networking, stamps, ingress, IaC |
| AI / eval | 2 | Prompts, routing, tools, eval suite, cost |
| Security engineer | 1 | Threat model, gates, registry, pen tests |
| Product designer | 1 | Builder UX for non-technical users |
| CoE template curators | 2 (from the business) | Template catalog, failure-queue triage |

---

## 14. Risks and open questions

| Risk | Impact | Mitigation |
|---|---|---|
| ACA custom-container sessions can't enforce registry-only egress | Sandbox exfiltration path | Spike first; Kata on AKS fallback behind the same interface |
| Claude model or quota availability in our Foundry region | Generation outage or throttling | Provisioned throughput, same-geo secondary region, degrade-by-rung |
| RLS policy or entity API bug | Cross-user data exposure | Policies generated, not hand-written; property tests; pen test before T2 |
| Template catalog doesn't cover real demand | Cost and quality fall back to rung 4 | Harvest from top from-scratch prompts; CoE owns catalog |
| App sprawl and ownerless apps | Unsupported apps holding firm data | Owner lifecycle, inactivity archive, tiered publish |
| Model upgrades silently change output | Quality regression | Eval suite gate + 5% canary |
| Non-technical users build the wrong thing confidently | Bad decisions on bad apps | Tier gates, owner accountability, sample data clearly marked in preview |

---

## 15. Out of scope (v1)

- Multiplayer editing (realtime service later, as Lovable did).
- Two-way GitHub sync (one-way eject only).
- Chargeback billing (usage is already metered per BU, so this is a reporting job later).
- Custom server-side functions and enterprise data connectors (roadmap after the data service is proven).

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
