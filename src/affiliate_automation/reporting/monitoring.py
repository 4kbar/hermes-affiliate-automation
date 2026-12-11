"""Read-only monitoring data for the dashboard, alerts and periodic reports.

Combines the profit engine, commissions and campaign-level spend for one
period. Alert rules are pure functions over that data so they can be tested
without a database. See ``spec/SPEC-monitoring-reporting-v1.md``.
"""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.decisions import DecisionRules
from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import (
    CHANNEL_ADS,
    DEFAULT_ADS_SUB_ID_PREFIX,
    commission_channel,
    is_cancelled,
)
from src.affiliate_automation.analytics.profit_report import build_profit_report
from src.affiliate_automation.models import AdCampaign, AdPerformance, AffiliateCommission

SEVERITIES = ("critical", "serious", "warning")
ACTIVE_CAMPAIGN_STATUSES = frozenset({"active"})
STALE_AFTER_DAYS = 2

_ZERO = Decimal("0")


@dataclass(frozen=True)
class SpendCaps:
    """Policy caps from settings (Rp/day). Defaults match the Rp50.000 pilot."""

    max_campaign_daily: Decimal = Decimal("50000")
    max_account_daily: Decimal = Decimal("50000")


def _rp(value) -> str:
    """Rupiah for alert text: Rp 65.000, -Rp 190.000."""
    if value is None:
        return "-"
    amount = Decimal(str(value)).quantize(Decimal("1"))
    text = f"Rp {abs(amount):,}".replace(",", ".")
    return f"-{text}" if amount < 0 else text


def _alert(severity: str, code: str, message: str, **subject) -> dict:
    return {"severity": severity, "code": code, "message": message, **subject}


def _sort_alerts(alerts: list[dict]) -> list[dict]:
    order = {severity: index for index, severity in enumerate(SEVERITIES)}
    return sorted(alerts, key=lambda item: (order[item["severity"]], str(item.get("date", "")), item["code"]))


def loss_alerts(products: list[dict]) -> list[dict]:
    """Advertised products that lose money or are recommended to stop."""
    alerts = []
    for product in products:
        if product.get("attribution") == "no_campaign":
            continue
        name = product.get("product_name") or product.get("shop_product_id") or "produk tanpa nama"
        decision = (product.get("recommendation") or {}).get("decision")
        net = product.get("net_profit")
        subject = {"shop_product_id": product.get("shop_product_id"), "net_profit": net, "roas": product.get("roas")}
        if decision == "stop":
            alerts.append(_alert(
                "critical", "loss_making",
                f"{name}: rekomendasi STOP — ROAS {product.get('roas')}, net {_rp(net)}.", **subject,
            ))
        elif net is not None and Decimal(net) < 0:
            alerts.append(_alert(
                "serious", "negative_net",
                f"{name}: net profit negatif ({_rp(net)}) — rekomendasi {decision or '-'}.", **subject,
            ))
    return alerts


def budget_alerts(daily_spend: list[dict], caps: SpendCaps) -> list[dict]:
    """Daily spend above the campaign budget, the campaign cap or the account cap.

    ``daily_spend`` items: ``date``, ``meta_campaign_id``, ``campaign_name``,
    ``spend`` and ``daily_budget`` (may be None).
    """
    alerts = []
    account: dict[date, Decimal] = defaultdict(lambda: _ZERO)
    for row in daily_spend:
        spend = Decimal(row["spend"])
        account[row["date"]] += spend
        subject = {"date": row["date"], "meta_campaign_id": row["meta_campaign_id"], "spend": spend}
        name = row.get("campaign_name") or row["meta_campaign_id"]
        if spend > caps.max_campaign_daily:
            alerts.append(_alert(
                "critical", "campaign_over_cap",
                f"{name}: spend {_rp(spend)} pada {row['date']} melebihi batas kebijakan "
                f"{_rp(caps.max_campaign_daily)}/hari per kampanye.", **subject,
            ))
        elif row.get("daily_budget") is not None and spend > Decimal(row["daily_budget"]):
            alerts.append(_alert(
                "warning", "campaign_over_budget",
                f"{name}: spend {_rp(spend)} pada {row['date']} melebihi budget harian "
                f"{_rp(row['daily_budget'])}.", **subject,
            ))
    for day, total in sorted(account.items()):
        if total > caps.max_account_daily:
            alerts.append(_alert(
                "critical", "account_over_cap",
                f"Total spend akun {_rp(total)} pada {day} melebihi batas {_rp(caps.max_account_daily)}/hari.",
                date=day, spend=total,
            ))
    return alerts


