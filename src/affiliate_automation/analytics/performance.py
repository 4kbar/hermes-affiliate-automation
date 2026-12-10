"""Read-only aggregated Meta performance reporting over existing tables."""

from datetime import date
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, AdPerformance


class AnalyticsInputError(ValueError):
    """Raised when a performance report filter is invalid."""


def _ratio(numerator: int | Decimal, denominator: int | Decimal, multiplier: int) -> Decimal | None:
    if not denominator:
        return None
    return (Decimal(numerator) * Decimal(multiplier) / Decimal(denominator)).quantize(
        Decimal("0.0001"), rounding=ROUND_HALF_UP
    )


def _money_ratio(numerator: Decimal, denominator: int | Decimal, multiplier: int = 1) -> Decimal | None:
    if not denominator:
        return None
    return (numerator * Decimal(multiplier) / Decimal(denominator)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def summarize_ad_performance(
    session: Session,
    start_date: date,
    end_date: date,
    *,
    group_by: str = "campaign",
    meta_campaign_id: str | None = None,
) -> dict:
    """Aggregate Meta campaign- or ad-level performance without writing data.

    Campaign reports use rows with NULL ``meta_ad_id``. Ad reports use rows
    with a non-NULL Meta ad ID, avoiding double-counting campaign and ad totals.
    Dates are inclusive. CTR is weighted by impressions; CPC and CPM are
    recomputed from summed spend/clicks/impressions rather than averaging rows.
    """
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise AnalyticsInputError("start_date and end_date must be date values")
    if start_date > end_date:
        raise AnalyticsInputError("start_date must be on or before end_date")
    if group_by not in {"campaign", "ad"}:
        raise AnalyticsInputError("group_by must be 'campaign' or 'ad'")
    if meta_campaign_id is not None and (
        not isinstance(meta_campaign_id, str)
        or not meta_campaign_id.isdecimal()
        or len(meta_campaign_id) > 32
    ):
        raise AnalyticsInputError("meta_campaign_id is invalid")

    filters = [
        AdPerformance.report_date >= start_date,
        AdPerformance.report_date <= end_date,
    ]
    if group_by == "campaign":
        filters.append(AdPerformance.meta_ad_id.is_(None))
    else:
        filters.append(AdPerformance.meta_ad_id.is_not(None))
    if meta_campaign_id is not None:
        filters.append(AdCampaign.meta_campaign_id == meta_campaign_id)

    currencies = {
        currency
        for currency in session.execute(
            select(AdCampaign.currency)
            .select_from(AdPerformance)
            .join(AdCampaign, AdCampaign.id == AdPerformance.campaign_id)
            .where(*filters)
            .distinct()
        ).scalars()
        if currency
    }
    if len(currencies) > 1:
        raise AnalyticsInputError(
            "Cannot combine performance totals across multiple currencies; filter to one currency."
        )
    currency = next(iter(currencies), None)

    group_columns = [AdCampaign.id, AdCampaign.meta_campaign_id, AdCampaign.campaign_name]
    if group_by == "ad":
        group_columns.append(AdPerformance.meta_ad_id)

    spend_sum = func.sum(AdPerformance.spend)
    impressions_sum = func.sum(AdPerformance.impressions)
    clicks_sum = func.sum(AdPerformance.clicks)
    grouped_query = (
        select(
            AdCampaign.meta_campaign_id.label("meta_campaign_id"),
            AdCampaign.campaign_name.label("campaign_name"),
            *([AdPerformance.meta_ad_id.label("meta_ad_id")] if group_by == "ad" else []),
            spend_sum.label("spend"),
            impressions_sum.label("impressions"),
            clicks_sum.label("clicks"),
            func.count(AdPerformance.id).label("records"),
            func.count(distinct(AdPerformance.report_date)).label("days_reported"),
        )
        .join(AdCampaign, AdCampaign.id == AdPerformance.campaign_id)
        .where(*filters)
        .group_by(*group_columns)
        .order_by(spend_sum.desc(), AdCampaign.meta_campaign_id)
    )
    rows = session.execute(grouped_query).mappings().all()

    totals_query = (
        select(
            func.coalesce(func.sum(AdPerformance.spend), 0).label("spend"),
            func.coalesce(func.sum(AdPerformance.impressions), 0).label("impressions"),
            func.coalesce(func.sum(AdPerformance.clicks), 0).label("clicks"),
            func.count(AdPerformance.id).label("records"),
            func.count(distinct(AdPerformance.report_date)).label("days_reported"),
        )
        .join(AdCampaign, AdCampaign.id == AdPerformance.campaign_id)
        .where(*filters)
    )
    totals = session.execute(totals_query).mappings().one()

    def metrics(spend: Decimal, impressions: int, clicks: int) -> dict:
        return {
            "spend": spend,
            "impressions": impressions,
            "clicks": clicks,
            "ctr_percent": _ratio(clicks, impressions, 100),
            "cpc": _money_ratio(spend, clicks),
            "cpm": _money_ratio(spend, impressions, 1000),
        }

    groups = []
    for row in rows:
        item = {
            "meta_campaign_id": row["meta_campaign_id"],
            "campaign_name": row["campaign_name"],
        }
        if group_by == "ad":
            item["meta_ad_id"] = row["meta_ad_id"]
        item.update(metrics(
            Decimal(row["spend"] or 0),
            int(row["impressions"] or 0),
            int(row["clicks"] or 0),
        ))
        item["records"] = int(row["records"])
        item["days_reported"] = int(row["days_reported"])
        groups.append(item)

    total_metrics = metrics(
        Decimal(totals["spend"] or 0),
        int(totals["impressions"] or 0),
        int(totals["clicks"] or 0),
    )
    total_metrics["records"] = int(totals["records"])
    total_metrics["days_reported"] = int(totals["days_reported"])
    return {
        "period": {"start_date": start_date, "end_date": end_date},
        "group_by": group_by,
        "currency": currency,
        "totals": total_metrics,
        "groups": groups,
    }
