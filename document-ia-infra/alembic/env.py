from logging.config import fileConfig
import re
from typing import Any

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from document_ia_infra.data.data_settings import database_settings as settings
from document_ia_infra.data.database import Base

_SCHEMA_IDENTIFIER_RE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]{0,62}\Z")

target_metadata = Base.metadata

config = context.config
if config.config_file_name is not None and not config.attributes.get(
    "skip_file_config", False
):
    fileConfig(config.config_file_name, disable_existing_loggers=False)


def get_url() -> str:
    url = config.attributes.get("sqlalchemy_url")
    if url is None:
        url = config.get_main_option("sqlalchemy.url")
    if url is None:
        # Used with cli execution
        url = settings.get_database_url(async_connection=True)
    return url


def run_migrations_offline() -> None:
    url = get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
        compare_server_default=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    connectable = config.attributes.get("connection", None)
    schema = config.attributes.get("schema", None)
    if "ssl_context" in config.attributes:
        ssl_context = config.attributes["ssl_context"]
    else:
        # CLI execution: honor POSTGRES_SSL_MODE from database_settings
        ssl_context = settings.get_ssl_context()

    if connectable is not None:
        async with connectable:
            await connectable.run_sync(do_run_migrations)
    else:
        connect_args: dict[str, Any] = {}
        if schema:
            if not _SCHEMA_IDENTIFIER_RE.fullmatch(schema):
                raise ValueError(
                    f"Invalid PostgreSQL schema identifier: {schema!r}. "
                    r"Expected pattern \A[A-Za-z_][A-Za-z0-9_]{0,62}\Z."
                )
            connect_args["server_settings"] = {"search_path": f'"{schema}", public'}
        if ssl_context is not None:
            connect_args["ssl"] = ssl_context
        # If no connection is provided in config, we create one
        connectable = create_async_engine(
            get_url(),
            poolclass=pool.NullPool,
            future=True,
            connect_args=connect_args,
        )
        try:
            async with connectable.connect() as connection:
                await connection.run_sync(do_run_migrations)
        finally:
            await connectable.dispose()


def do_run_migrations(connection: Connection) -> None:
    schema = config.attributes.get("schema", None)
    context_kwargs = {
        "connection": connection,
        "target_metadata": target_metadata,
        "compare_type": True,
        "compare_server_default": True,
        "transaction_per_migration": True,
        "render_as_batch": False,
    }
    if schema:
        context_kwargs["version_table_schema"] = schema

    context.configure(**context_kwargs)
    with context.begin_transaction():
        context.run_migrations()


def run():
    """
    Point d’entrée utilisé par alembic.command.* ; détermine offline/online.
    """
    if context.is_offline_mode():
        run_migrations_offline()
    else:
        import asyncio

        asyncio.run(run_migrations_online())


run()
