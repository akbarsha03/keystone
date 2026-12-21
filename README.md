# Keystone

**An internal-only, enterprise AI app builder.** Employees describe an internal tool in chat and get a working, governed, hosted app, inside the firm's own cloud tenant.

This repo is a **system design**, not an implementation: a take-home for a principal engineer role. It contains the design, the decisions behind it, the contracts a team would build against, a threat model, a runnable cost model and sample evals.

> Cloud: **Azure**. Wherever a service is named, the AWS equivalent follows as `(AWS: …)`.

## The one idea

**The platform guarantees what the LLM can't be trusted to get right.**

| Concern | Guaranteed by the platform, not by generated code |
|---|---|
| Login | Private ingress enforces Entra ID (AWS: IAM Identity Center) before any request reaches an app |
| Data access | Data service + Postgres row-level security compiled from the app's entity spec |
| Schema changes | Platform diffs entity specs and generates migrations; the LLM never writes SQL |
| Secrets | Key Vault (AWS: Secrets Manager) injects at runtime; none in code, sandbox or prompts |
| Dependencies | Allowlisted internal registry only; no public npm, no CDN scripts |
| Running untrusted code | Hyper-V-isolated sandboxes (AWS: Firecracker microVMs) with registry-only egress |

So a wrong LLM output stays a quality problem and never becomes a security incident.

## Headline numbers

| | |
|---|---|
| Design point | 20k builders · 2k daily active · ~200 concurrent sessions · ~5k published apps (10× headroom) |
| LLM spend, template-first | **~$166k / year** (vs ~$431k without templates) — [`cost-model/`](cost-model/cost_model.py) |
| Cost of a new app | ~$0.0004 (template) · ~$0.035 (template + generators) · ~$0.52 (from scratch) |
| SLOs | Preview p50 < 10s on template paths · ≥ 90% generation success · 99.9% published apps |

## How to read this repo

| If you have | Read |
|---|---|
| 5 minutes | This README + [design.md §0 Summary](docs/design.md#0-summary) (decisions, rejected alternatives, Azure ↔ AWS glossary) |
| 30 minutes | [docs/design.md](docs/design.md) §4-13 (architecture, agent, sandbox, data, security, cost, lifecycle, SLOs, rollout) |
| A security hat on | [docs/threat-model.md](docs/threat-model.md) (STRIDE per trust boundary) + design.md §9 |
| An architect hat on | [docs/adr/](docs/adr/README.md) (10 decisions with options considered) + [contracts/](contracts/) |
| A finance hat on | `python3 cost-model/cost_model.py`, then change the assumptions and rerun |

## Repo map

```
docs/
  design.md                 system design: the source of truth (20+ Mermaid diagrams)
  adr/                      10 architecture decision records
  threat-model.md           STRIDE per trust boundary, mapped to design.md §9 controls
  research/lovable.md       how Lovable works and scaled (input to the design)
contracts/
  entity-spec.schema.json   app data model: drives generators, entity API, migrations and RLS
  data-service.openapi.yaml entity API for generated apps
  agent-tools.json          Claude tool definitions exposed to the coding model
  sandbox.ts                thin sandbox interface (ACA sessions <-> Kata fallback)
  template.schema.json      template manifest (template.json)
cost-model/cost_model.py    scale assumptions -> $/app, $/year (self-checking)
evals/sample-prompts.yaml   sample eval cases, scoring and merge gate
```

## Validation

Everything here is checked, not just written:
- All Mermaid diagrams render (`@mermaid-js/mermaid-cli`).
- JSON Schemas are valid (Draft 2020-12), their examples validate, and negative cases (unknown field type, missing stable ID, enum without values) are rejected.
- OpenAPI spec lints clean with Redocly (only the license warning, as this is private).
- `sandbox.ts` type-checks under `tsc --strict`.
- `cost_model.py` runs its own assertions (rung costs ordered, doc figures in range, known-price check) before printing.

## Status

Design accepted for presentation (2026-12-21). Next: a 2-week spike on the two biggest risks (sandbox egress lockdown; RLS + entity API under pen test), then a pilot with one business unit, per [design.md §13](docs/design.md#13-rollout-team-and-phasing).
