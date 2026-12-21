# ADR-0008: Version every app in its own git repo

- **Status:** Accepted, amended by [ADR-0011](0011-open-source-first-stack.md): The repo-per-app decision stands; Forgejo is the git host. Amended by [ADR-0016](0016-app-types-and-openui.md): an OpenUI app's repo holds view files, query and metric references, pipeline spec and entity spec instead of React code.
- **Date:** 2026-12-21

## Context

Versions must support restore, template upgrades to existing apps, engineer export, and audit.

## Options considered

1. **JSON snapshots of the file map in Postgres**: simple; upgrades and export become custom code.
2. **One git repo per app** in Azure DevOps Repos / Gitea (AWS: GitLab / Gitea on EKS).

## Decision

Git repo per app, one commit per AI turn with the prompt as the message. Postgres keeps version metadata (number, commit SHA, message ID). Eject is one-way (design.md §11): the engineer clones into the normal SDLC and the Keystone app becomes read-only.

## Consequences

- Template upgrades become merges or merge requests.
- Audit trail is tamper-evident.
- Two-way sync is deferred: off-platform edits would bypass every platform guarantee.
