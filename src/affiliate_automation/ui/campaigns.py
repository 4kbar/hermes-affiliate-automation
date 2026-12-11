"""Per-campaign effectiveness for the UI (read-only).

Combines the profit engine's per-campaign metrics with campaign activity
(status, recorded budget, spend days). Revenue, ROAS and net profit exist only
for a campaign that alone promotes its product (``single_campaign``); shared or
unmapped campaigns show spend metrics only, as in the profit engine.
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.decisions import DecisionRules
from src.affiliate_automation.analytics.profit import DEFAULT_ADS_SUB_ID_PREFIX
from src.affiliate_automation.analytics.profit_report import build_profit_report
from src.affiliate_automation.models import AdCampaign, AffiliateProduct, ApprovalAuditLog, ApprovalRequest
from src.affiliate_automation.reporting.monitoring import campaign_activity, daily_campaign_spend
from src.affiliate_automation.services.ads_control.engine import serialize_request

_ZERO = Decimal("0")
NO_SPEND = "no_spend"
ATTRIBUTION_NOTE = {
    "single_campaign": None,
    "shared_product": "Produk ini dipromosikan beberapa kampanye; komisi tidak bisa dibagi per kampanye.",
    "unmapped": "Kampanye belum dipetakan ke produk; jalankan map-campaign.",
    NO_SPEND: "Belum ada spend pada periode ini.",
}
_METRIC_KEYS = ("impressions", "clicks", "ctr_percent", "cpc", "cpm", "revenue", "revenue_validated",
                "orders", "net_profit", "roas", "break_even_cpc")


def roas_band(roas: Decimal | None, *, stop_below: Decimal, scale_at: Decimal) -> str | None:
    if roas is None:
        return None
    if roas < stop_below:
        return "below_stop"
    if roas >= scale_at:
        return "scale"
    return "between"


def _days(start: date, end: date):
    day = start
    while day <= end:
        yield day
        day += timedelta(days=1)


def campaign_effectiveness(
    session: Session,
    start: date,
    end: date,
    *,
    attribution: str = "sub_id",
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
    rules: DecisionRules | None = None,
    pilot_campaign_id: str | None = None,
    pilot_stop_roas: Decimal | None = None,
    include_daily: bool = False,
) -> dict:
    rules = rules or DecisionRules()
    report = build_profit_report(session, start, end, rules=rules, include_daily=True,
                                 attribution=attribution, ads_sub_id_prefix=ads_sub_id_prefix)
    spend_rows = daily_campaign_spend(session, start, end)
    activity = {row["meta_campaign_id"]: row for row in campaign_activity(session, spend_rows)}
    metrics = {row["meta_campaign_id"]: row for row in report["campaigns"]}
    products = {item["product_id"]: item for item in report["products"]}
    names = dict(session.execute(select(AffiliateProduct.id, AffiliateProduct.product_name)).all())

    rows = []
    for meta_id, active in activity.items():
        metric = metrics.get(meta_id)
        attribution_kind = metric["attribution"] if metric else NO_SPEND
        product_id = metric["product_id"] if metric else None
        is_pilot = pilot_campaign_id is not None and meta_id == pilot_campaign_id
        stop_below = pilot_stop_roas if is_pilot and pilot_stop_roas is not None else rules.stop_roas_below
        row = {
            "meta_campaign_id": meta_id,
            "campaign_name": active["campaign_name"],
            "status": active["status"],
            "daily_budget": active["daily_budget"],
            "mapped": active["mapped"],
            "spend": active["spend"],
            "spend_days": active["spend_days"],
            "avg_daily_spend": active["avg_daily_spend"],
            "last_spend_date": active["last_spend_date"],
            "attribution": attribution_kind,
            "attribution_note": ATTRIBUTION_NOTE.get(attribution_kind),
            "product_id": product_id,
            "product_name": names.get(product_id),
            "shop_product_id": metric["shop_product_id"] if metric else None,
            **{key: (metric or {}).get(key) for key in _METRIC_KEYS},
            "recommendation": (metric or {}).get("recommendation"),
            "is_pilot": is_pilot,
            "stop_roas": stop_below,
        }
        row["roas_band"] = roas_band(row["roas"], stop_below=stop_below, scale_at=rules.scale_roas_at_least)
        if include_daily:
            row["daily"] = _daily(start, end, meta_id, spend_rows,
                                  products.get(product_id) if attribution_kind == "single_campaign" else None)
        rows.append(row)
    rows.sort(key=lambda item: (-item["spend"], item["meta_campaign_id"]))

    attributable = [row for row in rows if row["revenue"] is not None]
    return {
        "period": {"start_date": start, "end_date": end},
        "attribution": report["attribution"],
        "rules": rules.as_dict(),
        "pilot_campaign_id": pilot_campaign_id,
        "pilot_stop_roas": pilot_stop_roas,
        "campaigns": rows,
        "totals": {
            "spend": sum((row["spend"] for row in rows), _ZERO),
            "revenue": sum((row["revenue"] for row in attributable), _ZERO),
            "orders": sum(row["orders"] or 0 for row in attributable),
            "attributable_campaigns": len(attributable),
        },
        "notes": report["notes"],
        "warnings": report["warnings"],
    }


def _daily(start: date, end: date, meta_id: str, spend_rows: list[dict], product: dict | None) -> list[dict]:
    spend = {row["date"]: row["spend"] for row in spend_rows if row["meta_campaign_id"] == meta_id}
    revenue = {item["date"]: item["revenue"] for item in product["daily"]} if product else {}
    return [
        {"date": day, "spend": spend.get(day, _ZERO),
         "revenue": revenue.get(day, _ZERO) if product else None}
        for day in _days(start, end)
    ]


def campaign_detail(session: Session, meta_campaign_id: str, start: date, end: date, **options) -> dict | None:
    campaign = session.scalar(select(AdCampaign).where(AdCampaign.meta_campaign_id == meta_campaign_id))
    if campaign is None:
        return None
    overview = campaign_effectiveness(session, start, end, include_daily=True, **options)
    row = next((item for item in overview["campaigns"] if item["meta_campaign_id"] == meta_campaign_id), None)
    if row is None:  # inactive and no spend in the period
        row = {
            "meta_campaign_id": campaign.meta_campaign_id, "campaign_name": campaign.campaign_name,
            "status": campaign.status, "daily_budget": campaign.daily_budget,
            "mapped": campaign.product_id is not None, "spend": _ZERO, "spend_days": 0,
            "avg_daily_spend": None, "last_spend_date": None, "attribution": NO_SPEND,
            "attribution_note": ATTRIBUTION_NOTE[NO_SPEND], "product_id": campaign.product_id,
            "product_name": None, "shop_product_id": None, **{key: None for key in _METRIC_KEYS},
            "recommendation": None, "is_pilot": meta_campaign_id == overview["pilot_campaign_id"],
            "stop_roas": None, "roas_band": None,
            "daily": [{"date": day, "spend": _ZERO, "revenue": None} for day in _days(start, end)],
        }

    budget_events = [
        {"actor": event.actor, "created_at": event.created_at, **(event.details or {})}
        for event in session.scalars(
            select(ApprovalAuditLog)
            .where(ApprovalAuditLog.event_type == "campaign_budget_recorded")
            .order_by(ApprovalAuditLog.id.desc())
        )
        if (event.details or {}).get("meta_campaign_id") == meta_campaign_id
    ][:20]
    requests = [
        serialize_request(request, meta_campaign_id)
        for request in session.scalars(
            select(ApprovalRequest).where(ApprovalRequest.campaign_id == campaign.id)
            .order_by(ApprovalRequest.id.desc()).limit(20)
        )
    ]
    return {
        "period": overview["period"],
        "attribution": overview["attribution"],
        "rules": overview["rules"],
        "campaign": row,
        "budget_history": budget_events,
        "requests": requests,
    }