def stale_spend_alerts(campaigns: list[dict], end_date: date) -> list[dict]:
    """Active campaigns without spend rows in the last days of the period."""
    threshold = end_date - timedelta(days=STALE_AFTER_DAYS - 1)
    alerts = []
    for campaign in campaigns:
        if (campaign.get("status") or "").lower() not in ACTIVE_CAMPAIGN_STATUSES:
            continue
        last = campaign.get("last_spend_date")
        if last is None or last < threshold:
            alerts.append(_alert(
                "warning", "stale_spend",
                f"{campaign.get('campaign_name') or campaign['meta_campaign_id']}: aktif tetapi tanpa "
                f"data spend sejak {last or 'awal periode'}; jalankan ingestion Meta.",
                meta_campaign_id=campaign["meta_campaign_id"],
            ))
    return alerts


def daily_campaign_spend(session: Session, start_date: date, end_date: date) -> list[dict]:
    """Campaign-level spend per day (ad-level rows excluded)."""
    rows = session.execute(
        select(
            AdPerformance.report_date,
            AdCampaign.meta_campaign_id,
            AdCampaign.campaign_name,
            AdCampaign.daily_budget,
            func.sum(AdPerformance.spend),
        )
        .join(AdCampaign, AdCampaign.id == AdPerformance.campaign_id)
        .where(
            AdPerformance.meta_ad_id.is_(None),
            AdPerformance.report_date >= start_date,
            AdPerformance.report_date <= end_date,
        )
        .group_by(
            AdPerformance.report_date, AdCampaign.meta_campaign_id,
            AdCampaign.campaign_name, AdCampaign.daily_budget,
        )
    ).all()
    return [
        {
            "date": day, "meta_campaign_id": meta_id, "campaign_name": name,
            "daily_budget": budget, "spend": Decimal(str(spend or 0)),
        }
        for day, meta_id, name, budget, spend in rows
    ]


def campaign_activity(session: Session, daily_spend: list[dict]) -> list[dict]:
    """Campaigns with spend in the period, plus active campaigns without spend."""
    spend_by_campaign: dict[str, dict] = defaultdict(lambda: {"spend": _ZERO, "days": 0, "last": None})
    for row in daily_spend:
        item = spend_by_campaign[row["meta_campaign_id"]]
        item["spend"] += row["spend"]
        item["days"] += 1 if row["spend"] > 0 else 0
        if row["spend"] > 0 and (item["last"] is None or row["date"] > item["last"]):
            item["last"] = row["date"]
    result = []
    for campaign in session.scalars(select(AdCampaign).order_by(AdCampaign.meta_campaign_id)):
        spent = spend_by_campaign.get(campaign.meta_campaign_id)
        if spent is None and (campaign.status or "").lower() not in ACTIVE_CAMPAIGN_STATUSES:
            continue
        spent = spent or {"spend": _ZERO, "days": 0, "last": None}
        result.append({
            "meta_campaign_id": campaign.meta_campaign_id,
            "campaign_name": campaign.campaign_name,
            "status": campaign.status,
            "daily_budget": campaign.daily_budget,
            "mapped": campaign.product_id is not None,
            "spend": spent["spend"],
            "spend_days": spent["days"],
            "avg_daily_spend": (spent["spend"] / spent["days"]).quantize(Decimal("0.01")) if spent["days"] else None,
            "last_spend_date": spent["last"],
        })
    return result


def _daily_commissions(
    session: Session, start_date: date, end_date: date, ads_sub_id_prefix: str,
) -> dict[date, dict[str, Decimal]]:
    rows = session.execute(
        select(
            AffiliateCommission.order_date,
            AffiliateCommission.commission_status,
            AffiliateCommission.estimated_commission,
            AffiliateCommission.validated_commission,
            AffiliateCommission.sub_ids,
            AffiliateCommission.traffic_channel,
        ).where(
            AffiliateCommission.order_date >= start_date,
            AffiliateCommission.order_date <= end_date,
        )
    ).all()
    daily: dict[date, dict[str, Decimal]] = defaultdict(lambda: {"ads": _ZERO, "non_ads": _ZERO})
    for day, status, estimated, validated, sub_ids, traffic_channel in rows:
        if is_cancelled(status):
            continue
        amount = Decimal(str(validated if validated is not None else (estimated or 0)))
        channel = commission_channel(sub_ids, traffic_channel, ads_sub_id_prefix)
        daily[day]["ads" if channel == CHANNEL_ADS else "non_ads"] += amount
    return daily


