import asyncio
import threading
import time
import uuid
from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from document_ia_api.application.services.api_key import (
    api_key_helper as api_key_helper_mod,
)
from document_ia_api.application.services.api_key.api_key_helper import (
    ApiKeyHelper,
    clear_api_key_verification_cache,
)
from document_ia_api.application.services.api_key.api_key_service import ApiKeyService
from document_ia_api.core import logging_setup
from document_ia_api.core.config import api_key_settings
from document_ia_infra.data.api_key.dto.api_key_dto import ApiKeyDTO
from document_ia_infra.data.api_key.enum.api_key_status import ApiKeyStatus

_REAL_GET_FROM_PRESENTED_KEY = ApiKeyService.get_from_presented_key


@pytest.fixture(autouse=True)
def _reset_verification_cache() -> None:
    clear_api_key_verification_cache()


def _make_dto(
    prefix: str,
    key_hash: str,
    *,
    api_key_id: uuid.UUID | None = None,
    status: ApiKeyStatus = ApiKeyStatus.ACTIVE,
) -> ApiKeyDTO:
    return ApiKeyDTO(
        id=api_key_id or uuid.uuid4(),
        organization_id=uuid.uuid4(),
        organization=None,
        key_hash=key_hash,
        prefix=prefix,
        status=status,
        created_at=datetime.now(),
        updated_at=datetime.now(),
    )


def _spy_password_hasher(helper: ApiKeyHelper) -> MagicMock:
    spy_ph = MagicMock(wraps=helper.ph)
    helper.ph = spy_ph
    return spy_ph


async def test_cache_skips_second_argon2_call_across_instances(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)

    helper1 = ApiKeyHelper()
    presented, prefix, _, key_hash = helper1.generate_new_api_key()
    dto = _make_dto(prefix=prefix, key_hash=key_hash)

    spy_ph1 = _spy_password_hasher(helper1)
    assert await helper1.verify_api_key_async(presented, dto) is True
    assert spy_ph1.verify.call_count == 1

    # New instance (as created per HTTP request by ApiKeyService) must hit the cache
    helper2 = ApiKeyHelper()
    spy_ph2 = _spy_password_hasher(helper2)
    assert await helper2.verify_api_key_async(presented, dto) is True
    spy_ph2.verify.assert_not_called()

    # Plaintext key must never be stored in cache keys
    assert all(presented not in key for key in api_key_helper_mod._verification_cache)


async def test_concurrent_verify_serializes_argon2_and_deduplicates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)

    helper = ApiKeyHelper()
    presented, prefix, _, key_hash = helper.generate_new_api_key()
    dto = _make_dto(prefix=prefix, key_hash=key_hash)

    active = 0
    max_concurrent = 0
    calls = 0
    lock = threading.Lock()
    real_verify = helper.ph.verify

    def slow_verify(stored_hash: str, mac: str) -> bool:
        nonlocal active, max_concurrent, calls
        with lock:
            active += 1
            calls += 1
            max_concurrent = max(max_concurrent, active)
        time.sleep(0.05)
        try:
            return real_verify(stored_hash, mac)
        finally:
            with lock:
                active -= 1

    spy_ph = _spy_password_hasher(helper)
    spy_ph.verify.side_effect = slow_verify

    results = await asyncio.gather(
        *(helper.verify_api_key_async(presented, dto) for _ in range(5))
    )

    assert results == [True] * 5
    assert max_concurrent == 1
    assert calls == 1


async def test_cache_expires_after_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)
    monkeypatch.setattr(api_key_helper_mod, "VERIFICATION_CACHE_TTL_SECONDS", 10.0)

    current_time = 1000.0
    monkeypatch.setattr(api_key_helper_mod.time, "monotonic", lambda: current_time)

    helper = ApiKeyHelper()
    presented, prefix, _, key_hash = helper.generate_new_api_key()
    dto = _make_dto(prefix=prefix, key_hash=key_hash)

    spy_ph = _spy_password_hasher(helper)
    assert await helper.verify_api_key_async(presented, dto) is True
    assert spy_ph.verify.call_count == 1

    # Still valid before TTL
    current_time = 1009.0
    assert await helper.verify_api_key_async(presented, dto) is True
    assert spy_ph.verify.call_count == 1

    # Expired at/after TTL -> Argon2 runs again
    current_time = 1010.0
    assert await helper.verify_api_key_async(presented, dto) is True
    assert spy_ph.verify.call_count == 2


