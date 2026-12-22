# PostgreSQL TLS Configuration & Security Architecture (SEC-06)

This document specifies how Document IA enforces TLS encryption and private Certificate Authority (CA) verification across both asynchronous (`asyncpg`) and synchronous (`psycopg2`) PostgreSQL drivers, including Alembic migrations for `document-ia-infra` and `document-ia-evals`.

---

## 1. Architecture Rationale

Document IA connects to PostgreSQL through two distinct drivers:
- **Async (`asyncpg`)**: Used by `document-ia-api`, `document-ia-worker`, `MigrationService`, and `document-ia-infra/alembic/env.py`. `asyncpg` does **not** accept `?sslmode=` URL query parameters; TLS must be configured via `connect_args["ssl"]`.
- **Sync (`psycopg2`)**: Used by `DatabaseManager` lazy sync sessions (Streamlit / scripts) and `document-ia-evals/alembic/env.py`. `psycopg2` does **not** accept an `ssl` (`ssl.SSLContext`) argument; it expects libpq parameters (`connect_args["sslmode"]` and `connect_args["sslrootcert"]`).

Additionally, managed PostgreSQL instances such as **Scaleway Managed RDB** (`pg-main` and `pg-analytics`) sign server certificates using a **per-instance private CA** rather than a public Mozilla/system root CA.

To satisfy security hardening requirement **SEC-06** without breaking either driver:
1. `DatabaseSettings` and `AnalyticsDatabaseSettings` normalize and validate `POSTGRES_SSL_MODE` (via `normalize_ssl_mode()`) and `POSTGRES_SSL_ROOT_CERT` in **fail-closed** mode.
2. `get_ssl_context()` maps PostgreSQL SSL modes to `asyncpg`-compatible `connect_args["ssl"]` values.
3. `build_sync_connect_args()` maps the same settings to `psycopg2`-compatible `sslmode` and `sslrootcert` parameters while stripping any async-only keys (`ssl`, `server_settings`) and restricting `sslrootcert` to `verify-ca` / `verify-full` for strict parity with `asyncpg`.

---

## 2. TLS Resolution Flow

```mermaid
flowchart TD
    ENV["Environment Variables<br/>(ANALYTICS_)POSTGRES_SSL_MODE<br/>(ANALYTICS_)POSTGRES_SSL_ROOT_CERT"] --> SETTINGS["DatabaseSettings / AnalyticsDatabaseSettings<br/>normalize_ssl_mode() (strip/lower, empty -> None)<br/>Validate SSL mode fail-closed (ValueError)"]

    SETTINGS --> ASYNC_FN["get_ssl_context()<br/>-> SSLContext | bool | str | None"]
    SETTINGS --> SYNC_FN["build_sync_connect_args()<br/>-> dict[str, Any]"]

    ASYNC_FN --> DM_ASYNC["DatabaseManager.async_engine<br/>if ssl_context is not None:<br/>connect_args['ssl'] = ssl_context"]
    ASYNC_FN --> MIG["MigrationService & infra/alembic/env.py<br/>connect_args['ssl'] = ssl_context"]

    SYNC_FN --> DM_SYNC["DatabaseManager._sync_engine (psycopg2)<br/>sslmode (+ sslrootcert for verify-ca/verify-full)"]
    SYNC_FN --> EVALS["evals/alembic/env.py (psycopg2)<br/>sslmode (+ sslrootcert for verify-ca/verify-full)"]
```

---

## 3. SSL Mode Compatibility Matrix

| `POSTGRES_SSL_MODE` | `asyncpg` (`connect_args["ssl"]`) | `psycopg2` (`connect_args`) | Certificate Verification |
| :--- | :--- | :--- | :--- |
| `None` / empty | Key omitted (`asyncpg` default: `prefer`) | `sslmode` and `sslrootcert` omitted | Driver default |
| `disable` | `False` (TLS explicitly disabled) | `sslmode="disable"` (`sslrootcert` omitted) | None (plaintext) |
| `allow` | `"allow"` (native `asyncpg`, non-SSL first then TLS) | `sslmode="allow"` (`sslrootcert` omitted) | None |
| `prefer` | `"prefer"` (native `asyncpg`, TLS first with plaintext fallback) | `sslmode="prefer"` (`sslrootcert` omitted) | None |
| `require` | `ssl.SSLContext` (`check_hostname=False`, `verify_mode=CERT_NONE`) | `sslmode="require"` (`sslrootcert` omitted) | Encrypted TLS, no CA verification |
| `verify-ca` | `ssl.create_default_context(cafile=...)` (`check_hostname=False`, `verify_mode=CERT_REQUIRED`) | `sslmode="verify-ca"`, `sslrootcert=<path>` (if set) | Full CA chain verification against `POSTGRES_SSL_ROOT_CERT` (or system store if unset) |
| `verify-full` | `ssl.create_default_context(cafile=...)` (`check_hostname=True`, `verify_mode=CERT_REQUIRED`) | `sslmode="verify-full"`, `sslrootcert=<path>` (if set) | CA chain + server hostname verification |
| Any other value | **Fail-closed `ValueError`** | **Fail-closed `ValueError`** | Rejected at settings validation |

