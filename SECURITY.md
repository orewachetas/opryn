# OPRYN — Security Architecture

## 1. Threat Model

OPRYN accepts arbitrary source code from users, installs dependencies, builds artifacts, executes untrusted processes, and serves them on `*.opryn.dev`. Primary threats:

1. **Container / Sandbox Escape** during build or runtime.
2. **SSRF & Lateral Movement** to cloud metadata (`169.254.169.254`), control plane, database, or other tenants.
3. **Secret Exfiltration** via `npm`/`pip` install scripts, build logs, or AI prompts.
4. **Prompt Injection** embedded in `README.md`, source comments, or error logs targeting the AI Repair Engine.
5. **Cross-Origin / Cookie Attacks** across `*.opryn.dev` subdomains.
6. **IDOR / Broken Access Control** on projects, deployments, logs, and env vars.
7. **Platform Abuse** (crypto mining, port scanning, phishing, spam).

---

## 2. Defense-in-Depth Controls

### A. Compute & Sandbox Isolation
- **Production**: Firecracker microVMs (dedicated guest kernel per build/runtime) or Kata/gVisor. Never raw Docker with shared host kernel for untrusted multi-tenant workloads.
- **No Docker socket**: `/var/run/docker.sock` is never mounted into any sandbox.
- **Non-root execution**: Drop all Linux capabilities (`CAP_DROP=ALL`), `no-new-privileges`, read-only rootfs where possible.
- **Hard limits**: CPU shares, memory cap, disk quota, `pids_max`, and strict wall-clock timeouts.

### B. Network Security
- **Egress Deny-List (Mandatory)**: Block `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16` (cloud metadata), and all internal control-plane/registry CIDRs.
- **Zero Inter-Tenant Traffic**: Separate virtual network namespace per tenant VM.
- **Port 25 Blocked**: Prevent outbound SMTP spam.

### C. Secrets & Redaction
- **Envelope Encryption**: Env vars encrypted at rest with AES-256-GCM using a master KMS/KEK key (`OPRYN_MASTER_KEY`). Plaintext secrets are never stored in PostgreSQL.
- **Build vs Runtime Separation**: Production secrets are **never** injected during `npm install` / `pip install` or baked into OCI image layers; they are injected in-memory at runtime only.
- **Automatic Redaction**: All known secret values and common token patterns (`ghp_`, `sk-`, `AKIA`, `Bearer `) are scrubbed before storing logs or sending context to the AI Repair Engine.

### D. Subdomain & Origin Isolation (`*.opryn.dev`)
- **Public Suffix List (PSL)**: Submit the user-app domain to the PSL so browsers treat `app1.opryn.dev` and `app2.opryn.dev` as distinct sites (isolating cookies, `localStorage`, and CORS).
- **Control Plane Separation**: Host OPRYN's own dashboard/API on an isolated origin with `__Host-` prefixed, `HttpOnly`, `Secure`, `SameSite=Lax/Strict` session cookies.

### E. AI Repair Engine Security
- Untrusted repo files and logs are wrapped as untrusted data; the repair engine has **no** host shell access, **no** production credentials, and **no** ability to modify control-plane or proxy files.
- Path traversal checks enforce that patches only touch files inside the project's sandbox workspace.
- Changes classified as Business Logic (`D`) or Security-Sensitive (`E`) require explicit user approval.

### F. Control Plane Auth & Authorization
- GitHub OAuth with signed state parameter (CSRF protection) and revocable server-side sessions.
- Every database query for projects, deployments, logs, domains, and env vars enforces `owner_id == current_user.id` (or verified org membership).
- ZIP uploads enforce max archive size, max file count, and strict zip-slip path validation.
