from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.message import Message
import importlib.util
import io
import json
from pathlib import Path
import sys
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parents[5]
SCRIPT_PATH = REPO_ROOT / "scripts" / "prune_scw_registry.py"

TEST_SECRET = "scw-test-secret-key-do-not-leak-9876543210"
TEST_ENDPOINT = "rg.fr-par.scw.cloud/registry-documentia-shared"


@pytest.fixture(scope="module")
def prune_mod() -> Any:
    """Load `scripts/prune_scw_registry.py` dynamically for unit tests."""
    module_name = "prune_scw_registry"
    if module_name in sys.modules:
        return sys.modules[module_name]
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


class _FakeHTTPResponse:
    def __init__(self, payload: dict[str, Any] | None) -> None:
        self._raw = b"" if payload is None else json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._raw

    def __enter__(self) -> _FakeHTTPResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


def _make_http_error(
    code: int, url: str = "https://api.scaleway.com/registry/v1/regions/fr-par/tags"
) -> urllib.error.HTTPError:
    headers = Message()
    return urllib.error.HTTPError(
        url=url,
        code=code,
        msg=f"HTTP {code}",
        hdrs=headers,
        fp=io.BytesIO(b'{"message": "error"}'),
    )


def test_parse_and_resolve_endpoint_valid_and_invalid(prune_mod: Any) -> None:
    region, namespace = prune_mod.parse_endpoint(TEST_ENDPOINT)
    assert region == "fr-par"
    assert namespace == "registry-documentia-shared"

    # Overrides work
    ov_region, ov_ns = prune_mod.resolve_region_and_namespace(
        endpoint=TEST_ENDPOINT,
        region="nl-ams",
        namespace="custom-ns",
    )
    assert ov_region == "nl-ams"
    assert ov_ns == "custom-ns"

    # Malformed endpoints rejected
    for bad in (
        "",
        "https://rg.fr-par.scw.cloud/ns",
        "rg.fr-par.scw.cloud/ns/",
        "rg.fr-par.scw.cloud/ns/extra",
        "ghcr.io/etalab-ia",
        "rg.fr-par.scw.cloud/",
    ):
        with pytest.raises(ValueError):
            prune_mod.parse_endpoint(bad)


def test_allowlist_protects_all_non_ephemeral_tags_and_metabase(
    prune_mod: Any,
) -> None:
    protected_tags = [
        "v1.2.3",
        "v0.0.1-rc.1",
        "sandbox-a1b2c3d",
        "sha-0123456789ab",
        "latest",
        "main",
        "develop",
        "production-abc",
    ]
    for tag in protected_tags:
        assert prune_mod.is_tag_deletable("document-ia-api", tag) is False
        with pytest.raises(prune_mod.ScalewayRegistryError):
            prune_mod.assert_tag_deletable("document-ia-api", tag)

    # metabase is never deletable even with a staging-/pr- tag
    for tag in ("staging-abcdef1", "pr-42-abcdef1"):
        assert prune_mod.is_tag_deletable("metabase", tag) is False
        with pytest.raises(prune_mod.ScalewayRegistryError):
            prune_mod.assert_tag_deletable("metabase", tag)
        assert prune_mod.is_tag_deletable("document-ia-api", tag) is True


