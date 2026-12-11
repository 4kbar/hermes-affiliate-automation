"""Read-only pilot analysis: candidates, GO/NO-GO preflight, daily status, evaluation.

Pure database reads (staging, READ ONLY transaction via the CLI runner) plus
the local pilot definition and kill switch file. Nothing here writes to the
database or calls Meta. See ``spec/SPEC-live-pilot-v1.md``.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError, _money_ratio, _ratio
from src.affiliate_automation.analytics.profit import is_cancelled
from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    ApprovalRequest,
)
from src.affiliate_automation.pilot.definition import PilotDefinition, validate
from src.affiliate_automation.services.ads_control.policy import INACTIVE_CAMPAIGN_STATUSES, PAUSE, RESUME

_ZERO = Decimal("0")
LAUNCH_APPROVAL_STATUSES = ("approved", "blocked", "executed")
PAUSE_TEST_STATUSES = ("approved", "blocked", "executed")

# Stop and evaluation thresholds (spec): kept here so tests and docs agree.
# The ROAS stop level and the spend it waits for live in the pilot definition
# (stop_roas, default 1.2; min_spend_before_stop, default 3 x daily budget).
NO_ORDER_BUDGET_MULTIPLE = 3
ROAS_MIN_SPEND_DAYS = 3
# Lifetime budgets: warn when spend runs this far ahead of the even pace.
PACING_WARN_RATIO = Decimal("1.25")
SCALE_ROAS_AT_LEAST = Decimal("1.5")
SCALE_MIN_SPEND_DAYS = 7
SCALE_MIN_ORDERS = 5
STALE_AFTER_DAYS = 2


def _decimal(value) -> Decimal:
    return Decimal(str(value)) if value is not None else _ZERO


# -- candidates ---------------------------------------------------------------


def pilot_candidates(
    session: Session,
    start_date: date,
    end_date: date,
    *,
    min_orders: int = 10,
    max_cancel_rate: Decimal = Decimal("20"),
    limit: int = 10,
) -> dict:
    """Rank products by commission per order (= break-even CPA) from real sales."""
    if start_date > end_date:
        raise AnalyticsInputError("start_date must be on or before end_date")
    rows = session.execute(
        select(
            AffiliateProduct.shop_product_id,
            AffiliateProduct.product_name,
            AffiliateCommission.order_date,
            AffiliateCommission.commission_status,
            AffiliateCommission.estimated_commission,
            AffiliateCommission.validated_commission,
        )
        .join(AffiliateProduct, AffiliateProduct.id == AffiliateCommission.product_id)
        .where(AffiliateCommission.order_date >= start_date, AffiliateCommission.order_date <= end_date)
    ).all()
    stats: dict[str, dict] = {}
    for shop_id, name, day, status, estimated, validated in rows:
        item = stats.setdefault(shop_id, {
            "shop_product_id": shop_id, "product_name": name, "orders": 0, "cancelled": 0,
            "commission": _ZERO, "commission_validated": _ZERO, "days": set(),
        })
        if is_cancelled(status):
            item["cancelled"] += 1
            continue
        amount = _decimal(validated if validated is not None else estimated)
        item["orders"] += 1
        item["commission"] += amount
        if validated is not None:
            item["commission_validated"] += amount
        item["days"].add(day)

    eligible, excluded = [], 0
    for item in stats.values():
        total = item["orders"] + item["cancelled"]
        cancel_rate = _ratio(item["cancelled"], total, 100) or _ZERO
        result = {
            "shop_product_id": item["shop_product_id"],
            "product_name": item["product_name"],
            "orders": item["orders"],
            "cancel_rate_percent": cancel_rate,
            "commission": item["commission"],
            "commission_validated": item["commission_validated"],
            "break_even_cpa": _money_ratio(item["commission"], item["orders"]),
            "active_days": len(item["days"]),
        }
        if item["orders"] < min_orders or cancel_rate > max_cancel_rate:
            excluded += 1
            continue
        eligible.append(result)
    eligible.sort(key=lambda item: (-(item["break_even_cpa"] or _ZERO), -item["orders"]))
    for rank, item in enumerate(eligible, start=1):
        item["rank"] = rank
    return {
        "period": {"start_date": start_date, "end_date": end_date},
        "criteria": {"min_orders": min_orders, "max_cancel_rate_percent": max_cancel_rate},
        "candidates": eligible[:limit],
        "excluded_products": excluded,
        "notes": [
            "break_even_cpa = average commission per non-cancelled order: the most an ad may "
            "cost per order before the pilot loses money.",
            "Figures come from organic sales; ad traffic may convert differently.",
        ],
    }


# -- shared pilot data --------------------------------------------------------


def _pilot_campaign(session: Session, pilot: PilotDefinition) -> AdCampaign | None:
    return session.scalar(select(AdCampaign).where(AdCampaign.meta_campaign_id == pilot.meta_campaign_id))


def _daily_spend(session: Session, campaign: AdCampaign | None, start: date, end: date) -> dict[date, Decimal]:
    if campaign is None:
        return {}
    rows = session.execute(
        select(AdPerformance.report_date, func.sum(AdPerformance.spend))
        .where(
            AdPerformance.campaign_id == campaign.id,
            AdPerformance.meta_ad_id.is_(None),
            AdPerformance.report_date >= start,
            AdPerformance.report_date <= end,
        )
        .group_by(AdPerformance.report_date)
    ).all()
    return {day: _decimal(spend) for day, spend in rows}


def _pilot_commissions(session: Session, pilot: PilotDefinition, start: date, end: date) -> list[dict]:
    """Commissions with a Sub ID exactly equal to the pilot's (case-insensitive)."""
    wanted = pilot.sub_id.lower()
    rows = session.execute(
        select(
            AffiliateCommission.order_date,
            AffiliateCommission.commission_status,
            AffiliateCommission.estimated_commission,
            AffiliateCommission.validated_commission,
            AffiliateCommission.sub_ids,
        ).where(
            AffiliateCommission.order_date >= start,
            AffiliateCommission.order_date <= end,
            func.lower(AffiliateCommission.sub_ids).contains(wanted),
        )
    ).all()
    result = []
    for day, status, estimated, validated, sub_ids in rows:
        if wanted not in {token.strip().lower() for token in (sub_ids or "").split(",")}:
            continue
        result.append({
            "date": day, "status": status, "cancelled": is_cancelled(status),
            "amount": _decimal(validated if validated is not None else estimated),
            "validated": validated is not None,
        })
    return result


