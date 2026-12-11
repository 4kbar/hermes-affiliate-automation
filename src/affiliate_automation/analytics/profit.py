"""Read-only product-level profit analytics (Phase 3 profit engine).

Attribution is per product: an operator maps each Meta campaign to the
affiliate product it promotes (``ad_campaigns.product_id``), and Shopee
commissions are linked to products by ``shop_product_id``. Spend of all
campaigns for a product is compared with the commissions of that product in the
same period.

Which commissions count as revenue depends on the attribution mode:

- ``sub_id`` (default): only commissions whose Shopee Sub ID starts with the
  ads prefix (the link used in Meta ads). Organic sales, such as Shopee Video,
  are reported separately and never inflate ROAS.
- ``product``: every commission of the product, as in V1. ROAS is then an upper
  bound of the ads' contribution.

See ``spec/SPEC-profit-engine-v1.md``.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import (
    AnalyticsInputError,
    _money_ratio,
    _ratio,
)
from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
)

CANCELLED_STATUSES = frozenset(
    {"cancelled", "canceled", "batal", "dibatalkan", "invalid", "rejected", "void"}
)

ATTRIBUTION_MODES = ("sub_id", "product")
DEFAULT_ADS_SUB_ID_PREFIX = "meta"

CHANNEL_ADS = "ads"
CHANNEL_ORGANIC = "organic"
CHANNEL_UNKNOWN = "unknown"

_MODE_NOTES = {
    "sub_id": "Revenue counts only commissions whose Shopee Sub ID starts with the ads "
    "prefix; organic and unknown-source commissions are reported as revenue_non_ads.",
    "product": "Attribution is per product: product commissions may include non-ad "
    "traffic, so ROAS is an upper bound of the ads' contribution.",
}
_COMMON_NOTES = (
    "When several campaigns spend on the same product in the period, campaign-level "
    "revenue and ROAS are not computed (attribution 'shared_product').",
    "Shopee commissions can be recorded late; the most recent days may be incomplete.",
)
# Kept for callers that list the V1 notes.
ATTRIBUTION_NOTES = (_MODE_NOTES["product"], *_COMMON_NOTES)

_ZERO = Decimal("0")


def _decimal(value) -> Decimal:
    return Decimal(str(value)) if value is not None else _ZERO


def is_cancelled(status: str | None) -> bool:
    return (status or "").strip().lower() in CANCELLED_STATUSES


def commission_channel(
    sub_ids: str | None,
    traffic_channel: str | None,
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> str:
    """Classify a commission as ``ads``, ``organic`` or ``unknown``.

    ``ads``: one of its Sub IDs starts with the ads prefix (case-insensitive).
    ``organic``: the source is known (Shopee reported a platform or other Sub
    IDs) but it is not an ads link. ``unknown``: no source information, e.g.
    rows imported before the source columns existed.
    """
    prefix = ads_sub_id_prefix.strip().lower()
    for sub_id in (sub_ids or "").split(","):
        if prefix and sub_id.strip().lower().startswith(prefix):
            return CHANNEL_ADS
    if (traffic_channel or "").strip() or (sub_ids or "").strip():
        return CHANNEL_ORGANIC
    return CHANNEL_UNKNOWN


def profit_metrics(
    *,
    spend: Decimal,
    impressions: int,
    clicks: int,
    revenue: Decimal | None,
    revenue_validated: Decimal | None = None,
    orders: int | None = None,
) -> dict:
    """Ad metrics plus revenue-based metrics; revenue None means 'not attributable'."""
    metrics = {
        "spend": spend,
        "impressions": impressions,
        "clicks": clicks,
        "ctr_percent": _ratio(clicks, impressions, 100),
        "cpc": _money_ratio(spend, clicks),
        "cpm": _money_ratio(spend, impressions, 1000),
        "revenue": revenue,
        "revenue_validated": None,
        "revenue_estimated": None,
        "orders": orders,
        "net_profit": None,
        "roas": None,
        "break_even_cpc": None,
    }
    if revenue is not None:
        validated = revenue_validated if revenue_validated is not None else _ZERO
        metrics.update(
            revenue_validated=validated,
            revenue_estimated=revenue - validated,
            net_profit=revenue - spend,
            roas=_ratio(revenue, spend, 1),
            break_even_cpc=_money_ratio(revenue, clicks),
        )
    return metrics


class _Bucket:
    """Accumulates spend and revenue, overall and per day."""

    def __init__(self) -> None:
        self.spend = _ZERO
        self.impressions = 0
        self.clicks = 0
        self.revenue = _ZERO
        self.revenue_validated = _ZERO
        self.orders = 0
        self.revenue_non_ads = _ZERO
        self.orders_non_ads = 0
        self.daily: dict[date, dict[str, Decimal]] = defaultdict(
            lambda: {"spend": _ZERO, "revenue": _ZERO}
        )

    def add_spend(self, day: date, spend: Decimal, impressions: int, clicks: int) -> None:
        self.spend += spend
        self.impressions += impressions
        self.clicks += clicks
        self.daily[day]["spend"] += spend

    def add_commission(self, day: date, amount: Decimal, validated: bool) -> None:
        self.revenue += amount
        if validated:
            self.revenue_validated += amount
        self.orders += 1
        self.daily[day]["revenue"] += amount

    def add_non_ads(self, amount: Decimal) -> None:
        self.revenue_non_ads += amount
        self.orders_non_ads += 1

    def metrics(self, *, with_revenue: bool = True) -> dict:
        metrics = profit_metrics(
            spend=self.spend,
            impressions=self.impressions,
            clicks=self.clicks,
            revenue=self.revenue if with_revenue else None,
            revenue_validated=self.revenue_validated if with_revenue else None,
            orders=self.orders if with_revenue else None,
        )
        metrics["revenue_non_ads"] = self.revenue_non_ads if with_revenue else None
        metrics["orders_non_ads"] = self.orders_non_ads if with_revenue else None
        return metrics

    def daily_series(self) -> list[dict]:
        return [
            {"date": day, "spend": values["spend"], "revenue": values["revenue"]}
            for day, values in sorted(self.daily.items())
        ]


def summarize_product_profit(
    session: Session,
    start_date: date,
    end_date: date,
    *,
    attribution: str = "sub_id",
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> dict:
    """Compare campaign spend with product commissions for an inclusive period.

    Read-only. Returns per-product and per-campaign metrics, daily series for
    the decision engine, a per-channel split of commissions, and the
    spend/revenue that could not be attributed so no amount disappears silently.
    """
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise AnalyticsInputError("start_date and end_date must be date values")
    if start_date > end_date:
        raise AnalyticsInputError("start_date must be on or before end_date")
    if attribution not in ATTRIBUTION_MODES:
        raise AnalyticsInputError("attribution must be one of: " + ", ".join(ATTRIBUTION_MODES))
    if not (ads_sub_id_prefix or "").strip():
        raise AnalyticsInputError("ads_sub_id_prefix must not be empty")
    # The campaign loops below reuse the name ``attribution`` per item.
    mode = attribution

    spend_rows = session.execute(
        select(
            AdPerformance.campaign_id,
            AdPerformance.report_date,
            func.sum(AdPerformance.spend),
            func.sum(AdPerformance.impressions),
            func.sum(AdPerformance.clicks),
        )
        .where(
            AdPerformance.meta_ad_id.is_(None),
            AdPerformance.report_date >= start_date,
            AdPerformance.report_date <= end_date,
        )
        .group_by(AdPerformance.campaign_id, AdPerformance.report_date)
    ).all()

    campaign_ids = {row[0] for row in spend_rows}
    campaigns = {
        campaign.id: campaign
        for campaign in session.scalars(
            select(AdCampaign).where(AdCampaign.id.in_(campaign_ids))
        )
    } if campaign_ids else {}

    commission_rows = session.execute(
        select(
            AffiliateCommission.product_id,
            AffiliateCommission.order_date,
            AffiliateCommission.commission_status,
            AffiliateCommission.estimated_commission,
            AffiliateCommission.validated_commission,
            AffiliateCommission.currency,
            AffiliateCommission.sub_ids,
            AffiliateCommission.traffic_channel,
        ).where(
            AffiliateCommission.order_date >= start_date,
            AffiliateCommission.order_date <= end_date,
        )
    ).all()
    undated_orders = session.scalar(
        select(func.count()).select_from(AffiliateCommission).where(
            AffiliateCommission.order_date.is_(None)
        )
    ) or 0

    currencies: set[str] = set()
    product_buckets: dict[int, _Bucket] = defaultdict(_Bucket)
    campaign_buckets: dict[int, _Bucket] = defaultdict(_Bucket)
    product_campaigns: dict[int, set[int]] = defaultdict(set)
    unmapped = _Bucket()
    unmapped_campaigns: set[int] = set()

    for campaign_id, day, spend, impressions, clicks in spend_rows:
        campaign = campaigns[campaign_id]
        spend, impressions, clicks = _decimal(spend), int(impressions or 0), int(clicks or 0)
        if spend == 0 and impressions == 0 and clicks == 0:
            continue
        if campaign.currency:
            currencies.add(campaign.currency.upper())
        campaign_buckets[campaign_id].add_spend(day, spend, impressions, clicks)
        if campaign.product_id is None:
            unmapped.add_spend(day, spend, impressions, clicks)
            unmapped_campaigns.add(campaign_id)
        else:
            product_buckets[campaign.product_id].add_spend(day, spend, impressions, clicks)
            product_campaigns[campaign.product_id].add(campaign_id)

    cancelled_orders = 0
    unattributed = _Bucket()
    channels = {
        channel: {"orders": 0, "revenue": _ZERO}
        for channel in (CHANNEL_ADS, CHANNEL_ORGANIC, CHANNEL_UNKNOWN)
    }
    for (
        product_id, day, status, estimated, validated, currency, sub_ids, traffic_channel,
    ) in commission_rows:
        if is_cancelled(status):
            cancelled_orders += 1
            continue
        if currency:
            currencies.add(currency.upper())
        amount = _decimal(validated) if validated is not None else _decimal(estimated)
        channel = commission_channel(sub_ids, traffic_channel, ads_sub_id_prefix)
        channels[channel]["orders"] += 1
        channels[channel]["revenue"] += amount
        bucket = product_buckets[product_id] if product_id is not None else unattributed
        if mode == "product" or channel == CHANNEL_ADS:
            bucket.add_commission(day, amount, validated is not None)
        else:
            bucket.add_non_ads(amount)

    if len(currencies) > 1:
        raise AnalyticsInputError(
            "Cannot compare spend and commissions across multiple currencies."
        )

    product_ids = set(product_buckets)
    products = {
        product.id: product
        for product in session.scalars(
            select(AffiliateProduct).where(AffiliateProduct.id.in_(product_ids))
        )
    } if product_ids else {}

    product_results = []
    for product_id, bucket in product_buckets.items():
        linked = product_campaigns.get(product_id, set())
        attribution = (
            "no_campaign" if not linked
            else "single_campaign" if len(linked) == 1
            else "shared_product"
        )
        product = products.get(product_id)
        product_results.append({
            "product_id": product_id,
            "shop_product_id": product.shop_product_id if product else None,
            "product_name": product.product_name if product else None,
            "attribution": attribution,
            "meta_campaign_ids": sorted(campaigns[c].meta_campaign_id for c in linked),
            **bucket.metrics(),
            "daily": bucket.daily_series(),
        })
    product_results.sort(key=lambda item: (-item["spend"], -item["revenue"], item["product_id"]))

    campaign_results = []
    for campaign_id, bucket in campaign_buckets.items():
        campaign = campaigns[campaign_id]
        product_id = campaign.product_id
        if product_id is None:
            attribution = "unmapped"
        elif len(product_campaigns[product_id]) == 1:
            attribution = "single_campaign"
        else:
            attribution = "shared_product"
        if attribution == "single_campaign":
            # The product's commissions belong to this campaign alone in V1.
            metrics = product_buckets[product_id].metrics()
        else:
            metrics = bucket.metrics(with_revenue=False)
        product = products.get(product_id) if product_id is not None else None
        campaign_results.append({
            "meta_campaign_id": campaign.meta_campaign_id,
            "campaign_name": campaign.campaign_name,
            "product_id": product_id,
            "shop_product_id": product.shop_product_id if product else None,
            "attribution": attribution,
            **metrics,
        })
    campaign_results.sort(key=lambda item: (-item["spend"], item["meta_campaign_id"]))

    # Totals cover advertised products only; revenue of products without any
    # campaign is reported separately so it cannot inflate the ads' ROAS.
    mapped = _Bucket()
    uncampaigned = _Bucket()
    for product_id, bucket in product_buckets.items():
        if product_id not in product_campaigns:
            uncampaigned.revenue += bucket.revenue
            uncampaigned.orders += bucket.orders
            uncampaigned.revenue_non_ads += bucket.revenue_non_ads
            uncampaigned.orders_non_ads += bucket.orders_non_ads
            continue
        mapped.spend += bucket.spend
        mapped.impressions += bucket.impressions
        mapped.clicks += bucket.clicks
        mapped.revenue += bucket.revenue
        mapped.revenue_validated += bucket.revenue_validated
        mapped.orders += bucket.orders
        mapped.revenue_non_ads += bucket.revenue_non_ads
        mapped.orders_non_ads += bucket.orders_non_ads

    # Whole-business view: every non-cancelled commission against all spend.
    total_spend = sum((bucket.spend for bucket in campaign_buckets.values()), _ZERO)
    total_commission = sum((item["revenue"] for item in channels.values()), _ZERO)

    warnings = []
    if mode == "sub_id":
        if total_spend > 0 and channels[CHANNEL_ADS]["orders"] == 0:
            warnings.append(
                "Campaigns spent in this period but no commission carries a Sub ID starting "
                f"with '{ads_sub_id_prefix}'. Tag the affiliate links used in ads, or use "
                "attribution 'product' for an upper bound."
            )
        if channels[CHANNEL_UNKNOWN]["orders"]:
            warnings.append(
                f"{channels[CHANNEL_UNKNOWN]['orders']} commissions have no source information "
                "(imported without Platform/Sub ID) and are counted as non-ads."
            )

    return {
        "period": {"start_date": start_date, "end_date": end_date},
        "currency": next(iter(currencies), None),
        "attribution": {"mode": mode, "ads_sub_id_prefix": ads_sub_id_prefix},
        "totals": mapped.metrics(),
        "business_totals": {
            "spend": total_spend,
            "commission": total_commission,
            "net_profit": total_commission - total_spend,
        },
        "channels": channels,
        "products": product_results,
        "campaigns": campaign_results,
        "unmapped_campaigns": {
            "meta_campaign_ids": sorted(campaigns[c].meta_campaign_id for c in unmapped_campaigns),
            "spend": unmapped.spend,
        },
        "products_without_campaign": {
            "orders": uncampaigned.orders,
            "revenue": uncampaigned.revenue,
            "orders_non_ads": uncampaigned.orders_non_ads,
            "revenue_non_ads": uncampaigned.revenue_non_ads,
        },
        "unattributed_commissions": {
            "orders": unattributed.orders,
            "revenue": unattributed.revenue,
            "orders_non_ads": unattributed.orders_non_ads,
            "revenue_non_ads": unattributed.revenue_non_ads,
        },
        "excluded": {
            "cancelled_orders": cancelled_orders,
            "undated_orders_all_time": int(undated_orders),
        },
        "warnings": warnings,
        "notes": [_MODE_NOTES[mode], *_COMMON_NOTES],
    }