def test_ttl_never_deletes_protected_tags_or_metabase_even_over_365_days(
    prune_mod: Any,
) -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    ancient = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_pr = (now - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    fresh_pr = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

    deleted_tag_ids: list[str] = []
    listed_image_ids: list[str] = []

    def fake_urlopen(req: Any, timeout: int = 30) -> _FakeHTTPResponse:
        assert req.get_header("X-auth-token") == TEST_SECRET
        parsed = urllib.parse.urlparse(req.full_url)
        method = req.get_method()

        if method == "GET" and parsed.path.endswith("/namespaces"):
            return _FakeHTTPResponse(
                {
                    "namespaces": [
                        {"id": "ns-wrong", "name": "registry-documentia-shared-extra"},
                        {"id": "ns-exact", "name": "registry-documentia-shared"},
                    ],
                    "total_count": 2,
                }
            )
        if method == "GET" and parsed.path.endswith("/images"):
            return _FakeHTTPResponse(
                {
                    "images": [
                        {
                            "id": "img-metabase",
                            "name": "metabase",
                            "namespace_id": "ns-exact",
                        },
                        {
                            "id": "img-other-ns",
                            "name": "document-ia-worker",
                            "namespace_id": "ns-wrong",
                        },
                        {
                            "id": "img-api",
                            "name": "document-ia-api",
                            "namespace_id": "ns-exact",
                        },
                    ],
                    "total_count": 3,
                }
            )
        if (
            method == "GET"
            and "/images/" in parsed.path
            and parsed.path.endswith("/tags")
        ):
            img_id = parsed.path.split("/images/", 1)[1].split("/", 1)[0]
            listed_image_ids.append(img_id)
            return _FakeHTTPResponse(
                {
                    "tags": [
                        {
                            "id": "t-v1",
                            "name": "v1.0.0",
                            "status": "ready",
                            "created_at": ancient,
                        },
                        {
                            "id": "t-sbx",
                            "name": "sandbox-1234567",
                            "status": "ready",
                            "created_at": ancient,
                        },
                        {
                            "id": "t-sha",
                            "name": "sha-1234567890ab",
                            "status": "ready",
                            "created_at": ancient,
                        },
                        {
                            "id": "t-lat",
                            "name": "latest",
                            "status": "ready",
                            "created_at": ancient,
                        },
                        {
                            "id": "t-pr-old",
                            "name": "pr-12-abcdef1",
                            "status": "ready",
                            "created_at": old_pr,
                        },
                        {
                            "id": "t-pr-fresh",
                            "name": "pr-99-abcdef2",
                            "status": "ready",
                            "created_at": fresh_pr,
                        },
                        {
                            "id": "t-stg-1",
                            "name": "staging-1111111",
                            "status": "ready",
                            "created_at": (now - timedelta(days=1)).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            ),
                        },
                        {
                            "id": "t-stg-2",
                            "name": "staging-2222222",
                            "status": "ready",
                            "created_at": (now - timedelta(days=2)).strftime(
                                "%Y-%m-%dT%H:%M:%SZ"
                            ),
                        },
                        {
                            "id": "t-stg-3",
                            "name": "staging-3333333",
                            "status": "ready",
                            "created_at": ancient,
                        },
                    ],
                    "total_count": 9,
                }
            )
        if method == "DELETE" and "/tags/" in parsed.path:
            tag_id = parsed.path.rsplit("/", 1)[-1]
            deleted_tag_ids.append(tag_id)
            return _FakeHTTPResponse({})
        raise AssertionError(f"Unexpected request: {method} {req.full_url}")

    client = prune_mod.ScalewayRegistryClient(region="fr-par", secret_key=TEST_SECRET)
    with patch.object(urllib.request.OpenerDirector, "open", side_effect=fake_urlopen):
        report = prune_mod.execute_prune(
            client,
            namespace="registry-documentia-shared",
            mode="ttl",
            keep_staging=2,
            pr_max_age_days=7,
            dry_run=False,
            now=now,
        )

    # metabase and wrong-namespace image were never even queried for tags
    assert listed_image_ids == ["img-api"]
    # Only the expired PR tag and the 3rd staging tag were deleted
    assert set(deleted_tag_ids) == {"t-pr-old", "t-stg-3"}
    assert report.total_deleted == 2
    assert report.images[0].protected_tags == 4


