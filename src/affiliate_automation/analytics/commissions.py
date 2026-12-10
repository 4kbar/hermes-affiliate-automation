"""Read-only Shopee commission summary by status and by product."""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import is_cancelled
from src.affiliate_automation.models import AffiliateCommission, AffiliateProduct

_ZERO = Decimal("0")


def summarize_commissions(session: Session, start_date: date, end_date: date) -> dict:
    """Totals of commissions ordered in the inclusive period.

    Cancelled orders are counted per status but excluded from ``totals`` and
    from the per-product revenue, matching the profit engine.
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
            AffiliateProduct.shop_product_id,
            AffiliateProduct.product_name,
        )
        .outerjoin(AffiliateProduct, AffiliateProduct.id == AffiliateCommission.product_id)
        .where(
            AffiliateCommission.order_date >= start_date,
            AffiliateCommission.order_date <= end_date,
        )
    ).all()

    currencies = {currency.upper() for *_, currency, _, _ in rows if currency}
    if len(currencies) > 1:
        raise AnalyticsInputError("Cannot combine commissions across multiple currencies.")

    by_status: dict[str, dict] = defaultdict(lambda: {"orders": 0, "estimated": _ZERO, "validated": _ZERO})
    by_product: dict[str | None, dict] = {}
    totals = {"orders": 0, "revenue": _ZERO, "revenue_validated": _ZERO, "revenue_estimated": _ZERO}
    for status, estimated, validated, _, shop_product_id, product_name in rows:
        estimated = Decimal(str(estimated or 0))
        validated = Decimal(str(validated)) if validated is not None else None
        status_bucket = by_status[(status or "").strip().lower() or "unknown"]
        status_bucket["orders"] += 1
        status_bucket["estimated"] += estimated
        status_bucket["validated"] += validated or _ZERO
        if is_cancelled(status):
            continue
        amount = validated if validated is not None else estimated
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
        "by_product": sorted(by_product.values(), key=lambda item: (-item["revenue"], str(item["shop_product_id"]))),
    }
