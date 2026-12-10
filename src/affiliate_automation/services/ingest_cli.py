"""Operator CLI that runs existing ingestion services against staging only.

Dry-run is the default: every write happens inside a transaction that is
rolled back. Data is kept only with an explicit ``--commit``.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any, Callable

import httpx
from sqlalchemy import text
from sqlalchemy.orm import Session

from src.affiliate_automation.meta.client import (
    MetaAuthenticationError,
    MetaConfigurationError,
    MetaPermissionError,
    MetaRateLimitError,
)
from src.affiliate_automation.services.meta_ingestion import (
    MetaIngestionError,
    sync_meta_ad_insights,
    sync_meta_campaign_insights,
)
from src.affiliate_automation.services.product_mapping import (
    ProductMappingError,
    map_campaign_to_product,
)
from src.affiliate_automation.services.shopee_ingestion import (
    ShopeeIngestionError,
    upsert_commission_report,
    upsert_products_from_report,
)
from src.affiliate_automation.shopee.importer import (
    MAX_REPORT_BYTES,
    CommissionReportRow,
    ShopeeReportError,
    parse_commission_report,
)

STAGING_DATABASE = "hermes_affiliate_staging"

# Errors whose messages are written by this project and never contain secrets.
_SAFE_INPUT_ERRORS = (
    MetaIngestionError,
    ShopeeIngestionError,
    ShopeeReportError,
    ProductMappingError,
)

_META_ERROR_MESSAGES: tuple[tuple[type[Exception], str], ...] = (
    (MetaAuthenticationError, "Meta access token is invalid or expired. Refresh it locally."),
    (MetaPermissionError, "Meta token lacks the required read permission."),
    (MetaRateLimitError, "Meta API rate limit reached. Retry later."),
    (MetaConfigurationError, "Meta integration is not configured correctly."),
    (httpx.TimeoutException, "Meta request timed out."),
    (httpx.HTTPError, "Meta API request failed."),
)


class IngestionSafetyError(RuntimeError):
    """Raised when the CLI cannot prove it is connected to staging."""


class IngestionExecutionError(RuntimeError):
    """Raised for failures whose raw details must not be shown."""


def _column_mapping(values: list[str] | None) -> dict[str, str] | None:
    if not values:
        return None
    mapping: dict[str, str] = {}
    for value in values:
        target, separator, header = value.partition("=")
        if not separator or not target.strip() or not header.strip():
            raise ShopeeReportError("--map must use FIELD=HEADER.")
        if target.strip() in mapping:
            raise ShopeeReportError(f"--map sets {target.strip()} more than once.")
        mapping[target.strip()] = header.strip()
    return mapping


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            f"Run Meta/Shopee ingestion against {STAGING_DATABASE} only. "
            "Dry-run (rollback) unless --commit is given. Meta access is read-only."
        )
    )
    subcommands = parser.add_subparsers(dest="source", required=True)

    meta = subcommands.add_parser("meta", help="ingest Meta campaigns and daily insights")
    meta.add_argument("--level", choices=("campaign", "ad"), default="campaign")
    meta.add_argument("--date-preset", default="last_7d", help="Meta insights date preset")

    shopee = subcommands.add_parser("shopee", help="import a Shopee commission report")
    shopee.add_argument("--file", required=True, type=Path, help="CSV or XLSX report")
    shopee.add_argument(
        "--map", action="append", metavar="FIELD=HEADER",
        help="map a canonical field to a report header; repeatable",
    )
    shopee.add_argument(
        "--create-products", action="store_true",
        help="create/rename catalog products from the report's product IDs and names",
    )

    mapping = subcommands.add_parser(
        "map-campaign", help="map a Meta campaign to the affiliate product it promotes",
    )
    mapping.add_argument("--campaign-id", required=True, help="numeric Meta campaign ID")
    target = mapping.add_mutually_exclusive_group(required=True)
    target.add_argument("--shop-product-id", help="Shopee product ID from the catalog")
    target.add_argument("--clear", action="store_true", help="remove the campaign's product")

    for subparser in (meta, shopee, mapping):
        subparser.add_argument(
            "--commit", action="store_true",
            help="persist changes; without it the transaction is rolled back",
        )
    return parser


def load_shopee_rows(path: Path, mapping: list[str] | None) -> list[CommissionReportRow]:
    """Validate the report fully before any database connection is opened."""
    try:
        if path.stat().st_size > MAX_REPORT_BYTES:
            raise ShopeeReportError("Report file exceeds the 20 MiB size limit.")
        content = path.read_bytes()
    except OSError as exc:
        raise ShopeeReportError("Report file could not be read.") from exc
    return parse_commission_report(content, path.name, column_mapping=_column_mapping(mapping))


def execute_ingestion(
    job: Callable[[Session], dict],
    *,
    configured_database: str,
    engine: Any,
    commit: bool,
    session_factory: Callable[..., Any] = Session,
) -> dict:
    """Run ``job`` in one staging transaction; commit only when asked to."""
    if (
        configured_database != STAGING_DATABASE
        or getattr(getattr(engine, "url", None), "database", None) != STAGING_DATABASE
        or getattr(getattr(engine, "dialect", None), "name", None) != "postgresql"
    ):
        raise IngestionSafetyError("Ingestion is restricted to the staging database.")

    session = session_factory(bind=engine)
    try:
        try:
            active_database = session.execute(text("SELECT current_database()")).scalar_one()
        except Exception as exc:
            raise IngestionExecutionError(
                "Could not connect to the staging database; check local configuration."
            ) from exc
        if active_database != STAGING_DATABASE:
            raise IngestionSafetyError("Active database is not the approved staging database.")

        result = job(session)
        if commit:
            session.commit()
        else:
            session.rollback()
        return result
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()


def _job_for(arguments: argparse.Namespace) -> Callable[[Session], dict]:
    if arguments.source == "meta":
        sync = sync_meta_ad_insights if arguments.level == "ad" else sync_meta_campaign_insights
        return lambda session: asyncio.run(sync(session, date_preset=arguments.date_preset))
    if arguments.source == "map-campaign":
        return lambda session: map_campaign_to_product(
            session, arguments.campaign_id, None if arguments.clear else arguments.shop_product_id,
        )
    rows = load_shopee_rows(arguments.file, arguments.map)

    def import_report(session: Session) -> dict:
        result = {}
        if arguments.create_products:
            # Products first, so the commission upsert can link to them.
            result["products"] = upsert_products_from_report(session, rows)
        result["commissions"] = upsert_commission_report(session, rows)
        return result

    return import_report


def _safe_message(error: Exception) -> tuple[str, int]:
    if isinstance(error, (IngestionSafetyError, *_SAFE_INPUT_ERRORS)):
        return str(error), 2
    if isinstance(error, IngestionExecutionError):
        return str(error), 1
    if isinstance(error, ValueError) and not isinstance(error, MetaConfigurationError):
        # MetaClient raises plain ValueError for an unsupported date preset.
        return "Ingestion parameters are invalid; check --date-preset.", 2
    for error_type, message in _META_ERROR_MESSAGES:
        if isinstance(error, error_type):
            return message, 1
    return "Ingestion failed; no changes were committed. Check staging and Meta availability.", 1


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    engine_obj: Any | None = None,
) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        job = _job_for(arguments)
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        if engine_obj is None:
            from src.affiliate_automation.db import engine as engine_obj
        result = execute_ingestion(
            job,
            configured_database=settings_obj.db_name,
            engine=engine_obj,
            commit=arguments.commit,
        )
    except Exception as exc:
        message, code = _safe_message(exc)
        print(message, file=sys.stderr)
        return code

    print(json.dumps(
        {
            "source": arguments.source,
            "mode": "committed" if arguments.commit else "dry_run",
            "result": result,
        },
        indent=2,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
