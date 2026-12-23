# Database Migrations with Alembic

This directory contains the shared Alembic configuration and migration files for Document IA (used by `document-ia-api` for the main database and by `document-ia-worker`'s `replicate_analytics` job for the analytics database).

## Overview

Alembic is used to manage database schema changes in a version-controlled manner. All database schema changes should be managed through migrations rather than direct database modifications.

## Configuration

The Alembic configuration is set up to work with our existing database setup:

- **Database URL**: Dynamically built from environment variables
- **Models**: Automatically imports all models from `document_ia_infra.data.*`
- **Target Metadata**: Uses the SQLAlchemy Base metadata

## Usage

### Running Migrations via CLI (Recommended)

Use the dedicated migration CLI to apply pending migrations on the main operational database (recommended for Kubernetes `initContainer`s, CI pipelines, and local development):

```bash
uv run --directory document-ia-api python -m document_ia_infra.data.migrate
```

`--directory document-ia-api` (or running inside the `document-ia-api` container image) is required so that the initial seed migration (`4f4ecb83db27`) can import `document_ia_api`.

#### Distributed Locking (`pg_advisory_lock`)

`MigrationService` serializes concurrent Alembic upgrades using a session-level PostgreSQL advisory lock (`SELECT pg_advisory_lock(:lock_key)` / `SELECT pg_advisory_unlock(:lock_key)`) on a dedicated `AUTOCOMMIT` connection, preventing `idle in transaction` timeouts and DDL race conditions when multiple replicas or `initContainer`s start concurrently:

- **Deterministic lock keys**: Signed 64-bit integers derived via SHA-256 and scoped per database and schema (`main:<schema>` vs. `analytics:<schema>`).
- **Timeouts**: `120s` lock acquisition timeout and `300s` upgrade timeout.
- **Safe release**: On acquisition timeout/cancellation or explicit unlock failure, the underlying pooled connection is invalidated (`invalidate()`) so PostgreSQL closes the session and releases the lock immediately.

#### Startup Behavior (`AUTO_MIGRATE`)

- `AUTO_MIGRATE=true` (default): `document-ia-api` runs `migration_service.auto_migrate()` during FastAPI lifespan startup for the main database.
- `AUTO_MIGRATE=false`: `document-ia-api` skips in-process migrations at startup. This is the recommended configuration for multi-replica Kubernetes deployments where migrations are delegated to an `initContainer` running `python -m document_ia_infra.data.migrate`.

### Using Alembic Directly

You can also use Alembic commands directly:

Run main-database Alembic CLI commands from `document-ia-api` (so `document_ia_api` is available for the initial seed migration `4f4ecb83db27`) pointing to `../document-ia-infra/alembic.ini`:

```bash
cd document-ia-api

# Apply all pending migrations
uv run alembic -c ../document-ia-infra/alembic.ini upgrade head

# Create a new migration (auto-generate from model changes)
uv run alembic -c ../document-ia-infra/alembic.ini revision --autogenerate -m "Description of changes"

# Show current migration status
uv run alembic -c ../document-ia-infra/alembic.ini current

# Show migration history
uv run alembic -c ../document-ia-infra/alembic.ini history

# Downgrade to previous migration
uv run alembic -c ../document-ia-infra/alembic.ini downgrade -1

# Dry run a migration for dev purposes
uv run alembic -c ../document-ia-infra/alembic.ini upgrade head --sql > migration.sql
```

## Migration Workflow

1. **Make model changes**: Update your SQLAlchemy models in `document-ia-infra/src/document_ia_infra/data/`
2. **Generate migration**: Run `uv run alembic -c ../document-ia-infra/alembic.ini revision --autogenerate -m "Description"` (from `document-ia-api/`)
3. **Review migration**: Check the generated migration file in `versions/`
4. **Apply migration**: Run `uv run --directory document-ia-api python -m document_ia_infra.data.migrate` (or `uv run alembic -c ../document-ia-infra/alembic.ini upgrade head` from `document-ia-api/`)
5. **Commit changes**: Commit both model changes and migration files

## Important Notes

- **Always review auto-generated migrations** before applying them
- **Test migrations** on a development database first
- **Never edit migration files** after they've been applied to production
- **Use descriptive messages** for migration names
- **Backup your database** before running migrations in production

## Environment Variables

Make sure the following environment variables are set (either `POSTGRESQL_URL` or the individual components):

- `POSTGRESQL_URL` (optional full PostgreSQL connection URL)
- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_DB`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`
- `POSTGRES_SSL_MODE` (optional SSL mode: `disable`, `allow`, `prefer`, `require`, `verify-ca`, `verify-full`)
- `POSTGRES_SSL_ROOT_CERT` (optional path to a custom CA PEM file, used with `verify-ca` and `verify-full`)
- `AUTO_MIGRATE` (optional boolean, default `true`; set to `false` on `document-ia-api` when migrations are run by an `initContainer` via `python -m document_ia_infra.data.migrate`)

## Troubleshooting

### Connection Issues

If you encounter connection issues, verify:
1. Database is running and accessible
2. Environment variables are correctly set
3. Database user has necessary permissions

### Migration Conflicts

If you have migration conflicts:
1. Check the migration history with `uv run alembic -c ../document-ia-infra/alembic.ini history`
2. Resolve conflicts by editing migration files (before applying)
3. Use `uv run alembic -c ../document-ia-infra/alembic.ini stamp` to mark the database at a specific revision if needed

### Rollback

To rollback a migration:
```bash
uv run alembic -c ../document-ia-infra/alembic.ini downgrade -1
```

To rollback to a specific revision:
```bash
uv run alembic -c ../document-ia-infra/alembic.ini downgrade <revision_id>
```
