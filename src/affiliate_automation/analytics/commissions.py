"""Read-only Shopee commission summary by status and by product."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import (
    DEFAULT_ADS_SUB_ID_PREFIX,
    commission_channel,
    is_cancelled,
)
from src.affiliate_automation.models import AffiliateCommission, AffiliateProduct

_ZERO = Decimal("0")


def summarize_commissions(
    session: Session,
    start_date: date,
    end_date: date,
    *,
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> dict:
    """Totals of commissions ordered in the inclusive period.

    Cancelled orders are counted per status but excluded from ``totals``, from
    the per-product revenue and from ``by_channel``, matching the profit engine.
    ``by_channel`` splits ads, organic and unknown sources; ``by_source`` lists
    the raw platform Shopee reported.
    """
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise AnalyticsInputError("start_date and end_date must be date values")
    if start_date > end_date:
        raise AnalyticsInputError("start_date must be on or before end_date")

    rows = session.execute(
        select(
            AffiliateCommission.commission_status,
            AffiliateCommission.estimated_commission,
            AffiliateCommission.validated_commission,
            AffiliateCommission.currency,
            AffiliateCommission.sub_ids,
            AffiliateCommission.traffic_channel,
            AffiliateProduct.shop_product_id,
            AffiliateProduct.product_name,
        )
        .outerjoin(AffiliateProduct, AffiliateProduct.id == AffiliateCommission.product_id)
        .where(
            AffiliateCommission.order_date >= start_date,
            AffiliateCommission.order_date <= end_date,
        )
    ).all()

    currencies = {row.currency.upper() for row in rows if row.currency}
    if len(currencies) > 1:
        raise AnalyticsInputError("Cannot combine commissions across multiple currencies.")

    by_status: dict[str, dict] = defaultdict(lambda: {"orders": 0, "estimated": _ZERO, "validated": _ZERO})
    by_product: dict[str | None, dict] = {}
    totals = {"orders": 0, "revenue": _ZERO, "revenue_validated": _ZERO, "revenue_estimated": _ZERO}
    by_channel = {name: {"orders": 0, "revenue": _ZERO} for name in ("ads", "organic", "unknown")}
    by_source: dict[str, dict] = defaultdict(lambda: {"orders": 0, "revenue": _ZERO})
    for (
        status, estimated, validated, _, sub_ids, traffic_channel, shop_product_id, product_name,
    ) in rows:
        estimated = Decimal(str(estimated or 0))
        validated = Decimal(str(validated)) if validated is not None else None
        status_bucket = by_status[(status or "").strip().lower() or "unknown"]
        status_bucket["orders"] += 1
        status_bucket["estimated"] += estimated
        status_bucket["validated"] += validated or _ZERO
        if is_cancelled(status):
            continue
        amount = validated if validated is not None else estimated
        channel = by_channel[commission_channel(sub_ids, traffic_channel, ads_sub_id_prefix)]
        channel["orders"] += 1
        channel["revenue"] += amount
        source = by_source[(traffic_channel or "").strip() or "unknown"]
        source["orders"] += 1
        source["revenue"] += amount
        product = by_product.setdefault(shop_product_id, {
            "shop_product_id": shop_product_id,
            "product_name": product_name,
            "orders": 0,
            "revenue": _ZERO,
        })
        product["orders"] += 1
        product["revenue"] += amount
        totals["orders"] += 1
        totals["revenue"] += amount
        if validated is not None:
            totals["revenue_validated"] += amount
        else:
            totals["revenue_estimated"] += amount

    return {
        "period": {"start_date": start_date, "end_date": end_date},
        "currency": next(iter(currencies), None),
        "totals": totals,
        "by_status": dict(sorted(by_status.items())),
        "by_channel": by_channel,
        "by_source": dict(sorted(by_source.items(), key=lambda item: -item[1]["revenue"])),
        "ads_sub_id_prefix": ads_sub_id_prefix,
        "by_product": sorted(by_product.values(), key=lambda item: (-item["revenue"], str(item["shop_product_id"]))),
    }
