"""Phase 7 pilot CLI. Read-only against staging; Meta ads are never changed.

  candidates --start-date --end-date      rank products for the pilot
  init ...                                write control/pilot.json (local file)
  preflight                               GO/NO-GO gates before launch
  status [--date] [--format text]         daily monitoring; exit 3 on a stop signal
  evaluate [--date]                       end-of-pilot verdict
"""

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.report import (
    ReportExecutionError,
    ReportSafetyError,
    _iso_date,
    execute_report,
    serialize_report,
)
from src.affiliate_automation.pilot import analysis
from src.affiliate_automation.pilot.definition import (
    CREATIVE_SOURCES,
    DEFAULT_STOP_ROAS,
    Creative,
    PilotDefinition,
    PilotDefinitionError,
    average_daily_budget,
    load,
    save,
    validate,
)
from src.affiliate_automation.pilot.text import render_status_text
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch
from src.affiliate_automation.services.ads_control.policy import policy_from_settings

STOP_EXIT_CODE = 3


def _money_arg(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise argparse.ArgumentTypeError("must be a positive number")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Phase 7 live pilot tooling. Read-only on staging; never changes Meta ads."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    candidates = commands.add_parser("candidates", help="rank products for the pilot from real commissions")
    candidates.add_argument("--start-date", required=True, type=_iso_date)
    candidates.add_argument("--end-date", required=True, type=_iso_date)
    candidates.add_argument("--min-orders", type=int, default=10)
    candidates.add_argument("--max-cancel-rate", type=Decimal, default=Decimal("20"))
    candidates.add_argument("--limit", type=int, default=10)

    init = commands.add_parser("init", help="write the pilot definition (local file only)")
    init.add_argument("--shop-product-id", required=True)
    init.add_argument("--campaign-id", required=True, help="numeric Meta campaign ID")
    init.add_argument("--sub-id", required=True, help="Shopee Sub ID used in the ad link, e.g. meta_pilot1")
    init.add_argument("--start-date", required=True, type=_iso_date)
    init.add_argument("--planned-days", type=int, default=14)
    budget = init.add_mutually_exclusive_group()
    budget.add_argument("--daily-budget", type=_money_arg, help="Ads Manager daily budget (default: policy cap)")
    budget.add_argument("--total-budget", type=_money_arg,
                        help="Ads Manager lifetime budget for the whole pilot, e.g. 350000 for 7 days")
    init.add_argument("--stop-roas", type=_money_arg, default=DEFAULT_STOP_ROAS,
                      help=f"stop when cumulative ROAS falls below this (default {DEFAULT_STOP_ROAS})")
    init.add_argument("--min-spend-before-stop", type=_money_arg,
                      help="spend needed before the ROAS stop applies (default: 3 x daily budget)")
    init.add_argument("--creative-source", required=True, choices=CREATIVE_SOURCES)
    init.add_argument("--creative-ref", required=True, help="where the video is, or proof of licence")
    init.add_argument("--actor", required=True, help="person responsible for the pilot")
    init.add_argument("--force", action="store_true", help="replace an existing pilot definition")

    commands.add_parser("preflight", help="GO/NO-GO gates before launch")
    for name, help_text in (("status", "daily monitoring and stop signals"),
                            ("evaluate", "end-of-pilot verdict")):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--date", type=_iso_date, help="as-of date (default: yesterday)")
        if name == "status":
            sub.add_argument("--format", choices=("json", "text"), default="json")
    return parser


def _read(settings_obj: Any, engine_obj: Any, job) -> dict:
    placeholder = SimpleNamespace(start_date=None, end_date=None, group_by=None, campaign_id=None)
    return execute_report(
        placeholder, configured_database=settings_obj.db_name, engine=engine_obj,
        summarize=lambda session, *_args, **_kwargs: job(session),
    )


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    engine_obj: Any | None = None,
    today: date | None = None,
) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        policy = policy_from_settings(settings_obj)
        pilot_path = Path(getattr(settings_obj, "pilot_file_path", "control/pilot.json"))
        prefix = getattr(settings_obj, "ads_sub_id_prefix", "meta")
        as_of = getattr(arguments, "date", None) or (today or date.today()) - timedelta(days=1)

        if arguments.command == "init":
            if arguments.total_budget is not None:
                budget_fields = dict(
                    budget_mode="total", total_budget=arguments.total_budget,
                    daily_budget=average_daily_budget(arguments.total_budget, arguments.planned_days),
                )
            else:
                budget_fields = dict(daily_budget=arguments.daily_budget or policy.max_campaign_daily_budget)
            definition = PilotDefinition(
                shop_product_id=arguments.shop_product_id.strip(),
                meta_campaign_id=arguments.campaign_id.strip(),
                sub_id=arguments.sub_id.strip(),
                **budget_fields,
                stop_roas=arguments.stop_roas,
                min_spend_before_stop=arguments.min_spend_before_stop,
                start_date=arguments.start_date,
                planned_days=arguments.planned_days,
                creative=Creative(source=arguments.creative_source, reference=arguments.creative_ref.strip()),
                created_by=arguments.actor.strip(),
            )
            problems = validate(definition, ads_sub_id_prefix=prefix, policy=policy)
            if problems:
                raise PilotDefinitionError(problems)
            save(definition, pilot_path, overwrite=arguments.force)
            print(serialize_report({"written": str(pilot_path), "pilot": definition.as_dict(),
                                    "next": "Run 'pilot preflight' after creating the campaign (paused)."}))
            return 0

        if engine_obj is None:
            from src.affiliate_automation.db import engine as engine_obj

        if arguments.command == "candidates":
            if arguments.start_date > arguments.end_date:
                raise AnalyticsInputError("start_date must be on or before end_date")
            result = _read(settings_obj, engine_obj, lambda session: analysis.pilot_candidates(
                session, arguments.start_date, arguments.end_date, min_orders=arguments.min_orders,
                max_cancel_rate=arguments.max_cancel_rate, limit=arguments.limit,
            ))
            print(serialize_report(result))
            return 0

        pilot = load(pilot_path)
        if arguments.command == "preflight":
            kill_switch = KillSwitch(Path(getattr(settings_obj, "ads_kill_switch_path", "control/kill_switch.json")))
            result = _read(settings_obj, engine_obj, lambda session: analysis.preflight(
                session, pilot, policy=policy, ads_sub_id_prefix=prefix,
                meta_write_enabled=bool(getattr(settings_obj, "enable_meta_write", False)),
                kill_switch_status=kill_switch.status(),
            ))
            print(serialize_report(result))
            return 0 if result["decision"] == "GO" else 1

        if arguments.command == "status":
            result = _read(settings_obj, engine_obj,
                           lambda session: analysis.pilot_status(session, pilot, as_of, caps=policy))
            print(render_status_text(result) if arguments.format == "text" else serialize_report(result))
            return STOP_EXIT_CODE if result["stop_signals"] and result["recommended_action"] != "evaluate" else 0

        result = _read(settings_obj, engine_obj,
                       lambda session: analysis.evaluate(session, pilot, as_of, caps=policy))
        print(serialize_report(result))
        return 0
    except PilotDefinitionError as exc:
        for problem in exc.problems:
            print(problem, file=sys.stderr)
        return 2
    except (AnalyticsInputError, ReportSafetyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ReportExecutionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print("Pilot command could not run; check local application configuration.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
