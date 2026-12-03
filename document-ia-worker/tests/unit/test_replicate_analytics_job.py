import copy
import logging
from datetime import datetime, UTC
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from document_ia_infra.data.event.dto.anonymization_enum import AnonymizationStatus
from document_ia_infra.data.event.dto.event_type_enum import EventType
from document_ia_infra.data.event.entity.event_entity import EventEntity
from document_ia_infra.data.organization.entity.organization import OrganizationEntity
from document_ia_task_scheduler.task.replicate_analytics.job import ReplicateAnalytics


def _make_started_event() -> EventEntity:
    return EventEntity(
        id=uuid4(),
        organization_id=uuid4(),
        workflow_id="wf",
        execution_id="ex",
        created_at=datetime.now(UTC),
        event_type=EventType.WORKFLOW_EXECUTION_STARTED.value,
        event={
            "s3_file_info": {"s3_key": "SECRET"},
            "metadata": {"user": "john"},
            "keep": 42,
        },
    )


class TestToReplicatedRow:
    def test_source_event_is_not_mutated(self):
        source = _make_started_event()
        source_snapshot = copy.deepcopy(source.event)

        ReplicateAnalytics._to_replicated_event(source)

        # The source payload (including nested dicts) is left untouched.
        assert source.event == source_snapshot
        assert source.event["s3_file_info"] == {"s3_key": "SECRET"}
        assert source.event["metadata"] == {"user": "john"}

    def test_returned_copy_is_anonymized_and_independent(self):
        source = _make_started_event()

        replica = ReplicateAnalytics._to_replicated_event(source)

        # Sensitive fields cleared, non-sensitive fields preserved.
        assert replica.event["s3_file_info"] is None
        assert replica.event.get("file_url") is None
        assert replica.event["metadata"] == {}
        assert replica.event["keep"] == 42
        assert replica.anonymization_status == AnonymizationStatus.DONE.value
        # Identity columns preserved for ON CONFLICT (id) dedup.
        assert replica.id == source.id
        assert replica.created_at == source.created_at

        # The replica payload is a distinct object graph from the source.
        assert replica.event is not source.event
        assert replica.event["metadata"] is not source.event["metadata"]

    def test_mutating_replica_does_not_affect_source(self):
        source = _make_started_event()

        replica = ReplicateAnalytics._to_replicated_event(source)
        replica.event["keep"] = "CHANGED"

        assert source.event["keep"] == 42


class TestToReplicatedOrganization:
    def test_source_organization_is_not_mutated(self):
        source = OrganizationEntity(
            id=uuid4(),
            contact_email="a@b.c",
            name="Org",
            platform_role="Standard",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        replica = ReplicateAnalytics._to_replicated_organization(source)
        # Mutating the replica must not leak back to the source entity.
        replica.name = "CHANGED"

        assert replica is not source
        assert source.name == "Org"
        assert replica.id == source.id


class TestReplicateEvents:
    @pytest.mark.asyncio
    async def test_replicate_events_aborts_on_bulk_insert_failure(self):
        source_manager = MagicMock()
        dest_manager = MagicMock()
        source_session = AsyncMock()
        dest_session = AsyncMock()
        source_manager.local_session.return_value.__aenter__.return_value = (
            source_session
        )
        dest_manager.local_session.return_value.__aenter__.return_value = dest_session

        ev1 = _make_started_event()
        ev2 = _make_started_event()

        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.EventRepository"
            ) as mock_repo_class,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
        ):
            mock_settings.EVENT_BATCH_SIZE = 2
            mock_repo = mock_repo_class.return_value
            mock_repo.get_replication_cursor = AsyncMock(return_value=None)
            # Returns batch of 2 events
            mock_repo.get_events_created_after = AsyncMock(return_value=[ev1, ev2])
            # Bulk insert fails with sensitive payload in error message
            mock_repo.bulk_insert_events = AsyncMock(
                side_effect=ValueError("Insert failed: sensitive_payload_token")
            )

            job = ReplicateAnalytics()
            with pytest.raises(
                RuntimeError, match="Error while replicating events batch: ValueError"
            ) as exc_info:
                await job._replicate_events(source_manager, dest_manager)

            assert "sensitive_payload_token" not in str(exc_info.value)
            # Bulk insert was called once and failed, loop aborted immediately
            mock_repo.bulk_insert_events.assert_called_once()
            # get_events_created_after should not have been called a second time
            mock_repo.get_events_created_after.assert_called_once()


