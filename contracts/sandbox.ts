/**
 * Keystone sandbox interface (design.md §7).
 *
 * Kept deliberately thin so the runtime can be swapped without touching the
 * orchestrator: kubernetes-sigs/agent-sandbox + Kata Containers (default) <->
 * self-hosted E2B on Firecracker (fallback). Same on AKS or EKS; Kata needs
 * nested-virt nodes (Azure Dv5/Ev5; AWS: .metal instances).
 * agent-sandbox owns pools and lifecycle (SandboxTemplate, SandboxWarmPool,
 * SandboxClaim), so this adapter stays a few hundred lines.
 */

export type SessionId = string & { readonly __brand: "SessionId" };
export type ProjectId = string & { readonly __brand: "ProjectId" };
export type UserId = string & { readonly __brand: "UserId" };

/** Commands are an allowlist, never a free-form shell. */
export type AllowedCommand =
  | { kind: "install" } // npm ci --ignore-scripts against the internal registry
  | { kind: "typecheck" } // tsc --noEmit
  | { kind: "lint"; fix: boolean } // eslint [--fix]
  | { kind: "build" } // vite build
  | { kind: "dev-server" }; // start/ensure Vite dev server on :5173

export interface ExecResult {
  exitCode: number;
  stdout: string; // truncated to a fixed cap
  stderr: string;
  durationMs: number;
}

export interface SignedUrl {
  url: string; // https://p-{project}.keystone-preview.net/?t=...
  expiresAt: Date; // short-lived (~60s); Envoy ext_authz swaps it for a preview-only cookie
}

export interface Limits {
  vcpu: number; // default 2
  memoryMb: number; // default 4096
  diskMb: number; // default 10240
  execTimeoutMs: number; // default 30 min
  idleTimeoutMs: number; // default 15 min
}

export interface Sandbox {
  /** SandboxClaim against a SandboxWarmPool built from the pre-baked template image (in Harbor). */
  boot(project: ProjectId, templateRef: string, limits?: Partial<Limits>): Promise<SessionId>;

  /** Bring a session back for a project: reuse if alive, else boot + checkout the given commit. */
  resume(project: ProjectId, commitSha: string): Promise<SessionId>;

  /** Path is validated by the caller AND here: must resolve inside /workspace. */
  writeFile(id: SessionId, path: string, content: string): Promise<void>;
  readFile(id: SessionId, path: string): Promise<string>;
  deleteFile(id: SessionId, path: string): Promise<void>;

  exec(id: SessionId, cmd: AllowedCommand): Promise<ExecResult>;

  /** Signed preview URL for one user; served via the preview proxy, never directly. */
  previewUrl(id: SessionId, user: UserId): Promise<SignedUrl>;

  /**
   * Durable state is git (one commit per AI turn), so a snapshot is a commit of
   * /workspace. Memory snapshots are a later optimisation, not a dependency.
   */
  snapshot(id: SessionId, message: string): Promise<{ commitSha: string }>;

  release(id: SessionId): Promise<void>;
}