---

## 4. Security Policies (Fail-Closed & Non-Disclosure)

1. **No silent fallback to `None`**: Any unrecognized `POSTGRES_SSL_MODE` (outside `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`) raises a `ValueError` via `normalize_ssl_mode()` during `DatabaseSettings` / `AnalyticsDatabaseSettings` validation, `get_ssl_context()`, and `build_sync_connect_args()`.
2. **No secret leakage in validation errors**: `DatabaseSettings` sets `hide_input_in_errors=True` and custom error messages never echo the raw `POSTGRES_SSL_MODE` value.
3. **Strict CA file validation & driver parity**: `validate_ssl_root_cert_path()` verifies that the configured path exists, is a regular file (`is_file()`), and is readable. Any `FileNotFoundError`, `IsADirectoryError`, `PermissionError`, `OSError`, or `ssl.SSLError` (corrupted/invalid/empty PEM) is converted into a `ValueError` without leaking file contents.
   - Enforced in `get_ssl_context()` whenever `POSTGRES_SSL_MODE` is `verify-ca` or `verify-full` and `POSTGRES_SSL_ROOT_CERT` is set.
   - Enforced in `build_sync_connect_args()` **only** when `POSTGRES_SSL_MODE` is `verify-ca` or `verify-full` and `POSTGRES_SSL_ROOT_CERT` is set. Omitting `sslrootcert` for non-verify modes (`None`, `disable`, `allow`, `prefer`, `require`) guarantees strict parity with `asyncpg` — preventing `libpq` from silently upgrading `sslmode=require` to `verify-ca` when a root CA file exists, and preventing `sslmode=disable` from failing on an unmounted CA path during local development or rollback.
4. **Explicit `disable` propagation**: `DatabaseManager.__init__()` checks `if self.ssl_context is not None:` (not truthiness) so `False` is forwarded to `asyncpg`, preventing silent fallback to `prefer`.
5. **Independent main & analytics configuration**: `AnalyticsDatabaseSettings` reads `ANALYTICS_POSTGRES_SSL_MODE` and `ANALYTICS_POSTGRES_SSL_ROOT_CERT` independently from `POSTGRES_SSL_MODE` and `POSTGRES_SSL_ROOT_CERT`.

---

## 5. Deployment Configuration Examples

### Local Development
No CA file is required locally:
```dotenv
POSTGRES_SSL_MODE=disable
POSTGRES_SSL_ROOT_CERT=
ANALYTICS_POSTGRES_SSL_MODE=
ANALYTICS_POSTGRES_SSL_ROOT_CERT=
```

### Scaleway Managed RDB (Staging / Production)

Mount each RDB instance's private CA certificate as a read-only Kubernetes volume (e.g. from a ConfigMap or Secret managed by infrastructure-as-code, following the same pattern as Redis `/etc/ssl/redis/ca.crt`):

```dotenv
# Main database (pg-main)
POSTGRES_SSL_MODE=verify-ca
POSTGRES_SSL_ROOT_CERT=/etc/ssl/postgres/ca.crt

# Analytics database (pg-analytics, used by replicate-analytics CronJob)
ANALYTICS_POSTGRES_SSL_MODE=verify-ca
ANALYTICS_POSTGRES_SSL_ROOT_CERT=/etc/ssl/postgres-analytics/ca.crt
```

> **Zero-downtime rollout path**: Deploy application pods with `POSTGRES_SSL_MODE=require` first (encrypted TLS without CA verification), mount the private CA volume, then switch `POSTGRES_SSL_MODE` to `verify-ca` (or `verify-full` when the server certificate SAN matches the connection hostname).