class TestReplicateAnalyticsExecute:
    @pytest.mark.asyncio
    async def test_skips_when_analytics_not_configured(self):
        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.DatabaseManager"
            ) as mock_db_manager_cls,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.migration_service"
            ) as mock_migration_service,
        ):
            mock_settings.is_configured.return_value = False
            mock_migration_service.auto_migrate_analytics = AsyncMock()

            job = ReplicateAnalytics()
            await job.execute()

            mock_db_manager_cls.assert_not_called()
            mock_migration_service.auto_migrate_analytics.assert_not_called()

    @pytest.mark.asyncio
    async def test_runs_migration_before_replication_and_disposes_managers(self):
        call_order: list[str] = []
        source_manager = MagicMock()
        source_manager.dispose_async = AsyncMock(
            side_effect=lambda: call_order.append("dispose_source")
        )
        dest_manager = MagicMock()
        dest_manager.dispose_async = AsyncMock(
            side_effect=lambda: call_order.append("dispose_dest")
        )

        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.DatabaseManager",
                side_effect=[source_manager, dest_manager],
            ),
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.migration_service"
            ) as mock_migration_service,
        ):
            mock_settings.is_configured.return_value = True
            mock_migration_service.auto_migrate_analytics = AsyncMock(
                side_effect=lambda **kwargs: call_order.append("migrate")
            )

            job = ReplicateAnalytics()
            with (
                patch.object(
                    job,
                    "_replicate_organizations",
                    new_callable=AsyncMock,
                    side_effect=lambda src, dst: call_order.append("replicate_orgs"),
                ) as mock_orgs,
                patch.object(
                    job,
                    "_replicate_events",
                    new_callable=AsyncMock,
                    side_effect=lambda src, dst: call_order.append("replicate_events"),
                ) as mock_events,
            ):
                await job.execute()

            assert call_order == [
                "migrate",
                "replicate_orgs",
                "replicate_events",
                "dispose_dest",
                "dispose_source",
            ]
            mock_migration_service.auto_migrate_analytics.assert_awaited_once_with(
                db_settings=mock_settings,
                db_manager=dest_manager,
            )
            mock_orgs.assert_awaited_once_with(source_manager, dest_manager)
            mock_events.assert_awaited_once_with(source_manager, dest_manager)
            dest_manager.dispose_async.assert_awaited_once()
            source_manager.dispose_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_migration_failure_propagates_and_disposes_without_replicating(self):
        source_manager = MagicMock()
        source_manager.dispose_async = AsyncMock()
        dest_manager = MagicMock()
        dest_manager.dispose_async = AsyncMock()

        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.DatabaseManager",
                side_effect=[source_manager, dest_manager],
            ),
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.migration_service"
            ) as mock_migration_service,
        ):
            mock_settings.is_configured.return_value = True
            mock_migration_service.auto_migrate_analytics = AsyncMock(
                side_effect=PermissionError("schema missing and role lacks CREATE")
            )

            job = ReplicateAnalytics()
            with (
                patch.object(
                    job, "_replicate_organizations", new_callable=AsyncMock
                ) as mock_orgs,
                patch.object(
                    job, "_replicate_events", new_callable=AsyncMock
                ) as mock_events,
            ):
                with pytest.raises(PermissionError, match="schema missing"):
                    await job.execute()

            mock_orgs.assert_not_called()
            mock_events.assert_not_called()
            dest_manager.dispose_async.assert_awaited_once()
            source_manager.dispose_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_replicate_organizations_db_error_propagates_without_leaking_contact_email(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        pii_email = "alice.secret@org.gouv.fr"
        org = OrganizationEntity(
            id=uuid4(),
            contact_email=pii_email,
            name="Sensitive Org",
            platform_role="Standard",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        source_session = AsyncMock()
        scalars_result = MagicMock()
        scalars_result.scalars.return_value.all.return_value = [org]
        source_session.execute.return_value = scalars_result

        dest_session = AsyncMock()
        dest_session.commit.side_effect = IntegrityError(
            "INSERT INTO organization (id, contact_email, name) VALUES (%s, %s, %s)",
            (str(org.id), pii_email, "Sensitive Org"),
            Exception(f"duplicate key value violates unique constraint: {pii_email}"),
        )

        source_manager = MagicMock()
        source_manager.local_session.return_value.__aenter__.return_value = (
            source_session
        )
        source_manager.dispose_async = AsyncMock()

        dest_manager = MagicMock()
        dest_manager.local_session.return_value.__aenter__.return_value = dest_session
        dest_manager.dispose_async = AsyncMock()

        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.DatabaseManager",
                side_effect=[source_manager, dest_manager],
            ),
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.migration_service"
            ) as mock_migration_service,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.OrganizationRepository"
            ) as mock_org_repo_cls,
            patch(
                "document_ia_task_scheduler.core.base_scheduled_job.handle_finish_execution"
            ) as mock_handle_finish,
        ):
            mock_settings.is_configured.return_value = True
            mock_migration_service.auto_migrate_analytics = AsyncMock()
            mock_org_repo_cls.return_value.upsert = AsyncMock()

            job = ReplicateAnalytics()
            with (
                caplog.at_level(logging.ERROR),
                patch.object(
                    job, "_replicate_events", new_callable=AsyncMock
                ) as mock_events,
            ):
                with pytest.raises(
                    RuntimeError,
                    match="Error while replicating organizations: IntegrityError",
                ) as exc_info:
                    await job.execute()

            assert pii_email not in str(exc_info.value)
            assert pii_email not in caplog.text
            mock_handle_finish.assert_called_once()
            assert pii_email not in (
                mock_handle_finish.call_args.kwargs["err_message"] or ""
            )
            mock_events.assert_not_called()
            dest_manager.dispose_async.assert_awaited_once()
            source_manager.dispose_async.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_dest_manager_init_failure_disposes_source_manager(self) -> None:
        source_manager = MagicMock()
        source_manager.dispose_async = AsyncMock()

        with (
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.replicate_analytics_settings"
            ) as mock_settings,
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.DatabaseManager",
                side_effect=[
                    source_manager,
                    ValueError("Invalid PostgreSQL schema identifier (length=10)."),
                ],
            ),
            patch(
                "document_ia_task_scheduler.task.replicate_analytics.job.migration_service"
            ) as mock_migration_service,
        ):
            mock_settings.is_configured.return_value = True
            mock_migration_service.auto_migrate_analytics = AsyncMock()

            job = ReplicateAnalytics()
            with pytest.raises(
                ValueError, match="Invalid PostgreSQL schema identifier"
            ):
                await job.execute()

            mock_migration_service.auto_migrate_analytics.assert_not_called()
            source_manager.dispose_async.assert_awaited_once()
