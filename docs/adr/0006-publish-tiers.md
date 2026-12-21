# ADR-0006: Tiered publish governance (T0-T3)

- **Status:** Accepted, amended by [ADR-0019](0019-external-audience-tier.md): adds a T4 external tier; and by [ADR-0018](0018-pipelines-airflow-spark.md): scheduled pipelines at T2+ need approval.
- **Date:** 2026-12-21

## Context

Builders can't judge risk. Apps vary from a personal to-do list to firm-wide tools holding client data.

## Options considered

1. **Everyone can publish anything after automated gates**: fast; no accountability for sensitive data.
2. **Every publish reviewed by security**: safe; doesn't scale to 5k apps.
3. **Tiers keyed on data classification and audience.**

## Decision

T0 private (no gate), T1 team + Public/Internal data (automated gates), T2 BU-wide or Confidential (gates + owner + manager approval), T3 client data/PII or firm-wide (gates + security/CoE review + data-protection sign-off). Classification is declared at project creation and enforced from the entity spec.

## Consequences

- Review effort concentrates on the few apps that matter.
- A field tagged PII forces the app to T2 or above.