def test_staging_keep_2_with_multipage_pagination_and_deterministic_sort(
    prune_mod: Any,
) -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    # Intentionally unsorted across 3 pages (page_size=2)
    pages: dict[int, list[dict[str, Any]]] = {
        1: [
            {
                "id": "id-b",
                "name": "staging-old1",
                "status": "ready",
                "created_at": (now - timedelta(hours=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            {
                "id": "id-a",
                "name": "staging-newest",
                "status": "ready",
                "created_at": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        ],
        2: [
            {
                "id": "id-c",
                "name": "staging-second",
                "status": "ready",
                "created_at": (now - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
            {
                "id": "id-d",
                "name": "staging-oldest",
                "status": "ready",
                "created_at": (now - timedelta(hours=10)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            },
        ],
        3: [
            {
                "id": "id-e",
                "name": "staging-deleting",
                "status": "deleting",
                "created_at": (now - timedelta(hours=20)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
            },
        ],
    }

    deleted_ids: list[str] = []

    def fake_urlopen(req: Any, timeout: int = 30) -> _FakeHTTPResponse:
        parsed = urllib.parse.urlparse(req.full_url)
        qs = urllib.parse.parse_qs(parsed.query)
        method = req.get_method()
        if method == "GET" and parsed.path.endswith("/namespaces"):
            return _FakeHTTPResponse(
                {"namespaces": [{"id": "ns-1", "name": "ns"}], "total_count": 1}
            )
        if method == "GET" and parsed.path.endswith("/images"):
            return _FakeHTTPResponse(
                {
                    "images": [
                        {
                            "id": "img-1",
                            "name": "document-ia-api",
                            "namespace_id": "ns-1",
                        }
                    ],
                    "total_count": 1,
                }
            )
        if method == "GET" and parsed.path.endswith("/tags"):
            page = int(qs["page"][0])
            return _FakeHTTPResponse({"tags": pages.get(page, []), "total_count": 5})
        if method == "DELETE":
            deleted_ids.append(parsed.path.rsplit("/", 1)[-1])
            return _FakeHTTPResponse({})
        raise AssertionError(f"Unexpected {method} {req.full_url}")

    client = prune_mod.ScalewayRegistryClient(
        region="fr-par", secret_key=TEST_SECRET, page_size=2
    )
    with patch.object(urllib.request.OpenerDirector, "open", side_effect=fake_urlopen):
        report = prune_mod.execute_prune(
            client, namespace="ns", mode="staging", keep_staging=2, now=now
        )

    assert set(deleted_ids) == {"id-b", "id-d"}
    assert report.images[0].skipped_deleting == 1
    assert report.images[0].kept_deletable == 2


def test_pr_closed_exact_prefix_does_not_match_pr_420(prune_mod: Any) -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    tags = [
        prune_mod.TagRecord(
            "t1", "pr-42-a1b2c3d", "ready", now, "2026-12-07T10:00:00Z"
        ),
        prune_mod.TagRecord(
            "t2", "pr-42-e4f5a6b", "ready", now, "2026-12-07T10:00:00Z"
        ),
        prune_mod.TagRecord(
            "t3", "pr-420-a1b2c3d", "ready", now, "2026-12-07T10:00:00Z"
        ),
        prune_mod.TagRecord("t4", "pr-4-a1b2c3d", "ready", now, "2026-12-07T10:00:00Z"),
        prune_mod.TagRecord(
            "t5", "staging-a1b2c3d", "ready", now, "2026-12-07T10:00:00Z"
        ),
        prune_mod.TagRecord("t6", "v1.0.0", "ready", now, "2026-12-07T10:00:00Z"),
    ]
    candidates, stats, warnings = prune_mod.select_deletions_for_image(
        "document-ia-api",
        tags,
        mode="pr-closed",
        keep_staging=2,
        pr_number=42,
        pr_max_age_days=7,
        now=now,
    )
    assert warnings == []
    assert [c.tag_name for c in candidates] == ["pr-42-a1b2c3d", "pr-42-e4f5a6b"]
    assert stats.protected_tags == 1
    assert stats.kept_deletable == 3

    # Missing pr_number raises ValueError (not AssertionError)
    with pytest.raises(ValueError, match="--pr-number"):
        prune_mod.select_deletions_for_image(
            "document-ia-api",
            tags,
            mode="pr-closed",
            keep_staging=2,
            pr_number=None,
            pr_max_age_days=7,
            now=now,
        )


def test_dry_run_issues_zero_delete_calls_and_generates_summary(
    prune_mod: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    old = (now - timedelta(days=15)).strftime("%Y-%m-%dT%H:%M:%SZ")
    delete_called = False

    def fake_urlopen(req: Any, timeout: int = 30) -> _FakeHTTPResponse:
        nonlocal delete_called
        parsed = urllib.parse.urlparse(req.full_url)
        method = req.get_method()
        if method == "DELETE":
            delete_called = True
            raise AssertionError("DELETE must never be called in --dry-run mode")
        if parsed.path.endswith("/namespaces"):
            return _FakeHTTPResponse(
                {
                    "namespaces": [
                        {"id": "ns-1", "name": "registry-documentia-shared"}
                    ],
                    "total_count": 1,
                }
            )
        if parsed.path.endswith("/images"):
            return _FakeHTTPResponse(
                {
                    "images": [
                        {
                            "id": "img-1",
                            "name": "document-ia-api",
                            "namespace_id": "ns-1",
                        }
                    ],
                    "total_count": 1,
                }
            )
        if parsed.path.endswith("/tags"):
            return _FakeHTTPResponse(
                {
                    "tags": [
                        {
                            "id": "t1",
                            "name": "pr-7-abcdef1",
                            "status": "ready",
                            "created_at": old,
                        },
                    ],
                    "total_count": 1,
                }
            )
        raise AssertionError(f"Unexpected {method} {req.full_url}")

    summary_file = tmp_path / "summary.md"
    monkeypatch.setenv("SCW_REGISTRY_SECRET_KEY", TEST_SECRET)
    monkeypatch.setenv("SCW_REGISTRY_ENDPOINT", TEST_ENDPOINT)

    with patch.object(urllib.request.OpenerDirector, "open", side_effect=fake_urlopen):
        rc = prune_mod.main(
            [
                "--mode",
                "ttl",
                "--pr-max-age-days",
                "7",
                "--keep-staging",
                "2",
                "--dry-run",
                "--summary-output",
                str(summary_file),
            ]
        )

    assert rc == 0
    assert delete_called is False
    content = summary_file.read_text(encoding="utf-8")
    assert "DRY-RUN" in content
    assert "`pr-7-abcdef1`" in content
    assert TEST_SECRET not in content


def test_invalid_or_missing_created_at_is_fail_closed(prune_mod: Any) -> None:
    now = datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc)
    tags = [
        prune_mod.TagRecord("t1", "staging-bad1", "ready", None, ""),
        prune_mod.TagRecord("t2", "staging-bad2", "ready", None, "not-a-date"),
        prune_mod.TagRecord("t3", "pr-5-bad3", "ready", None, "2026-01-01T00:00:00"),
    ]
    candidates, stats, warnings = prune_mod.select_deletions_for_image(
        "document-ia-api",
        tags,
        mode="ttl",
        keep_staging=1,
        pr_number=None,
        pr_max_age_days=1,
        now=now,
    )
    assert candidates == []
    assert stats.skipped_invalid_date == 3
    assert len(warnings) == 3

    # Naive ISO timestamp is rejected by parse_iso_utc (fail-closed)
    assert prune_mod.parse_iso_utc("2026-01-01T00:00:00") is None
    assert prune_mod.parse_iso_utc("2026-01-01T00:00:00Z") is not None


def test_http_retries_429_5xx_and_idempotent_404_on_delete(prune_mod: Any) -> None:
    attempts = {"count": 0}

    def flaky_urlopen(req: Any, timeout: int = 30) -> _FakeHTTPResponse:
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise _make_http_error(429)
        if attempts["count"] == 2:
            raise _make_http_error(503)
        return _FakeHTTPResponse(
            {"namespaces": [{"id": "ns-1", "name": "ns"}], "total_count": 1}
        )

    client = prune_mod.ScalewayRegistryClient(
        region="fr-par", secret_key=TEST_SECRET, max_retries=3, backoff_base=0.0
    )
    with (
        patch.object(urllib.request.OpenerDirector, "open", side_effect=flaky_urlopen),
        patch("time.sleep", return_value=None),
    ):
        ns_id = client.get_namespace_id("ns")
    assert ns_id == "ns-1"
    assert attempts["count"] == 3

    # 404 on DELETE is idempotent and returns False
    with patch.object(
        urllib.request.OpenerDirector, "open", side_effect=_make_http_error(404)
    ):
        deleted = client.delete_tag("document-ia-api", "tag-gone", "staging-abcdef1")
    assert deleted is False


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "   ",
        ".",
        "..",
        "../namespaces",
        "img/123",
        "img\\123",
        "abc\ndef",
        "abc..def",
    ],
)
def test_rejects_dangerous_image_id_and_tag_id_before_url_construction(
    prune_mod: Any, bad_id: str
) -> None:
    client = prune_mod.ScalewayRegistryClient(region="fr-par", secret_key=TEST_SECRET)
    with patch.object(urllib.request.OpenerDirector, "open") as mock_open:
        with pytest.raises(prune_mod.ScalewayRegistryError, match="Invalid Scaleway"):
            client.list_image_tags(bad_id)
        with pytest.raises(prune_mod.ScalewayRegistryError, match="Invalid Scaleway"):
            client.delete_tag("document-ia-api", bad_id, "staging-abcdef1")
        mock_open.assert_not_called()


def test_secret_never_leaks_in_repr_exceptions_or_cli_output(
    prune_mod: Any, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client = prune_mod.ScalewayRegistryClient(
        region="fr-par", secret_key=TEST_SECRET, max_retries=1, backoff_base=0.0
    )
    assert TEST_SECRET not in repr(client)

    # HTTP error never leaks token
    with patch.object(
        urllib.request.OpenerDirector, "open", side_effect=_make_http_error(403)
    ):
        with pytest.raises(prune_mod.ScalewayRegistryError) as exc_info:
            client.get_namespace_id("ns")
    assert TEST_SECRET not in str(exc_info.value)

    # Network error that echoes token is redacted
    url_err = urllib.error.URLError(f"proxy error with {TEST_SECRET}")
    with patch.object(urllib.request.OpenerDirector, "open", side_effect=url_err):
        with pytest.raises(prune_mod.ScalewayRegistryError) as net_exc:
            client.get_namespace_id("ns")
    assert TEST_SECRET not in str(net_exc.value)
    assert "***" in str(net_exc.value)

    # Missing secret fails closed
    monkeypatch.delenv("SCW_REGISTRY_SECRET_KEY", raising=False)
    rc = prune_mod.main(["--mode", "staging", "--endpoint", TEST_ENDPOINT])
    assert rc == 1
    captured = capsys.readouterr()
    assert "SCW_REGISTRY_SECRET_KEY" in captured.err
    assert TEST_SECRET not in captured.err
    assert TEST_SECRET not in captured.out


def test_paginate_continues_when_page_smaller_than_page_size_but_below_total_count(
    prune_mod: Any,
) -> None:
    """QUAL-01: continue paginating when API returns fewer items than page_size while below total_count."""
    seen_pages: list[int] = []
    pages: dict[int, list[dict[str, Any]]] = {
        1: [
            {
                "id": "t-1",
                "name": "staging-1111111",
                "status": "ready",
                "created_at": "2026-12-07T09:00:00Z",
            },
            {
                "id": "t-2",
                "name": "staging-2222222",
                "status": "ready",
                "created_at": "2026-12-07T08:00:00Z",
            },
        ],
        2: [
            {
                "id": "t-3",
                "name": "staging-3333333",
                "status": "ready",
                "created_at": "2026-12-07T07:00:00Z",
            },
            {
                "id": "t-4",
                "name": "staging-4444444",
                "status": "ready",
                "created_at": "2026-12-07T06:00:00Z",
            },
        ],
        3: [
            {
                "id": "t-5",
                "name": "staging-5555555",
                "status": "ready",
                "created_at": "2026-12-07T05:00:00Z",
            },
        ],
    }

    def fake_open(req: Any, timeout: int = 30) -> _FakeHTTPResponse:
        parsed = urllib.parse.urlparse(req.full_url)
        qs = urllib.parse.parse_qs(parsed.query)
        page = int(qs["page"][0])
        seen_pages.append(page)
        # Server caps response at 2 items/page even though client requested page_size=10
        return _FakeHTTPResponse({"tags": pages.get(page, []), "total_count": 5})

    client = prune_mod.ScalewayRegistryClient(
        region="fr-par", secret_key=TEST_SECRET, page_size=10
    )
    with patch.object(urllib.request.OpenerDirector, "open", side_effect=fake_open):
        tags = client.list_image_tags("img-1")

    assert seen_pages == [1, 2, 3]
    assert [t.id for t in tags] == ["t-1", "t-2", "t-3", "t-4", "t-5"]


def test_client_blocks_http_redirects_to_protect_auth_header(prune_mod: Any) -> None:
    """SEC-03: 3xx redirects must fail closed without forwarding X-Auth-Token."""
    requested_urls: list[str] = []

    class _RedirectingHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> urllib.response.addinfourl:
            requested_urls.append(req.full_url)
            headers = Message()
            headers["Location"] = "https://attacker.example.com/steal-token"
            resp = urllib.response.addinfourl(
                io.BytesIO(b""), headers, req.full_url, code=302
            )
            resp.msg = "Found"
            return resp

    # Build an opener with our fake HTTPS handler + the real _NoRedirectHandler
    opener = urllib.request.build_opener(
        _RedirectingHTTPSHandler(),
        prune_mod._NoRedirectHandler(),
    )
    client = prune_mod.ScalewayRegistryClient(
        region="fr-par",
        secret_key=TEST_SECRET,
        max_retries=1,
        backoff_base=0.0,
        opener=opener,
    )
    with pytest.raises(prune_mod.ScalewayRegistryError, match="HTTP 302") as exc_info:
        client.get_namespace_id("ns")

    assert len(requested_urls) == 1
    assert requested_urls[0].startswith("https://api.scaleway.com/")
    assert TEST_SECRET not in str(exc_info.value)


def test_execute_prune_rejects_naive_now_datetime(prune_mod: Any) -> None:
    """QUAL-04: naive datetime for `now` must be rejected fail-closed."""
    client = prune_mod.ScalewayRegistryClient(region="fr-par", secret_key=TEST_SECRET)
    naive_now = datetime(2026, 12, 7, 10, 0, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        prune_mod.execute_prune(
            client,
            namespace="registry-documentia-shared",
            mode="staging",
            now=naive_now,
        )


def test_client_validates_timeout_and_page_size_bounds(prune_mod: Any) -> None:
    """QUAL-08: timeout must be > 0 and page_size must be in [1, 100]."""
    with pytest.raises(ValueError, match="timeout"):
        prune_mod.ScalewayRegistryClient(
            region="fr-par", secret_key=TEST_SECRET, timeout=0
        )
    with pytest.raises(ValueError, match="timeout"):
        prune_mod.ScalewayRegistryClient(
            region="fr-par", secret_key=TEST_SECRET, timeout=-5
        )
    with pytest.raises(ValueError, match="page_size"):
        prune_mod.ScalewayRegistryClient(
            region="fr-par", secret_key=TEST_SECRET, page_size=0
        )
    with pytest.raises(ValueError, match="page_size"):
        prune_mod.ScalewayRegistryClient(
            region="fr-par", secret_key=TEST_SECRET, page_size=101
        )
