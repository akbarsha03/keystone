# ADR-0019: T4 external tier for sharing data apps with clients

- **Status:** Accepted (design now; ship after the internal pilot)
- **Date:** 2026-12-21

## Context

Finance heads want to share some dashboards with their customers (the firm's clients). Exposing apps outside the firm raises identity, data-segregation, independence and confidentiality requirements that internal tiers don't cover.

## Decision

A **T4 "external"** publish tier:

- **Read-only data apps only.** No functional (write) apps, no Next.js variant, no copilot for external viewers in v1.
- **Identity:** Entra External ID (B2B guests) federated through Keycloak; MFA required; access expires by default.
- **Segregation:** a per-client row-level policy in the semantic layer (Cube security context keyed on the client ID claim) plus a dedicated per-client schema for extracts; one client can never see another's rows.
- **Independence and ethical walls:** the publishing engagement must own the data; sharing is checked against the firm's independence and conflict systems before approval.
- **Approval:** data owner + security + engagement partner sign-off; quarterly access recertification.
- **Exposure:** a separate external gateway host with WAF and rate limits; exports watermarked and labelled with Purview sensitivity labels.

## Consequences

- Shipped only after the internal tiers have run for a quarter without a gate escape.
- Adds penetration testing of the external surface before launch, and client-facing support and SLAs.
