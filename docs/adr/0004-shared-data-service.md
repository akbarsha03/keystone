# ADR-0004: Shared data service: schema per app, entity API, RLS

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): The schema-per-app + RLS decision stands; the entity API is now PostgREST configured by the spec compiler, Postgres runs on CloudNativePG. Amended by [ADR-0016](0016-app-types-and-openui.md): this service now backs **functional apps**; data apps query the firm's platforms through the semantic layer (ADR-0017).
- **Date:** 2026-12-21

## Context

Internal tools need stored data and login. Builders are non-technical and generated code is untrusted, so data access must be safe regardless of what the LLM writes. ~5k apps in year 1.

## Options considered

1. **Frontend-only apps**: too limited for internal tools.
2. **Database per app** (Lovable Cloud style): strong isolation; 5k databases is heavy to run and costly.
3. **Shared tables keyed by app_id**: cheap; all isolation rests on one WHERE clause.
4. **Schema per app in shared Postgres Flexible clusters** (AWS: RDS / Aurora PostgreSQL) with a generic entity API.

## Decision

Schema per app (dev and prod schemas), ~500 per cluster, generic entity API driven by the entity spec (contracts/entity-spec.schema.json), accessed only via @corp/data-client with the user's Entra token. RLS policies are compiled from the spec. No database credentials in generated code.

## Consequences

- No custom server-side logic in v1; a later functions tier adds it.
- The data API is on the critical path of every published app and carries the 99.9% SLO.
- RLS compiler and entity API need property tests and a pen test before T2 apps.