def _summary(pilot: PilotDefinition, spend: dict[date, Decimal], commissions: list[dict], caps) -> dict:
    total_spend = sum(spend.values(), _ZERO)
    spend_days = sum(1 for value in spend.values() if value > 0)
    live = [item for item in commissions if not item["cancelled"]]
    revenue = sum((item["amount"] for item in live), _ZERO)
    validated = sum((item["amount"] for item in live if item["validated"]), _ZERO)
    orders = len(live)
    return {
        "spend": total_spend,
        "spend_days": spend_days,
        "budget_mode": pilot.budget_mode,
        "budget_limit": pilot.budget_limit,
        "budget_remaining": pilot.budget_limit - total_spend,
        "over_total_budget": total_spend > pilot.budget_limit,
        "days_over_cap": sorted(day for day, value in spend.items() if value > caps.max_campaign_daily_budget),
        "days_over_pilot_budget": sorted(day for day, value in spend.items() if value > pilot.daily_budget),
        "orders": orders,
        "cancelled_orders": len(commissions) - orders,
        "commission": revenue,
        "commission_validated": validated,
        "commission_pending": revenue - validated,
        "cpa": _money_ratio(total_spend, orders),
        "roas": _ratio(revenue, total_spend, 1),
        "roas_validated": _ratio(validated, total_spend, 1),
        "net_profit": revenue - total_spend,
        "net_profit_validated": validated - total_spend,
    }


# -- preflight ----------------------------------------------------------------


