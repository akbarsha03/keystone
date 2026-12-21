# ADR-0020: Retrieval (RAG) with structure-aware chunks and a permission pre-filter

- **Status:** Accepted
- **Date:** 2026-12-21

## Context

The agent, the in-app copilot and document-grounded apps all need retrieval over three corpora:

1. **Data catalog**: metrics, datasets, columns, glossary terms and lineage from OpenMetadata and Cube (~1-5M chunks). Grounds "revenue by region" in the right certified metric.
2. **Templates and components**: template context cards and `@corp/ui` component docs (~1k chunks).
3. **Documents**: certified document collections such as finance policies, accounting manuals, board-pack commentary and engagement deliverables on SharePoint / OneDrive (unbounded). Lets a dashboard explain its numbers and lets staff build document-grounded apps.

Permissions are the hard part. A table name like `client_x_restructuring_fees` or a document title can be confidential by itself, so retrieval must hide **existence**, not only content.

## Options considered

1. **Fixed-size chunks in a separate vector database, filtered after search**: simple; post-filtering loses recall (the top-k were forbidden) and leaks through counts and timing; a second store and a second permission mechanism.
2. **Search the platforms' own APIs at query time** (Unity Catalog search, SharePoint search): always-current permissions; no shared ranking across sources, slow, uneven quality.
3. **Structure-aware chunks with permission metadata in pgvector, filtered inside the database by row-level security, re-checked on read.**

## Decision

Option 3.

- **Chunk by structure.** Catalog: one chunk per metric, glossary term and dataset; columns in groups of up to ~40 with the table description. Documents: layout-aware parsing (**Docling**, MIT) into heading sections of ~500-800 tokens with ~10% overlap; tables and lists kept whole; heading path kept on each chunk.
- **Every chunk carries metadata:** `source_id`, `source_version`, `allowed_principals[]` (Entra groups and service principals copied from the source's ACL), `classification` and Purview sensitivity label, `stamp`, `owner`, `acl_version`, `indexed_at`.
- **Index:** an Airflow indexer reads change events (OpenMetadata, Cube, Microsoft Graph change notifications for SharePoint), re-chunks and re-embeds only what changed, and reconciles nightly. Deletes and permission changes propagate on the same path.
- **Embeddings** go through LiteLLM, so classification routing applies (Confidential text is never embedded via OpenRouter). The model is pinned; a model change is a full rebuild into a new index, then a switch-over.
- **Store: pgvector on CloudNativePG**, with Postgres full-text search for hybrid retrieval. **Row-level security** on the chunk table enforces `allowed_principals && caller_principals`, classification ceiling and stamp **inside the search** (filtered HNSW with iterative scans), so forbidden chunks are never candidates. **At 10× (~50M chunks) the path is OpenSearch k-NN** (already run for logs), with document-level security and the same metadata.
- **Query:** router rewrites the query → hybrid BM25 + vector, pre-filtered → reciprocal rank fusion → rerank → **re-check access against the source for the final top-k** (closes the ACL sync lag) → results enter the prompt as fenced, untrusted data with citations.
- **Scope at query time:** the agent inside a project sees only the project's bound sources and collections; discovery search sees what the builder can access; the copilot searches as the viewer.
- **Document text does reach the model** (unlike warehouse rows), but only text the caller may read, routed by its classification. Documents with encryption-based protection (Purview "restricted") are not indexed.

## Consequences

- One permission mechanism (RLS) for app data and retrieval; one store we already operate.
- ACL sync lag is bounded by change notifications plus the re-check on read; nightly reconciliation catches missed events.
- Embeddings are classified like their source and live in the stamp; erasure requests delete chunks and embeddings.
- Retrieval quality and permission safety are both eval-gated: recall@10 on golden questions, and permission-leak tests that fail the build on any forbidden chunk.
- Cost is small: initial embedding of ~3M chunks is tens of dollars; ongoing re-embedding and query embeddings stay well under $10k/yr ([cost model](../../cost-model/cost_model.py)). Retrieved context adds input tokens to copilot answers, which the cost model counts.
