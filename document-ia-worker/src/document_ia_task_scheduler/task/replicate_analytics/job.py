import copy
import logging

from sqlalchemy import select

from document_ia_infra.data.database import DatabaseManager
from document_ia_infra.data.event.dto.anonymization_enum import AnonymizationStatus
from document_ia_infra.data.event.entity.event_entity import EventEntity
from document_ia_infra.data.event.repository.event import EventRepository
from document_ia_infra.data.migration_service import migration_service
from document_ia_infra.data.organization.entity.organization import OrganizationEntity
from document_ia_infra.data.organization.repository.organization_repository import (
    OrganizationRepository,
)
from document_ia_task_scheduler.core.base_scheduled_job import BaseScheduledJob
from document_ia_task_scheduler.task.replicate_analytics.replicate_analytics_settings import (
    replicate_analytics_settings,
)

logger = logging.getLogger(__name__)


class ReplicateAnalytics(BaseScheduledJob):
    """Replicate data from the main database to the analytics database.

    - schema migrations: applied idempotently to the analytics database before
      replication via ``migration_service.auto_migrate_analytics()``.
    - organization: full, idempotent replication (upsert), no anonymization.
    - event_store: incremental replication from the cursor on the
      destination (``created_at >= replication_cursor``). Rows already replicated are
      updated gracefully via ``ON CONFLICT (id) DO UPDATE``.
    """

    def _get_job_name(self) -> str:
        return "ReplicateAnalytics"

    async def _internal_execute(self) -> None:
        if not replicate_analytics_settings.is_configured():
            logger.info(
                "Analytics database not configured (ANALYTICS_*), skipping replication."
            )
            return

        # The analytics schema is owned and migrated idempotently by this job
        # via migration_service.auto_migrate_analytics() before replication.
        source_manager: DatabaseManager | None = None
        dest_manager: DatabaseManager | None = None
        try:
            source_manager = DatabaseManager()
            dest_manager = DatabaseManager(db_settings=replicate_analytics_settings)
            await migration_service.auto_migrate_analytics(
                db_settings=replicate_analytics_settings,
                db_manager=dest_manager,
            )
            await self._replicate_organizations(source_manager, dest_manager)
            await self._replicate_events(source_manager, dest_manager)
        finally:
            if dest_manager is not None:
                await dest_manager.dispose_async()
            if source_manager is not None:
                await source_manager.dispose_async()

    async def _replicate_organizations(
        self, source_manager: DatabaseManager, dest_manager: DatabaseManager
    ) -> None:
        try:
            async with source_manager.local_session() as source_session:
                result = await source_session.execute(select(OrganizationEntity))
                orgs = [
                    self._to_replicated_organization(org)
                    for org in result.scalars().all()
                ]

            async with dest_manager.local_session() as dest_session:
                org_repository = OrganizationRepository(dest_session)
                # Unitary upsert per row is deliberate: organization is a small
                # reference table (max ~1000 rows), so a full row-by-row upsert is
                # simple and fast enough here; no need for a bulk statement.
                for org in orgs:
                    await org_repository.upsert(org)
                await dest_session.commit()
        except Exception as e:
            logger.error("Error while replicating organizations: %s", type(e).__name__)
            raise RuntimeError(
                f"Error while replicating organizations: {type(e).__name__}"
            ) from None

        logger.info(f"Replicated {len(orgs)} organizations")

    async def _replicate_events(
        self, source_manager: DatabaseManager, dest_manager: DatabaseManager
    ) -> None:
        batch_size = replicate_analytics_settings.EVENT_BATCH_SIZE

        async with dest_manager.local_session() as dest_session:
            cursor = await EventRepository(dest_session).get_replication_cursor()

        total_replicated = 0
        while True:
            async with source_manager.local_session() as source_session:
                events = await EventRepository(source_session).get_events_created_after(
                    after=cursor, limit=batch_size
                )

            if not events:
                break

            events = [self._to_replicated_event(event) for event in events]
            try:
                async with dest_manager.local_session() as dest_session:
                    await EventRepository(dest_session).bulk_insert_events(events)
                total_replicated += len(events)
            except Exception as e:
                logger.error(
                    "Error while replicating events batch: %s", type(e).__name__
                )
                raise RuntimeError(
                    f"Error while replicating events batch: {type(e).__name__}"
                ) from None

            if len(events) < batch_size:
                break

            # Advance the cursor to the last event's created_at. The next query
            # (created_at >= cursor) re-reads only the few events sharing that
            # timestamp (deduplicated by ON CONFLICT). Since far fewer than
            # batch_size events share a created_at, a full batch always spans
            # several timestamps, so the cursor strictly advances and the loop
            # terminates.
            cursor = events[-1].created_at

        logger.info(f"Replicated {total_replicated} events")

    @staticmethod
    def _to_replicated_organization(org: OrganizationEntity) -> OrganizationEntity:
        # Replicate on a deep copy so the source entity is never touched.
        # Organizations are copied as-is (no anonymization).
        return copy.deepcopy(org)

    @staticmethod
    def _to_replicated_event(event: EventEntity) -> EventEntity:
        # Copy all columns generically, then apply only the intentional
        # transforms: anonymize the payload and mark it as anonymized.
        new_event = copy.deepcopy(event)

        # Anonymize the copy's payload (in place). Working on new_event.event
        # (the deep copy), not event.event, keeps the source entity untouched.
        EventRepository.anonymize_payload(new_event.event_type, new_event.event)
        new_event.anonymization_status = AnonymizationStatus.DONE.value

        return new_event
