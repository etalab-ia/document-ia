#!/usr/bin/env python3
"""Fail-closed Scaleway Container Registry retention & pruning tool.

Uses Python 3.12+ standard library exclusively (zero third-party dependencies).
Targets the Scaleway Registry API v1 (`https://api.scaleway.com/registry/v1`).

Security invariants:
- Authentication secret is read exclusively from `SCW_REGISTRY_SECRET_KEY`
  environment variable (never accepted as a CLI argument, never logged or
  exposed in exceptions or object representations).
- Strict image allowlist (`ALLOWED_IMAGES`): any image outside the 5 managed
  `document-ia-*` images (e.g. `metabase`) is ignored before listing tags.
- Strict deletable tag prefix allowlist (`DELETABLE_TAG_PREFIXES`): only
  `staging-*` and `pr-*` tags can ever be deleted. Tags matching `v*`,
  `sandbox-*`, `sha-*`, `latest`, or any other prefix are unconditionally
  protected via a double guard (selection + pre-DELETE assertion).
- Fail-closed timestamp handling: tags missing a valid UTC ISO-8601
  `created_at` timestamp are preserved with a warning.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any, cast
import urllib.error
import urllib.parse
import urllib.request

ALLOWED_IMAGES: frozenset[str] = frozenset(
    {
        "document-ia-api",
        "document-ia-worker",
        "document-ia-remove-ppi",
        "document-ia-replicate-analytics",
        "document-ia-evals",
    }
)

DELETABLE_TAG_PREFIXES: tuple[str, ...] = ("staging-", "pr-")

SCW_API_HOST: str = "https://api.scaleway.com"
SCW_ENDPOINT_RE: re.Pattern[str] = re.compile(
    r"^rg\.([a-z0-9-]+)\.scw\.cloud/([a-z0-9][a-z0-9._-]*)$"
)
REGION_RE: re.Pattern[str] = re.compile(r"^[a-z0-9-]+$")
NAMESPACE_RE: re.Pattern[str] = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
RESOURCE_ID_RE: re.Pattern[str] = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")

DEFAULT_TIMEOUT_SECONDS: int = 30
DEFAULT_MAX_RETRIES: int = 3
DEFAULT_BACKOFF_SECONDS: float = 1.0
DEFAULT_PAGE_SIZE: int = 100
DEFAULT_MAX_PAGES: int = 200
RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


def _empty_str_list() -> list[str]:
    return []


def _empty_image_stats_list() -> list[ImagePruneStats]:
    return []


def _sanitize_gha_message(message: str) -> str:
    """Prevent GitHub Actions workflow command injection via newlines."""
    return message.replace("\r", " ").replace("\n", " ")


class ScalewayRegistryError(RuntimeError):
    """Raised on Scaleway Registry API or safety-guardrail failures.

    Never contains credentials or authentication headers.
    """


@dataclass(frozen=True)
class ImageRecord:
    """Managed container image metadata from Scaleway Registry API v1."""

    id: str
    name: str
    namespace_id: str


@dataclass(frozen=True)
class TagRecord:
    """Container image tag metadata from Scaleway Registry API v1."""

    id: str
    name: str
    status: str
    created_at: datetime | None
    raw_created_at: str


@dataclass(frozen=True)
class DeletionCandidate:
    """Tag selected for deletion with its justification."""

    image_name: str
    tag_id: str
    tag_name: str
    created_at: datetime | None
    reason: str


@dataclass
class ImagePruneStats:
    """Per-image retention statistics."""

    image_name: str
    total_tags: int = 0
    protected_tags: int = 0
    skipped_deleting: int = 0
    skipped_invalid_date: int = 0
    kept_deletable: int = 0
    deleted_tags: list[str] = field(default_factory=_empty_str_list)
    already_deleted_tags: list[str] = field(default_factory=_empty_str_list)
    would_delete_tags: list[str] = field(default_factory=_empty_str_list)


@dataclass
class PruneReport:
    """Aggregated report for a prune execution."""

    mode: str
    region: str
    namespace: str
    dry_run: bool
    images: list[ImagePruneStats] = field(default_factory=_empty_image_stats_list)
    warnings: list[str] = field(default_factory=_empty_str_list)

    @property
    def total_deleted(self) -> int:
        return sum(len(img.deleted_tags) for img in self.images)

    @property
    def total_already_deleted(self) -> int:
        return sum(len(img.already_deleted_tags) for img in self.images)

    @property
    def total_would_delete(self) -> int:
        return sum(len(img.would_delete_tags) for img in self.images)


def validate_resource_id(value: str, label: str) -> str:
    """Validate Scaleway resource IDs before embedding in URL path segments.

    Rejects empty values, path traversal segments (`.`, `..`), slashes,
    backslashes, and control characters (fail-closed).
    """
    cleaned = value.strip()
    if (
        not cleaned
        or cleaned in (".", "..")
        or "/" in cleaned
        or "\\" in cleaned
        or ".." in cleaned
        or not RESOURCE_ID_RE.match(cleaned)
    ):
        raise ScalewayRegistryError(
            f"Invalid Scaleway {label}: refusing to construct URL path segment."
        )
    return cleaned


def parse_endpoint(endpoint: str) -> tuple[str, str]:
    """Extract and validate `(region, namespace)` from a Scaleway endpoint."""
    cleaned = endpoint.strip()
    match = SCW_ENDPOINT_RE.match(cleaned)
    if not match:
        raise ValueError(
            "Invalid Scaleway registry endpoint: expected "
            "'rg.<region>.scw.cloud/<namespace>'."
        )
    return match.group(1), match.group(2)


def resolve_region_and_namespace(
    endpoint: str | None,
    region: str | None,
    namespace: str | None,
) -> tuple[str, str]:
    """Resolve `(region, namespace)` from endpoint and optional CLI overrides."""
    resolved_region: str | None = None
    resolved_namespace: str | None = None

    if endpoint and endpoint.strip():
        resolved_region, resolved_namespace = parse_endpoint(endpoint)

    if region and region.strip():
        resolved_region = region.strip()
    if namespace and namespace.strip():
        resolved_namespace = namespace.strip()

    if not resolved_region or not REGION_RE.match(resolved_region):
        raise ValueError(
            "Missing or invalid Scaleway region (provide --endpoint or --region)."
        )
    if not resolved_namespace or not NAMESPACE_RE.match(resolved_namespace):
        raise ValueError(
            "Missing or invalid Scaleway namespace (provide --endpoint or --namespace)."
        )

    return resolved_region, resolved_namespace


def parse_iso_utc(raw: object) -> datetime | None:
    """Parse an ISO-8601 timezone-aware timestamp into UTC, or return None."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(cleaned)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def is_tag_deletable(image_name: str, tag_name: str) -> bool:
    """Return True only if both image and tag prefix are in the strict allowlists."""
    if image_name not in ALLOWED_IMAGES:
        return False
    return tag_name.startswith(DELETABLE_TAG_PREFIXES)


