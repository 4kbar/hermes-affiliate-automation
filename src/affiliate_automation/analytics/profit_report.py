"""Read-only staging CLI: product profit, ROAS, break-even and recommendations.

Reuses ``analytics.report.execute_report`` so the staging guard, live
``current_database()`` check, READ ONLY transaction and safe error handling are
the same as the performance report. Recommendations are advisory only.
"""

import argparse
import sys
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.decisions import DecisionRules, recommend
from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import (
    ATTRIBUTION_MODES,
    DEFAULT_ADS_SUB_ID_PREFIX,
    summarize_product_profit,
)
from src.affiliate_automation.analytics.report import (
    ReportExecutionError,
    ReportSafetyError,
    _iso_date,
    execute_report,
    serialize_report,
)

_DEFAULT_RULES = DecisionRules()


def _decimal_arg(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not parsed.is_finite():
        raise argparse.ArgumentTypeError("must be a finite number")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Print read-only product profit, ROAS, break-even and advisory "
            "scale/maintain/stop recommendations from hermes_affiliate_staging. "
            "This command does not call Meta and does not change ads."
        )
    )
    parser.add_argument("--start-date", required=True, type=_iso_date, help="inclusive start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", required=True, type=_iso_date, help="inclusive end date (YYYY-MM-DD)")
    parser.add_argument("--include-daily", action="store_true", help="include daily spend/revenue series")
    parser.add_argument(
        "--attribution", choices=ATTRIBUTION_MODES, default="sub_id",
        help="sub_id: only commissions from ads-tagged links count as revenue (default); "
        "product: every commission of the product (upper bound)",
    )
    rules = parser.add_argument_group("decision rules")
    rules.add_argument("--min-spend-days", type=int, default=_DEFAULT_RULES.min_spend_days)
    rules.add_argument("--min-total-spend", type=_decimal_arg, default=_DEFAULT_RULES.min_total_spend)
    rules.add_argument("--stop-roas-below", type=_decimal_arg, default=_DEFAULT_RULES.stop_roas_below)
    rules.add_argument("--scale-roas-at-least", type=_decimal_arg, default=_DEFAULT_RULES.scale_roas_at_least)
    rules.add_argument("--scale-consecutive-days", type=int, default=_DEFAULT_RULES.scale_consecutive_days)
    return parser


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.start_date > arguments.end_date:
        parser.error("--start-date must be on or before --end-date")
    # Report-runner fields: this report has no grouping or campaign filter.
    arguments.group_by = "product"
    arguments.campaign_id = None
    return arguments


def rules_from(arguments: argparse.Namespace) -> DecisionRules:
    return DecisionRules(
        min_spend_days=arguments.min_spend_days,
        min_total_spend=arguments.min_total_spend,
        stop_roas_below=arguments.stop_roas_below,
        scale_roas_at_least=arguments.scale_roas_at_least,
        scale_consecutive_days=arguments.scale_consecutive_days,
    )


def build_profit_report(
    session: Session,
    start_date,
    end_date,
    *,
    rules: DecisionRules,
    include_daily: bool = False,
    attribution: str = "sub_id",
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> dict:
    """Profit summary plus one advisory recommendation per advertised product."""
    report = summarize_product_profit(
        session, start_date, end_date,
        attribution=attribution, ads_sub_id_prefix=ads_sub_id_prefix,
    )
    by_product: dict[int, dict | None] = {}
    for product in report["products"]:
        if product["attribution"] == "no_campaign":
            product["recommendation"] = None
        else:
            product["recommendation"] = recommend(product["daily"], rules)
        by_product[product["product_id"]] = product["recommendation"]
        if not include_daily:
            del product["daily"]
    for campaign in report["campaigns"]:
        # Only a campaign that alone promotes its product inherits the
        # product's recommendation; shared or unmapped campaigns get none.
        campaign["recommendation"] = (
            by_product.get(campaign["product_id"])
            if campaign["attribution"] == "single_campaign"
            else None
        )
    report["decision_rules"] = rules.as_dict()
    return report


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    engine_obj: Any | None = None,
) -> int:
    arguments = parse_arguments(argv)
    try:
        rules = rules_from(arguments)
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        if engine_obj is None:
            from src.affiliate_automation.db import engine as engine_obj
        result = execute_report(
            arguments,
            configured_database=settings_obj.db_name,
            engine=engine_obj,
            summarize=lambda session, start, end, **_: build_profit_report(
                session, start, end, rules=rules, include_daily=arguments.include_daily,
                attribution=arguments.attribution,
                ads_sub_id_prefix=getattr(
                    settings_obj, "ads_sub_id_prefix", DEFAULT_ADS_SUB_ID_PREFIX,
                ),
            ),
        )
    except (AnalyticsInputError, ReportSafetyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ReportExecutionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Report could not be started; check local application configuration.", file=sys.stderr)
        return 1

    print(serialize_report(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
