# Keystone

**An internal-only, enterprise AI app builder.** Employees describe an internal tool in chat and get a working, governed, hosted app, inside the firm's own tenant, on a **fully open-source stack, including the LLM**.

This repo is a **system design**, not an implementation: a take-home for a principal engineer role. It contains the design, the decisions behind it, the contracts a team would build against, a threat model, a runnable cost model and an eval suite.

> Infrastructure: **Azure**, with the AWS equivalent in brackets as `(AWS: …)`. Everything above the VM layer is open source and identical on both.

## The one idea

**The platform guarantees what the LLM can't be trusted to get right.**

| Concern | Guaranteed by the platform, not by generated code |
|---|---|
| Login | Envoy Gateway enforces OIDC (Keycloak, federated to Entra ID) before any request reaches an app |
| Data access | PostgREST + Postgres row-level security and column grants compiled from the app's entity spec |
| Schema changes | Spec compiler + Atlas plan migrations; the LLM never writes SQL |
| Secrets | OpenBao injects at runtime; none in code, sandbox or prompts |
| Dependencies | Allowlisted Verdaccio registry only; no public npm, no CDN scripts |
| Running untrusted code | Kata microVM per sandbox, Cilium egress to the registry only |
| Model and data sovereignty | Open-weight models on our own GPUs; no third-party processor |

So a wrong LLM output stays a quality problem and never becomes a security incident.

## Headline numbers

| | |
|---|---|
| Design point | 20k builders · 2k daily active · ~200 concurrent sessions · ~5k published apps (10× headroom) |
| GPU fleet, year 1 | **18 GPUs, ~$0.95M/yr** (the HA floor; a per-token API would be ~$0.17M) |
| GPU fleet, 10× scale | 58 GPUs with templates vs 138 without: **templates save ~$4.2M/yr** |
| Break-even vs per-token API | ~11,500 output tokens/s per coder replica (benchmarked in the spike) |
| SLOs | Preview p50 < 10s on template paths · ≥ 90% generation success · 99.9% published apps |

All from [`cost-model/cost_model.py`](cost-model/cost_model.py). Change an assumption and rerun.

## How to read this repo

| If you have | Read |
|---|---|
| 5 minutes | This README + [design.md §0 Summary](docs/design.md#0-summary) (trade-off, decisions, OSS stack table) |
| 30 minutes | [docs/design.md](docs/design.md) §4-13 (architecture, agent, sandbox, data, security, cost, lifecycle, SLOs, rollout) |
| A security hat on | [docs/threat-model.md](docs/threat-model.md) (STRIDE per trust boundary) + design.md §9 |
| An architect hat on | [docs/adr/](docs/adr/README.md) (14 decisions, with superseded ones kept) + [contracts/](contracts/) |
| A finance hat on | `python3 cost-model/cost_model.py` |

## Repo map

```
docs/
  design.md                   system design: the source of truth (20+ Mermaid diagrams)
  adr/                        14 architecture decision records (3 superseded, 6 amended)
  threat-model.md             STRIDE per trust boundary, mapped to design.md §9 controls
  research/lovable.md         how Lovable works and scaled (input to the design)
contracts/
  entity-spec.schema.json     app data model: compiled to schema, grants, RLS, PostgREST, Atlas
  data-service.openapi.yaml   PostgREST surface for the example app
  agent-tools.json            tool definitions (OpenAI-compatible, via LiteLLM to vLLM)
  sandbox.ts                  thin sandbox interface (agent-sandbox + Kata <-> E2B fallback)
  template.schema.json        template manifest (template.json)
cost-model/cost_model.py      scale -> GPU fleet -> $/year, vs per-token API (self-checking)
evals/promptfooconfig.yaml    promptfoo eval suite: quality, migrations, safety, merge gate
```

## What we build vs what we adopt

**Adopted (open source):** Kubernetes, Cilium, Envoy Gateway, Keycloak, vLLM, llm-d, LiteLLM, Temporal, Valkey, CloudNativePG, PostgREST, Atlas, OPA, agent-sandbox, Kata Containers, Rook-Ceph, OpenBao, Forgejo, Verdaccio, Harbor, Tekton + Chains, cosign, Semgrep, gitleaks, OSV-Scanner, GuardDog, Trivy, Syft/Grype, ModelScan, OpenTelemetry, Prometheus, Jaeger, OpenSearch, Grafana, Langfuse, promptfoo, Plop, ts-morph, Next.js, Argo CD, OpenTofu.

**Built (the product):** Temporal workflows (agent turn, publish, lifecycle), the spec compiler, the agent tools, Rego policies, the template catalog with generators and context cards, and the builder UI.

## Validation

Everything here is checked, not just written:
- All Mermaid diagrams render (`@mermaid-js/mermaid-cli`).
- JSON Schemas are valid (Draft 2020-12), their examples validate, and negative cases are rejected (unknown field type, missing stable ID, missing classification, `npm:` aliases / git URLs / tarballs as dependency versions).
- OpenAPI lints clean with Redocly (only the license warning, as this is private).
- `sandbox.ts` type-checks under `tsc --strict`.
- `promptfoo validate` accepts the eval config.
- `cost_model.py` runs its own assertions before printing.

## Status

Design accepted for presentation (2026-12-21). Next: a ~4-week spike on the biggest risks (Kata + Cilium egress lockdown, PostgREST + RLS pen test, open-weight model bake-off, vLLM throughput per replica), then a pilot with one business unit, per [design.md §13](docs/design.md#13-rollout-team-and-phasing).
