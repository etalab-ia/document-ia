# Analytics Database Auto-Migration & Replication Architecture

## 1. Security & Isolation Rationale (Scaleway Kubernetes Least-Privilege)

On the Scaleway Kubernetes infrastructure (`document-ia-infra`), `document-ia-api` is strictly isolated from the shared Analytics PostgreSQL cluster (`pg-analytics`):

- **Secret isolation**: `docia-api-secret` excludes all `ANALYTICS_*` credentials (`ANALYTICS_POSTGRESQL_URL`, `ANALYTICS_POSTGRES_*`).
- **Network isolation**: Cilium `NetworkPolicy` blocks egress from API pods to `<analytics_db_ip>/32:5432`.
- **Database least-privilege (PostgreSQL 16)**: The analytics role (`docia_<env>_analytics`) is granted `USAGE, CREATE` only on its pre-provisioned target schema (`data_<env>`, created by Pulumi `stacks/postgres_analytics`) and does **not** hold the `CREATE` privilege on the `docia_analytics` database.
- **Dedicated migration owners**:
  - For `pg-main`, the recommended Kubernetes pattern is a dedicated `initContainer` running `python -m document_ia_infra.data.migrate` (with `pg_advisory_lock`) while API pods run with `AUTO_MIGRATE=false`.
  - For `pg-analytics`, only the `replicate-analytics` CronJob (`document-ia-worker/Dockerfile`, target `replicate_analytics`) has network egress and credentials for `pg-analytics`. Consequently, `replicate_analytics` owns running `migration_service.auto_migrate_analytics()` before replicating `organization` and anonymized `event_store` rows.

```mermaid
flowchart LR
    subgraph K8s["Scaleway Kubernetes Cluster"]
        INIT["initContainer: db-migrate\npython -m document_ia_infra.data.migrate\nNo ANALYTICS_* env vars"]
        API["document-ia-api\n(UID 10001, readOnlyRootFilesystem)\nAUTO_MIGRATE=false, No ANALYTICS_*"]
        CRON["CronJob: replicate-analytics\n(UID 10001, readOnlyRootFilesystem)\nMain + docia_<env>_analytics"]
    end

    subgraph PG_MAIN["pg-main (PostgreSQL)"]
        MAIN_DB[("public schema\norganization, api_key,\nwebhook, event_store")]
    end

    subgraph PG_ANALYTICS["pg-analytics (PostgreSQL 16)"]
        ANA_DB[("data_<env> schema\n(pre-created by Pulumi)\norganization, event_store\n(api_key stays empty)")]
    end

    INIT -->|"auto_migrate() + pg_advisory_lock (main:public)"| MAIN_DB
    API -->|"Runtime queries (migrations skipped)"| MAIN_DB
    API -.->|"Blocked by Cilium NetworkPolicy"| BLOCK["X :5432"]
    CRON -->|"1. auto_migrate_analytics() + pg_advisory_lock (analytics:data_<env>)"| ANA_DB
    CRON -->|"2. Read organizations & incremental events"| MAIN_DB
    CRON -->|"3. Upsert organizations & anonymized events"| ANA_DB
```

---

## 2. Shared Alembic Packaging (`document-ia-infra`)

`MigrationService`, `alembic.ini`, and the `alembic/` migration directory live in `document-ia-infra` so both `document-ia-api` (main DB) and `document-ia-worker` (`replicate_analytics`, analytics DB) share the exact same schema source of truth without cross-importing `document-ia-api`.

### Wheel Packaging for Non-Editable & Read-Only Runtimes

In `document-ia-infra/pyproject.toml`, Hatchling bundles `alembic.ini` and `alembic/` into the built wheel via `force-include`:

```toml
[tool.hatch.build.targets.wheel]
packages = ["src/document_ia_infra"]

[tool.hatch.build.targets.wheel.force-include]
"alembic.ini" = "document_ia_infra/data/_alembic/alembic.ini"
"alembic" = "document_ia_infra/data/_alembic/alembic"
```

