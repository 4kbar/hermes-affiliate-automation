from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from src.affiliate_automation.models import (
    AdCampaign,
    AffiliateCommission,
    AffiliateProduct,
    Base,
)
from src.affiliate_automation.services import ingest_cli
from src.affiliate_automation.services.product_mapping import (
    ProductMappingError,
    map_campaign_to_product,
)
from src.affiliate_automation.services.shopee_ingestion import (
    ShopeeIngestionError,
    upsert_commission_report,
    upsert_products_from_report,
)
from src.affiliate_automation.shopee.importer import CommissionReportRow


def row(ref, product_id=None, name=None):
    return CommissionReportRow(
        row_number=2, order_ref=ref, commission_status="completed",
        estimated_commission=Decimal("1000.00"), shop_product_id=product_id, product_name=name,
    )


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            db.add(AdCampaign(meta_campaign_id="1001", campaign_name="Campaign", currency="IDR"))
            db.commit()
            yield db
    finally:
        engine.dispose()


def test_products_are_created_then_commissions_link_to_them(session):
    rows = [row("O1", "SHOP-1", "Blender"), row("O2", "SHOP-1"), row("O3", "SHOP-2"), row("O4")]

    assert upsert_products_from_report(session, rows) == 2
    upsert_commission_report(session, rows)
    session.flush()

    products = dict(session.execute(select(AffiliateProduct.shop_product_id, AffiliateProduct.product_name)).all())
    assert products == {"SHOP-1": "Blender", "SHOP-2": "SHOP-2"}  # ID as fallback name
    linked = session.scalar(
        select(func.count()).select_from(AffiliateCommission).where(AffiliateCommission.product_id.is_not(None))
    )
    assert linked == 3


def test_product_upsert_is_idempotent_and_keeps_name_without_new_one(session):
    upsert_products_from_report(session, [row("O1", "SHOP-1", "Blender")])
    upsert_products_from_report(session, [row("O2", "SHOP-1")])
    upsert_products_from_report(session, [row("O3", "SHOP-1", "Blender Pro")])
    session.flush()

    assert session.scalar(select(func.count()).select_from(AffiliateProduct)) == 1
    assert session.scalar(select(AffiliateProduct.product_name)) == "Blender Pro"


def test_campaign_is_mapped_and_cleared(session):
    upsert_products_from_report(session, [row("O1", "SHOP-1", "Blender")])

    first = map_campaign_to_product(session, "1001", "SHOP-1")
    second = map_campaign_to_product(session, "1001", None)

    assert first == {"meta_campaign_id": "1001", "previous_shop_product_id": None, "shop_product_id": "SHOP-1"}
    assert second["previous_shop_product_id"] == "SHOP-1"
    assert session.scalar(select(AdCampaign.product_id)) is None


@pytest.mark.parametrize(
    "campaign_id, product_id, message",
    [
        ("9999", "SHOP-1", "not in the database"),
        ("1001", "SHOP-404", "not in the catalog"),
        ("10a1", "SHOP-1", "numeric"),
    ],
)
def test_mapping_errors_are_actionable(session, campaign_id, product_id, message):
    upsert_products_from_report(session, [row("O1", "SHOP-1")])

    with pytest.raises(ProductMappingError, match=message):
        map_campaign_to_product(session, campaign_id, product_id)


def postgres_session(database):
    class RecordingSession:
        bind = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            url=SimpleNamespace(database=database),
        )
        statements = []

        def get_bind(self):
            return self.bind

        def execute(self, statement):
            self.statements.append(statement)

    return RecordingSession()


def test_writes_refuse_non_staging_postgresql():
    session = postgres_session("hermes_affiliate")

    with pytest.raises(ShopeeIngestionError, match="restricted to hermes_affiliate_staging"):
        upsert_products_from_report(session, [row("O1", "SHOP-1")])
    with pytest.raises(ProductMappingError, match="restricted to hermes_affiliate_staging"):
        map_campaign_to_product(session, "1001", "SHOP-1")
    assert session.statements == []


def test_cli_map_campaign_dry_run_by_default(monkeypatch, capsys):
    captured = {}

    def fake_execute(job, *, configured_database, engine, commit):
        captured["commit"] = commit
        captured["job"] = job
        return {"meta_campaign_id": "1001"}

    monkeypatch.setattr(ingest_cli, "execute_ingestion", fake_execute)
    code = ingest_cli.main(
        ["map-campaign", "--campaign-id", "1001", "--shop-product-id", "SHOP-1"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),
    )

    assert code == 0
    assert captured["commit"] is False
    assert '"mode": "dry_run"' in capsys.readouterr().out


def test_cli_map_campaign_requires_product_or_clear():
    with pytest.raises(SystemExit):
        ingest_cli.build_parser().parse_args(["map-campaign", "--campaign-id", "1001"])


def test_cli_shopee_create_products_runs_before_commissions(tmp_path, monkeypatch, session):
    report = tmp_path / "report.csv"
    report.write_text(
        "Order ID,Commission Status,Commission,Product ID,Product Name\n"
        "ORD-1,completed,10.00,SHOP-9,Kettle\n",
        encoding="utf-8",
    )
    results = {}

    def run_job_on_sqlite(job, *, configured_database, engine, commit):
        results["value"] = job(session)
        return results["value"]

    monkeypatch.setattr(ingest_cli, "execute_ingestion", run_job_on_sqlite)
    code = ingest_cli.main(
        ["shopee", "--file", str(report), "--create-products"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),
    )

    assert code == 0
    assert results["value"] == {"products": 1, "commissions": 1}
    stored = session.scalar(select(AffiliateCommission).where(AffiliateCommission.order_ref == "ORD-1"))
    assert stored.product_id is not None


def test_cli_mapping_error_is_safe_exit_code_2(monkeypatch, capsys):
    def failing(job, **kwargs):
        raise ProductMappingError("Product SHOP-404 is not in the catalog; import first.")

    monkeypatch.setattr(ingest_cli, "execute_ingestion", failing)
    code = ingest_cli.main(
        ["map-campaign", "--campaign-id", "1001", "--clear"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),
    )

    assert code == 2
    assert "not in the catalog" in capsys.readouterr().err
