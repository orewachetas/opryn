# OPRYN — Deployment & Verification Pipeline

## End-to-End Lifecycle

```mermaid
flowchart LR
    A["1. Ingest (GitHub / ZIP)"] --> B["2. Analyze Stack"]
    B --> C["3. Sandbox Build"]
    C --> D{"Build & Boot OK?"}
    D -->|"No (attempts <= 3)"| E["4. AI Repair Engine"]
    E -->|"Apply Patch"| C
    D -->|"Yes"| F["5. Verification Engine"]
    F -->|"Fail"| E
    F -->|"Pass"| G["6. Immutable OCI Artifact"]
    G --> H["7. Deploy & Healthcheck"]
    H --> I["8. Route *.opryn.dev"]
```

## Stage Breakdown

1. **Ingest (`QUEUED`)**:
   - Clone selected GitHub branch (shallow clone, submodules disabled by default) or extract validated ZIP into an isolated workspace.
2. **Analyze (`ANALYZING`)**:
   - Inspect manifests (`package.json`, `requirements.txt`, `pyproject.toml`, `Dockerfile`).
   - Detect language, framework (React+Vite, Next.js, Express, FastAPI, Flask), package manager, entry point, port, and required env vars.
3. **Sandbox Build & Boot (`BUILDING`)**:
   - Install dependencies inside isolated sandbox (no production secrets).
   - Run build command (e.g. `npm run build`).
   - Start process with injected `PORT` and `0.0.0.0` binding.
4. **Autonomous Repair (`REPAIRING`, max 3 attempts)**:
   - Parse stderr, exit codes, and port-probe failures.
   - Classify repair (`A` Config, `B` Dependency, `C` Code Bug, `D` Business Logic, `E` Security).
   - Apply minimal patch (`A`/`B`/`C`), record exact unified diff + explanation, and re-run build/boot.
   - Pause and request user approval if `D` or `E` is required, or if external credentials are missing.
5. **Verification (`VERIFYING`)**:
   - Verify process stays up (no crash loop over stability window).
   - Probe TCP port + HTTP `/` and `/health` (expect non-5xx).
   - For web frontends, run isolated Playwright smoke check (page loads, zero uncaught console/page errors, navigation works).
6. **Artifact & Deploy (`DEPLOYING` → `LIVE`)**:
   - Build immutable OCI artifact identified by SHA-256 digest.
   - Start runtime instance with resource limits and encrypted runtime env vars.
   - Run production health check; only then atomically update reverse proxy route for `<slug>.opryn.dev`.
   - Previous live instance remains available for one-click rollback.