async def test_cache_is_bounded_and_evicts_oldest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)
    monkeypatch.setattr(api_key_helper_mod, "VERIFICATION_CACHE_MAX_SIZE", 2)

    helper = ApiKeyHelper()
    keys_and_dtos: list[tuple[str, ApiKeyDTO]] = []
    for _ in range(3):
        presented, prefix, _, key_hash = helper.generate_new_api_key()
        keys_and_dtos.append((presented, _make_dto(prefix=prefix, key_hash=key_hash)))

    spy_ph = _spy_password_hasher(helper)
    for presented, dto in keys_and_dtos:
        assert await helper.verify_api_key_async(presented, dto) is True

    assert spy_ph.verify.call_count == 3
    assert len(api_key_helper_mod._verification_cache) == 2

    # Oldest entry (index 0) was evicted -> triggers Argon2 again
    first_key, first_dto = keys_and_dtos[0]
    assert await helper.verify_api_key_async(first_key, first_dto) is True
    assert spy_ph.verify.call_count == 4


async def test_invalid_keys_are_never_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)

    helper = ApiKeyHelper()
    presented, prefix, _, _ = helper.generate_new_api_key()
    _, _, _, other_key_hash = helper.generate_new_api_key()
    wrong_hash_dto = _make_dto(prefix=prefix, key_hash=other_key_hash)

    spy_ph = _spy_password_hasher(helper)
    assert await helper.verify_api_key_async(presented, wrong_hash_dto) is False
    assert await helper.verify_api_key_async(presented, wrong_hash_dto) is False
    assert spy_ph.verify.call_count == 2
    assert len(api_key_helper_mod._verification_cache) == 0


async def test_key_hash_change_invalidates_cache_hit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)

    helper = ApiKeyHelper()
    presented, prefix, _, key_hash = helper.generate_new_api_key()
    _, _, _, rotated_hash = helper.generate_new_api_key()
    key_id = uuid.uuid4()

    dto_v1 = _make_dto(prefix=prefix, key_hash=key_hash, api_key_id=key_id)
    dto_rotated = _make_dto(prefix=prefix, key_hash=rotated_hash, api_key_id=key_id)

    spy_ph = _spy_password_hasher(helper)
    assert await helper.verify_api_key_async(presented, dto_v1) is True
    assert spy_ph.verify.call_count == 1

    # Same key_id and prefix, but rotated key_hash in DB -> cache miss & rejected
    assert await helper.verify_api_key_async(presented, dto_rotated) is False
    assert spy_ph.verify.call_count == 2


async def test_revoked_or_deleted_key_is_rejected_immediately_despite_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(api_key_settings, "APP_ENV", "dev")
    monkeypatch.setattr(api_key_settings, "API_KEY_VERSION", 2)
    monkeypatch.setattr(
        ApiKeyService, "get_from_presented_key", _REAL_GET_FROM_PRESENTED_KEY
    )

    service = ApiKeyService(db_session=MagicMock())
    presented, prefix, _, key_hash = service.api_key_helper.generate_new_api_key()
    key_id = uuid.uuid4()
    active_dto = _make_dto(
        prefix=prefix,
        key_hash=key_hash,
        api_key_id=key_id,
        status=ApiKeyStatus.ACTIVE,
    )

    # 1. Warm the cache with an active key
    service.api_key_repository.get_by_prefix_with_relation = AsyncMock(
        return_value=active_dto
    )
    assert await service.get_from_presented_key(presented) == active_dto
    assert len(api_key_helper_mod._verification_cache) == 1

    # 2. Key deleted/revoked in DB (repository filters status=ACTIVE and returns None)
    service.api_key_repository.get_by_prefix_with_relation = AsyncMock(
        return_value=None
    )
    assert await service.get_from_presented_key(presented) is None

    # 3. Defense-in-depth: even if repository returned a non-ACTIVE DTO, reject immediately
    revoked_dto = _make_dto(
        prefix=prefix,
        key_hash=key_hash,
        api_key_id=key_id,
        status=ApiKeyStatus.REVOKED,
    )
    service.api_key_repository.get_by_prefix_with_relation = AsyncMock(
        return_value=revoked_dto
    )
    assert await service.get_from_presented_key(presented) is None


def test_logging_setup_routes_gunicorn_error_to_console_and_loki(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(logging_setup.logging_settings, "LOKI_LOGGING_ENABLED", False)
    loggers_no_loki = logging_setup._get_loggers()
    assert loggers_no_loki["gunicorn.error"] == {
        "handlers": ["console"],
        "level": "INFO",
        "propagate": False,
    }

    monkeypatch.setattr(logging_setup.logging_settings, "LOKI_LOGGING_ENABLED", True)
    loggers_with_loki = logging_setup._get_loggers()
    assert loggers_with_loki["gunicorn.error"] == {
        "handlers": ["console", "loki"],
        "level": "INFO",
        "propagate": False,
    }
