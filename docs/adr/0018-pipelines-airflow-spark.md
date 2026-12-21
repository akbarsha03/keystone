# ADR-0018: Pipelines: our Airflow orchestrates, compute runs where the data lives

- **Status:** Accepted
- **Date:** 2026-12-21

## Context

Some data apps need heavy transformation (joins over billions of rows, period roll-ups, reconciliations) before anything can be shown. That means scheduled jobs, typically Apache Airflow driving Apache Spark.

## Options considered

1. **Run Spark ourselves for everything**: one model; moves the firm's data into our compute and duplicates their platform.
2. **Use each platform's own scheduler** (Databricks Workflows, Fabric pipelines): native; a different model per platform, outside our publish governance.
3. **Our Airflow orchestrates; compute is pushed to the platform that holds the data.**

## Decision

Option 3.

- **Airflow** (Apache-2) runs in the stamp. DAGs are **compiled from a pipeline spec**, never written freehand: the model writes a spec (sources, SQL or dbt transforms, schedule, outputs) and our DAG factory compiles it. Same rule as the entity spec: the model writes specs, the platform writes the code that runs.
- **Compute goes to the data**: Databricks Jobs, Fabric Spark, or (AWS: EMR) on locked-down job clusters with cluster policies. **Spark on Kubernetes** (Spark operator) in the stamp is only for sources without compute of their own (uploads, Postgres).
- **Transforms are SQL first** (Spark SQL, dbt). PySpark steps only come from CoE-reviewed templates.
- **Outputs** are Delta / Iceberg tables in a per-app schema in the firm's lakehouse, registered in Cube and OpenMetadata.
- **Data quality gates**: dbt tests and reconciliation checks (row counts, control totals against the source) must pass before a run's output is published; otherwise the app shows the last good data with a staleness banner.
- **Governance**: a pipeline is untrusted code. Specs are validated and dry-run on a sample; scheduled runs at T2+ need approval; runs use the app's service principal; each run has a cost budget.

## Consequences

- One orchestration, audit and approval model across platforms.
- Scheduled pipelines are the largest cost line (~$0.44M/yr in the cost model); budgets, schedule limits per tier and showback are required.
- Airflow becomes a platform dependency: HA scheduler, metadata DB on CloudNativePG, upgrades by the data platform team.
