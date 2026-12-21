# ADR-0007: One shared host for all published apps

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): The shared-host decision stands; Ceph RGW + Envoy Gateway (OIDC via Keycloak) replace Blob + the managed ingress.
- **Date:** 2026-12-21

## Context

~5k published apps must be served privately, behind Entra login, with a strict CSP and instant rollback.

## Options considered

1. **One Azure Static Web App per app**: simple per app; 5k resources, subscription limits, login configured per app.
2. **Blob Storage (AWS: S3) + one private ingress** that enforces Entra login (AWS: internal ALB with OIDC auth).

## Decision

Shared host: built artifacts in Blob under apps/{id}/{version}/, served through one private ingress on *.apps.keystone.corp that authenticates every request with Entra before it reaches the app and sets the CSP. Publishing and rollback are atomic pointer changes.

## Consequences

- Apps contain no login code, so the LLM can't get auth wrong.
- The ingress is a shared critical component; it is part of the 99.9% SLO.
