# ADR-0013: Run generated code in agent-sandbox + Kata microVMs

- **Status:** Accepted
- **Date:** 2026-12-21

## Context

Supersedes ADR-0003 (ACA dynamic sessions) under ADR-0011. Peak ~200 concurrent sandboxes; untrusted code needs VM-level isolation and registry-only egress.

## Options considered

1. **ACA dynamic sessions** (managed): no longer fits the open-source stack.
2. **Self-hosted E2B** (Apache-2, Firecracker): purpose-built; self-hosting targets GCP/AWS first.
3. **kubernetes-sigs/agent-sandbox + Kata Containers**: Kubernetes-native sandbox, warm pool and claim resources; microVM per pod.

## Decision

agent-sandbox + Kata (Cloud Hypervisor) on nested-virt node pools (Azure Dv5/Ev5; AWS: .metal instances), Cilium FQDN egress policy allowing the internal registry only. Self-hosted E2B is the fallback behind the same Sandbox interface.

## Consequences

- agent-sandbox is young: the spike exercises warm pools, claims and failure handling.
- Sandbox nodes are a separate pool from platform and GPU nodes.
- Durable state stays in git, so losing a sandbox loses nothing.
