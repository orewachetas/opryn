# OPRYN — System Architecture

## 1. Repository Audit Summary

Audited `/Users/chetas/OPRYN` prior to backend implementation:

| Area | Current State | Gaps |
|---|---|---|
| **Frontend** | React 19, TypeScript, Vite 8, Tailwind CSS 3, React Router 7 | `src/lib/api.ts` uses in-memory `mockProjects`; `NewProjectPage.tsx` simulates analysis with `setTimeout`; `DeploymentPage.tsx` renders hardcoded logs and metrics; `DashboardLayout.tsx` has hardcoded user `"Chetas"` and `#` nav links. |
| **Backend** | None | No FastAPI/control-plane service, no auth, no API routes. |
| **Database** | None | No PostgreSQL schema, migrations, or persistence layer. |
| **Sandbox / Build** | None | No isolated build/execution environment, no analyzer, no AI repair loop. |
| **Domain / Proxy** | Static `vercel.json` SPA rewrite only | No `*.opryn.dev` wildcard DNS/TLS or dynamic reverse proxy. |

---

## 2. Target Architecture (Modular Monolith + Isolated Execution)

OPRYN separates the **Control Plane** (API, auth, metadata, orchestration) from **Untrusted Execution** (sandboxed build/repair/verification and isolated production runtime).

```mermaid
flowchart TD
    User["Developer (Web / GitHub / ZIP)"] -->|"HTTPS"| FE["OPRYN Frontend (React + Vite)"]
    FE -->|"REST + SSE/WS"| API["Control Plane API (FastAPI)"]
    API --> PG[("PostgreSQL (Normalized Schema)")]
    API --> KMS["Secrets Vault / Envelope Encryption"]
    API --> Redis["Redis (Job Queue & Log Pub/Sub)"]

    Redis --> Worker["Build & Repair Worker"]
    Worker --> Sandbox["Isolated Sandbox (Firecracker / gVisor Adapter)"]
    Sandbox --> Analyzer["Codebase Analyzer"]
    Sandbox --> Repair["AI Repair Engine (Bounded Patcher)"]
    Sandbox --> Verify["Verification Engine (HTTP + Playwright)"]

    Verify -->|"Verified Digest"| Reg["Private OCI Registry"]
    Reg --> Runtime["Production Runtime Orchestrator"]
    Runtime --> App["User App Instance (Non-root, Isolated Net)"]

    Visitor["End User Browser"] --> CF["Cloudflare Edge (DNS, WAF, DDoS)"]
    CF --> Proxy["Edge Reverse Proxy (Caddy / Traefik)"]
    Proxy -->|"Host: myapp.opryn.dev"| App
```

### Core Subsystems

1. **Control Plane (`backend/app/`)**:
   - Modular FastAPI application with clear module boundaries:
     - `auth`: GitHub OAuth, secure HTTP-only sessions, JWT/session revocation, development-mode auth adapter.
     - `users` & `orgs`: User profiles, organizations, memberships, tenant ownership enforcement.
     - `projects`: Project CRUD, framework/runtime config, slug & subdomain allocation.
     - `github_integration`: GitHub App installation, repo/branch listing, webhook verification.
     - `deployments`: Deployment state machine, build jobs, log persistence & streaming, rollbacks.
     - `domains`: Subdomain validation, reserved names, collision handling, proxy route sync.
     - `secrets`: Envelope-encrypted environment variables, log/prompt redaction.
     - `analyzer`, `sandbox`, `repair`, `verifier`: Phased execution modules with strict adapter interfaces.
     - `audit`: Immutable audit log for sensitive actions.

2. **Database & Migrations**:
   - PostgreSQL in production (with SQLAlchemy 2.0 + Alembic migrations).
   - SQLite adapter supported for local development/testing when PostgreSQL is not installed locally.

3. **Execution & Isolation Boundary**:
   - **Production target**: Firecracker microVMs (or Kata Containers / gVisor) with dedicated virtual network interfaces, egress filtering, CPU/RAM/disk/PID limits, and ephemeral rootfs.
   - **Development adapter**: Explicit `SANDBOX_MODE=local_dev` adapter when KVM/Firecracker is unavailable locally — clearly marked non-production-secure.

4. **Edge & Domain Routing (`*.opryn.dev`)**:
   - Cloudflare wildcard DNS (`*.opryn.dev`) → Caddy/Traefik with Let's Encrypt DNS-01 wildcard TLS.
   - Dynamic route table updated only by the Control Plane after a deployment passes verification.
