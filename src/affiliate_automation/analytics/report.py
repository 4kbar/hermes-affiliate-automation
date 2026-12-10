"""Read-only staging CLI for campaign/ad performance analytics."""

import argparse
import json
import sys
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import (
    AnalyticsInputError,
    summarize_ad_performance,
)

STAGING_DATABASE = "hermes_affiliate_staging"


class ReportSafetyError(RuntimeError):
    """Raised when the report cannot prove it is connected to staging."""


class ReportExecutionError(RuntimeError):
    """Raised for database/report failures without exposing raw details."""


def _iso_date(value: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format") from exc
    if parsed.isoformat() != value:
        raise argparse.ArgumentTypeError("date must use YYYY-MM-DD format")
    return parsed


def _campaign_id(value: str) -> str:
    if not value.isascii() or not value.isdigit() or len(value) > 32:
        raise argparse.ArgumentTypeError("campaign ID must contain 1–32 digits")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Print read-only Meta performance analytics from hermes_affiliate_staging. "
            "This command does not call Meta."
        )
    )
    parser.add_argument("--start-date", required=True, type=_iso_date, help="inclusive start date (YYYY-MM-DD)")
    parser.add_argument("--end-date", required=True, type=_iso_date, help="inclusive end date (YYYY-MM-DD)")
    parser.add_argument("--group-by", choices=("campaign", "ad"), default="campaign")
    parser.add_argument("--campaign-id", type=_campaign_id, help="optional numeric Meta campaign ID")
    return parser


def parse_arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.start_date > arguments.end_date:
        parser.error("--start-date must be on or before --end-date")
    return arguments


def execute_report(
    arguments: argparse.Namespace,
    *,
    configured_database: str,
    engine: Any,
    session_factory: Callable[..., Any] = Session,
    summarize: Callable[..., dict] = summarize_ad_performance,
) -> dict:
    """Run analytics only after config, engine URL, and live DB all prove staging."""
    if (
        configured_database != STAGING_DATABASE
        or getattr(getattr(engine, "url", None), "database", None) != STAGING_DATABASE
        or getattr(getattr(engine, "dialect", None), "name", None) != "postgresql"
    ):
        raise ReportSafetyError("Report access is restricted to the staging database.")

    connection = None
    transaction = None
    session = None
    try:
        connection = engine.connect()
        transaction = connection.begin()
        connection.exec_driver_sql("SET TRANSACTION READ ONLY")
        active_database = connection.execute(text("SELECT current_database()")).scalar_one()
        if active_database != STAGING_DATABASE:
            raise ReportSafetyError("Active database is not the approved staging database.")

        session = session_factory(bind=connection, join_transaction_mode="create_savepoint")
        return summarize(
            session,
            arguments.start_date,
            arguments.end_date,
            group_by=arguments.group_by,
            meta_campaign_id=arguments.campaign_id,
        )
    except (AnalyticsInputError, ReportSafetyError):
        raise
    except Exception as exc:
        raise ReportExecutionError(
            "Report query failed; check staging database availability and the selected filters."
        ) from exc
    finally:
        cleanup_failed = False
        if session is not None:
            try:
                session.close()
            except Exception:
                cleanup_failed = True
        if transaction is not None:
            try:
                transaction.rollback()
            except Exception:
                cleanup_failed = True
        if connection is not None:
            try:
                connection.close()
            except Exception:
                cleanup_failed = True
        if cleanup_failed:
            raise ReportExecutionError("Database transaction cleanup failed safely.")


def _json_default(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Unsupported JSON value: {type(value).__name__}")


def serialize_report(result: dict) -> str:
    return json.dumps(result, default=_json_default, ensure_ascii=False, indent=2)


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    engine_obj: Any | None = None,
) -> int:
    arguments = parse_arguments(argv)

    try:
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        if engine_obj is None:
            from src.affiliate_automation.db import engine as engine_obj
        result = execute_report(
            arguments,
            configured_database=settings_obj.db_name,
            engine=engine_obj,
        )
    except AnalyticsInputError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except ReportSafetyError as exc:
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
