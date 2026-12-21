# Research: how Lovable works (input to the Keystone design)

## 1. What Lovable offers

Lovable turns a chat prompt into a working full-stack web app with a live preview. It started as the open-source **GPT Engineer** (spring 2023). By Nov 2026 it reported 70M+ projects created.

| Area | Capability |
|---|---|
| Generation | Prompt → React + Vite + TypeScript + Tailwind + shadcn/ui app |
| Modes | **Agent mode** (edits and verifies on its own), **Chat/Plan mode** (discuss before editing) |
| Preview | Live dev server with hot reload, shown in an iframe next to the chat |
| Editing | Chat edits, visual select-and-edit, direct code view |
| Backend | **Lovable Cloud** (managed, built on Supabase: Postgres, Auth, Storage, Edge Functions) or bring your own Supabase |
| Integrations | GitHub two-way sync, Stripe, MCP access from Claude Code / Cursor |
| Ship | One-click publish to `*.lovable.app`, custom domains |
| Team | Multiplayer workspaces, security scan, SEO tab, version history / restore |
| Billing | Credit-based plans (every AI message costs credits) |

```mermaid
mindmap
  root((Lovable))
    Build
      Prompt to app
      Agent mode
      Plan / Chat mode
      Visual edit
      Code view
    Run
      Live preview sandbox
      Hot reload
      Version history
    Backend
      Lovable Cloud
      Supabase DB + Auth
      Edge functions
      Stripe
    Ship
      Publish to lovable.app
      Custom domain
      GitHub sync
    Team
      Multiplayer
      Security scan
      Credits billing
```

---

## 2. How Lovable is likely built

Facts below come from Lovable's engineering blog and Modal's case study. Where a piece isn't public, it's marked *(inferred)*.

### Key public facts

- **Opinionated stack.** Greenfield apps only, one fixed stack (React/Vite/Tailwind/shadcn + Supabase). An early stack-picker was removed. Fewer choices mean the LLM gets it right more often.
- **Agent design was simplified on purpose.** A multi-agent async system was built and then mostly deleted because agents went down rabbit holes. By late 2024 the main flow was **one model response** that wrote files using XML-like tags (`<lov-write>`), parsed after generation, with no open-ended tool loop. Agent mode with tools came later, once tool calling got reliable.
- **Context selection by small models.** Fine-tuned tiny LLMs choose which files the main coding model needs to see.
- **Knowledge files + RAG instead of fine-tuning.** Short docs that describe common mistakes are retrieved into the prompt. An internal "Stack Overflow" of problems and fixes cut stuck-user rate by about 5%.
- **Sandboxes.** Each session runs in an isolated sandbox that keeps the files and a dev server alive, so edits hot-reload without a full build. They moved from a VM provider to **Modal Sandboxes** (orchestration code went from about 15k lines to about 700). Peaks reached 20k concurrent sandboxes and about 1M sandboxes a day.
- **Stateful snapshots.** Memory, CPU and disk are checkpointed. An internal framework ("Camille") forks and merges whole running machines, so agents can try several approaches in parallel.
- **OJ dev server (2026).** A Rust replacement for the Vite dev server (built on Rolldown + Oxc). Median time to a usable preview fell from 17.4s to 8.0s, sandbox acquisition from 14.5s to 3.0s, and memory use dropped about 6.5x.
- **Realtime.** The frontend moved off Firestore to their own realtime service (Nov 2026).

### Inferred high-level architecture

```mermaid
flowchart LR
    U[User browser] -->|chat / SSE| WEB[Web app<br/>Next/React SPA]
    WEB --> API[API gateway<br/>auth, credits, rate limit]
    API --> ORCH[Agent orchestrator]

    subgraph AI[AI layer]
        CTX[Context selector<br/>small fine-tuned LLM]
        RAG[(Knowledge files<br/>+ fix database)]
        LLM[Frontier coding LLM<br/>Claude / GPT / Gemini]
    end

    ORCH --> CTX --> LLM
    RAG --> LLM
    LLM -->|file ops stream| ORCH

    subgraph SBX[Sandbox fleet - Modal]
        S1[Sandbox<br/>files + OJ/Vite dev server]
        SNAP[(Snapshots<br/>fork / restore)]
    end

    ORCH -->|write files, run tsc| S1
    S1 <--> SNAP
    S1 -->|encrypted tunnel| PREV[Preview proxy<br/>*.lovableproject.com]
    PREV --> U

    ORCH --> DB[(Postgres<br/>projects, messages, versions)]
    ORCH --> GIT[(Git storage<br/>per-project repo)]
    GIT <--> GH[GitHub sync]

    API --> RT[Realtime service<br/>multiplayer]

    PUB[Publish pipeline<br/>vite build] --> CDN[CDN / edge<br/>*.lovable.app]
    GIT --> PUB

    S1 -.-> SUPA[Lovable Cloud / Supabase<br/>user app's DB + auth]
    CDN -.-> SUPA
```