def _ranking(products: list[dict]) -> list[dict]:
    ranked = []
    for product in products:
        commission = Decimal(product.get("revenue") or 0) + Decimal(product.get("revenue_non_ads") or 0)
        ranked.append({
            "shop_product_id": product.get("shop_product_id"),
            "product_name": product.get("product_name"),
            "commission_total": commission,
            "revenue_ads": product.get("revenue"),
            "revenue_non_ads": product.get("revenue_non_ads"),
            "orders": (product.get("orders") or 0) + (product.get("orders_non_ads") or 0),
            "spend": product.get("spend"),
            "net_profit": product.get("net_profit") if product.get("attribution") != "no_campaign" else None,
            "roas": product.get("roas") if product.get("attribution") != "no_campaign" else None,
            "attribution": product.get("attribution"),
            "decision": (product.get("recommendation") or {}).get("decision"),
        })
    ranked.sort(key=lambda item: (-item["commission_total"], str(item["shop_product_id"])))
    for position, item in enumerate(ranked, start=1):
        item["rank"] = position
    return ranked


def data_freshness(session: Session, end_date: date) -> dict:
    """Latest dates present in the data, independent of the report period.

    Shopee commissions arrive only when an export is imported, so a report can
    look quiet simply because the newest export was never loaded.
    """
    last_order = session.scalar(select(func.max(AffiliateCommission.order_date)))
    last_spend = session.scalar(select(func.max(AdPerformance.report_date)))
    return {
        "last_commission_date": last_order,
        "last_spend_date": last_spend,
        "commissions_stale": last_order is None or last_order < end_date - timedelta(days=STALE_AFTER_DAYS),
    }


