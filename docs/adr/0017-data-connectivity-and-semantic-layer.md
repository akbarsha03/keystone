# ADR-0017: Query data in place through certified connectors and a semantic layer

- **Status:** Accepted
- **Date:** 2026-12-21

## Context

Data apps read the firm's existing platforms: Databricks, Snowflake, Microsoft Fabric / Synapse, SQL Server / Oracle read replicas, and Excel uploads. Finance numbers have to be right, consistent across apps, and visible only to people entitled to them.

## Options considered

1. **Copy data into Keystone**: simple queries; duplicates regulated data, breaks freshness and residency, and bypasses the platforms' own access controls.
2. **Let the model write raw SQL against any table**: flexible; inconsistent metric definitions, injection and runaway-cost risk.
3. **Query in place through a semantic layer**, with certified connectors and the viewer's own identity.

## Decision

Option 3.

- **Certified connector catalog**, owned by the data platform team. Each connector = a driver (**Trino** connector or **ADBC / Arrow Flight SQL**), credentials in **OpenBao**, and an **MCP server** that gives the agent read-only tools (`list_metrics`, `describe_dataset`, `preview_query`). Builders pick from the catalog; they can't add connectors. v1: Databricks, Snowflake, Fabric, Postgres / SQL Server replicas, Excel / SharePoint upload, Keystone Postgres.
- **Semantic layer: Cube** (Apache-2 core). Metrics and dimensions are defined once, reviewed by finance data stewards, and reused by every app. Cube handles result caching and pre-aggregations and is the only query path for published apps.
- **What the model may write:** metric queries against Cube. Raw SQL only at T0-T1, only against catalog-certified tables, parsed with **SQLGlot**: SELECT only, allowlisted tables, a LIMIT, cost checked with EXPLAIN first. Promoting a T1 app to T2+ means turning its SQL into reviewed Cube metrics.
- **Identity:** an interactive viewer queries **as themselves** (OAuth on-behalf-of token exchange via Keycloak to Databricks / Snowflake / Fabric), so Unity Catalog, Snowflake or Fabric row and column policies apply. Scheduled jobs use **one service principal per app**, whose grants are approved at publish.
- **Catalog metadata** (descriptions, owners, PII tags, lineage) comes from **OpenMetadata**, synced from Unity Catalog / Purview, and feeds the agent's context.
- **The LLM never sees result rows by default**: it gets schemas, metric definitions and at most a few sample rows when classification allows. The renderer binds query results to components directly.

## Consequences

- One definition per metric across apps; every number can show its metric, query, source and as-of time.
- Data stays in place; Keystone holds only caches with TTLs and the functional-app store.
- Warehouse compute becomes the larger running cost (~$0.48M/yr vs ~$0.08M/yr LLM at year 1); Cube caching and per-app refresh budgets are the levers, with showback per BU.
- On-behalf-of auth must be proven per platform in the spike; where it isn't available, a per-app service principal with row filters applies, and the app is capped at T1.
- The semantic layer needs owners: finance data stewards certify metrics (operating model, design.md §13).
