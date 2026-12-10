"""Persist read-only Meta campaign snapshots and daily campaign/ad insights.

The service uses the existing campaign/performance tables only. It never
commits: the caller owns the transaction and should roll back on any error.
"""

from collections.abc import Awaitable, Callable
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, literal_column
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.orm import Session

from src.affiliate_automation.meta.client import MetaClient
from src.affiliate_automation.models import AdCampaign, AdPerformance


class MetaIngestionError(ValueError):
    """Raised when Meta data cannot be safely mapped to existing tables."""


def _decimal(value: Any, field: str, *, required: bool = False) -> Decimal | None:
    if value is None or value == "":
        if required:
            raise MetaIngestionError(f"Meta field {field} is missing")
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise MetaIngestionError(f"Meta field {field} is not numeric") from exc
    if not parsed.is_finite() or parsed < 0:
        raise MetaIngestionError(f"Meta field {field} must be a finite non-negative number")
    return parsed


def _nonnegative_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise MetaIngestionError(f"Meta field {field} is not an integer")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str) and value.isdecimal():
        parsed = int(value)
    else:
        raise MetaIngestionError(f"Meta field {field} is not an integer")
    if parsed < 0:
        raise MetaIngestionError(f"Meta field {field} cannot be negative")
    return parsed