def build_monitoring(
    session: Session,
    start_date: date,
    end_date: date,
    *,
    rules: DecisionRules | None = None,
    caps: SpendCaps | None = None,
    attribution: str = "sub_id",
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> dict:
    """Everything the dashboard and the periodic reports need for one period."""
    if not isinstance(start_date, date) or not isinstance(end_date, date):
        raise AnalyticsInputError("start_date and end_date must be date values")
    if start_date > end_date:
        raise AnalyticsInputError("start_date must be on or before end_date")
    rules = rules or DecisionRules()
    caps = caps or SpendCaps()

    profit = build_profit_report(
        session, start_date, end_date, rules=rules,
        attribution=attribution, ads_sub_id_prefix=ads_sub_id_prefix,
    )
    daily_spend = daily_campaign_spend(session, start_date, end_date)
    campaigns = campaign_activity(session, daily_spend)
    commissions = _daily_commissions(session, start_date, end_date, ads_sub_id_prefix)

    spend_by_day: dict[date, Decimal] = defaultdict(lambda: _ZERO)
    for row in daily_spend:
        spend_by_day[row["date"]] += row["spend"]
    daily = []
    day = start_date
    while day <= end_date:
        values = commissions.get(day, {"ads": _ZERO, "non_ads": _ZERO})
        daily.append({
            "date": day,
            "spend": spend_by_day.get(day, _ZERO),
            "commission_ads": values["ads"],
            "commission_non_ads": values["non_ads"],
        })
        day += timedelta(days=1)

    alerts = loss_alerts(profit["products"]) + budget_alerts(daily_spend, caps)
    alerts += stale_spend_alerts(campaigns, end_date)
    unmapped = profit["unmapped_campaigns"]
    if unmapped["meta_campaign_ids"]:
        alerts.append(_alert(
            "warning", "unmapped_spend",
            f"{len(unmapped['meta_campaign_ids'])} kampanye belum dipetakan ke produk "
            f"(spend {_rp(unmapped['spend'])}); jalankan map-campaign.",
            meta_campaign_ids=unmapped["meta_campaign_ids"],
        ))
    for warning in profit["warnings"]:
        alerts.append(_alert("warning", "attribution", warning))

    totals = profit["totals"]
    business = profit["business_totals"]
    return {
        "period": {"start_date": start_date, "end_date": end_date},
        "currency": profit["currency"] or "IDR",
        "attribution": profit["attribution"],
        "kpis": {
            "commission_total": business["commission"],
            "commission_ads": profit["channels"]["ads"]["revenue"],
            "commission_non_ads": profit["channels"]["organic"]["revenue"]
            + profit["channels"]["unknown"]["revenue"],
            "spend": business["spend"],
            "net_profit_business": business["net_profit"],
            "net_profit_ads": totals["net_profit"],
            "roas_ads": totals["roas"],
            "orders": sum(item["orders"] for item in profit["channels"].values()),
        },
        "channels": profit["channels"],
        "daily": daily,
        "products": _ranking(profit["products"]),
        "campaigns": campaigns,
        "alerts": _sort_alerts(alerts),
        "caps": asdict(caps),
        "freshness": data_freshness(session, end_date),
        "decision_rules": profit["decision_rules"],
        "notes": profit["notes"],
    }


# -- periodic text reports ----------------------------------------------------

REPORT_PERIODS = {"daily": 1, "weekly": 7}


def report_window(period: str, end_date: date) -> tuple[date, date, date, date]:
    """(start, end, previous_start, previous_end) for a period ending on end_date."""
    if period not in REPORT_PERIODS:
        raise AnalyticsInputError("period must be one of: " + ", ".join(REPORT_PERIODS))
    length = REPORT_PERIODS[period]
    start = end_date - timedelta(days=length - 1)
    return start, end_date, start - timedelta(days=length), start - timedelta(days=1)


def _money(value, currency: str) -> str:
    if currency == "IDR":
        return _rp(value)
    if value is None:
        return "-"
    amount = Decimal(str(value)).quantize(Decimal("1"))
    return f"{currency} {amount:,}".replace(",", ".")


def _change(current, previous) -> str:
    current, previous = Decimal(current or 0), Decimal(previous or 0)
    if previous == 0:
        return "baru" if current else "±0"
    percent = ((current - previous) / abs(previous) * 100).quantize(Decimal("1"))
    return f"{'+' if percent >= 0 else ''}{percent}%"


def freshness_line(freshness: dict | None) -> str:
    if not freshness:
        return "Data terakhir: tidak diketahui."
    commission = freshness["last_commission_date"] or "belum ada"
    spend = freshness["last_spend_date"] or "belum ada"
    line = f"Data terakhir: komisi s/d {commission} · spend Meta s/d {spend}"
    if freshness["commissions_stale"]:
        line += "\n⚠ Komisi belum mutakhir: impor export Shopee terbaru sebelum menilai angka di atas."
    return line


def render_alerts_text(monitoring: dict, *, limit: int = 15) -> str:
    """Alerts as plain text; empty string when there are none (silent cron)."""
    alerts = monitoring["alerts"]
    if not alerts:
        return ""
    span = monitoring["period"]
    period = str(span["start_date"]) + ("" if span["start_date"] == span["end_date"] else f" s/d {span['end_date']}")
    lines = [f"Hermes — {len(alerts)} alert ({period})"]
    lines += [f"[{alert['severity'].upper()}] {alert['message']}" for alert in alerts[:limit]]
    if len(alerts) > limit:
        lines.append(f"… dan {len(alerts) - limit} alert lainnya (lihat dashboard).")
    lines += ["", freshness_line(monitoring.get("freshness")), "Hanya-baca; tidak ada iklan yang diubah."]
    return "\n".join(lines)


def render_period_report(period: str, current: dict, previous: dict) -> str:
    """Telegram-friendly plain text: KPIs with change, top products, alerts."""
    currency = current["currency"]
    kpis, before = current["kpis"], previous["kpis"]
    label = "Harian" if period == "daily" else "Mingguan"
    span = current["period"]
    lines = [
        f"Hermes — laporan {label.lower()} {span['start_date']}"
        + ("" if span["start_date"] == span["end_date"] else f" s/d {span['end_date']}"),
        "",
    ]
    for title, key in (
        ("Komisi total", "commission_total"),
        ("Komisi iklan", "commission_ads"),
        ("Komisi non-iklan", "commission_non_ads"),
        ("Spend iklan", "spend"),
        ("Net bisnis", "net_profit_business"),
    ):
        lines.append(f"{title}: {_money(kpis[key], currency)} ({_change(kpis[key], before[key])})")
    lines.append(f"Pesanan: {kpis['orders']} ({_change(kpis['orders'], before['orders'])})")
    lines.append(f"ROAS iklan: {kpis['roas_ads'] or '-'}")
    lines += ["", freshness_line(current.get("freshness"))]

    top = [item for item in current["products"] if item["commission_total"] > 0][:5]
    if top:
        lines += ["", "Produk teratas (komisi):"]
        for item in top:
            name = item["product_name"] or item["shop_product_id"] or "produk tanpa nama"
            if len(name) > 60:
                name = name[:59] + "…"
            lines.append(f"{item['rank']}. {name} — {_money(item['commission_total'], currency)}")

    alerts = current["alerts"]
    lines += ["", f"Alert: {len(alerts)}" if alerts else "Alert: tidak ada"]
    for alert in alerts[:10]:
        lines.append(f"[{alert['severity'].upper()}] {alert['message']}")
    if len(alerts) > 10:
        lines.append(f"… dan {len(alerts) - 10} alert lainnya (lihat dashboard).")
    lines += ["", "Hanya-baca; tidak ada iklan yang diubah."]
    return "\n".join(lines)
