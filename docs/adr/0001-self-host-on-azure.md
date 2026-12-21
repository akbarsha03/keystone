# ADR-0001: Self-host Keystone in the firm's Azure tenant

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): Azure now supplies VMs, disks and network only; everything above runs as open-source components on Kubernetes.
- **Date:** 2026-12-21

## Context

Keystone generates and runs code that touches firm and client data. The research prototype (managed E2B, Supabase, Vercel, public Anthropic API) would move code, prompts and data outside the tenant.

## Options considered

1. **Managed SaaS everywhere**: fastest to build; fails data residency and client confidentiality obligations.
2. **Hybrid** (self-host all but the LLM via public API): still sends code and prompts to a third party outside the enterprise contract.
3. **Fully self-hosted on Azure** (AWS: same pattern on EKS): matches the firm's Microsoft estate (Entra, M365).

## Decision

Fully self-host on Azure: AKS (AWS: EKS) for the platform, Entra ID (AWS: IAM Identity Center) for SSO, private networking only. A local Docker sandbox is allowed for developer prototyping only.

## Consequences

- We own uptime and patching of the platform services; managed services (ACA sessions, Postgres Flexible, Service Bus) keep that small.
- Every external dependency must be reachable via Private Link (AWS: PrivateLink).