def preflight(
    session: Session,
    pilot: PilotDefinition,
    *,
    policy,
    ads_sub_id_prefix: str,
    meta_write_enabled: bool,
    kill_switch_status: dict,
) -> dict:
    """GO/NO-GO gates before the pilot campaign is switched on in Ads Manager."""
    checks = []

    def check(name: str, ok: bool, detail: str, *, required: bool = True) -> None:
        checks.append({"check": name, "ok": bool(ok), "required": required, "detail": detail})

    problems = validate(pilot, ads_sub_id_prefix=ads_sub_id_prefix, policy=policy)
    check("definition_valid", not problems, "; ".join(problems) or "Pilot definition passes policy checks.")
    check("creative_rights", pilot.creative.source in ("own", "licensed") and len(pilot.creative.reference.strip()) >= 5,
          f"Creative source '{pilot.creative.source}', reference recorded.")

    product = session.scalar(select(AffiliateProduct).where(AffiliateProduct.shop_product_id == pilot.shop_product_id))
    check("product_in_catalog", product is not None,
          "Product found in the catalog." if product else "Import a Shopee report with --create-products first.")

    campaign = _pilot_campaign(session, pilot)
    check("campaign_ingested", campaign is not None,
          "Campaign found in staging." if campaign else
          "Create the campaign (paused) in Ads Manager, then run Meta ingestion.")
    mapped = campaign is not None and product is not None and campaign.product_id == product.id
    check("campaign_mapped", mapped,
          "Campaign is mapped to the pilot product." if mapped else
          "Run: ingest_cli map-campaign --campaign-id <id> --shop-product-id <id> --commit")
    budget = campaign.daily_budget if campaign is not None else None
    budget_ok = budget is not None and Decimal(budget) <= pilot.daily_budget
    check("campaign_budget_recorded", budget_ok,
          f"Recorded daily budget {budget} ≤ pilot budget {pilot.daily_budget}." if budget_ok else
          "Record the Ads Manager daily budget with ads_control record-budget; it must not exceed the pilot budget.")

    others = _ZERO
    if campaign is not None:
        for other in session.scalars(select(AdCampaign).where(AdCampaign.id != campaign.id)):
            if (other.status or "").lower() not in INACTIVE_CAMPAIGN_STATUSES and other.daily_budget:
                others += Decimal(other.daily_budget)
    account_total = others + pilot.daily_budget
    check("account_budget_within_cap", account_total <= policy.max_account_daily_budget,
          f"Active budgets incl. pilot: {account_total} (cap {policy.max_account_daily_budget}).")

    approval = None
    if campaign is not None:
        approval = session.scalar(
            select(ApprovalRequest)
            .where(
                ApprovalRequest.campaign_id == campaign.id,
                ApprovalRequest.action == RESUME,
                ApprovalRequest.status.in_(LAUNCH_APPROVAL_STATUSES),
            )
            .order_by(ApprovalRequest.id.desc())
        )
    check("launch_approved_by_human", approval is not None,
          f"Approval request #{approval.id} ({approval.status}) approved by {approval.approved_by}." if approval else
          "Propose resume_campaign for the pilot campaign and have a person approve it (ads_control).")

    check("meta_write_disabled", not meta_write_enabled,
          "Hermes cannot change ads; launch and pause are done manually in Ads Manager."
          if not meta_write_enabled else "ENABLE_META_WRITE is true: not allowed for the V1 pilot.")
    check("kill_switch", True,
          f"Kill switch {'engaged' if kill_switch_status.get('engaged') else 'released'}: "
          "only affects Hermes execution, which stays blocked anyway.", required=False)

    go = all(item["ok"] for item in checks if item["required"])
    return {"pilot": pilot.as_dict(), "decision": "GO" if go else "NO-GO", "checks": checks}


# -- daily status -------------------------------------------------------------


def _roas_stop_due(pilot: PilotDefinition, summary: dict) -> bool:
    return (summary["spend_days"] >= ROAS_MIN_SPEND_DAYS and summary["spend"] >= pilot.stop_min_spend
            and summary["roas"] is not None and summary["roas"] < pilot.stop_roas)


