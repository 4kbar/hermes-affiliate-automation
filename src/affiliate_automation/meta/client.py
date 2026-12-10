import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from pydantic import SecretStr

from src.affiliate_automation.config import Settings, settings


class MetaConfigurationError(ValueError):
    """Raised when required read-only Meta API settings are missing or invalid."""


class MetaResponseError(RuntimeError):
    """Raised when Meta returns a response that does not match the expected shape."""


class MetaRateLimitError(RuntimeError):
    """Raised when Meta's response body identifies an API rate limit."""


class MetaAuthenticationError(RuntimeError):
    """Raised when Meta rejects an expired, invalid, or revoked access token."""


class MetaPermissionError(RuntimeError):
    """Raised when Meta reports that required read access is missing."""


MAX_PAGES = 1000


async def collect_pages(
    fetch: Callable[..., Awaitable[dict]],
    *,
    max_pages: int = MAX_PAGES,
) -> list[dict[str, Any]]:
    """Follow ``after`` cursors until Meta reports no more pages.

    Raises ``MetaResponseError`` for malformed pages, a missing or repeated
    cursor, or more than ``max_pages`` pages, so a misbehaving API cannot keep
    the caller looping forever.
    """
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    seen: set[str] = set()
    for _ in range(max_pages):
        page = await fetch(limit=MetaClient.MAX_PAGE_SIZE, after=cursor)
        if not isinstance(page, dict):
            raise MetaResponseError("Meta returned an invalid page response")
        data = page.get("data")
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise MetaResponseError("Meta returned an invalid data page")
        rows.extend(data)
        paging = page.get("paging") or {}
        if not isinstance(paging, dict):
            raise MetaResponseError("Meta returned invalid pagination metadata")
        if not paging.get("has_more"):
            return rows
        cursors = paging.get("cursors") or {}
        next_cursor = cursors.get("after") if isinstance(cursors, dict) else None
        if not isinstance(next_cursor, str) or not next_cursor.strip() or next_cursor in seen:
            raise MetaResponseError("Meta pagination cursor is invalid or repeated")
        seen.add(next_cursor)
        cursor = next_cursor
    raise MetaResponseError(f"Meta pagination exceeded the {max_pages}-page limit")


