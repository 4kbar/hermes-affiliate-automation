"""Rule-based scale/maintain/stop recommendations (advisory, read-only).

Pure functions: no database or Meta access. Input is the daily spend/revenue
series produced by ``analytics.profit``. Output is a recommendation with the
reasons and numbers behind it, never an action.
"""

from dataclasses import asdict, dataclass
from datetime import date, timedelta
from decimal import Decimal

from src.affiliate_automation.analytics.performance import AnalyticsInputError, _ratio

INSUFFICIENT_DATA = "insufficient_data"
STOP = "stop"
MAINTAIN = "maintain"
SCALE = "scale"


@dataclass(frozen=True)
class DecisionRules:
    """Thresholds from spec/SPEC-profit-engine-v1.md; amounts use report currency."""

    min_spend_days: int = 3
    min_total_spend: Decimal = Decimal("150000")
    stop_roas_below: Decimal = Decimal("1.0")
    scale_roas_at_least: Decimal = Decimal("1.5")
    scale_consecutive_days: int = 3

    def __post_init__(self) -> None:
        if self.min_spend_days < 1 or self.scale_consecutive_days < 1:
            raise AnalyticsInputError("Day thresholds must be at least 1.")
        if self.min_total_spend < 0 or self.stop_roas_below < 0:
            raise AnalyticsInputError("Spend and ROAS thresholds cannot be negative.")
        if self.scale_roas_at_least <= self.stop_roas_below:
            raise AnalyticsInputError("Scale ROAS must be higher than stop ROAS.")

    def as_dict(self) -> dict:
        return asdict(self)


def _consecutive(days: list[date]) -> bool:
    return all(later - earlier == timedelta(days=1) for earlier, later in zip(days, days[1:]))


def recommend(daily: list[dict], rules: DecisionRules | None = None) -> dict:
    """Recommend scale, maintain, stop, or insufficient_data for one product.

    ``daily`` items need ``date``, ``spend`` and ``revenue``. Total ROAS uses
    every day in the period; the scale rule needs the most recent
    ``scale_consecutive_days`` spend days to be consecutive calendar days, each
    with ROAS at or above the scale threshold.
    """
    rules = rules or DecisionRules()
    total_spend = sum((Decimal(day["spend"]) for day in daily), Decimal("0"))
    total_revenue = sum((Decimal(day["revenue"]) for day in daily), Decimal("0"))
    spend_days = sorted(
        (day for day in daily if Decimal(day["spend"]) > 0), key=lambda day: day["date"]
    )
    roas = _ratio(total_revenue, total_spend, 1)
    evidence = {
        "spend_days": len(spend_days),
        "total_spend": total_spend,
        "total_revenue": total_revenue,
        "roas": roas,
    }

    def result(decision: str, reasons: list[str]) -> dict:
        return {"decision": decision, "reasons": reasons, "evidence": evidence, "advisory": True}

    shortfalls = []
    if len(spend_days) < rules.min_spend_days:
        shortfalls.append(
            f"Only {len(spend_days)} day(s) with spend; at least {rules.min_spend_days} needed."
        )
    if total_spend < rules.min_total_spend:
        shortfalls.append(
            f"Total spend {total_spend} is below the minimum {rules.min_total_spend}."
        )
    if shortfalls:
        return result(INSUFFICIENT_DATA, shortfalls)

    if roas < rules.stop_roas_below:
        return result(STOP, [
            f"Period ROAS {roas} is below {rules.stop_roas_below}: spend exceeds commission revenue."
        ])

    recent = spend_days[-rules.scale_consecutive_days:]
    recent_roas = [_ratio(Decimal(day["revenue"]), Decimal(day["spend"]), 1) for day in recent]
    evidence["recent_daily_roas"] = [
        {"date": day["date"], "roas": value} for day, value in zip(recent, recent_roas)
    ]
    if (
        len(recent) == rules.scale_consecutive_days
        and _consecutive([day["date"] for day in recent])
        and all(value >= rules.scale_roas_at_least for value in recent_roas)
    ):
        return result(SCALE, [
            f"ROAS was at least {rules.scale_roas_at_least} on each of the last "
            f"{rules.scale_consecutive_days} consecutive spend days."
        ])

    return result(MAINTAIN, [
        f"Period ROAS {roas} is between {rules.stop_roas_below} and the scale rule; "
        f"the last {rules.scale_consecutive_days} spend days did not all reach "
        f"{rules.scale_roas_at_least} consecutively."
    ])
