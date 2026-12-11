"""Read-only staging CLI for the Phase 6 dashboard, periodic reports and alerts.

Reuses ``analytics.report.execute_report``: staging-only configuration, live
``current_database()`` check, READ ONLY transaction and safe error messages.
Nothing here calls Meta or changes ads.

  dashboard --start-date --end-date [--out FILE]   write a self-contained HTML file
  report --period daily|weekly [--end-date]        print a text report
  alerts --start-date --end-date [--format text]   print alerts (text: empty when none)
"""

import argparse
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import ATTRIBUTION_MODES, DEFAULT_ADS_SUB_ID_PREFIX
from src.affiliate_automation.analytics.report import (
    ReportExecutionError,
    ReportSafetyError,
    _iso_date,
    execute_report,
    serialize_report,
)
from src.affiliate_automation.reporting.html import render_dashboard
from src.affiliate_automation.reporting.monitoring import (
    REPORT_PERIODS,
    SpendCaps,
    build_monitoring,
    render_alerts_text,
    render_period_report,
    report_window,
)

DEFAULT_REPORT_DIR = Path("reports")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only Hermes monitoring from hermes_affiliate_staging. Does not call Meta."
    )
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--attribution", choices=ATTRIBUTION_MODES, default="sub_id")

    dashboard = commands.add_parser("dashboard", help="write the HTML dashboard")
    dashboard.add_argument("--start-date", required=True, type=_iso_date)
    dashboard.add_argument("--end-date", required=True, type=_iso_date)
    dashboard.add_argument("--out", type=Path, help="output file (default reports/dashboard-<start>_<end>.html)")
    common(dashboard)

    report = commands.add_parser("report", help="print a daily or weekly text report")
    report.add_argument("--period", choices=tuple(REPORT_PERIODS), required=True)
    report.add_argument("--end-date", type=_iso_date, help="last day included (default: yesterday)")
    common(report)

    alerts = commands.add_parser("alerts", help="print alerts as JSON or text")
    alerts.add_argument("--start-date", required=True, type=_iso_date)
    alerts.add_argument("--end-date", required=True, type=_iso_date)
    alerts.add_argument(
        "--fail-on-critical", action="store_true",
        help="exit with code 3 when any critical alert exists (for cron)",
    )
    alerts.add_argument(
        "--format", choices=("json", "text"), default="json",
        help="text prints nothing when there are no alerts, so a cron job stays silent",
    )
    common(alerts)
    return parser


def parse_arguments(argv: list[str] | None = None, *, today: date | None = None) -> argparse.Namespace:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.command == "report":
        end = arguments.end_date or (today or date.today()) - timedelta(days=1)
        (arguments.start_date, arguments.end_date,
         arguments.previous_start, arguments.previous_end) = report_window(arguments.period, end)
    elif arguments.start_date > arguments.end_date:
        parser.error("--start-date must be on or before --end-date")
    return arguments


def _caps(settings_obj: Any) -> SpendCaps:
    return SpendCaps(
        max_campaign_daily=Decimal(str(getattr(settings_obj, "ads_max_campaign_daily_budget", 50000))),
        max_account_daily=Decimal(str(getattr(settings_obj, "ads_max_account_daily_budget", 50000))),
    )


def _run(arguments, settings_obj, engine_obj, job) -> dict:
    runner_args = SimpleNamespace(
        start_date=arguments.start_date, end_date=arguments.end_date, group_by=None, campaign_id=None,
    )
    return execute_report(
        runner_args,
        configured_database=settings_obj.db_name,
        engine=engine_obj,
        summarize=lambda session, *_args, **_kwargs: job(session),
    )


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    engine_obj: Any | None = None,
    today: date | None = None,
) -> int:
    arguments = parse_arguments(argv, today=today)
    try:
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        if engine_obj is None:
            from src.affiliate_automation.db import engine as engine_obj
        options = {
            "caps": _caps(settings_obj),
            "attribution": arguments.attribution,
            "ads_sub_id_prefix": getattr(settings_obj, "ads_sub_id_prefix", DEFAULT_ADS_SUB_ID_PREFIX),
        }

        if arguments.command == "report":
            def job(session):
                return {
                    "current": build_monitoring(session, arguments.start_date, arguments.end_date, **options),
                    "previous": build_monitoring(
                        session, arguments.previous_start, arguments.previous_end, **options,
                    ),
                }
            result = _run(arguments, settings_obj, engine_obj, job)
            print(render_period_report(arguments.period, result["current"], result["previous"]))
            return 0

        result = _run(
            arguments, settings_obj, engine_obj,
            lambda session: build_monitoring(session, arguments.start_date, arguments.end_date, **options),
        )
        if arguments.command == "alerts":
            if arguments.format == "text":
                text = render_alerts_text(result)
                if text:
                    print(text)
            else:
                print(serialize_report({
                    "period": result["period"],
                    "alerts": result["alerts"],
                    "caps": result["caps"],
                    "freshness": result["freshness"],
                }))
            critical = any(alert["severity"] == "critical" for alert in result["alerts"])
            return 3 if arguments.fail_on_critical and critical else 0

        out = arguments.out or DEFAULT_REPORT_DIR / (
            f"dashboard-{arguments.start_date}_{arguments.end_date}.html"
        )
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            render_dashboard(result, generated_at=datetime.now().strftime("%Y-%m-%d %H:%M")),
            encoding="utf-8",
        )
        print(f"Dashboard written to {out}")
        return 0
    except (AnalyticsInputError, ReportSafetyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ReportExecutionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError:
        print("Dashboard file could not be written; check the --out path.", file=sys.stderr)
        return 1
    except Exception:
        print("Report could not be started; check local application configuration.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
