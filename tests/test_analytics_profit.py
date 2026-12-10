from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import (
    is_cancelled,
    profit_metrics,
    summarize_product_profit,
)
from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    Base,
)

D8, D9, D10 = date(2026, 12, 8), date(2026, 12, 9), date(2026, 12, 10)


def spend(campaign, day, amount, impressions=1000, clicks=50, ad_id=None):
    return AdPerformance(
        campaign_id=campaign.id, meta_ad_id=ad_id, report_date=day,
        spend=Decimal(amount), impressions=impressions, clicks=clicks,
    )


def commission(ref, product, day, estimated, validated=None, status="completed", currency="IDR"):
    return AffiliateCommission(
        order_ref=ref, product_id=product.id if product else None, order_date=day,
        commission_status=status, estimated_commission=Decimal(estimated),
        validated_commission=Decimal(validated) if validated is not None else None,
        currency=currency,
    )


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            solo = AffiliateProduct(product_name="Solo Product", shop_product_id="SHOP-SOLO")
            shared = AffiliateProduct(product_name="Shared Product", shop_product_id="SHOP-SHARED")
            organic = AffiliateProduct(product_name="Organic Product", shop_product_id="SHOP-ORG")
            db.add_all([solo, shared, organic])
            db.flush()

            c_solo = AdCampaign(meta_campaign_id="1001", campaign_name="Solo", product_id=solo.id, currency="IDR")
            c_shared_a = AdCampaign(meta_campaign_id="2001", campaign_name="Shared A", product_id=shared.id, currency="IDR")
            c_shared_b = AdCampaign(meta_campaign_id="2002", campaign_name="Shared B", product_id=shared.id, currency="IDR")
            c_unmapped = AdCampaign(meta_campaign_id="3001", campaign_name="Unmapped", currency="IDR")
            db.add_all([c_solo, c_shared_a, c_shared_b, c_unmapped])
            db.flush()

            db.add_all([
                spend(c_solo, D8, "50000.00"),
                spend(c_solo, D9, "50000.00"),
                # Ad-level rows must never be added on top of campaign rows.
                spend(c_solo, D8, "50000.00", ad_id="7001"),
                spend(c_shared_a, D8, "30000.00"),
                spend(c_shared_b, D9, "20000.00"),
                spend(c_unmapped, D9, "15000.00"),
                spend(c_solo, date(2026, 11, 30), "99999.00"),  # outside period
            ])
            db.add_all([
                commission("O1", solo, D8, "60000.00", validated="55000.00"),
                commission("O2", solo, D9, "90000.00"),
                commission("O3", solo, D9, "40000.00", status="Cancelled"),
                commission("O4", shared, D9, "25000.00"),
                commission("O5", organic, D9, "10000.00"),
                commission("O6", None, D9, "7000.00"),
                commission("O7", solo, None, "5000.00"),
                commission("O8", solo, date(2026, 12, 1), "1234.00"),  # outside period
            ])
            db.commit()
            yield db
    finally:
        engine.dispose()


def by_key(items, key, value):
    return next(item for item in items if item[key] == value)


def test_product_profit_uses_validated_then_estimated_revenue(session):
    result = summarize_product_profit(session, D8, D10)
    solo = by_key(result["products"], "shop_product_id", "SHOP-SOLO")

    assert solo["attribution"] == "single_campaign"
    assert solo["spend"] == Decimal("100000.00")  # campaign rows only
    assert solo["revenue"] == Decimal("145000.00")  # 55000 validated + 90000 estimated
    assert solo["revenue_validated"] == Decimal("55000.00")
    assert solo["revenue_estimated"] == Decimal("90000.00")
    assert solo["orders"] == 2
    assert solo["net_profit"] == Decimal("45000.00")
    assert solo["roas"] == Decimal("1.4500")
    assert solo["break_even_cpc"] == Decimal("1450.00")  # 145000 / 100 clicks
    assert solo["daily"] == [
        {"date": D8, "spend": Decimal("50000.00"), "revenue": Decimal("55000.00")},
        {"date": D9, "spend": Decimal("50000.00"), "revenue": Decimal("90000.00")},
    ]


def test_shared_product_has_no_campaign_level_revenue(session):
    result = summarize_product_profit(session, D8, D10)
    shared = by_key(result["products"], "shop_product_id", "SHOP-SHARED")
    campaign = by_key(result["campaigns"], "meta_campaign_id", "2001")

    assert shared["attribution"] == "shared_product"
    assert shared["meta_campaign_ids"] == ["2001", "2002"]
    assert shared["spend"] == Decimal("50000.00")
    assert shared["roas"] == Decimal("0.5000")
    assert campaign["attribution"] == "shared_product"
    assert campaign["spend"] == Decimal("30000.00")
    assert campaign["revenue"] is None and campaign["roas"] is None


def test_single_campaign_inherits_product_revenue(session):
    campaign = by_key(summarize_product_profit(session, D8, D10)["campaigns"], "meta_campaign_id", "1001")

    assert campaign["attribution"] == "single_campaign"
    assert campaign["shop_product_id"] == "SHOP-SOLO"
    assert campaign["roas"] == Decimal("1.4500")


def test_nothing_is_dropped_silently(session):
    result = summarize_product_profit(session, D8, D10)

    assert result["unmapped_campaigns"] == {"meta_campaign_ids": ["3001"], "spend": Decimal("15000.00")}
    assert result["products_without_campaign"] == {"orders": 1, "revenue": Decimal("10000.00")}
    assert result["unattributed_commissions"] == {"orders": 1, "revenue": Decimal("7000.00")}
    assert result["excluded"] == {"cancelled_orders": 1, "undated_orders_all_time": 1}
    assert by_key(result["campaigns"], "meta_campaign_id", "3001")["attribution"] == "unmapped"
    assert result["notes"]


