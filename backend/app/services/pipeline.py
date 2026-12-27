from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import decrypt_secret, redact_secrets
from app.models import (
    BuildJob,
    Deployment,
    DeploymentLog,
    Domain,
    EnvironmentVariable,
    GitHubRepository,
    Project,
    RepairAttempt,
    RuntimeInstance,
    User,
)
from app.services.analyzer import analyze_workspace
from app.services.proxy_sync import sync_proxy_route
from app.services.repair import attempt_autonomous_repair
from app.services.runtime import find_free_port, start_runtime_process, stop_runtime_process, verify_http_health
from app.services.sandbox import get_sandbox_provider
from app.services.storage import (
    compute_directory_digest,
    get_artifacts_dir,
    get_deployment_work_dir,
    get_project_source_dir,
)
from app.core.config import get_settings as _get_settings


def _append_log(
    db: Session,
    deployment_id: str,
    message: str,
    *,
    stream: str = "build",
    level: str = "info",
    secret_values: list[str] | None = None,
) -> None:
    clean = redact_secrets(message, secret_values or [])
    db.add(DeploymentLog(deployment_id=deployment_id, stream=stream, level=level, message=clean))
    db.commit()


def run_deployment_pipeline(
    deployment_id: str,
    session_factory: sessionmaker[Session] = SessionLocal,
) -> None:
    """Execute the build, autonomous repair loop, artifact digest, runtime boot, and HTTP verification pipeline."""
    settings = get_settings()
    db = session_factory()
    sandbox = get_sandbox_provider()
    new_runtime_id: str | None = None

    try:
        deployment = db.query(Deployment).filter(Deployment.id == deployment_id).first()
        if not deployment or deployment.status == "CANCELLED":
            return
        project = db.query(Project).filter(Project.id == deployment.project_id).first()
        if not project:
            return

        env_rows = db.query(EnvironmentVariable).filter(EnvironmentVariable.project_id == project.id).all()
        build_env: dict[str, str] = {}
        runtime_env: dict[str, str] = {}
        all_secrets: list[str] = []
        for row in env_rows:
            val = decrypt_secret(row.encrypted_value, row.nonce)
            all_secrets.append(val)
            if row.scope == "build":
                build_env[row.key] = val
            else:
                runtime_env[row.key] = val

        # 1. Ingest source into isolated deployment workdir
        deployment.status = "ANALYZING"
        project.status = "ANALYZING"
        db.commit()

        work_dir = get_deployment_work_dir(deployment.id)
        if work_dir.exists():
            shutil.rmtree(work_dir)

        source_dir = get_project_source_dir(project.id)
        if any(source_dir.iterdir()):
            shutil.copytree(source_dir, work_dir)
            _append_log(db, deployment.id, "Copied project source into build workspace.", secret_values=all_secrets)
        elif project.source_type == "github":
            gh = db.query(GitHubRepository).filter(GitHubRepository.project_id == project.id).first()
            if not gh:
                raise RuntimeError("No GitHub repository linked to this project.")
            work_dir.mkdir(parents=True, exist_ok=True)
            owner = db.query(User).filter(User.id == project.owner_id).first()
            if owner and owner.encrypted_github_token and owner.github_token_nonce:
                gh_token = decrypt_secret(owner.encrypted_github_token, owner.github_token_nonce)
                all_secrets.append(gh_token)
                clone_url = f"https://x-access-token:{gh_token}@github.com/{gh.repo_full_name}.git"
            else:
                clone_url = f"https://github.com/{gh.repo_full_name}.git"
            _append_log(db, deployment.id, f"Cloning {gh.repo_full_name} ({gh.selected_branch})...", secret_values=all_secrets)
            clone_res = sandbox.run_command(
                f"git -c credential.helper= clone --depth 1 --branch {gh.selected_branch} --no-recurse-submodules {clone_url} .",
                cwd=work_dir,
                env={"GIT_TERMINAL_PROMPT": "0"},
                on_line=lambda line: _append_log(db, deployment.id, line, secret_values=all_secrets),
            )
            if clone_res.exit_code != 0:
                raise RuntimeError(f"Git clone failed with exit code {clone_res.exit_code}")
        else:
            raise RuntimeError("No source code uploaded yet. Upload a ZIP archive or link a GitHub repository.")

        # 2. Analyze if needed (or upgrade legacy Vite-only config if backend/requirements.txt is present)
        if project.runtime == "unknown" or not project.start_command or (
            (work_dir / "backend" / "requirements.txt").is_file()
            and project.start_command
            and "http.server" in project.start_command
        ):
            analysis = analyze_workspace(work_dir)
            project.runtime = analysis.runtime
            project.framework = analysis.framework
            project.package_manager = analysis.package_manager
            project.build_command = analysis.build_command or project.build_command
            project.start_command = analysis.start_command or project.start_command
            project.port = analysis.port
            db.commit()
            _append_log(
                db,
                deployment.id,
                f"Analyzed stack: {project.runtime} / {project.framework} (start: {project.start_command})",
                secret_values=all_secrets,
            )

        max_attempts = max(1, settings.max_repair_attempts)
        last_repair: RepairAttempt | None = None
        verified_runtime: RuntimeInstance | None = None
        final_digest: str | None = None

        for attempt in range(max_attempts + 1):
            failure_context = ""
            try:
                # 3. Install dependencies & Build
                deployment.status = "BUILDING"
                project.status = "BUILDING"
                db.commit()

                build_job = BuildJob(deployment_id=deployment.id, sandbox_id=f"local-{deployment.id[:8]}", status="RUNNING")
                db.add(build_job)
                db.commit()

                if (work_dir / "package.json").is_file() and not (work_dir / "node_modules").exists():
                    pm = project.package_manager or "npm"
                    npm_cache = Path(_get_settings().workspace_root) / ".npm-cache"
                    npm_cache.mkdir(parents=True, exist_ok=True)
                    install_cmd = (
                        f"npm install --no-audit --no-fund --prefer-offline --cache {npm_cache}"
                        if pm == "npm"
                        else f"{pm} install"
                    )
                    _append_log(db, deployment.id, f"Running: {install_cmd}", secret_values=all_secrets)
                    inst_res = sandbox.run_command(
                        install_cmd,
                        cwd=work_dir,
                        env=build_env,
                        on_line=lambda line: _append_log(db, deployment.id, line, secret_values=all_secrets),
                    )
                    if inst_res.exit_code != 0:
                        build_job.status = "FAILED"
                        build_job.exit_code = inst_res.exit_code
                        build_job.duration_ms = inst_res.duration_ms
                        db.commit()
                        failure_context = inst_res.output
                        raise RuntimeError(f"Dependency install failed (exit {inst_res.exit_code})")

                if project.build_command:
                    _append_log(db, deployment.id, f"Running build: {project.build_command}", secret_values=all_secrets)
                    build_res = sandbox.run_command(
                        project.build_command,
                        cwd=work_dir,
                        env=build_env,
                        on_line=lambda line: _append_log(db, deployment.id, line, secret_values=all_secrets),
                    )
                    build_job.exit_code = build_res.exit_code
                    build_job.duration_ms = build_res.duration_ms
                    if build_res.exit_code != 0:
                        build_job.status = "FAILED"
                        db.commit()
                        failure_context = build_res.output
                        raise RuntimeError(f"Build failed (exit {build_res.exit_code})")

                build_job.status = "DONE"
                db.commit()

                # 4. Create immutable artifact digest
                digest = compute_directory_digest(work_dir)
                artifact_dir = get_artifacts_dir() / digest.replace("sha256:", "")
                if not artifact_dir.exists():
                    skip_node_modules = bool(project.start_command and "--directory dist" in project.start_command)
                    ignore_fn = shutil.ignore_patterns("node_modules", ".git") if skip_node_modules else None
                    shutil.copytree(work_dir, artifact_dir, symlinks=True, ignore=ignore_fn)
                final_digest = digest
                deployment.image_digest = digest
                deployment.verification_stage = "BUILD_OK"
                db.commit()
                _append_log(db, deployment.id, f"Created immutable artifact {digest}", secret_values=all_secrets)

                # 5. Start runtime & verify HTTP health
                deployment.status = "VERIFYING"
                project.status = "VERIFYING"
                db.commit()

                if not project.start_command:
                    raise RuntimeError("No start command configured for this project.")

                port = find_free_port()
                start_cmd = project.start_command.replace("$PORT", str(port)).replace("${PORT}", str(port))
                runtime_instance = RuntimeInstance(
                    deployment_id=deployment.id,
                    project_id=project.id,
                    sandbox_id=f"rt-{deployment.id[:8]}",
                    internal_host="127.0.0.1",
                    internal_port=port,
                    status="STARTING",
                )
                db.add(runtime_instance)
                db.commit()
                new_runtime_id = runtime_instance.id

                _append_log(
                    db,
                    deployment.id,
                    f"Starting runtime on port {port}: {start_cmd}",
                    stream="runtime",
                    secret_values=all_secrets,
                )
                proc = start_runtime_process(runtime_instance.id, start_cmd, artifact_dir, port, runtime_env)
                ok, health_msg = verify_http_health(port, proc, timeout_seconds=10.0)
                if not ok:
                    stop_runtime_process(runtime_instance.id)
                    runtime_instance.status = "CRASHED"
                    db.commit()
                    new_runtime_id = None
                    failure_context = health_msg
                    raise RuntimeError(f"Runtime verification failed: {health_msg}")

                _append_log(db, deployment.id, f"Verification passed: {health_msg}", stream="verify", secret_values=all_secrets)
                verified_runtime = runtime_instance
                if last_repair is not None:
                    last_repair.verification_result = "RESOLVED"
                    db.commit()
                break

            except Exception as attempt_exc:
                err_msg = failure_context or str(attempt_exc)
                _append_log(db, deployment.id, f"Attempt {attempt + 1} failed: {attempt_exc}", stream="repair", level="warn", secret_values=all_secrets)

                if attempt >= max_attempts:
                    if last_repair is not None:
                        last_repair.verification_result = "UNRESOLVED"
                        db.commit()
                    raise

                deployment.status = "REPAIRING"
                project.status = "REPAIRING"
                db.commit()

                outcome = attempt_autonomous_repair(
                    db,
                    deployment_id=deployment.id,
                    project=project,
                    work_dir=work_dir,
                    attempt_number=attempt + 1,
                    error_text=err_msg,
                    secret_values=all_secrets,
                )
                if not outcome.attempted:
                    raise

                last_repair = outcome.repair_attempt
                _append_log(
                    db,
                    deployment.id,
                    f"AI Repair #{attempt + 1}: {outcome.message}",
                    stream="repair",
                    secret_values=all_secrets,
                )
                if outcome.requires_approval:
                    deployment.status = "AWAITING_APPROVAL"
                    project.status = "AWAITING_APPROVAL"
                    db.commit()
                    return

        if verified_runtime is None or final_digest is None:
            raise RuntimeError("Deployment failed without a verified runtime.")

        # 6. Promote deployment & stop older instances
        old_instances = (
            db.query(RuntimeInstance)
            .filter(
                RuntimeInstance.project_id == project.id,
                RuntimeInstance.id != verified_runtime.id,
                RuntimeInstance.status == "RUNNING",
            )
            .all()
        )
        for old in old_instances:
            stop_runtime_process(old.id)
            old.status = "STOPPED"

        verified_runtime.status = "RUNNING"
        deployment.status = "LIVE"
        deployment.verification_stage = "VERIFIED"
        deployment.finished_at = datetime.now(timezone.utc)
        project.status = "LIVE"
        project.active_deployment_id = deployment.id

        for domain in db.query(Domain).filter(Domain.project_id == project.id).all():
            domain.tls_status = "ACTIVE"
            domain.verified = True
            sync_proxy_route(domain.hostname, verified_runtime.internal_host, verified_runtime.internal_port)

        db.commit()
        _append_log(
            db,
            deployment.id,
            f"Deployment v{deployment.version} is LIVE.",
            stream="verify",
            secret_values=all_secrets,
        )
    except Exception as exc:
        if new_runtime_id:
            stop_runtime_process(new_runtime_id)
        db.rollback()
        deployment = db.query(Deployment).filter(Deployment.id == deployment_id).first()
        if deployment and deployment.status != "CANCELLED":
            deployment.status = "FAILED"
            deployment.error_summary = str(exc)
            deployment.finished_at = datetime.now(timezone.utc)
            project = db.query(Project).filter(Project.id == deployment.project_id).first()
            if project and not project.active_deployment_id:
                project.status = "FAILED"
            db.add(
                DeploymentLog(
                    deployment_id=deployment.id,
                    stream="build",
                    level="error",
                    message=f"Deployment failed: {exc}",
                )
            )
            db.commit()
    finally:
        db.close()