def stop_signals(pilot: PilotDefinition, summary: dict, *, day_number: int, caps) -> list[dict]:
    signals = []
    # A lifetime budget lets Meta spend unevenly per day: there the total is the limit.
    if pilot.budget_mode != "total" and summary["days_over_cap"]:
        signals.append({"code": "over_cap", "action": "pause",
                        "message": f"Spend exceeded the policy cap {caps.max_campaign_daily_budget}/day on "
                                   + ", ".join(str(day) for day in summary["days_over_cap"]) + "."})
    if summary["over_total_budget"]:
        signals.append({"code": "over_total_budget", "action": "pause",
                        "message": f"Spent {summary['spend']}, above the pilot budget {pilot.budget_limit}."})
    if summary["orders"] == 0 and summary["spend"] >= pilot.daily_budget * NO_ORDER_BUDGET_MULTIPLE:
        signals.append({"code": "no_orders", "action": "stop",
                        "message": f"Spent {summary['spend']} without a single pilot order."})
    if _roas_stop_due(pilot, summary):
        signals.append({"code": "roas_below_stop", "action": "stop",
                        "message": f"Cumulative ROAS {summary['roas']} is below the stop level {pilot.stop_roas}."})
    if day_number > pilot.planned_days:
        signals.append({"code": "planned_end", "action": "evaluate",
                        "message": f"Planned {pilot.planned_days} days are over; run 'pilot evaluate'."})
    return signals


def pilot_status(session: Session, pilot: PilotDefinition, as_of: date, *, caps) -> dict:
    if as_of < pilot.start_date:
        raise AnalyticsInputError(f"The pilot starts on {pilot.start_date}.")
    campaign = _pilot_campaign(session, pilot)
    spend = _daily_spend(session, campaign, pilot.start_date, as_of)
    commissions = _pilot_commissions(session, pilot, pilot.start_date, as_of)
    summary = _summary(pilot, spend, commissions, caps)
    day_number = (as_of - pilot.start_date).days + 1

    warnings = []
    if campaign is None:
        warnings.append("Pilot campaign is not in staging; run Meta ingestion.")
    last_spend = max((day for day, value in spend.items() if value > 0), default=None)
    if campaign is not None and (last_spend is None or last_spend < as_of - timedelta(days=STALE_AFTER_DAYS - 1)):
        warnings.append(f"No spend data since {last_spend or pilot.start_date}; run Meta ingestion.")
    if pilot.budget_mode == "total":
        if summary["days_over_cap"]:
            warnings.append("Lifetime budget pacing: daily spend above the policy cap on "
                            + ", ".join(str(day) for day in summary["days_over_cap"])
                            + "; acceptable only while the total stays within budget.")
        elapsed = min(day_number, pilot.planned_days)
        even_pace = pilot.budget_limit * elapsed / pilot.planned_days
        if summary["spend"] > even_pace * PACING_WARN_RATIO and not summary["over_total_budget"]:
            warnings.append(f"Spending ahead of pace: {summary['spend']} after {elapsed} days "
                            f"(even pace {even_pace.quantize(Decimal('1'))}).")
    warnings.append("Shopee reports commissions late: re-import the latest export before judging recent days.")

    by_day = defaultdict(lambda: {"orders": 0, "commission": _ZERO})
    for item in commissions:
        if not item["cancelled"]:
            by_day[item["date"]]["orders"] += 1
            by_day[item["date"]]["commission"] += item["amount"]
    today_spend = spend.get(as_of, _ZERO)
    signals = stop_signals(pilot, summary, day_number=day_number, caps=caps)
    return {
        "as_of": as_of,
        "day": day_number,
        "planned_days": pilot.planned_days,
        "campaign_status": campaign.status if campaign is not None else None,
        "today": {
            "spend": today_spend,
            "budget_used_percent": _ratio(today_spend, pilot.daily_budget, 100),
            "orders": by_day[as_of]["orders"],
            "commission": by_day[as_of]["commission"],
        },
        "cumulative": summary,
        "thresholds": {"stop_roas": pilot.stop_roas, "min_spend_before_stop": pilot.stop_min_spend,
                       "min_spend_days": ROAS_MIN_SPEND_DAYS},
        "stop_signals": signals,
        "recommended_action": signals[0]["action"] if signals else "continue",
        "warnings": warnings,
    }