def test_totals_cover_advertised_products_only(session):
    totals = summarize_product_profit(session, D8, D10)["totals"]

    assert totals["spend"] == Decimal("150000.00")  # solo 100k + shared 50k
    assert totals["revenue"] == Decimal("170000.00")  # solo 145k + shared 25k; organic excluded
    assert totals["net_profit"] == Decimal("20000.00")
    assert totals["roas"] == Decimal("1.1333")


def test_mixed_currency_is_rejected(session):
    session.add(commission("O9", None, D9, "1.00", currency="USD"))
    session.commit()

    with pytest.raises(AnalyticsInputError, match="multiple currencies"):
        summarize_product_profit(session, D8, D10)


def test_empty_period_returns_empty_report(session):
    result = summarize_product_profit(session, date(2025, 1, 1), date(2025, 1, 2))

    assert result["products"] == [] and result["campaigns"] == []
    assert result["totals"]["spend"] == Decimal("0")
    assert result["totals"]["roas"] is None


def test_invalid_period_is_rejected(session):
    with pytest.raises(AnalyticsInputError):
        summarize_product_profit(session, D10, D8)


@pytest.mark.parametrize("status", ["cancelled", "CANCELED", " Dibatalkan ", "batal", "void"])
def test_cancelled_status_variants(status):
    assert is_cancelled(status)


@pytest.mark.parametrize("status", ["completed", "pending", "valid", None, ""])
def test_non_cancelled_statuses(status):
    assert not is_cancelled(status)


def test_metrics_without_spend_or_clicks_use_null_ratios():
    metrics = profit_metrics(spend=Decimal("0"), impressions=0, clicks=0, revenue=Decimal("10"))

    assert metrics["roas"] is None and metrics["break_even_cpc"] is None
    assert metrics["net_profit"] == Decimal("10")


# --- profit report CLI -------------------------------------------------------

from types import SimpleNamespace

from src.affiliate_automation.analytics import profit_report
from src.affiliate_automation.analytics.decisions import DecisionRules

LOOSE_RULES = DecisionRules(min_spend_days=1, min_total_spend=Decimal("0"))


def test_profit_report_adds_product_recommendations(session):
    report = profit_report.build_profit_report(session, D8, D10, rules=LOOSE_RULES)

    solo = by_key(report["products"], "shop_product_id", "SHOP-SOLO")
    shared = by_key(report["products"], "shop_product_id", "SHOP-SHARED")
    organic = by_key(report["products"], "shop_product_id", "SHOP-ORG")
    assert solo["recommendation"]["decision"] == "maintain"  # ROAS 1.45, only 2 spend days
    assert shared["recommendation"]["decision"] == "stop"  # ROAS 0.5
    assert organic["recommendation"] is None
    assert "daily" not in solo
    assert report["decision_rules"]["min_spend_days"] == 1


def test_only_single_campaigns_inherit_recommendation(session):
    report = profit_report.build_profit_report(session, D8, D10, rules=LOOSE_RULES)

    assert by_key(report["campaigns"], "meta_campaign_id", "1001")["recommendation"]["decision"] == "maintain"
    assert by_key(report["campaigns"], "meta_campaign_id", "2001")["recommendation"] is None
    assert by_key(report["campaigns"], "meta_campaign_id", "3001")["recommendation"] is None


def test_default_rules_need_more_data(session):
    report = profit_report.build_profit_report(session, D8, D10, rules=DecisionRules(), include_daily=True)

    solo = by_key(report["products"], "shop_product_id", "SHOP-SOLO")
    assert solo["recommendation"]["decision"] == "insufficient_data"
    assert len(solo["daily"]) == 2


def test_profit_cli_rejects_invalid_rules_before_database(capsys):
    code = profit_report.main(
        ["--start-date", "2026-12-01", "--end-date", "2026-12-09", "--scale-roas-at-least", "0.5"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),
    )

    assert code == 2
    assert "Scale ROAS must be higher" in capsys.readouterr().err


def test_profit_cli_refuses_non_staging_before_connecting(capsys):
    class NoConnectEngine:
        url = SimpleNamespace(database="hermes_affiliate")
        dialect = SimpleNamespace(name="postgresql")

        def connect(self):
            raise AssertionError("must not connect")

    code = profit_report.main(
        ["--start-date", "2026-12-01", "--end-date", "2026-12-09"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate"),
        engine_obj=NoConnectEngine(),
    )

    assert code == 2
    assert "restricted to the staging database" in capsys.readouterr().err


def test_profit_cli_runs_report_through_staging_runner(monkeypatch, capsys):
    captured = {}

    def fake_execute(arguments, *, configured_database, engine, summarize):
        captured["arguments"] = arguments
        return {"totals": {"roas": Decimal("1.2500")}, "products": []}

    monkeypatch.setattr(profit_report, "execute_report", fake_execute)

    code = profit_report.main(
        ["--start-date", "2026-12-01", "--end-date", "2026-12-09"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),
    )

    assert code == 0
    assert '"roas": "1.2500"' in capsys.readouterr().out
    assert captured["arguments"].group_by == "product"
    assert captured["arguments"].campaign_id is None


def test_profit_cli_rejects_reversed_dates():
    with pytest.raises(SystemExit) as exit_info:
        profit_report.parse_arguments(["--start-date", "2026-12-09", "--end-date", "2026-12-01"])
    assert exit_info.value.code == 2
