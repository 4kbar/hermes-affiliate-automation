"""Optional real-PostgreSQL integration test against an isolated test server."""

import asyncio
import os
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    Base,
)
from src.affiliate_automation.services.meta_ingestion import (
    sync_meta_ad_insights,
    sync_meta_campaign_insights,
)
from src.affiliate_automation.services.shopee_ingestion import upsert_commission_report
from src.affiliate_automation.shopee.importer import parse_commission_report


class FakeMetaClient:
    async def get_account(self):
        return {"currency": "IDR"}

    async def list_campaigns(self, limit=25, after=None):
        return {
            "data": [{
                "id": "9001001",
                "name": "Disposable integration campaign",
                "objective": "OUTCOME_TRAFFIC",
                "status": "PAUSED",
            }]
        }

    async def get_campaign_insights(
        self, campaign_id, limit=25, after=None, date_preset="last_7d"
    ):
        return {
            "data": [{
                "campaign_id": campaign_id,
                "date_start": "2026-12-08",
                "date_stop": "2026-12-08",
                "spend": "2500.25",
                "impressions": "1500",
                "clicks": "30",
                "ctr": "2.0",
                "cpc": "83.34",
                "cpm": "1666.83",
            }]
        }

    async def list_ads(self, limit=25, after=None):
        return {"data": [{"id": "9002001", "campaign_id": "9001001"}]}

    async def get_ad_insights(
        self, ad_id, limit=25, after=None, date_preset="last_7d"
    ):
        return {
            "data": [{
                "ad_id": ad_id,
                "campaign_id": "9001001",
                "date_start": "2026-12-08",
                "date_stop": "2026-12-08",
                "spend": "350.75",
                "impressions": "300",
                "clicks": "9",
                "ctr": "3.0",
                "cpc": "38.97",
                "cpm": "1169.17",
            }]
        }


@pytest.fixture
def isolated_postgres_engine():
    database_url = os.getenv("HERMES_TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("Set HERMES_TEST_DATABASE_URL to run isolated PostgreSQL integration tests")

    url = make_url(database_url)
    if (
        url.get_backend_name() != "postgresql"
        or url.host not in {"127.0.0.1", "localhost"}
        or url.port in {None, 5432}
        or url.database != "hermes_affiliate_staging"
    ):
        pytest.fail(
            "Integration test requires a local disposable PostgreSQL cluster on a non-production port, "
            "with database name hermes_affiliate_staging."
        )

    schema = f"hermes_ingest_test_{uuid.uuid4().hex[:12]}"
    admin_engine = create_engine(url)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))

    test_engine = create_engine(
        url,
        connect_args={"options": f"-c search_path={schema}"},
    )
    try:
        Base.metadata.create_all(test_engine)
        yield test_engine
    finally:
        test_engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()


def test_meta_ingestion_postgres_is_idempotent_in_isolated_schema(isolated_postgres_engine):
    client = FakeMetaClient()
    with Session(isolated_postgres_engine) as session:
        first = asyncio.run(sync_meta_campaign_insights(session, client))
        session.commit()
        second = asyncio.run(sync_meta_campaign_insights(session, client))
        session.commit()

        assert first == second == {"campaigns": 1, "performance_rows": 1}
        assert session.scalar(select(func.count()).select_from(AdCampaign)) == 1
        assert session.scalar(select(func.count()).select_from(AdPerformance)) == 1
        record = session.execute(select(AdPerformance)).scalar_one()
        assert record.spend == Decimal("2500.25")
        assert record.meta_ad_id is None


def test_shopee_commission_postgres_upsert_is_idempotent_and_preserves_product_link(
    isolated_postgres_engine,
):
    initial_rows = parse_commission_report(
        b"Order ID,Commission Status,Commission,Product ID\n"
        b"ORD-PG-1,estimated,10.00,SHOP-PG-1\n",
        "report.csv",
    )
    updated_rows = parse_commission_report(
        b"Order ID,Commission Status,Commission,Validated Commission\n"
        b"ORD-PG-1,validated,12.50,11.25\n",
        "report.csv",
    )

    with Session(isolated_postgres_engine) as session:
        product = AffiliateProduct(product_name="Disposable product", shop_product_id="SHOP-PG-1")
        session.add(product)
        session.flush()
        product_id = product.id

        assert upsert_commission_report(session, initial_rows) == 1
        session.commit()
        assert upsert_commission_report(session, updated_rows) == 1
        session.commit()

        assert session.scalar(select(func.count()).select_from(AffiliateCommission)) == 1
        commission = session.scalar(select(AffiliateCommission))
        assert commission is not None
        assert commission.product_id == product_id
        assert commission.estimated_commission == Decimal("12.50")
        assert commission.validated_commission == Decimal("11.25")
        assert commission.commission_status == "validated"


def test_meta_ad_ingestion_postgres_is_idempotent_without_new_tables(
    isolated_postgres_engine,
):
    client = FakeMetaClient()
    with Session(isolated_postgres_engine) as session:
        first = asyncio.run(sync_meta_ad_insights(session, client))
        session.commit()
        second = asyncio.run(sync_meta_ad_insights(session, client))
        session.commit()

        assert first == second == {"campaigns": 1, "ads": 1, "performance_rows": 1}
        assert session.scalar(select(func.count()).select_from(AdCampaign)) == 1
        assert session.scalar(select(func.count()).select_from(AdPerformance)) == 1
        record = session.execute(select(AdPerformance)).scalar_one()
        assert record.meta_ad_id == "9002001"
        assert record.spend == Decimal("350.75")
