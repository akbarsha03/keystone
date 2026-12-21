# Keystone threat model

STRIDE per trust boundary. Controls reference the attack-vector table in [design.md §9](design.md#9-security-containing-the-attack-vectors) (V1-V14) and the ADRs.

**Assumptions**
- Employees are authenticated (Entra SSO + MFA) but may be careless, curious, or compromised.
- **The model is untrusted.** It can be steered by prompt injection (from user text, pasted documents, package READMEs, or data rows), can invent package names, and copies insecure patterns.
- **Generated code is hostile until proven otherwise**, in the sandbox and in the browser.
- Builders can't review code, so no control may depend on a builder reading it.

## Trust boundaries

```mermaid
flowchart LR
    subgraph B1["TB1: Employee browser"]
        UI[Builder UI]
        PV["Preview iframe<br/>*.keystone-preview.net"]
        APP["Published app<br/>*.apps.keystone.corp"]
    end
    subgraph B2["TB2: Keystone platform (trusted)"]
        BFF[BFF]
        WRK[Workers]
        PUB[Publish service]
        DS[PostgREST]
        CB["Cube + connectors"]
        AF[Airflow]
    end
    subgraph B3["TB3: Model providers (external, enterprise agreement)"]
        LLM["LiteLLM → Azure AI Foundry · Bedrock<br/>(OpenRouter: non-confidential only)"]
    end
    subgraph B4["TB4: Sandbox (untrusted code)"]
        SBX["agent-sandbox<br/>Kata microVM"]
    end
    subgraph B5["TB5: Supply chain"]
        REG[Internal registry]
    end
    subgraph B6["TB6: App data"]
        PG[(App Postgres)]
    end
    subgraph B7["TB7: Firm data platforms (their policies)"]
        LAKE[("Databricks · Snowflake · Fabric")]
    end
    subgraph B9["TB9: Retrieval index"]
        IX[("Chunks + embeddings<br/>pgvector, RLS")]
    end
    subgraph B8["TB8: External clients (T4)"]
        EXT["Client viewer<br/>Entra External ID"]
    end

    UI -- "1" --> BFF
    WRK -- "2" --> LLM
    WRK -- "3" --> SBX
    SBX -- "4" --> REG
    PV -- "5" --> SBX
    APP -- "6" --> DS --> PG
    PUB -- "7" --> APP
    APP -- "8" --> CB -- "8" --> LAKE
    WRK -- "9" --> AF -- "9" --> LAKE
    EXT -- "10" --> APP
    WRK -- "11" --> IX
```

## Threats by boundary

### 1. Browser → platform (UI → BFF)

| STRIDE | Threat | Control |
|---|---|---|
| S | Stolen session used to build or publish | Keycloak OIDC federated to Entra ID (SSO + MFA, conditional access), short sessions (V12) |
| T | Tampered request publishes at a lower tier | Tier computed server-side from spec classification + audience, never from the client (ADR-0006) |
| R | Builder denies creating a harmful app | Every prompt, tool call, dependency, publish and approval audited to OpenSearch, forwarded to the SOC (V14) |
| I | User reads another user's project | Project RBAC checked on every API call and every preview URL |
| D | One user floods generation | Per-user quotas, concurrency limit at the queue, token budget per request (V13) |
| E | Builder approves their own T2/T3 app | Approver must be a different identity from the builder; T3 needs security/CoE group membership |

### 2. Platform → model providers (workers → LiteLLM → managed APIs)

| STRIDE | Threat | Control |
|---|---|---|
| S | A workload other than the workers calls the models, or provider keys leak | LiteLLM requires per-service keys from OpenBao; Cilium allows only worker and eval namespaces to reach it; only LiteLLM holds provider credentials (workload identity / short-lived keys) and only LiteLLM may egress to provider endpoints; sandboxes can't reach any LLM endpoint |
| S | Traffic to the provider is intercepted or redirected | Private endpoints (Azure Private Link; AWS: PrivateLink) for Foundry and Bedrock; TLS to OpenRouter with FQDN-pinned egress |
| T | **Prompt injection** in user text, files, package docs or data rows steers the agent | Tools only touch the project's own sandbox; no shell, network, SQL or cross-project tool exists; every tool argument validated server-side (V6, contracts/agent-tools.json) |
| T | **Provider changes model behaviour** or a model is steered to emit malicious code | Model versions pinned; every change through the eval suite incl. safety cases and a 5% canary; generated code stays untrusted (sandbox, gates, signed clean builds) (V15) |
| I | **Prompts and code retained, trained on, or processed out of region** by a provider | Enterprise agreement (no training on our data), deployments pinned to the stamp's region / data zone; **classification-based routing**: OPA decides the allowed providers, LiteLLM enforces it, Confidential and PII never reach OpenRouter; no secrets in prompts; Langfuse logs stay in the stamp with retention limits (V11) |
| I | One user's prompt leaks into another's output via the provider prompt cache | Provider caches match only identical prefixes within our account; per-project layers (4-6) are never shared across projects |
| D | Provider outage, rate limiting or quota exhaustion; runaway spend | LiteLLM fails over Foundry ↔ Bedrock, queues with an ETA, per-user and per-BU budgets; reserved quota; degrade by rung (ADR-0015) |

### 3. Platform → sandbox (workers → agent-sandbox)

| STRIDE | Threat | Control |
|---|---|---|
| T | Model writes outside the workspace (path traversal) | Path must resolve inside /workspace and a template extension point; checked by worker and sandbox |
| E | **Sandbox escape** to the host | Kata microVM per sandbox (own kernel), non-root, read-only rootfs except /workspace, resource limits, dedicated node pool (V4, ADR-0013) |
| I | **Exfiltration / SSRF** from generated code to internal services, LLM endpoints or metadata IP | Cilium default-deny egress with FQDN allowlist (DNS + registry only); metadata and RFC1918 blocked (V5). **Spike to verify before pilot.** |
| D | Fork bomb, crypto mining | CPU/RAM/disk/time limits, idle timeout, per-user session caps (V13) |
| E | Free-form commands | Only allowlisted commands (`AllowedCommand` in contracts/sandbox.ts) |

### 4. Sandbox → supply chain

| STRIDE | Threat | Control |
|---|---|---|
| S | Typosquat or **slopsquat** package | Only the internal registry is reachable; add_dependency checks the curated allowlist (V1, V2) |
| S | Allowlist bypass via version spec (`npm:` alias, git URL, tarball) | `version` restricted to semver; parsed with npm-package-arg; resolved name@version re-checked; lockfile entries must resolve to the internal registry |
| T | Compromised new version of an allowlisted package | 14-day quarantine, SCA + malware scan on ingest, continuous re-scan (V1) |
| E | Install scripts execute malware | `npm ci --ignore-scripts`, lockfile with integrity hashes (V1) |
| T | Runtime script from a public CDN bypasses the registry | Lint rejects external URLs; CSP `script-src 'self'` at the ingress (V3) |

### 5. Browser → preview

| STRIDE | Threat | Control |
|---|---|---|
| I | Preview JS steals platform or SSO cookies | Preview on a separate registrable domain; iframe `sandbox` attribute (V9) |
| S | Preview URL shared with someone outside | 60-second signed token bound to the user, swapped for a preview-only cookie by the proxy (V9) |
| E | Browser reaches a sandbox directly | Sandboxes accept traffic only from Envoy Gateway (Cilium policy); ext_authz verifies the signed token |

### 6. Published app → PostgREST → Postgres

| STRIDE | Threat | Control |
|---|---|---|
| S | Request without a valid user | Envoy Gateway enforces OIDC login before the app or data API; PostgREST verifies the JWT again (ADR-0007) |
| E | **Cross-app access** on a shared PostgREST: token for app A replayed with `Accept-Profile: app_b_prod` | Per-app Keycloak client (`aud` = app, role set by mapper); Envoy requires the audience per host and sets the profile header from the route, stripping the client's; `db-pre-request` audience/schema check; each app role granted its own schemas only |
| I | **IDOR / cross-user reads** from buggy generated code | RLS compiled from the spec; PostgREST sets role and JWT claims on the connection, not app code (ADR-0004) |
| T | SQL injection | No SQL from apps; PostgREST checks column names against its schema cache and binds all values |
| I | Over-exposure of classified fields | Column grants compiled from field classification; ungranted columns never returned |
| T | Destructive schema change wipes data | Spec-diff migrations, plain-English confirm, backup, 30-day soft keep (ADR-0005) |
| T | **Mass assignment**: client sets or changes the owner field to take over rows | Owner column DEFAULT = caller subject, no UPDATE grant unless a role allows it; RLS `WITH CHECK` on writes |
| E | **Prompt-injected spec change widens access** or downgrades classification | Semantic validation (ownerField type, declared roles); widening and downgrades treated as destructive: user confirm + T2+ re-approval (ADR-0005) |
| T | ORDER BY / filter injection | PostgREST resolves order/filter columns from its schema cache only |
| D | One app starves a shared cluster | Per-app quotas on rows, storage and requests/min |

### 7. Publish pipeline

| STRIDE | Threat | Control |
|---|---|---|
| T | Compromised dev sandbox output gets shipped | Tekton rebuilds from the Forgejo commit + lockfile in a clean Kata pod; never ship from the sandbox (V10) |
| T | Artifact swapped after build | Tekton Chains: cosign signature + SLSA provenance; gateway serves only verified versions (V10) |
| I | Secrets hardcoded in code | gitleaks on every version; publish blocked on a hit; runtime values come from OpenBao via External Secrets (V7) |
| E | Vulnerable code (XSS, broken auth) reaches users | SAST (Semgrep) + dependency scan gates; login and data access are platform-owned, so the highest-impact bugs can't be generated (V8) |

### 8. Data app → Cube → connectors → firm data platforms

| STRIDE | Threat | Control |
|---|---|---|
| E | **Confused deputy**: the app's service principal shows a viewer rows they aren't entitled to | Interactive queries use the viewer's on-behalf-of token, so platform policies apply; per-app principals only for jobs, bound datasets only (ADR-0017, V18) |
| I | Cached result served to a different viewer | Cube cache keys include the security context |
| T | Generated SQL reads beyond intent or injects | Published apps query certified metrics only; T0-T1 raw SQL parsed by SQLGlot: SELECT, allowlisted tables, LIMIT (V17) |
| D | Dashboards overload the firm's warehouse or its budget | EXPLAIN cost cap, statement timeouts, per-connector concurrency queues, dedicated warehouse / resource monitor, cache + pre-aggregations |
| I | Aggregates reveal individuals (pay, ratings) | Small-cell suppression on PII / HR measures (V21) |
| T | **Injection through data**: a cell value steers the copilot or agent | Model sees metadata, not rows; copilot tools are read-only metric queries in the viewer's identity (V19) |
| I | Exfiltration by export | Export row limits per tier, Purview labels and watermarks, DLP, export audit (V20) |
| R | Can't prove where a number came from | Lineage + as-of per tile; query tags with app id; query history on the platform |

### 9. Pipelines (Airflow → Databricks Jobs / Spark)

| STRIDE | Threat | Control |
|---|---|---|
| T | Generated transform overwrites shared tables | DAGs compiled from pipeline specs; writes only to the app's lakehouse schema; principal has no other write grants (ADR-0018, V22) |
| I | Job exfiltrates data to the internet | Cluster policies: no internet egress, approved libraries only |
| D | Runaway job cost | Budget and timeout per run; schedule limits per tier |
| T | Bad data published as fact | dbt tests + reconciliation gate; failed run keeps last good data with a staleness banner |
| E | Scheduled job runs with a departed owner's rights | Jobs run as the app principal, never a person; owner lifecycle pauses ownerless pipelines |

### 10. External clients → T4 apps

| STRIDE | Threat | Control |
|---|---|---|
| I | **Cross-client leakage** | Per-client Cube security context from the token claim; per-client extract schemas; automated cross-tenant tests before every T4 publish (ADR-0019, V23) |
| S | Guest account takeover or stale access | Entra External ID with MFA; expiring access; quarterly recertification |
| I | Independence or ethical-wall breach | Independence check and engagement partner sign-off before publish |
| D / T | Internet-facing attack surface | Separate external host with WAF and rate limits; read-only data apps only; pen test before launch |

### 11. Retrieval (indexer → chunk store → agent, copilot, apps)

| STRIDE | Threat | Control |
|---|---|---|
| I | **Existence leak**: a confidential table or document name appears in results | Permission pre-filter via RLS on chunk metadata (`allowed_principals`, classification, stamp); no counts or facets over forbidden chunks (ADR-0020, V24) |
| I | **Stale ACL**: access removed at the source, chunk still returned | Change notifications, nightly reconciliation, top-k re-checked at the source (V25) |
| E | Agent retrieves outside the project's scope | Agent queries limited to the project's bound sources and collections |
| T | **Poisoned document** steers the agent or copilot | Retrieved text fenced as untrusted; read-only tools; collections are certified, with owners (V26) |
| I | Embedding inversion; cross-user answer cache | Embeddings classified like the source and kept in the stamp; caches keyed by principal set (V27) |
| I | Deleted or erased content still retrievable | Deletes propagate through the indexer; erasure removes chunks and embeddings; reconciliation verifies |
| I | Restricted documents sent to a provider | Purview "restricted" (encrypted) documents not indexed; embeddings and answers routed by classification |

## Residual risks (accepted, monitored)

| Risk | Why accepted | Monitoring |
|---|---|---|
| Logic bugs in generated apps (wrong calculation, wrong workflow) | Can't be caught by gates; owner accountability via tiers | Owner, failure queue, user feedback |
| Allowlisted package turns malicious between scans | Window limited by quarantine + continuous re-scan | Registry alerts, SBOM lookup of affected apps |
| Insider with legitimate T3 access exports data via a built app | Same risk as any internal tool with that access | DLP, audit to SIEM, data API rate anomalies |
| A certified metric is defined wrongly | Stewards review; no automated gate proves business meaning | Reconciliation checks, golden-question evals, user feedback on tiles |
| Unpatched self-run component (Postgres, Ceph, OpenBao, Keycloak, LiteLLM, Cube, Trino, Airflow) | We chose to run them (ADR-0011) | Renovate + Argo CD, Trivy in Harbor, monthly patch window (V16) |