class MetaClient:
    MAX_PAGE_SIZE = 100
    MAX_RETRIES = 2
    MAX_RETRY_DELAY_SECONDS = 10.0
    RATE_LIMIT_ERROR_CODES = {4, 17, 32, 341, 613, 80000, 80004}

    def __init__(
        self,
        config: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.config = config or settings
        self.transport = transport
        self.base_url = (
            f"https://graph.facebook.com/{self.config.meta_api_version}"
        )

    def _request_headers(self) -> dict[str, str]:
        token: SecretStr = self.config.meta_access_token
        access_token = token.get_secret_value().strip()
        if not access_token:
            raise MetaConfigurationError("META_ACCESS_TOKEN is not configured")
        return {"Authorization": f"Bearer {access_token}"}

    def _account_path(self) -> str:
        account_id = self.config.meta_ad_account_id.strip()
        if account_id.startswith("act_"):
            account_id = account_id[4:]
        if not account_id or not account_id.isdecimal():
            raise MetaConfigurationError("META_AD_ACCOUNT_ID is not valid")
        return f"act_{account_id}"

    @staticmethod
    def _retry_delay(response: httpx.Response | None, attempt: int) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After", "").strip()
            try:
                return min(max(float(retry_after), 0.0), MetaClient.MAX_RETRY_DELAY_SECONDS)
            except ValueError:
                try:
                    retry_at = parsedate_to_datetime(retry_after)
                    return min(
                        max((retry_at - datetime.now(retry_at.tzinfo)).total_seconds(), 0.0),
                        MetaClient.MAX_RETRY_DELAY_SECONDS,
                    )
                except (TypeError, ValueError, OverflowError):
                    pass
        return min(0.25 * (2**attempt), MetaClient.MAX_RETRY_DELAY_SECONDS)

    @staticmethod
    def _clean_response(payload: dict[str, Any]) -> dict[str, Any]:
        """Omit paging URLs because Graph API next URLs can contain credentials."""
        paging = payload.get("paging")
        if not isinstance(paging, dict):
            return payload
        cursors = paging.get("cursors")
        clean_paging: dict[str, Any] = {"has_more": bool(paging.get("next"))}
        if isinstance(cursors, dict):
            clean_paging["cursors"] = {
                key: value for key, value in cursors.items()
                if key in {"before", "after"} and isinstance(value, str)
            }
        return {**payload, "paging": clean_paging}

    @classmethod
    def _graph_error_code(cls, response: httpx.Response) -> int | None:
        try:
            error = response.json().get("error", {})
            code = error.get("code") if isinstance(error, dict) else None
            return int(code) if code is not None else None
        except (ValueError, TypeError, AttributeError):
            return None

    async def _get(self, path: str, params: dict[str, Any]) -> dict:
        headers = self._request_headers()
        async with httpx.AsyncClient(timeout=30, headers=headers, transport=self.transport) as client:
            for attempt in range(self.MAX_RETRIES + 1):
                response: httpx.Response | None = None
                try:
                    response = await client.get(f"{self.base_url}/{path}", params=params)
                    graph_error_code = (
                        self._graph_error_code(response) if response.status_code >= 400 else None
                    )
                    if graph_error_code == 190:
                        raise MetaAuthenticationError("Meta access token is invalid or expired")
                    if graph_error_code in {10, 200}:
                        raise MetaPermissionError("Meta access token lacks required read permission")
                    if graph_error_code in self.RATE_LIMIT_ERROR_CODES:
                        raise MetaRateLimitError("Meta API rate limit reached")

                    retry_after = response.headers.get("Retry-After", "").strip()
                    retryable_status = response.status_code >= 500 or (
                        response.status_code == 429 and bool(retry_after)
                    )
                    if retryable_status and attempt < self.MAX_RETRIES:
                        await asyncio.sleep(self._retry_delay(response, attempt))
                        continue
                    response.raise_for_status()
                    payload = response.json()
                    if not isinstance(payload, dict):
                        raise MetaResponseError("Meta API returned an unexpected response format")
                    return self._clean_response(payload)
                except (httpx.TimeoutException, httpx.TransportError):
                    if attempt >= self.MAX_RETRIES:
                        raise
                    await asyncio.sleep(self._retry_delay(response, attempt))
                except httpx.HTTPStatusError as exc:
                    retryable_status = exc.response.status_code >= 500 or (
                        exc.response.status_code == 429
                        and bool(exc.response.headers.get("Retry-After", "").strip())
                    )
                    if not retryable_status or attempt >= self.MAX_RETRIES:
                        raise
                    await asyncio.sleep(self._retry_delay(exc.response, attempt))
        raise RuntimeError("Meta request retry loop ended unexpectedly")

    def _page_params(self, limit: int, after: str | None, **params: Any) -> dict[str, Any]:
        if not 1 <= limit <= self.MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {self.MAX_PAGE_SIZE}")
        if after is not None and (not after.strip() or len(after) > 2048):
            raise ValueError("after cursor is invalid")
        result = {"limit": limit, **params}
        if after:
            result["after"] = after
        return result

    async def list_campaigns(self, limit: int = 25, after: str | None = None) -> dict:
        return await self._get(
            f"{self._account_path()}/campaigns",
            self._page_params(
                limit, after,
                fields="id,name,objective,status,effective_status,daily_budget,lifetime_budget",
            ),
        )

    async def list_ad_sets(self, limit: int = 25, after: str | None = None) -> dict:
        return await self._get(
            f"{self._account_path()}/adsets",
            self._page_params(
                limit, after,
                fields="id,campaign_id,name,status,effective_status,daily_budget,lifetime_budget",
            ),
        )

    async def list_ads(self, limit: int = 25, after: str | None = None) -> dict:
        return await self._get(
            f"{self._account_path()}/ads",
            self._page_params(
                limit, after,
                fields="id,campaign_id,adset_id,name,status,effective_status",
            ),
        )

    @staticmethod
    def _validate_object_id(object_id: str) -> str:
        if not object_id.isdecimal() or len(object_id) > 32:
            raise ValueError("Meta object ID is not valid")
        return object_id

    @staticmethod
    def _validate_date_preset(date_preset: str) -> str:
        allowed = {
            "today", "yesterday", "this_month", "last_month", "this_quarter",
            "maximum", "data_maximum", "last_3d", "last_7d", "last_14d",
            "last_28d", "last_30d", "last_90d", "last_week_mon_sun",
            "last_week_sun_sat", "last_quarter", "last_year",
            "this_week_mon_today", "this_week_sun_today", "this_year",
        }
        if date_preset not in allowed:
            raise ValueError("date_preset is not supported")
        return date_preset

    async def get_campaign_insights(
        self, campaign_id: str, limit: int = 25, after: str | None = None,
        date_preset: str = "last_7d",
    ) -> dict:
        campaign_id = self._validate_object_id(campaign_id)
        date_preset = self._validate_date_preset(date_preset)
        return await self._get(
            f"{campaign_id}/insights",
            self._page_params(
                limit, after, level="campaign", date_preset=date_preset,
                time_increment=1,
                fields="campaign_id,campaign_name,date_start,date_stop,spend,impressions,reach,clicks,ctr,cpc,cpm",
            ),
        )

    async def get_ad_insights(
        self, ad_id: str, limit: int = 25, after: str | None = None,
        date_preset: str = "last_7d",
    ) -> dict:
        ad_id = self._validate_object_id(ad_id)
        date_preset = self._validate_date_preset(date_preset)
        return await self._get(
            f"{ad_id}/insights",
            self._page_params(
                limit, after, level="ad", date_preset=date_preset,
                time_increment=1,
                fields="ad_id,ad_name,campaign_id,campaign_name,date_start,date_stop,spend,impressions,reach,clicks,ctr,cpc,cpm",
            ),
        )

    async def get_account(self) -> dict:
        account_path = self._account_path()
        return await self._get(
            account_path,
            {"fields": "id,name,account_status,currency"},
        )

    async def get_permissions(self) -> dict:
        """Return permissions granted to the current Meta token principal."""
        return await self._get("me/permissions", {})

    async def get_insights(self, limit: int = 25, after: str | None = None) -> dict:
        account_path = self._account_path()
        return await self._get(
            f"{account_path}/insights",
            self._page_params(
                limit, after, level="account", date_preset="last_7d",
                fields="account_name,spend,impressions,clicks,ctr,cpc",
            ),
        )
