# OPRYN — Database Schema

Normalized relational schema (PostgreSQL primary; SQLite-compatible types for local dev/test). All tenant-owned tables carry ownership foreign keys and indexes.

## Entities & Relationships

```mermaid
erDiagram
    users ||--o{ organization_memberships : belongs
    organizations ||--o{ organization_memberships : has
    organizations ||--o{ projects : owns
    users ||--o{ projects : creates
    projects ||--o| github_repositories : linked_to
    projects ||--o{ domains : has
    projects ||--o{ environment_variables : has
    projects ||--o{ deployments : has
    deployments ||--o{ build_jobs : runs
    deployments ||--o{ repair_attempts : triggers
    repair_attempts ||--o{ patches : produces
    deployments ||--o{ runtime_instances : launches
    deployments ||--o{ deployment_logs : emits
    deployments ||--o{ usage_metrics : records
    users ||--o{ audit_events : performs
```

## Core Tables

1. **`users`**: `id` (UUID PK), `email` (unique), `username`, `avatar_url`, `github_id` (unique nullable), `is_active`, `created_at`.
2. **`sessions`**: `id` (UUID PK), `user_id` (FK -> `users.id` ON DELETE CASCADE), `token_hash` (unique index), `expires_at`, `revoked_at`, `created_at`.
3. **`organizations`**: `id` (UUID PK), `name`, `slug` (unique), `owner_id` (FK -> `users.id`), `created_at`.
4. **`organization_memberships`**: `id` (UUID PK), `organization_id` (FK), `user_id` (FK), `role` (`owner|admin|member`), unique `(organization_id, user_id)`.
5. **`projects`**: `id` (UUID PK), `organization_id` (FK), `owner_id` (FK -> `users.id`), `name`, `slug` (unique), `source_type` (`github|zip`), `runtime`, `framework`, `package_manager`, `build_command`, `start_command`, `port`, `root_directory`, `status`, `active_deployment_id` (nullable), `created_at`, `updated_at`.
6. **`github_repositories`**: `id` (UUID PK), `project_id` (FK unique), `installation_id`, `repo_full_name`, `default_branch`, `selected_branch`, `last_commit_sha`.
7. **`domains`**: `id` (UUID PK), `project_id` (FK), `hostname` (unique, e.g. `myapp.opryn.dev`), `subdomain` (unique), `is_primary`, `tls_status`, `verified`, `created_at`.
8. **`environment_variables`**: `id` (UUID PK), `project_id` (FK), `key`, `encrypted_value` (never plaintext), `nonce`, `scope` (`runtime|build`), `created_at`, `updated_at`, unique `(project_id, key)`.
9. **`deployments`**: `id` (UUID PK), `project_id` (FK), `version` (int), `status` (`QUEUED|ANALYZING|BUILDING|REPAIRING|VERIFYING|DEPLOYING|LIVE|FAILED|CANCELLED`), `commit_sha`, `image_digest`, `verification_stage`, `error_summary`, `started_at`, `finished_at`, `created_at`.
10. **`build_jobs`**: `id` (UUID PK), `deployment_id` (FK), `sandbox_id`, `status`, `exit_code`, `duration_ms`, `created_at`.
11. **`repair_attempts`**: `id` (UUID PK), `deployment_id` (FK), `attempt_number`, `error_description`, `root_cause`, `classification` (`A|B|C|D|E`), `status`, `verification_result`, `confidence`, `created_at`.
12. **`patches`**: `id` (UUID PK), `repair_attempt_id` (FK), `file_path`, `diff`, `explanation`, `approved`, `applied`, `created_at`.
13. **`runtime_instances`**: `id` (UUID PK), `deployment_id` (FK), `project_id` (FK), `sandbox_id`, `internal_host`, `internal_port`, `status` (`STARTING|RUNNING|STOPPED|CRASHED`), `cpu_limit`, `memory_limit_mb`, `started_at`.
14. **`deployment_logs`**: `id` (UUID PK), `deployment_id` (FK), `stream` (`build|runtime|repair|verify`), `level`, `message` (secret-redacted), `created_at`.
15. **`audit_events`**: `id` (UUID PK), `user_id` (FK nullable), `organization_id` (FK nullable), `action`, `resource_type`, `resource_id`, `metadata_json`, `ip_address`, `created_at`.
16. **`usage_metrics`**: `id` (UUID PK), `project_id` (FK), `deployment_id` (FK nullable), `cpu_percent`, `memory_mb`, `disk_mb`, `ai_tokens_used`, `recorded_at`.
