"""CLI entry point to run Alembic migrations for the main PostgreSQL database.

Intended for Kubernetes initContainers, CI pipelines, and local development:

    uv run --directory document-ia-api python -m document_ia_infra.data.migrate

Must be executed in an environment where ``document_ia_api`` is installed
(e.g. the ``document-ia-api`` container image or ``uv run --directory document-ia-api``)
so the initial seed migration ``4f4ecb83db27`` can import ``document_ia_api``.
"""

import asyncio
import logging

from document_ia_infra.data.database import database_manager
from document_ia_infra.data.migration_service import migration_service

logger = logging.getLogger(__name__)


def _configure_logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )


async def run_main_migrations() -> None:
    """Apply pending Alembic migrations on the main operational database."""
    try:
        await migration_service.auto_migrate()
    finally:
        await database_manager.dispose_async()


def main() -> int:
    """Execute main database migrations and return a process exit code."""
    _configure_logging()
    try:
        asyncio.run(run_main_migrations())
    except Exception:
        logger.exception("Main database Alembic migrations failed.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