# -- evaluation ---------------------------------------------------------------


def evaluate(session: Session, pilot: PilotDefinition, as_of: date, *, caps) -> dict:
    campaign = _pilot_campaign(session, pilot)
    end = min(as_of, pilot.end_date)
    spend = _daily_spend(session, campaign, pilot.start_date, end)
    # Orders may be attributed a little after the last ad day.
    commissions = _pilot_commissions(session, pilot, pilot.start_date, as_of)
    summary = _summary(pilot, spend, commissions, caps)

    pause_requests = []
    if campaign is not None:
        pause_requests = [
            {"id": request.id, "status": request.status, "approved_by": request.approved_by}
            for request in session.scalars(
                select(ApprovalRequest)
                .where(ApprovalRequest.campaign_id == campaign.id, ApprovalRequest.action == PAUSE)
                .order_by(ApprovalRequest.id)
            )
        ]
    campaign_inactive = campaign is not None and (campaign.status or "").lower() in INACTIVE_CAMPAIGN_STATUSES
    pause_test_done = any(item["status"] in PAUSE_TEST_STATUSES for item in pause_requests) and campaign_inactive

    reasons = []
    if summary["spend"] == 0:
        verdict = "continue_testing"
        reasons.append("No spend recorded yet.")
    elif summary["orders"] == 0 and summary["spend"] >= pilot.daily_budget * NO_ORDER_BUDGET_MULTIPLE:
        verdict = "stop"
        reasons.append("No pilot orders after meaningful spend.")
    elif _roas_stop_due(pilot, summary):
        verdict = "stop"
        reasons.append(f"ROAS {summary['roas']} is below the stop level {pilot.stop_roas}: "
                       "too little margin for fees, tax and returns.")
    elif (summary["roas"] is not None and summary["roas"] >= SCALE_ROAS_AT_LEAST
          and (summary["roas_validated"] or _ZERO) < SCALE_ROAS_AT_LEAST):
        verdict = "wait_for_validation"
        reasons.append("ROAS including pending commissions clears the bar, validated ROAS does not yet.")
    else:
        gates = {
            f"≥ {SCALE_MIN_SPEND_DAYS} spend days": summary["spend_days"] >= SCALE_MIN_SPEND_DAYS,
            f"validated ROAS ≥ {SCALE_ROAS_AT_LEAST}": (summary["roas_validated"] or _ZERO) >= SCALE_ROAS_AT_LEAST,
            f"≥ {SCALE_MIN_ORDERS} pilot orders": summary["orders"] >= SCALE_MIN_ORDERS,
            **({"spend within the total budget": not summary["over_total_budget"]}
               if pilot.budget_mode == "total" else
               {"no day above the policy cap": not summary["days_over_cap"]}),
            "pause test recorded": pause_test_done,
        }
        missing = [name for name, ok in gates.items() if not ok]
        verdict = "continue_testing" if missing else "scale_up_candidate"
        reasons += [f"Not yet: {name}." for name in missing] or ["All scale-up gates pass."]

    next_budget = None
    if verdict == "scale_up_candidate":
        increase = Decimal(str(getattr(caps, "max_budget_increase_pct", 20))) / 100
        step = (pilot.daily_budget * (1 + increase)).quantize(Decimal("1"))
        next_budget = min(step, caps.max_campaign_daily_budget)
        if next_budget <= pilot.daily_budget:
            reasons.append("The policy cap blocks any increase: raising it needs a separate decision.")
            next_budget = None
    next_total = next_budget * pilot.planned_days if next_budget is not None and pilot.budget_mode == "total" else None
    return {
        "as_of": as_of,
        "period": {"start_date": pilot.start_date, "end_date": end},
        "summary": summary,
        "pause_test": {
            "requests": pause_requests,
            "campaign_status": campaign.status if campaign is not None else None,
            "done": pause_test_done,
        },
        "verdict": verdict,
        "reasons": reasons,
        "suggested_next_daily_budget": next_budget,
        "suggested_next_total_budget": next_total,
        "advisory_only": True,
    }
