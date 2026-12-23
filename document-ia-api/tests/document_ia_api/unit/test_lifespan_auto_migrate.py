import asyncio
import logging
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI

from document_ia_api import main as api_main


@asynccontextmanager
async def _fake_local_session():
    yield MagicMock()


def _make_fake_consumer_cls() -> tuple[MagicMock, MagicMock]:
    consumer = MagicMock()
    consumer.stop_flag = asyncio.Event()
    consumer.start = AsyncMock()
    consumer.stop = AsyncMock()

    consumer_cls = MagicMock(return_value=consumer)
    consumer_cls.__getitem__.return_value = MagicMock(return_value=consumer)
    return consumer_cls, consumer


@pytest.mark.asyncio
async def test_lifespan_skips_auto_migrate_when_disabled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = FastAPI()
    fake_consumer_cls, fake_consumer = _make_fake_consumer_cls()

    with (
        patch.object(api_main.infra_settings, "AUTO_MIGRATE", False),
        patch.object(api_main.s3_service, "check_connectivity", new_callable=AsyncMock),
        patch.object(
            api_main.redis_service, "check_connectivity", new_callable=AsyncMock
        ),
        patch.object(api_main.redis_service, "close", new_callable=AsyncMock),
        patch.object(
            api_main.database_manager,
            "local_session",
            side_effect=_fake_local_session,
        ),
        patch.object(
            api_main.database_manager, "dispose_async", new_callable=AsyncMock
        ),
        patch.object(
            api_main.database_service,
            "check_database_connectivity",
            new_callable=AsyncMock,
        ),
        patch.object(
            api_main.migration_service, "auto_migrate", new_callable=AsyncMock
        ) as mock_auto_migrate,
        patch.object(api_main, "AsyncIoConsumer", fake_consumer_cls),
        patch.object(api_main.webhook_notification_service, "bind_stop_event"),
        patch.object(
            api_main.webhook_notification_service, "aclose", new_callable=AsyncMock
        ),
    ):
        with caplog.at_level(logging.INFO, logger=api_main.__name__):
            async with api_main.lifespan(app):
                pass

    mock_auto_migrate.assert_not_awaited()
    fake_consumer.start.assert_awaited_once()
    fake_consumer.stop.assert_awaited_once()
    assert any(
        "AUTO_MIGRATE=false — skipping Alembic migrations in API lifespan"
        in rec.message
        for rec in caplog.records
    )


@pytest.mark.asyncio
async def test_lifespan_runs_auto_migrate_when_enabled() -> None:
    app = FastAPI()
    fake_consumer_cls, fake_consumer = _make_fake_consumer_cls()

    with (
        patch.object(api_main.infra_settings, "AUTO_MIGRATE", True),
        patch.object(api_main.s3_service, "check_connectivity", new_callable=AsyncMock),
        patch.object(
            api_main.redis_service, "check_connectivity", new_callable=AsyncMock
        ),
        patch.object(api_main.redis_service, "close", new_callable=AsyncMock),
        patch.object(
            api_main.database_manager,
            "local_session",
            side_effect=_fake_local_session,
        ),
        patch.object(
            api_main.database_manager, "dispose_async", new_callable=AsyncMock
        ),
        patch.object(
            api_main.database_service,
            "check_database_connectivity",
            new_callable=AsyncMock,
        ),
        patch.object(
            api_main.migration_service, "auto_migrate", new_callable=AsyncMock
        ) as mock_auto_migrate,
        patch.object(api_main, "AsyncIoConsumer", fake_consumer_cls),
        patch.object(api_main.webhook_notification_service, "bind_stop_event"),
        patch.object(
            api_main.webhook_notification_service, "aclose", new_callable=AsyncMock
        ),
    ):
        async with api_main.lifespan(app):
            pass

    mock_auto_migrate.assert_awaited_once()
    fake_consumer.start.assert_awaited_once()
    fake_consumer.stop.assert_awaited_once()