async def _all_pages(fetch: Callable[..., Awaitable[dict]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        page = await fetch(limit=100, after=cursor)
        if not isinstance(page, dict):
            raise MetaIngestionError("Meta returned an invalid page response")
        data = page.get("data")
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise MetaIngestionError("Meta returned an invalid data page")
        rows.extend(data)
        paging = page.get("paging") or {}
        if not isinstance(paging, dict):
            raise MetaIngestionError("Meta returned invalid pagination metadata")
        has_more = bool(paging.get("has_more"))
        cursors = paging.get("cursors") or {}
        if not isinstance(cursors, dict):
            raise MetaIngestionError("Meta returned invalid pagination cursors")
        next_cursor = cursors.get("after") if has_more else None
        if not has_more:
            return rows
        if not isinstance(next_cursor, str) or not next_cursor.strip() or next_cursor in seen_cursors:
            raise MetaIngestionError("Meta pagination cursor is invalid or repeated")
        seen_cursors.add(next_cursor)
        cursor = next_cursor


def _campaign_values(row: dict[str, Any], currency: str) -> dict[str, Any]:
    campaign_id = row.get("id")
    name = row.get("name")
    status = row.get("status")
    if not isinstance(campaign_id, str) or not campaign_id.isdecimal():
        raise MetaIngestionError("Meta campaign ID is missing or invalid")
    if not isinstance(name, str) or not name.strip():
        raise MetaIngestionError(f"Meta campaign {campaign_id} has no name")
    if not isinstance(status, str) or not status.strip():
        raise MetaIngestionError(f"Meta campaign {campaign_id} has no status")
    return {
        "meta_campaign_id": campaign_id,
        "campaign_name": name[:255],
        "objective": row.get("objective"),
        "status": status[:40],
        "currency": currency,
    }


def _performance_values(
    row: dict[str, Any],
    local_campaign_id: int,
    *,
    meta_ad_id: str | None = None,
) -> dict[str, Any]:
    campaign_id = row.get("campaign_id")
    if not isinstance(campaign_id, str) or not campaign_id.isdecimal():
        raise MetaIngestionError("Meta performance row has no valid campaign ID")
    try:
        report_date = date.fromisoformat(row["date_start"])
        date_stop = date.fromisoformat(row["date_stop"])
    except (KeyError, TypeError, ValueError) as exc:
        raise MetaIngestionError("Meta performance row has an invalid report date") from exc
    if report_date != date_stop:
        raise MetaIngestionError("Meta returned a date range where a daily row was expected")
    impressions = _nonnegative_int(row.get("impressions"), "impressions")
    clicks = _nonnegative_int(row.get("clicks"), "clicks")
    return {
        "campaign_id": local_campaign_id,
        "meta_ad_id": meta_ad_id,
        "report_date": report_date,
        "spend": _decimal(row.get("spend"), "spend", required=True),
        "impressions": impressions,
        "clicks": clicks,
        "ctr": _decimal(row.get("ctr"), "ctr"),
        "cpc": _decimal(row.get("cpc"), "cpc"),
        "cpm": _decimal(row.get("cpm"), "cpm"),
    }


async def _campaign_snapshot(meta: MetaClient) -> dict[str, dict[str, Any]]:
    account = await meta.get_account()
    currency = account.get("currency")
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
        raise MetaIngestionError("Meta account currency is missing or invalid")
    currency = currency.upper()
    rows = await _all_pages(meta.list_campaigns)
    snapshots: dict[str, dict[str, Any]] = {}
    for row in rows:
        values = _campaign_values(row, currency)
        meta_id = values["meta_campaign_id"]
        if meta_id in snapshots:
            raise MetaIngestionError("Meta returned a duplicate campaign ID")
        snapshots[meta_id] = values
    return snapshots


def _upsert_campaign_snapshots(
    session: Session,
    snapshots: dict[str, dict[str, Any]],
) -> dict[str, int]:
    local_ids: dict[str, int] = {}
    for meta_id, values in snapshots.items():
        statement = postgres_insert(AdCampaign).values(**values)
        statement = statement.on_conflict_do_update(
            index_elements=[AdCampaign.meta_campaign_id],
            set_={
                "campaign_name": statement.excluded.campaign_name,
                "objective": statement.excluded.objective,
                "status": statement.excluded.status,
                "currency": statement.excluded.currency,
                "updated_at": func.now(),
            },
        ).returning(AdCampaign.id, AdCampaign.meta_campaign_id)
        local_id, returned_meta_id = session.execute(statement).one()
        local_ids[returned_meta_id] = local_id
    return local_ids


def _upsert_performance(session: Session, values: dict[str, Any]) -> None:
    statement = postgres_insert(AdPerformance).values(**values)
    statement = statement.on_conflict_do_update(
        index_elements=[
            AdPerformance.campaign_id,
            func.coalesce(AdPerformance.meta_ad_id, literal_column("''")),
            AdPerformance.report_date,
        ],
        set_={
            "spend": statement.excluded.spend,
            "impressions": statement.excluded.impressions,
            "clicks": statement.excluded.clicks,
            "ctr": statement.excluded.ctr,
            "cpc": statement.excluded.cpc,
            "cpm": statement.excluded.cpm,
        },
    )
    session.execute(statement)


async def sync_meta_campaign_insights(
    session: Session,
    client: MetaClient | None = None,
    *,
    date_preset: str = "last_7d",
) -> dict[str, int]:
    """Fetch and upsert campaign snapshots and daily metrics.

    PostgreSQL is required because conflict handling must match the normalized
    functional unique index on ``ad_performance``. This does no DDL and does
    not commit. It only stores campaign-level metrics, with ``meta_ad_id`` NULL.
    """
    if session.get_bind().dialect.name != "postgresql":
        raise MetaIngestionError("Meta ingestion currently requires PostgreSQL")
    if session.get_bind().url.database != "hermes_affiliate_staging":
        raise MetaIngestionError("Meta ingestion is restricted to hermes_affiliate_staging")
    meta = client or MetaClient()
    campaign_values_by_meta_id = await _campaign_snapshot(meta)
    if not campaign_values_by_meta_id:
        return {"campaigns": 0, "performance_rows": 0}

    # Complete remote reads and validate every insight before opening a write
    # transaction or acquiring row/index locks.
    performance_by_meta_id: dict[str, list[dict[str, Any]]] = {}
    for meta_id in campaign_values_by_meta_id:
        rows = await _all_pages(
            lambda **kwargs: meta.get_campaign_insights(
                meta_id, date_preset=date_preset, **kwargs
            )
        )
        validated_rows = []
        seen_report_dates: set[date] = set()
        for row in rows:
            if row.get("campaign_id") != meta_id:
                raise MetaIngestionError("Meta insight campaign ID does not match requested campaign")
            values = _performance_values(row, 1)
            if values["report_date"] in seen_report_dates:
                raise MetaIngestionError("Meta returned duplicate daily insight rows for a campaign")
            seen_report_dates.add(values["report_date"])
            validated_rows.append(values)
        performance_by_meta_id[meta_id] = validated_rows

    campaign_pk_by_meta_id = _upsert_campaign_snapshots(session, campaign_values_by_meta_id)

    performance_count = 0
    for meta_id, local_id in campaign_pk_by_meta_id.items():
        for values in performance_by_meta_id[meta_id]:
            values["campaign_id"] = local_id
            _upsert_performance(session, values)
            performance_count += 1

    return {"campaigns": len(campaign_pk_by_meta_id), "performance_rows": performance_count}


async def sync_meta_ad_insights(
    session: Session,
    client: MetaClient | None = None,
    *,
    date_preset: str = "last_7d",
) -> dict[str, int]:
    """Persist daily ad-level performance in the existing staging schema."""
    bind = session.get_bind()
    if bind.dialect.name != "postgresql":
        raise MetaIngestionError("Meta ingestion currently requires PostgreSQL")
    if bind.url.database != "hermes_affiliate_staging":
        raise MetaIngestionError("Meta ingestion is restricted to hermes_affiliate_staging")

    meta = client or MetaClient()
    campaign_snapshots = await _campaign_snapshot(meta)
    if not campaign_snapshots:
        return {"campaigns": 0, "ads": 0, "performance_rows": 0}

    ads = await _all_pages(meta.list_ads)
    ads_by_id: dict[str, dict[str, Any]] = {}
    for ad in ads:
        ad_id = ad.get("id")
        meta_campaign_id = ad.get("campaign_id")
        if not isinstance(ad_id, str) or not ad_id.isdecimal() or len(ad_id) > 32:
            raise MetaIngestionError("Meta ad ID is missing or invalid")
        if meta_campaign_id not in campaign_snapshots:
            raise MetaIngestionError("Meta ad references a campaign outside the account snapshot")
        if ad_id in ads_by_id:
            raise MetaIngestionError("Meta returned a duplicate ad ID")
        ads_by_id[ad_id] = ad

    performance_by_ad: dict[str, list[dict[str, Any]]] = {}
    for ad_id, ad in ads_by_id.items():
        rows = await _all_pages(
            lambda **kwargs: meta.get_ad_insights(
                ad_id, date_preset=date_preset, **kwargs
            )
        )
        validated_rows = []
        seen_report_dates: set[date] = set()
        for row in rows:
            if row.get("ad_id") != ad_id or row.get("campaign_id") != ad["campaign_id"]:
                raise MetaIngestionError("Meta insight ad or campaign ID does not match requested ad")
            values = _performance_values(row, 1, meta_ad_id=ad_id)
            if values["report_date"] in seen_report_dates:
                raise MetaIngestionError("Meta returned duplicate daily insight rows for an ad")
            seen_report_dates.add(values["report_date"])
            validated_rows.append(values)
        performance_by_ad[ad_id] = validated_rows

    # Do not hold database write locks while waiting on Meta API responses.
    local_campaign_ids = _upsert_campaign_snapshots(session, campaign_snapshots)
    rows_written = 0
    for ad_id, insight_rows in performance_by_ad.items():
        local_campaign_id = local_campaign_ids[ads_by_id[ad_id]["campaign_id"]]
        for values in insight_rows:
            values["campaign_id"] = local_campaign_id
            _upsert_performance(session, values)
            rows_written += 1

    return {
        "campaigns": len(local_campaign_ids),
        "ads": len(ads_by_id),
        "performance_rows": rows_written,
    }