At runtime, `_find_project_root()` in `document_ia_infra.data.migration_service` resolves the Alembic root in deterministic priority order:

1. **Packaged wheel bundle**: `<site-packages>/document_ia_infra/data/_alembic/` (used in Docker Nix `FROM scratch` images with `UV_NO_EDITABLE=1`, Scalingo non-editable installs, and Kubernetes `readOnlyRootFilesystem: true` + `UID 10001:10001` with `PYTHONDONTWRITEBYTECODE=1`).
2. **Source tree parents**: `document-ia-infra/` (editable local development).
3. **Current working directory & parents**: custom CLI/test execution.
4. **`/app` fallback**: legacy container layouts.
5. **Fail closed**: raises `FileNotFoundError` if neither `alembic.ini` nor `alembic/` can be found.

---

## 3. Security & Compatibility Mechanisms

| Mechanism | Purpose | Implementation |
| :--- | :--- | :--- |
| **Distributed advisory locking (`pg_advisory_lock`)** | Serializes concurrent Alembic upgrades across replicas, `initContainer`s, or overlapping CronJob runs to prevent DDL race conditions on both `pg-main` and `pg-analytics`. | `MigrationService._run_migrations()` acquires a session-level `SELECT pg_advisory_lock(:lock_key)` on a dedicated `AUTOCOMMIT` connection (preventing `idle in transaction` timeouts) using a deterministic signed int64 key scoped by `main:<schema>` or `analytics:<schema>` (120s lock timeout, 300s upgrade timeout). Releases via `pg_advisory_unlock(:lock_key)` in `finally:`, and calls `lock_conn.invalidate()` on acquisition timeout/cancellation or unlock failure to force immediate physical session closure. |
| **Analytics migration guard (`4f4ecb83db27`)** | Prevents `ModuleNotFoundError` (no `document_ia_api` in `replicate_analytics`), avoids requiring `DOCUMENT_IA_API_KEY` / `API_KEY_PEPPER_*`, and guarantees zero `api_key` hashes or synthetic `PlatformAdmin` rows are ever inserted into `pg-analytics`. | `MigrationService._run_migrations()` sets `cfg.attributes["is_analytics"] = True` for analytics runs. Migration `4f4ecb83db27` checks `op.get_context().config.attributes.get("is_analytics", False)` at the start of `upgrade()` and `downgrade()`, returning immediately before any local `document_ia_api` imports. |
| **PostgreSQL 16 least-privilege schema check** | In PG16, `CREATE SCHEMA IF NOT EXISTS` fails with `InsufficientPrivilegeError` (`SQLSTATE 42501`) if the role lacks `CREATE` on the database, even when the schema already exists. | `auto_migrate_analytics()` runs a parameterized `SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema` first. It executes `CREATE SCHEMA "<schema>"` only when absent (local dev). On `SQLSTATE 42501`, it raises an actionable `PermissionError` stating that the schema must be pre-created by infrastructure. |
| **Strict SQL identifier validation** | Prevents SQL injection via `ANALYTICS_POSTGRES_SCHEMA` before DDL (`CREATE SCHEMA`) or `SET search_path`. | `_validate_schema_identifier()` enforces `\A[A-Za-z_][A-Za-z0-9_]{0,62}\Z` (PostgreSQL `NAMEDATALEN` 63-char bound, no trailing newline) and raises `ValueError` on invalid input. Database URLs are passed via `cfg.attributes["sqlalchemy_url"]` (bypassing `ConfigParser` `%`-interpolation to prevent crashes and password leaks on `%`-encoded credentials). |
| **TLS (`ssl_context`) propagation** | `DatabaseSettings.get_database_url(async_connection=True)` strips `?sslmode=...` for `asyncpg`; `alembic/env.py` must still enforce TLS (including private CA verification via `*_POSTGRES_SSL_ROOT_CERT`) when `*_POSTGRES_SSL_MODE` is set (`disable`/`allow`/`prefer`/`require`/`verify-ca`/`verify-full`). | `MigrationService` passes `cfg.attributes["ssl_context"] = db_settings.get_ssl_context()`, which `alembic/env.py` forwards into `connect_args["ssl"]` whenever `ssl_context is not None`. See [POSTGRES_TLS_SECURITY.md](./POSTGRES_TLS_SECURITY.md). |
| **Fail-loud CronJob error policy** | Ensures Kubernetes marks failed `replicate-analytics` Jobs as `Failed` so Loki/Cockpit alerting triggers immediately. | `ReplicateAnalytics._internal_execute()` checks `replicate_analytics_settings.is_configured()` (clean INFO log + exit 0 if unset), runs `auto_migrate_analytics(db_settings=..., db_manager=dest_manager)` before replication, propagates any migration or replication exception to `BaseScheduledJob.execute()` (exit code 1), and always disposes both engines in `finally:`. |