def assert_tag_deletable(image_name: str, tag_name: str) -> None:
    """Fail-closed final guardrail executed immediately before every DELETE call."""
    if not is_tag_deletable(image_name, tag_name):
        raise ScalewayRegistryError(
            f"Refusing to delete protected tag '{tag_name}' on image '{image_name}' "
            "(fail-closed allowlist guard)."
        )


def _md_code(value: str) -> str:
    sanitized = (
        value.replace("\r", " ")
        .replace("\n", " ")
        .replace("`", "'")
        .replace("|", "\\|")
    )
    return f"`{sanitized}`"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block all HTTP redirects so X-Auth-Token is never forwarded."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            "Redirects are disabled for Scaleway Registry API requests",
            headers,
            fp,
        )


class ScalewayRegistryClient:
    """Minimal stdlib HTTP client for Scaleway Container Registry API v1."""

    def __init__(
        self,
        region: str,
        secret_key: str,
        *,
        timeout: int = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_SECONDS,
        max_pages: int = DEFAULT_MAX_PAGES,
        page_size: int = DEFAULT_PAGE_SIZE,
        opener: urllib.request.OpenerDirector | None = None,
    ) -> None:
        if not REGION_RE.match(region):
            raise ValueError(f"Invalid Scaleway region '{region}'.")
        if not secret_key or not secret_key.strip():
            raise ValueError("SCW_REGISTRY_SECRET_KEY must be a non-empty string.")
        if timeout <= 0:
            raise ValueError("timeout must be > 0.")
        if max_retries < 1:
            raise ValueError("max_retries must be >= 1.")
        if max_pages < 1:
            raise ValueError("max_pages must be >= 1.")
        if not (1 <= page_size <= 100):
            raise ValueError("page_size must be between 1 and 100.")

        self.region = region
        self._secret_key = secret_key.strip()
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.max_pages = max_pages
        self.page_size = page_size
        self._opener = (
            opener
            if opener is not None
            else urllib.request.build_opener(_NoRedirectHandler())
        )

    def __repr__(self) -> str:
        return f"ScalewayRegistryClient(region={self.region!r}, secret_key='***')"

    def _redact(self, message: str) -> str:
        if self._secret_key and self._secret_key in message:
            return message.replace(self._secret_key, "***")
        return message

    def _build_url(self, path: str, query: dict[str, str] | None = None) -> str:
        encoded_region = urllib.parse.quote(self.region, safe="")
        base = f"{SCW_API_HOST}/registry/v1/regions/{encoded_region}{path}"
        if not query:
            return base
        return f"{base}?{urllib.parse.urlencode(query)}"

    def _retry_delay(self, attempt: int, headers: Any | None = None) -> float:
        if headers is not None:
            retry_after = headers.get("Retry-After")
            if isinstance(retry_after, str) and retry_after.strip().isdigit():
                return min(float(int(retry_after.strip())), 30.0)
        return self.backoff_base * (2 ** (attempt - 1))

    def _request(
        self,
        method: str,
        path: str,
        query: dict[str, str] | None = None,
        *,
        allow_404: bool = False,
    ) -> dict[str, Any] | None:
        url = self._build_url(path, query)
        headers = {
            "X-Auth-Token": self._secret_key,
            "Accept": "application/json",
            "User-Agent": "document-ia-scw-registry-prune/1.0",
        }

        for attempt in range(1, self.max_retries + 1):
            request = urllib.request.Request(url, headers=headers, method=method)
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    raw_body = response.read()
                    if not raw_body:
                        return {}
                    parsed: object = json.loads(raw_body.decode("utf-8"))
                    if not isinstance(parsed, dict):
                        raise ScalewayRegistryError(
                            f"Scaleway Registry API {method} {path} returned unexpected JSON payload."
                        )
                    return cast(dict[str, Any], parsed)
            except urllib.error.HTTPError as exc:
                status_code = exc.code
                if allow_404 and status_code == 404:
                    return None
                if status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    time.sleep(self._retry_delay(attempt, exc.headers))
                    continue
                raise ScalewayRegistryError(
                    f"Scaleway Registry API {method} {path} failed with HTTP {status_code}."
                ) from None
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if attempt < self.max_retries:
                    time.sleep(self._retry_delay(attempt))
                    continue
                reason = self._redact(str(exc))
                raise ScalewayRegistryError(
                    f"Scaleway Registry API {method} {path} network error: {reason}"
                ) from None
            except json.JSONDecodeError:
                raise ScalewayRegistryError(
                    f"Scaleway Registry API {method} {path} returned invalid JSON."
                ) from None

        raise ScalewayRegistryError(
            f"Scaleway Registry API {method} {path} exhausted retries."
        )

    def _paginate(
        self,
        path: str,
        item_key: str,
        query: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        base_query = dict(query or {})

        for page in range(1, self.max_pages + 1):
            page_query = {
                **base_query,
                "page": str(page),
                "page_size": str(self.page_size),
            }
            payload = self._request("GET", path, page_query)
            if payload is None:
                break
            raw_items: object = payload.get(item_key, [])
            if not isinstance(raw_items, list):
                raise ScalewayRegistryError(
                    f"Scaleway Registry API GET {path} returned non-list '{item_key}'."
                )
            items = cast(list[object], raw_items)
            for item in items:
                if isinstance(item, dict):
                    results.append(cast(dict[str, Any], item))

            total_count = payload.get("total_count")
            if not items:
                return results
            if isinstance(total_count, int) and not isinstance(total_count, bool):
                if len(results) >= total_count:
                    return results
            elif len(items) < self.page_size:
                return results

        raise ScalewayRegistryError(
            f"Scaleway Registry API GET {path} exceeded max_pages={self.max_pages}."
        )

    def get_namespace_id(self, namespace_name: str) -> str:
        """Resolve exact namespace ID by name (never substring match)."""
        namespaces = self._paginate(
            "/namespaces", "namespaces", query={"name": namespace_name}
        )
        for ns in namespaces:
            if ns.get("name") == namespace_name:
                ns_id = ns.get("id")
                if isinstance(ns_id, str) and ns_id.strip():
                    return validate_resource_id(ns_id, "namespace_id")
        raise ScalewayRegistryError(
            f"Scaleway registry namespace '{namespace_name}' not found in region '{self.region}'."
        )

    def list_allowed_images(self, namespace_id: str) -> list[ImageRecord]:
        """List only managed allowlisted images belonging strictly to `namespace_id`."""
        safe_ns_id = validate_resource_id(namespace_id, "namespace_id")
        raw_images = self._paginate(
            "/images", "images", query={"namespace_id": safe_ns_id}
        )
        allowed: list[ImageRecord] = []
        for img in raw_images:
            img_ns_id = img.get("namespace_id")
            img_name = img.get("name")
            img_id = img.get("id")
            if (
                img_ns_id == safe_ns_id
                and isinstance(img_name, str)
                and img_name in ALLOWED_IMAGES
                and isinstance(img_id, str)
                and img_id.strip()
            ):
                allowed.append(
                    ImageRecord(
                        id=validate_resource_id(img_id, "image_id"),
                        name=img_name,
                        namespace_id=safe_ns_id,
                    )
                )
        allowed.sort(key=lambda item: item.name)
        return allowed

    def list_image_tags(self, image_id: str) -> list[TagRecord]:
        """List all tags for an image across all pages."""
        safe_image_id = validate_resource_id(image_id, "image_id")
        encoded_image_id = urllib.parse.quote(safe_image_id, safe="")
        raw_tags = self._paginate(
            f"/images/{encoded_image_id}/tags",
            "tags",
            query={"order_by": "created_at_desc"},
        )
        records: list[TagRecord] = []
        for tag in raw_tags:
            tag_id = tag.get("id")
            tag_name = tag.get("name")
            if not isinstance(tag_id, str) or not tag_id.strip():
                continue
            if not isinstance(tag_name, str) or not tag_name.strip():
                continue
            raw_status = tag.get("status")
            status = raw_status if isinstance(raw_status, str) else ""
            raw_created = tag.get("created_at")
            raw_created_str = raw_created if isinstance(raw_created, str) else ""
            records.append(
                TagRecord(
                    id=validate_resource_id(tag_id, "tag_id"),
                    name=tag_name.strip(),
                    status=status,
                    created_at=parse_iso_utc(raw_created),
                    raw_created_at=raw_created_str,
                )
            )
        return records

    def delete_tag(self, image_name: str, tag_id: str, tag_name: str) -> bool:
        """Delete a tag after enforcing the final fail-closed allowlist guard.

        Returns True if the tag was deleted, or False if it was already absent (HTTP 404).
        """
        assert_tag_deletable(image_name, tag_name)
        safe_tag_id = validate_resource_id(tag_id, "tag_id")
        encoded_tag_id = urllib.parse.quote(safe_tag_id, safe="")
        response = self._request("DELETE", f"/tags/{encoded_tag_id}", allow_404=True)
        return response is not None


def select_deletions_for_image(
    image_name: str,
    tags: list[TagRecord],
    *,
    mode: str,
    keep_staging: int,
    pr_number: int | None,
    pr_max_age_days: int,
    now: datetime,
) -> tuple[list[DeletionCandidate], ImagePruneStats, list[str]]:
    """Compute fail-closed deletion candidates and stats for a single image."""
    stats = ImagePruneStats(image_name=image_name, total_tags=len(tags))
    warnings: list[str] = []
    candidates: list[DeletionCandidate] = []

    if image_name not in ALLOWED_IMAGES:
        stats.protected_tags = len(tags)
        return candidates, stats, warnings

    staging_tags: list[TagRecord] = []
    pr_tags: list[TagRecord] = []

    for tag in tags:
        if tag.status == "deleting":
            stats.skipped_deleting += 1
            continue
        if not is_tag_deletable(image_name, tag.name):
            stats.protected_tags += 1
            continue
        if tag.name.startswith("staging-"):
            staging_tags.append(tag)
        elif tag.name.startswith("pr-"):
            pr_tags.append(tag)
        else:
            stats.protected_tags += 1

    if mode in ("staging", "ttl"):
        valid_staging: list[TagRecord] = []
        for tag in staging_tags:
            if tag.created_at is None:
                stats.skipped_invalid_date += 1
                warnings.append(
                    f"Preserved '{image_name}:{tag.name}' (id={tag.id}): "
                    f"missing or invalid created_at '{tag.raw_created_at}'."
                )
            else:
                valid_staging.append(tag)

        valid_staging.sort(
            key=lambda t: (
                t.created_at or datetime.min.replace(tzinfo=timezone.utc),
                t.id,
            ),
            reverse=True,
        )
        kept = valid_staging[:keep_staging]
        to_delete = valid_staging[keep_staging:]
        stats.kept_deletable += len(kept)
        for tag in to_delete:
            candidates.append(
                DeletionCandidate(
                    image_name=image_name,
                    tag_id=tag.id,
                    tag_name=tag.name,
                    created_at=tag.created_at,
                    reason=f"staging retention (keep {keep_staging})",
                )
            )
    else:
        stats.kept_deletable += len(staging_tags)

    if mode == "pr-closed":
        if pr_number is None or pr_number < 1:
            raise ValueError(
                "--pr-number must be a positive integer in 'pr-closed' mode."
            )
        target_prefix = f"pr-{pr_number}-"
        for tag in pr_tags:
            if tag.name.startswith(target_prefix):
                candidates.append(
                    DeletionCandidate(
                        image_name=image_name,
                        tag_id=tag.id,
                        tag_name=tag.name,
                        created_at=tag.created_at,
                        reason=f"PR #{pr_number} closed",
                    )
                )
            else:
                stats.kept_deletable += 1
    elif mode == "ttl":
        cutoff = now - timedelta(days=pr_max_age_days)
        for tag in pr_tags:
            if tag.created_at is None:
                stats.skipped_invalid_date += 1
                warnings.append(
                    f"Preserved '{image_name}:{tag.name}' (id={tag.id}): "
                    f"missing or invalid created_at '{tag.raw_created_at}'."
                )
            elif tag.created_at < cutoff:
                candidates.append(
                    DeletionCandidate(
                        image_name=image_name,
                        tag_id=tag.id,
                        tag_name=tag.name,
                        created_at=tag.created_at,
                        reason=f"PR tag older than {pr_max_age_days}d",
                    )
                )
            else:
                stats.kept_deletable += 1
    else:
        stats.kept_deletable += len(pr_tags)

    return candidates, stats, warnings


def execute_prune(
    client: ScalewayRegistryClient,
    *,
    namespace: str,
    mode: str,
    keep_staging: int = 2,
    pr_number: int | None = None,
    pr_max_age_days: int = 7,
    dry_run: bool = False,
    now: datetime | None = None,
) -> PruneReport:
    """Run the full fail-closed pruning workflow against Scaleway Registry."""
    if mode not in ("staging", "pr-closed", "ttl"):
        raise ValueError(f"Unsupported mode '{mode}'.")
    if keep_staging < 1:
        raise ValueError("--keep-staging must be >= 1.")
    if pr_max_age_days < 1:
        raise ValueError("--pr-max-age-days must be >= 1.")
    if mode == "pr-closed" and (pr_number is None or pr_number < 1):
        raise ValueError("--pr-number must be a positive integer in 'pr-closed' mode.")

    if now is not None and now.tzinfo is None:
        raise ValueError("now must be timezone-aware.")
    effective_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    namespace_id = client.get_namespace_id(namespace)
    images = client.list_allowed_images(namespace_id)

    report = PruneReport(
        mode=mode,
        region=client.region,
        namespace=namespace,
        dry_run=dry_run,
    )

    for image in images:
        tags = client.list_image_tags(image.id)
        candidates, stats, warnings = select_deletions_for_image(
            image.name,
            tags,
            mode=mode,
            keep_staging=keep_staging,
            pr_number=pr_number,
            pr_max_age_days=pr_max_age_days,
            now=effective_now,
        )
        report.warnings.extend(warnings)

        for candidate in candidates:
            assert_tag_deletable(candidate.image_name, candidate.tag_name)
            if dry_run:
                stats.would_delete_tags.append(candidate.tag_name)
                print(
                    _sanitize_gha_message(
                        f"[DRY-RUN] Would delete {candidate.image_name}:{candidate.tag_name} "
                        f"({candidate.reason})"
                    )
                )
            else:
                deleted = client.delete_tag(
                    candidate.image_name, candidate.tag_id, candidate.tag_name
                )
                if deleted:
                    stats.deleted_tags.append(candidate.tag_name)
                    print(
                        _sanitize_gha_message(
                            f"[DELETED] {candidate.image_name}:{candidate.tag_name} "
                            f"({candidate.reason})"
                        )
                    )
                else:
                    stats.already_deleted_tags.append(candidate.tag_name)
                    print(
                        _sanitize_gha_message(
                            f"[ALREADY-DELETED] {candidate.image_name}:{candidate.tag_name} "
                            f"({candidate.reason})"
                        )
                    )

        report.images.append(stats)

    return report


def render_markdown_summary(report: PruneReport) -> str:
    """Render a clean Markdown summary suitable for `$GITHUB_STEP_SUMMARY`."""
    mode_label = f"{report.mode} (DRY-RUN)" if report.dry_run else report.mode
    action_col = "Would Delete" if report.dry_run else "Deleted"

    lines: list[str] = [
        f"### Scaleway Container Registry Prune — {_md_code(mode_label)}",
        "",
        f"- **Region**: {_md_code(report.region)}",
        f"- **Namespace**: {_md_code(report.namespace)}",
        f"- **Dry Run**: {_md_code(str(report.dry_run).lower())}",
        "",
        f"| Image | Total | Protected | Kept | Skipped (deleting) | Skipped (invalid date) | {action_col} |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for stats in report.images:
        acted_count = (
            len(stats.would_delete_tags) if report.dry_run else len(stats.deleted_tags)
        )
        lines.append(
            f"| {_md_code(stats.image_name)} | {stats.total_tags} | "
            f"{stats.protected_tags} | {stats.kept_deletable} | "
            f"{stats.skipped_deleting} | {stats.skipped_invalid_date} | {acted_count} |"
        )

    lines.append("")
    if report.dry_run:
        lines.append(
            f"**Total tags that would be deleted**: `{report.total_would_delete}`"
        )
    else:
        lines.append(f"**Total tags deleted**: `{report.total_deleted}`")
        if report.total_already_deleted > 0:
            lines.append(
                f"**Already deleted (HTTP 404 idempotent)**: `{report.total_already_deleted}`"
            )

    tag_details: list[str] = []
    for stats in report.images:
        tags = stats.would_delete_tags if report.dry_run else stats.deleted_tags
        if tags:
            formatted_tags = ", ".join(_md_code(t) for t in tags)
            tag_details.append(f"- {_md_code(stats.image_name)}: {formatted_tags}")

    if tag_details:
        lines.extend(["", f"#### {action_col} Tags", *tag_details])

    if report.warnings:
        lines.extend(["", "#### Warnings (Fail-Closed Preserved)"])
        for warning in report.warnings:
            lines.append(f"- {_sanitize_gha_message(warning)}")

    return "\n".join(lines) + "\n"


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Expected positive integer, got '{value}'."
        ) from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError(f"Expected integer >= 1, got '{value}'.")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser (never accepts secret key via CLI)."""
    parser = argparse.ArgumentParser(
        description="Fail-closed Scaleway Container Registry tag retention tool."
    )
    parser.add_argument(
        "--mode",
        required=True,
        choices=("staging", "pr-closed", "ttl"),
        help="Pruning mode: staging, pr-closed, or ttl.",
    )
    parser.add_argument(
        "--endpoint",
        default=None,
        help="Scaleway registry endpoint (defaults to SCW_REGISTRY_ENDPOINT env var).",
    )
    parser.add_argument(
        "--region",
        default=None,
        help="Optional Scaleway region override (e.g. fr-par).",
    )
    parser.add_argument(
        "--namespace",
        default=None,
        help="Optional Scaleway namespace override.",
    )
    parser.add_argument(
        "--keep-staging",
        type=_positive_int,
        default=2,
        help="Number of most recent staging-* tags to keep per image (>= 1).",
    )
    parser.add_argument(
        "--pr-number",
        type=_positive_int,
        default=None,
        help="Pull request number to prune (required for --mode pr-closed, >= 1).",
    )
    parser.add_argument(
        "--pr-max-age-days",
        type=_positive_int,
        default=7,
        help="Maximum age in days for pr-* tags in ttl mode (>= 1).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Simulate pruning without issuing any DELETE requests.",
    )
    parser.add_argument(
        "--summary-output",
        default=None,
        help="Optional file path to write the Markdown summary.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.mode == "pr-closed" and args.pr_number is None:
        parser.error("--pr-number is required when --mode is 'pr-closed'.")

    secret_key = os.environ.get("SCW_REGISTRY_SECRET_KEY", "").strip()
    if not secret_key:
        print(
            "::error::SCW_REGISTRY_SECRET_KEY environment variable is required (fail-closed).",
            file=sys.stderr,
        )
        return 1

    endpoint = args.endpoint or os.environ.get("SCW_REGISTRY_ENDPOINT")
    try:
        region, namespace = resolve_region_and_namespace(
            endpoint=endpoint,
            region=args.region,
            namespace=args.namespace,
        )
        client = ScalewayRegistryClient(region=region, secret_key=secret_key)
        report = execute_prune(
            client,
            namespace=namespace,
            mode=args.mode,
            keep_staging=args.keep_staging,
            pr_number=args.pr_number,
            pr_max_age_days=args.pr_max_age_days,
            dry_run=args.dry_run,
        )
    except (ValueError, ScalewayRegistryError) as exc:
        print(f"::error::{_sanitize_gha_message(str(exc))}", file=sys.stderr)
        return 1

    for warning in report.warnings:
        print(f"::warning::{_sanitize_gha_message(warning)}")

    summary_md = render_markdown_summary(report)
    if args.summary_output:
        summary_path = Path(args.summary_output)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(summary_md, encoding="utf-8")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
