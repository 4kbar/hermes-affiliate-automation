"""Persist parsed commission rows with an order-reference idempotency key."""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AffiliateCommission, AffiliateProduct
from src.affiliate_automation.services.staging_guard import require_staging_or_sqlite
from src.affiliate_automation.shopee.importer import CommissionReportRow


class ShopeeIngestionError(ValueError):
    """Raised when a report cannot be safely applied to the current schema."""


def _insert_for(session: Session):
    dialect = require_staging_or_sqlite(session, ShopeeIngestionError)
    return postgres_insert if dialect == "postgresql" else sqlite_insert


def upsert_products_from_report(
    session: Session,
    rows: Sequence[CommissionReportRow],
) -> int:
    """Create or rename catalog products for report rows with a Shopee product ID.

    ``shop_product_id`` is the idempotency key. An existing name is only
    replaced by a non-empty report name. Returns the number of distinct
    products upserted. Does not commit.
    """
    insert = _insert_for(session)
    names: dict[str, str | None] = {}
    for row in rows:
        if row.shop_product_id:
            names[row.shop_product_id] = row.product_name or names.get(row.shop_product_id)
    for shop_product_id, name in names.items():
        statement = insert(AffiliateProduct).values(
            shop_product_id=shop_product_id,
            product_name=(name or shop_product_id)[:255],
        )
        updates = {"updated_at": func.now()}
        if name:
            updates["product_name"] = statement.excluded.product_name
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[AffiliateProduct.shop_product_id],
                set_=updates,
            )
        )
    return len(names)


def upsert_commission_report(
    session: Session,
    rows: Sequence[CommissionReportRow],
) -> int:
    """Insert/update commission rows, leaving transaction control to the caller.

    `order_ref` is the idempotency key. Product rows are linked when a report
    product ID matches `affiliate_products.shop_product_id`. PostgreSQL writes
    are restricted to `hermes_affiliate_staging`; SQLite is allowed for tests.
    This service does not commit; the caller owns commit/rollback boundaries.
    """
    insert = _insert_for(session)
    if not rows:
        return 0

    product_ids = {row.shop_product_id for row in rows if row.shop_product_id}
    product_map: dict[str, int] = {}
    if product_ids:
        product_map = {
            product_id: product_pk
            for product_id, product_pk in session.execute(
                select(AffiliateProduct.shop_product_id, AffiliateProduct.id).where(
                    AffiliateProduct.shop_product_id.in_(product_ids)
                )
            )
            if product_id is not None
        }

    for row in rows:
        matched_product_id = product_map.get(row.shop_product_id or "")
        values = {
            "order_ref": row.order_ref,
            "commission_status": row.commission_status,
            "estimated_commission": row.estimated_commission,
            "validated_commission": row.validated_commission,
            "order_date": row.order_date,
            "currency": row.currency,
            "traffic_channel": row.traffic_channel,
            "sub_ids": row.sub_ids,
        }
        if matched_product_id is not None:
            values["product_id"] = matched_product_id

        statement = insert(AffiliateCommission).values(**values)
        excluded = statement.excluded
        updates = {
            "commission_status": excluded.commission_status,
            "estimated_commission": excluded.estimated_commission,
            "validated_commission": func.coalesce(
                excluded.validated_commission,
                AffiliateCommission.validated_commission,
            ),
            "order_date": func.coalesce(excluded.order_date, AffiliateCommission.order_date),
            "currency": excluded.currency,
            "traffic_channel": func.coalesce(
                excluded.traffic_channel, AffiliateCommission.traffic_channel,
            ),
            "sub_ids": func.coalesce(excluded.sub_ids, AffiliateCommission.sub_ids),
        }
        if matched_product_id is not None:
            updates["product_id"] = excluded.product_id
        session.execute(
            statement.on_conflict_do_update(
                index_elements=[AffiliateCommission.order_ref],
                set_=updates,
            )
        )
    return len(rows)
