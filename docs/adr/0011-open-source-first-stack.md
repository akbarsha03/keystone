# ADR-0011: Open-source-first stack

- **Status:** Accepted, amended by [ADR-0015](0015-managed-llm-apis.md): open source end to end *except the LLM*, which is consumed as a managed API behind LiteLLM
- **Date:** 2026-12-21

## Context

Product direction is full sovereignty and portability: no third-party processor for code, prompts or data, and no dependence on one cloud's managed services. The earlier design used managed Azure services and custom-built components for several layers.

## Options considered

1. **Managed services + custom components** (previous design): least to operate; cloud lock-in, more custom code to own.
2. **Open source for logic, managed for state**: portable logic, still tied to the cloud's databases, storage and LLM.
3. **Open source end to end, including the LLM**: maximum sovereignty and portability; we run the stateful systems and the GPU fleet.

## Decision

Open source end to end. Azure supplies VMs, disks and network only (AWS: the same). Custom-built components are replaced by proven projects: PostgREST (entity API), Atlas (migrations), Temporal (workflows), Envoy Gateway + Keycloak (login), OPA (policy), Tekton + Chains (build and provenance), Forgejo (git), Verdaccio + Harbor (registries), CloudNativePG, Rook-Ceph, OpenBao, Valkey, Cilium, OpenTelemetry/Prometheus/Jaeger/OpenSearch/Grafana, Langfuse, promptfoo, Plop/ts-morph. Custom code is limited to the product: workflows, spec compiler, tools, Rego policies, templates, UI. Entra ID stays as the upstream corporate IdP.

## Consequences

- About two more engineers (data platform/SRE) to run the stateful systems; see design.md §13. (ML infrastructure was dropped with ADR-0015.)
- Same Helm charts run on AKS, EKS or on-prem; the cloud becomes a commodity.
- Licences reviewed by the OSPO: Grafana (AGPL) and Forgejo (GPL-3) used unmodified, with permissive fallbacks.
- Earlier ADRs keep their architectural decisions; only the implementing technology changes (see amended statuses).