### Request lifecycle (one prompt → updated preview)

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as Web UI
    participant API as API / Orchestrator
    participant CTX as Context selector
    participant LLM as Coding LLM
    participant SB as Sandbox
    participant DB as Postgres + Git

    User->>UI: "Add a login page"
    UI->>API: POST /chat (SSE)
    API->>API: auth, deduct credits
    API->>SB: acquire or resume sandbox (snapshot)
    API->>CTX: file tree + prompt
    CTX-->>API: relevant files
    API->>LLM: system prompt + knowledge + files + history
    loop streaming
        LLM-->>API: text + file ops (write / edit / delete)
        API-->>UI: stream tokens + file status
        API->>SB: apply file op
        SB-->>UI: HMR update in preview iframe
    end
    API->>SB: tsc / lint check
    alt errors
        API->>LLM: errors → self-fix pass
    end
    API->>DB: commit version, save message
    API-->>UI: done
```

---

## 3. Scaling challenges and how they likely solved them

```mermaid
flowchart TD
    C1[Sandbox cold start slow<br/>14.5s acquire] --> S1[Warm pools + memory snapshots<br/>+ OJ Rust dev server → 3.0s]
    C2[Dev server RAM heavy<br/>Vite > 1.5GB on big apps] --> S2[OJ: one Rust binary,<br/>~6.5x less memory]
    C3[Provider outages / scale limits<br/>VM platform] --> S3[Migrated to Modal Sandboxes<br/>15k → 700 LOC, 20k concurrent]
    C4[Traffic spikes<br/>250k apps in 48h promo] --> S4[Elastic serverless sandboxes<br/>+ per-user queues / rate limits]
    C5[LLM cost + latency<br/>huge contexts] --> S5[Small-model context selection<br/>+ prompt caching + credits]
    C6[LLM provider limits / outages] --> S6[Multi-provider routing<br/>Anthropic / OpenAI / Google]
    C7[Agents loop / get stuck] --> S7[Constrained tool chain,<br/>knowledge RAG, fix database]
    C8[Bad generated code] --> S8[Incremental tsc in sandbox<br/>+ auto self-fix pass]
    C9[Running untrusted code] --> S9[gVisor/microVM isolation,<br/>egress limits, separate preview domain]
    C10[Realtime fan-out at scale<br/>Firestore limits/cost] --> S10[Own realtime service]
    C11[Try many approaches safely] --> S11[Fork/merge whole machines<br/>Camille]
```

| Challenge | Why it hurts | Fix |
|---|---|---|
| Sandbox cold start | Users wait before they see anything | Warm pool, memory snapshots, Rust dev server |
| Memory per sandbox | Cost grows linearly with ~1M sandboxes/day | OJ dev server, idle sandboxes hibernate to snapshot |
| Vendor risk | A provider outage takes the whole product down | Modal migration, keep orchestration thin |
| LLM spend | Each message sends a large context | Context selection, prompt caching, credit pricing |
| Code quality | Broken builds mean users churn | Fixed stack, knowledge RAG, type-check + self-fix loop |
| Security | Running LLM-written code | Isolated sandboxes, preview on a separate domain, security scan |

---

## Sources

- [How we built Lovable and why we keep rebuilding it](https://lovable.dev/blog/how-we-built-lovable-and-why-we-keep-rebuilding-it)
- [Modal: Lovable case study](https://modal.com/blog/lovable-case-study)
- [Faster previews, powered by OJ](https://lovable.dev/blog/faster-previews-oj)
- [Lovable docs](https://docs.lovable.dev/llms.txt) · [Changelog](https://docs.lovable.dev/changelog.md) · [Lovable Cloud](https://docs.lovable.dev/integrations/cloud.md)
- [AI Agent Index: Lovable](https://theaiagentindex.com/agents/lovable)
- [Lovable review 2026 (DEV)](https://dev.to/jovan_chan_9500711396d4e6/lovable-review-2026-full-stack-react-apps-the-20-plan-and-why-credits-go-faster-than-you-think-2dcm)
- [Build your own AI app builder (freeCodeCamp)](https://www.freecodecamp.org/news/build-your-own-ai-app-builder-with-next-js-aws-and-sandboxes/)
- [Build your own Lovable on Upstash Box](https://upstash.com/blog/build-your-own-lovable)
