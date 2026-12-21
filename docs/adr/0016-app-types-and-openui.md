# ADR-0016: Two app types, rendered with OpenUI by default

- **Status:** Accepted. Amends [ADR-0004](0004-shared-data-service.md) and [ADR-0008](0008-git-repo-per-app.md).
- **Date:** 2026-12-21

## Context

What staff actually build is mostly **dashboards and trend analysis** over the firm's data, plus **input systems** (forms, data capture, approvals). Audiences include finance heads and, later, their customers. Generating a full Next.js app for each is slow, costly, and makes every app an untrusted code base.

## Options considered

1. **Generate Next.js code for every app** (previous design): maximum freedom; every app is untrusted code that needs a sandbox, a supply chain and a clean build.
2. **Declarative generative UI**: the model writes a view in **OpenUI Lang** (or A2UI), rendered only by components we own. Fewer tokens, no generated code in the UI.
3. **Buy BI** (Power BI Copilot, Databricks AI/BI Genie, Snowflake Cortex Analyst): good for analysts inside one platform; doesn't cover input apps, cross-platform data, or our publish governance (see the Power BI overlap risk in design.md §14).

## Decision

Two app types, three rendering variants:

| | Data app | Functional app |
|---|---|---|
| Purpose | Dashboards, trends, reports | Input systems: forms, capture, approvals |
| Data | Firm's warehouse / lakehouse, queried in place through the semantic layer (ADR-0017) | Keystone Postgres via PostgREST (ADR-0004), synced to the lakehouse |
| Default rendering | **OpenUI Lang** on `@corp/ui` charts, tables, KPI cards, filters | **OpenUI Lang** on `@corp/ui` forms, tables, approvals |

- **OpenUI Lang** (Thesys, open source) is the default. The model chooses and arranges components from our catalog; it never emits React, HTML or script. Data is bound by query reference: **the LLM never handles the numbers**.
- **CopilotKit + AG-UI** (MIT) adds an optional "ask this dashboard" copilot inside a published app, limited to registered components and the viewer's own entitlements.
- **Next.js code generation** stays as the **custom app** variant for what the catalog can't express, using the existing sandbox, gates and eject path.
- Every app is still a Forgejo repo: an OpenUI app's repo holds its view files, query and metric references, pipeline spec and entity spec.

## Consequences

- Most apps contain no generated code: no sandbox, npm supply chain or clean JS build for them; preview renders in the trusted runtime.
- OpenUI turns cost ~2.7× less than Next.js turns ([cost model](../../cost-model/cost_model.py)).
- The component catalog becomes a product: chart types, accessibility, number formatting, export. Missing components are the main reason to fall back to Next.js; their usage drives the catalog roadmap.
- The untrusted surface moves to the **data layer** (generated SQL and pipeline specs): see ADR-0017 and ADR-0018.
