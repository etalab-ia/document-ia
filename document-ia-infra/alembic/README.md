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
4. **Apply migration**: Run `uv run alembic -c ../document-ia-infra/alembic.ini upgrade head` (from `document-ia-api/`)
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
