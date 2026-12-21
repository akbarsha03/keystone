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
        DS[Data service]
    end
    subgraph B3["TB3: LLM provider"]
        LLM["Foundry Claude<br/>(AWS: Bedrock)"]
    end
    subgraph B4["TB4: Sandbox (untrusted code)"]
        SBX[ACA session]
    end
    subgraph B5["TB5: Supply chain"]
        REG[Internal registry]
    end
    subgraph B6["TB6: App data"]
        PG[(App Postgres)]
    end

    UI -- "1" --> BFF
    WRK -- "2" --> LLM
    WRK -- "3" --> SBX
    SBX -- "4" --> REG
    PV -- "5" --> SBX
    APP -- "6" --> DS --> PG
    PUB -- "7" --> APP
```

## Threats by boundary

### 1. Browser → platform (UI → BFF)

| STRIDE | Threat | Control |
|---|---|---|
| S | Stolen session used to build or publish | Entra SSO + MFA, conditional access, short sessions (V12) |
| T | Tampered request publishes at a lower tier | Tier computed server-side from spec classification + audience, never from the client (ADR-0006) |
| R | Builder denies creating a harmful app | Every prompt, tool call, dependency, publish and approval audited to Sentinel (AWS: Security Hub) (V14) |
| I | User reads another user's project | Project RBAC checked on every API call and every preview URL |
| D | One user floods generation | Per-user quotas, concurrency limit at the queue, token budget per request (V13) |
| E | Builder approves their own T2/T3 app | Approver must be a different identity from the builder; T3 needs security/CoE group membership |

### 2. Platform → LLM (workers → Foundry)

| STRIDE | Threat | Control |
|---|---|---|
| S | Traffic sent to a spoofed endpoint | Private endpoint only (Private Link; AWS: PrivateLink), managed identity auth |
| T | **Prompt injection** in user text, files, package docs or data rows steers the agent | Tools only touch the project's own sandbox; no shell, network, SQL or cross-project tool exists; every tool argument validated server-side (V6, contracts/agent-tools.json) |
| I | Secrets or confidential data sent to the model | No secrets in sandbox or prompts; optional DLP on prompts; zero data retention contract (V7, V11) |
| D | Provider outage or quota exhaustion | Provisioned throughput, same-geo failover, degrade-by-rung (ADR-0002, ADR-0009) |

### 3. Platform → sandbox (workers → ACA session)

| STRIDE | Threat | Control |
|---|---|---|
| T | Model writes outside the workspace (path traversal) | Path must resolve inside /workspace and a template extension point; checked by worker and sandbox |
| E | **Sandbox escape** to the host | Hyper-V isolation (AWS: Firecracker microVM), non-root, read-only rootfs except /workspace, resource limits (V4, ADR-0003) |
| I | **Exfiltration / SSRF** from generated code to internal services or metadata IP | Default-deny egress; only the internal registry reachable; metadata and RFC1918 blocked; isolated VNet (V5). **Spike to verify before pilot.** |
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
| E | Browser reaches the session pool directly | Only the proxy holds the managed identity for the pool |

### 6. Published app → data service → Postgres

| STRIDE | Threat | Control |
|---|---|---|
| S | Request without a valid user | Ingress enforces Entra login before the app or data API (ADR-0007) |
| I | **IDOR / cross-user reads** from buggy generated code | RLS compiled from the spec; identity set on the connection by the data service, not by app code (ADR-0004) |
| T | SQL injection | No SQL from apps; filters validated against the spec and always bound as parameters |
| I | Over-exposure of classified fields | Fields tagged by classification; responses filtered by caller clearance |
| T | Destructive schema change wipes data | Spec-diff migrations, plain-English confirm, backup, 30-day soft keep (ADR-0005) |
| T | **Mass assignment**: client sets or changes the owner field to take over rows | Owner fields server-controlled; RLS `WITH CHECK` on writes; unknown fields rejected |
| E | **Prompt-injected spec change widens access** or downgrades classification | Semantic validation (ownerField type, declared roles); widening and downgrades treated as destructive: user confirm + T2+ re-approval (ADR-0005) |
| T | ORDER BY / filter injection | Sort and filter fields mapped to quoted identifiers from the spec; pattern-validated |
| D | One app starves a shared cluster | Per-app quotas on rows, storage and requests/min |

### 7. Publish pipeline

| STRIDE | Threat | Control |
|---|---|---|
| T | Compromised dev sandbox output gets shipped | Rebuild from git commit + lockfile in a clean ephemeral builder; never ship from the sandbox (V10) |
| T | Artifact swapped after build | cosign signature + SLSA provenance; ingress serves only signed versions (V10) |
| I | Secrets hardcoded in code | gitleaks on every version; publish blocked on a hit; runtime values come from Key Vault (AWS: Secrets Manager) at the edge (V7) |
| E | Vulnerable code (XSS, broken auth) reaches users | SAST (Semgrep) + dependency scan gates; login and data access are platform-owned, so the highest-impact bugs can't be generated (V8) |

## Residual risks (accepted, monitored)

| Risk | Why accepted | Monitoring |
|---|---|---|
| Logic bugs in generated apps (wrong calculation, wrong workflow) | Can't be caught by gates; owner accountability via tiers | Owner, failure queue, user feedback |
| Allowlisted package turns malicious between scans | Window limited by quarantine + continuous re-scan | Registry alerts, SBOM lookup of affected apps |
| Insider with legitimate T3 access exports data via a built app | Same risk as any internal tool with that access | DLP, audit to SIEM, data API rate anomalies |