---

## 4. Execution Sequence (`replicate_analytics`)

```mermaid
sequenceDiagram
    autonumber
    participant K8s as K8s CronJob
    participant Job as ReplicateAnalytics
    participant Mig as MigrationService
    participant PG as pg-analytics (PG16)
    participant Src as pg-main

    K8s->>Job: execute()
    alt ANALYTICS_* not configured
        Job-->>K8s: Log INFO & exit 0
    else ANALYTICS_* configured
        Job->>Mig: auto_migrate_analytics(db_settings, db_manager)
        Mig->>Mig: Validate schema identifier
        Mig->>PG: SELECT 1 FROM information_schema.schemata WHERE schema_name = :schema
        alt Schema missing
            Mig->>PG: CREATE SCHEMA "<schema>"
            Note right of PG: SQLSTATE 42501 -> PermissionError -> Exit 1
        end
        Mig->>PG: SELECT pg_advisory_lock(:key) [AUTOCOMMIT, scope=analytics:<schema>, 120s timeout]
        Mig->>PG: alembic upgrade head (is_analytics=True, schema, ssl_context, 300s timeout)
        Note over Mig,PG: 4f4ecb83db27 skipped (0 api_key rows, no document_ia_api import)
        Mig->>PG: finally: SELECT pg_advisory_unlock(:key) (or invalidate() on error)
        Job->>Src: Read organizations & incremental events
        Job->>PG: Upsert organizations & anonymized events
        Job->>Job: finally: dispose_async() (dest & source)
        Job-->>K8s: Exit 0 (or Exit 1 on any unhandled failure)
    end
```

---

## 5. CLI & Operational Commands

Because migration `4f4ecb83db27` seeds the default organization and admin API key on the **main** database using `document_ia_api`, run main-database migration commands from the `document-ia-api` virtual environment (or inside the `document-ia-api` container image).

Recommended migration CLI (used by Kubernetes `initContainer`s, CI pipelines, and local runs; wraps `MigrationService.auto_migrate()` with `pg_advisory_lock` and clean pool disposal):

```bash
uv run --directory document-ia-api python -m document_ia_infra.data.migrate
```

Raw Alembic CLI commands remain available for development (pointing to `document-ia-infra/alembic.ini`):

```bash
cd document-ia-api
uv run alembic -c ../document-ia-infra/alembic.ini upgrade head
uv run alembic -c ../document-ia-infra/alembic.ini downgrade -1
uv run alembic -c ../document-ia-infra/alembic.ini current
```

### Container Verification (Offline Smoke Checks)

Both `document-ia-api` and `document-ia-replicate-analytics` container images are verified in `.github/workflows/document-ia-cd.yml` under `UID 10001:10001` with read-only `/app` and `--network none`:

- **`document-ia-api`**: starts with zero `ANALYTICS_*` env vars and resolves `alembic.ini` + `alembic/` via `MigrationService()`.
- **`document-ia-replicate-analytics`**: confirms `document_ia_api` is not installed (`importlib.util.find_spec("document_ia_api") is None`), resolves `alembic.ini` + `alembic/` (including `4f4ecb83db27`), and imports `ReplicateAnalytics` with zero `DOCUMENT_IA_API_KEY`, `API_KEY_PEPPER_*`, or `ANALYTICS_*` env vars.
