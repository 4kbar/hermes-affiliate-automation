"""Read-only Meta account readiness report and local CLI."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from src.affiliate_automation.meta.client import (
    MetaAuthenticationError,
    MetaClient,
    MetaConfigurationError,
    MetaPermissionError,
    MetaRateLimitError,
    MetaResponseError,
)


ACCOUNT_STATUS = {
    1: "ACTIVE",
    2: "DISABLED",
    3: "UNSETTLED",
    7: "PENDING_RISK_REVIEW",
    8: "PENDING_SETTLEMENT",
    9: "IN_GRACE_PERIOD",
    100: "PENDING_CLOSURE",
    101: "CLOSED",
    201: "ANY_ACTIVE",
    202: "ANY_CLOSED",
}


def _masked_account_id(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip()
    if normalized.startswith("act_"):
        normalized = normalized[4:]
    if not normalized.isdecimal():
        return "invalid"
    if len(normalized) <= 5:
        return "act_***"
    return f"act_{normalized[:3]}***{normalized[-2:]}"


def _safe_error(error: Exception) -> dict[str, Any]:
    if isinstance(error, MetaAuthenticationError):
        return {"category": "authentication_rejected"}
    if isinstance(error, MetaPermissionError):
        return {"category": "permission_denied"}
    if isinstance(error, MetaRateLimitError):
        return {"category": "rate_limited"}
    if isinstance(error, MetaConfigurationError):
        return {"category": "configuration_invalid"}
    if isinstance(error, MetaResponseError):
        return {"category": "unexpected_response"}
    if isinstance(error, httpx.TimeoutException):
        return {"category": "timeout"}
    if isinstance(error, httpx.RequestError):
        return {"category": "network_error"}
    if isinstance(error, httpx.HTTPStatusError):
        result: dict[str, Any] = {
            "category": "http_error",
            "http_status": error.response.status_code,
        }
        try:
            payload = error.response.json().get("error", {})
            if isinstance(payload, dict):
                for key in ("code", "error_subcode", "type"):
                    value = payload.get(key)
                    if isinstance(value, (int, str)):
                        result[key] = value
        except (ValueError, TypeError, AttributeError):
            pass
        return result
    return {"category": "unexpected_error", "error_type": type(error).__name__}


async def _probe(operation: Callable[[], Awaitable[Any]]) -> dict[str, Any]:
    try:
        return {"status": "ok", "data": await operation()}
    except Exception as exc:
        return {"status": "error", "error": _safe_error(exc)}


async def _collect_pages(fetch: Callable[..., Awaitable[dict]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    seen: set[str] = set()
    for _ in range(1000):
        page = await fetch(limit=100, after=cursor)
        if not isinstance(page, dict):
            raise MetaResponseError("Meta returned an invalid page")
        data = page.get("data")
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise MetaResponseError("Meta returned an invalid data collection")
        rows.extend(data)
        paging = page.get("paging") or {}
        if not isinstance(paging, dict):
            raise MetaResponseError("Meta returned invalid pagination metadata")
        if not paging.get("has_more"):
            return rows
        cursors = paging.get("cursors") or {}
        next_cursor = cursors.get("after") if isinstance(cursors, dict) else None
        if not isinstance(next_cursor, str) or not next_cursor.strip() or next_cursor in seen:
            raise MetaResponseError("Meta returned an invalid pagination cursor")
        seen.add(next_cursor)
        cursor = next_cursor
    raise MetaResponseError("Meta pagination exceeded the 1000-page readiness limit")


def _successful_data(probe: dict[str, Any]) -> Any:
    return probe.get("data") if probe.get("status") == "ok" else None


async def build_meta_readiness_report(
    client: MetaClient | None = None,
) -> dict[str, Any]:
    """Check read access and visible account objects without database access."""
    meta = client or MetaClient()
    probes: dict[str, dict[str, Any]] = {}
    probes["account"] = await _probe(meta.get_account)
    probes["campaigns"] = await _probe(lambda: _collect_pages(meta.list_campaigns))
    probes["ad_sets"] = await _probe(lambda: _collect_pages(meta.list_ad_sets))
    probes["ads"] = await _probe(lambda: _collect_pages(meta.list_ads))
    probes["account_insights"] = await _probe(lambda: meta.get_insights(limit=1))
    probes["permissions"] = await _probe(meta.get_permissions)

    campaign_data = _successful_data(probes["campaigns"])
    campaigns = campaign_data if isinstance(campaign_data, list) else None
    ad_data = _successful_data(probes["ads"])
    ads = ad_data if isinstance(ad_data, list) else None
    for key, collection, id_key, fetch in (
        ("sample_campaign_insights", campaigns, "id", meta.get_campaign_insights),
        ("sample_ad_insights", ads, "id", meta.get_ad_insights),
    ):
        if collection is None:
            probes[key] = {"status": "skipped_collection_unavailable"}
            continue
        if len(collection) == 0:
            probes[key] = {"status": "skipped_empty_collection"}
            continue
        object_id = collection[0].get(id_key)
        if not isinstance(object_id, str):
            probes[key] = {"status": "error", "error": {"category": "invalid_object_id"}}
            continue
        probes[key] = await _probe(lambda fetch=fetch, object_id=object_id: fetch(object_id, limit=1))

    account = _successful_data(probes["account"])
    account = account if isinstance(account, dict) else {}
    account_status = account.get("account_status")
    try:
        account_status = ACCOUNT_STATUS.get(int(account_status), f"UNKNOWN_{account_status}")
    except (TypeError, ValueError):
        account_status = "unavailable" if account_status is None else f"UNKNOWN_{account_status}"
    configured_id = getattr(meta.config, "meta_ad_account_id", "")
    returned_id = account.get("id")
    normalized_returned = str(returned_id or "").removeprefix("act_")
    normalized_configured = str(configured_id or "").strip().removeprefix("act_")
    warnings: list[str] = []
    if campaigns == [] and probes["campaigns"]["status"] == "ok":
        warnings.append(
            "No campaigns are visible in the configured account; zero results alone do not indicate a permission error."
        )
    elif campaigns is None:
        warnings.append("Campaign count is unavailable because the campaign endpoint failed.")
    if normalized_returned and normalized_configured and normalized_returned != normalized_configured:
        warnings.append("The returned account ID differs from the configured account ID.")

    status_counts = (
        Counter(
            str(row.get("effective_status") or row.get("status") or "UNKNOWN").upper()
            for row in campaigns
        )
        if campaigns is not None
        else None
    )
    active_count = status_counts.get("ACTIVE", 0) if status_counts is not None else None
    permission_rows = _successful_data(probes["permissions"])
    if isinstance(permission_rows, dict) and isinstance(permission_rows.get("data"), list):
        permissions = [
            {"name": row.get("permission"), "status": row.get("status")}
            for row in permission_rows["data"]
            if isinstance(row, dict)
        ]
        ads_read_granted: bool | None = any(
            row["name"] == "ads_read" and str(row["status"]).lower() == "granted"
            for row in permissions
        )
    else:
        permissions = None
        ads_read_granted = None

    required_probes = (
        "account", "campaigns", "ad_sets", "ads", "account_insights", "permissions"
    )
    all_required_ok = all(probes[name]["status"] == "ok" for name in required_probes)
    sample_insights_ok = all(
        probes[name]["status"] in {
            "ok", "skipped_empty_collection", "skipped_collection_unavailable"
        }
        for name in ("sample_campaign_insights", "sample_ad_insights")
    )
    if (
        not all_required_ok
        or not sample_insights_ok
        or ads_read_granted is not True
        or account_status != "ACTIVE"
    ):
        readiness = "needs_attention"
    elif not campaigns:
        readiness = "connected_empty"
    else:
        readiness = "connected_with_campaigns"

    insights_data = _successful_data(probes["account_insights"])
    insight_rows = insights_data.get("data") if isinstance(insights_data, dict) else None
    return {
        "readiness": readiness,
        "account": {
            "id": _masked_account_id(returned_id or configured_id),
            "name": account.get("name"),
            "status": account_status,
            "active": account_status == "ACTIVE",
            "currency": account.get("currency"),
        },
        "campaigns": {
            "total": len(campaigns) if campaigns is not None else None,
            "active": active_count,
            "nonactive": len(campaigns) - active_count if active_count is not None else None,
            "statuses": dict(status_counts) if status_counts is not None else None,
        },
        "ad_sets": {
            "total": len(_successful_data(probes["ad_sets"]))
            if isinstance(_successful_data(probes["ad_sets"]), list) else None
        },
        "ads": {"total": len(ads) if ads is not None else None},
        "insights": {
            "account_sample_rows": len(insight_rows)
            if isinstance(insight_rows, list) else None,
            "campaign_sample_status": probes["sample_campaign_insights"]["status"],
            "ad_sample_status": probes["sample_ad_insights"]["status"],
        },
        "permissions": {
            "detected": permissions,
            "ads_read_granted": ads_read_granted,
        },
        "meta_write_enabled": bool(getattr(meta.config, "enable_meta_write", False)),
        "endpoints": {
            name: {key: value for key, value in result.items() if key != "data"}
            for name, result in probes.items()
        },
        "warnings": warnings,
    }


async def _main() -> int:
    report = await build_meta_readiness_report()
    print(json.dumps(report, indent=2, sort_keys=True))
    return 1 if report["readiness"] == "needs_attention" else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
