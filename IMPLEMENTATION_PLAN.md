# OPRYN — Implementation Plan & Checklist

## Phase 1: Repository Audit
- [x] Inspect frontend pages, layouts, routing, and `src/lib/api.ts`
- [x] Inspect build/lint configs (`package.json`, `vite.config.ts`, `vercel.json`, `.oxlintrc.json`)
- [x] Verify local toolchain (`python3`, `node`, `npm`, `git` remote)
- [x] Produce `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `SECURITY.md`, `DEPLOYMENT_PIPELINE.md`, `DATABASE_SCHEMA.md`

## Phase 2: Functional Control Plane (Completed)
- [x] Backend package structure (`backend/app/...`) with FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2
- [x] Normalized database models + initial Alembic migration (Users, Orgs, Memberships, Projects, GitHubRepos, Deployments, BuildJobs, RepairAttempts, Patches, Domains, EnvVars, RuntimeInstances, Logs, AuditEvents, UsageMetrics)
- [x] Envelope encryption service for environment variable secrets + log redaction helper
- [x] Authentication module (GitHub OAuth flow + secure session cookies + dev sign-in fallback gated by `ENVIRONMENT=development`)
- [x] Tenant-scoped CRUD APIs:
  - `/api/auth/*` (login, callback, me, logout)
  - `/api/projects/*` (list, create, get, update, delete, ZIP upload, GitHub import)
  - `/api/projects/{id}/env` (set/list masked/delete env vars)
  - `/api/projects/{id}/deployments` (trigger deploy, list, get, logs, rollback, cancel)
  - `/api/domains/*` (availability check, slugify, reserved check)
- [x] Connect frontend (`src/lib/api.ts`, `DashboardPage`, `NewProjectPage`, `DeploymentPage`, `DashboardLayout`) to real backend APIs
- [x] Automated backend tests (`pytest`) covering auth, tenant isolation (IDOR prevention), secrets masking, domain slug/reserved validation, and deployment lifecycle

## Phase 3: Basic Deployment Pipeline (Completed)
- [x] Source ingestion (ZIP extraction with zip-slip protection + GitHub shallow clone)
- [x] Static codebase analyzer (React + Vite, Next.js, Node/Express, Python/FastAPI/Flask detection)
- [x] Build runner + immutable SHA-256 artifact storage + local runtime adapter
- [x] Real build/runtime/verify log capture, SSE streaming, `/preview/{slug}` proxy, and stop/cancel controls

## Phase 4: Sandbox Infrastructure (Completed)
- [x] Sandbox interface (`SandboxProvider`: `FirecrackerSandboxProvider`, `GVisorSandboxProvider`, `LocalDevSandboxProvider`)
- [x] Resource limits (`SandboxLimits`: CPU, RAM, disk quota, PID limit, execution timeout)
- [x] SSRF & private-IP/metadata egress validation (`validate_outbound_host`) + patch path traversal guard (`is_safe_relative_path`)

## Phase 5: Backend Support (Node/Express & Python/FastAPI/Flask)
- [ ] Dynamic port injection (`PORT`), `0.0.0.0` binding verification
- [ ] Process health checks & crash-loop detection
- [ ] Start/stop/restart runtime management

## Phase 6: Autonomous AI Repair Engine (Completed)
- [x] Failure log & stack-trace parser
- [x] Deterministic deployment-config fixers (bind host `0.0.0.0`, `$PORT` env injection, start command, missing Python/Node deps)
- [x] Bounded LLM patch generator (max 3 attempts, prompt-injection isolation, secret redaction, path traversal checks)
- [x] Repair classification (`A` config, `B` deps, `C` code bug, `D` business logic, `E` security)
- [x] Patch diff viewer & approval workflow in `DeploymentPage` + `/repairs/{id}/approve` endpoint

## Phase 7: Verification & Domain System (`*.opryn.dev`) (Completed)
- [x] HTTP health-check verification runner (`verify_http_health`)
- [x] Cloudflare DNS + Caddy wildcard TLS (`*.opryn.dev`) configuration (`infra/caddy/Caddyfile`)
- [x] Dynamic proxy route registration (`sync_proxy_route` / `remove_proxy_route`) & zero-downtime promotion
- [x] Public Suffix List & origin/cookie isolation documented in `SECURITY.md`

## Phase 8: Production Hardening & Observability (Completed)
- [x] Prometheus metrics (`/api/metrics`)
- [x] Quotas (`max_projects_per_user`), rate limiting (`max_deployments_per_hour`), and emergency kill-switch (`/api/projects/{id}/suspend`)
- [x] Production Docker & Compose stack (`backend/Dockerfile`, `infra/caddy/Dockerfile`, `docker-compose.prod.yml`, `.env.example`)
- [x] Security & SSRF test suite (`test_ssrf_and_patch_path_traversal_guards`)
