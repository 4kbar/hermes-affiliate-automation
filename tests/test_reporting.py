import json
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    Base,
)
from src.affiliate_automation.reporting import cli
from src.affiliate_automation.reporting.html import render_dashboard
from src.affiliate_automation.reporting.monitoring import (
    SpendCaps,
    budget_alerts,
    build_monitoring,
    data_freshness,
    loss_alerts,
    render_alerts_text,
    render_period_report,
    report_window,
    stale_spend_alerts,
)

D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        kettle = AffiliateProduct(product_name="Kettle", shop_product_id="K1")
        mask = AffiliateProduct(product_name="Masker", shop_product_id="M1")
        db.add_all([kettle, mask])
        db.flush()
        campaign = AdCampaign(
            meta_campaign_id="111", campaign_name="Kettle ads", product_id=kettle.id,
            status="ACTIVE", daily_budget=Decimal("40000"), currency="IDR",
        )
        idle = AdCampaign(meta_campaign_id="222", campaign_name="Idle", status="ACTIVE", currency="IDR")
        db.add_all([campaign, idle])
        db.flush()
        for day, amount in ((D1, "30000"), (D2, "45000"), (D3, "60000")):
            db.add(AdPerformance(campaign_id=campaign.id, report_date=day, spend=Decimal(amount),
                                 impressions=1000, clicks=40))
        db.add_all([
            AffiliateCommission(order_ref="A1", product_id=kettle.id, order_date=D1, commission_status="Selesai",
                                estimated_commission=Decimal("20000"), sub_ids="meta_111", traffic_channel="Others"),
            AffiliateCommission(order_ref="V1", product_id=mask.id, order_date=D2, commission_status="Selesai",
                                estimated_commission=Decimal("90000"), traffic_channel="Shopeevideo-Shopee"),
            AffiliateCommission(order_ref="V2", product_id=kettle.id, order_date=D3, commission_status="Tertunda",
                                estimated_commission=Decimal("10000"), traffic_channel="Shopeevideo-Shopee"),
            AffiliateCommission(order_ref="X1", product_id=mask.id, order_date=D3, commission_status="Dibatalkan",
                                estimated_commission=Decimal("50000"), traffic_channel="Shopeevideo-Shopee"),
        ])
        db.commit()
        yield db
    engine.dispose()


# -- pure alert rules ---------------------------------------------------------


def test_loss_alerts_distinguish_stop_and_negative_net():
    products = [
        {"product_name": "A", "attribution": "single_campaign", "net_profit": Decimal("-5000"),
         "roas": Decimal("0.5"), "recommendation": {"decision": "stop"}},
        {"product_name": "B", "attribution": "single_campaign", "net_profit": Decimal("-1"),
         "roas": Decimal("0.9"), "recommendation": {"decision": "insufficient_data"}},
        {"product_name": "C", "attribution": "single_campaign", "net_profit": Decimal("10"),
         "roas": Decimal("2"), "recommendation": {"decision": "scale"}},
        {"product_name": "D", "attribution": "no_campaign", "net_profit": Decimal("-9"),
         "recommendation": None},
    ]

    alerts = loss_alerts(products)

    assert [(a["severity"], a["code"]) for a in alerts] == [
        ("critical", "loss_making"), ("serious", "negative_net"),
    ]
    assert "-Rp 5.000" in alerts[0]["message"]


def test_budget_alerts_cap_budget_and_account():
    caps = SpendCaps(max_campaign_daily=Decimal("50000"), max_account_daily=Decimal("70000"))
    rows = [
        {"date": D1, "meta_campaign_id": "1", "campaign_name": "A", "daily_budget": Decimal("30000"),
         "spend": Decimal("40000")},
        {"date": D1, "meta_campaign_id": "2", "campaign_name": "B", "daily_budget": None,
         "spend": Decimal("50000")},
        {"date": D2, "meta_campaign_id": "1", "campaign_name": "A", "daily_budget": Decimal("30000"),
         "spend": Decimal("50000.01")},
    ]

    codes = [(a["code"], a.get("meta_campaign_id"), a["date"]) for a in budget_alerts(rows, caps)]

    assert ("campaign_over_budget", "1", D1) in codes
    assert ("campaign_over_cap", "1", D2) in codes
    assert ("account_over_cap", None, D1) in codes  # 90.000 > 70.000
    assert not any(code[1] == "2" for code in codes)  # exactly at the cap is allowed
    assert len(codes) == 3


def test_stale_spend_only_for_active_campaigns():
    campaigns = [
        {"meta_campaign_id": "1", "status": "ACTIVE", "last_spend_date": date(2026, 12, 7)},
        {"meta_campaign_id": "2", "status": "active", "last_spend_date": date(2026, 12, 8)},
        {"meta_campaign_id": "3", "status": "PAUSED", "last_spend_date": None},
        {"meta_campaign_id": "4", "status": "ACTIVE", "last_spend_date": None},
    ]
    alerts = stale_spend_alerts(campaigns, date(2026, 12, 9))
    assert [a["meta_campaign_id"] for a in alerts] == ["1", "4"]


# -- monitoring data ----------------------------------------------------------


def test_build_monitoring_kpis_daily_ranking_and_alerts(session):
    data = build_monitoring(session, D1, D3)

    kpis = data["kpis"]
    assert kpis["commission_total"] == Decimal("120000.00")
    assert kpis["commission_ads"] == Decimal("20000.00")
    assert kpis["commission_non_ads"] == Decimal("100000.00")
    assert kpis["spend"] == Decimal("135000.00")
    assert kpis["orders"] == 3
    assert [row["date"] for row in data["daily"]] == [D1, D2, D3]
    assert data["daily"][1] == {
        "date": D2, "spend": Decimal("45000.00"),
        "commission_ads": Decimal("0"), "commission_non_ads": Decimal("90000.00"),
    }
    ranking = data["products"]
    assert [(item["rank"], item["shop_product_id"]) for item in ranking] == [(1, "M1"), (2, "K1")]
    assert ranking[0]["net_profit"] is None  # no campaign: no ads economics
    assert ranking[1]["revenue_ads"] == Decimal("20000.00")
    codes = [alert["code"] for alert in data["alerts"]]
    # Rp135.000 spend is below the Rp150.000 minimum: insufficient data, so the
    # loss shows as negative_net rather than a STOP recommendation.
    assert "negative_net" in codes and "loss_making" not in codes
    assert codes[0] == "account_over_cap"
    assert "campaign_over_cap" in codes and "campaign_over_budget" in codes
    assert "stale_spend" in codes  # the idle active campaign
    assert [alert["severity"] for alert in data["alerts"]] == sorted(
        (alert["severity"] for alert in data["alerts"]),
        key=["critical", "serious", "warning"].index,
    )


def test_build_monitoring_rejects_bad_period(session):
    with pytest.raises(AnalyticsInputError):
        build_monitoring(session, D3, D1)


def test_report_window():
    assert report_window("daily", D3) == (D3, D3, D2, D2)
    assert report_window("weekly", date(2026, 12, 14)) == (
        date(2026, 12, 8), date(2026, 12, 14), date(2026, 12, 1), date(2026, 12, 7),
    )
    with pytest.raises(AnalyticsInputError):
        report_window("monthly", D3)


def test_period_report_shows_changes_top_products_and_alerts(session):
    current = build_monitoring(session, D2, D3)
    previous = build_monitoring(session, D1, D1)
    current["products"][0]["product_name"] = "X" * 80

    text = render_period_report("weekly", current, previous)

    assert text.startswith("Hermes — laporan mingguan 2026-12-02 s/d 2026-12-03")
    assert "Komisi total: Rp 100.000 (+400%)" in text
    assert "Spend iklan: Rp 105.000 (+250%)" in text
    assert "1. " + "X" * 59 + "…" in text
    assert "[CRITICAL]" in text
    assert text.endswith("tidak ada iklan yang diubah.")


# -- HTML ---------------------------------------------------------------------


def test_dashboard_escapes_data_and_is_self_contained(session):
    data = build_monitoring(session, D1, D3)
    data["products"][0]["product_name"] = '<script>alert("x")</script>'
    data["alerts"][0]["message"] = "<img src=x onerror=alert(1)>"

    page = render_dashboard(data, generated_at="2026-12-11 09:00")

    assert page.startswith("<!DOCTYPE html>")
    assert '<script>alert("x")</script>' not in page
    assert "<img src=x" not in page
    assert "&lt;script&gt;" in page
    assert not re.search(r'(src|href)="(https?:)?//', page)  # no external assets
    payload = re.search(r'<script type="application/json">(.*?)</script>', page, re.S).group(1)
    assert len(json.loads(payload)["rows"]) == 3
    for section in ("Alert", "Ranking produk", "Monitoring kampanye", "Sumber komisi",
                    "Tampilkan sebagai tabel"):
        assert section in page


def test_dashboard_handles_empty_period():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        page = render_dashboard(build_monitoring(db, D1, D1), generated_at="now")
    engine.dispose()
    assert "Tidak ada alert" in page
    assert "Belum ada komisi" in page


# -- CLI ----------------------------------------------------------------------


class NoConnectEngine:
    url = SimpleNamespace(database="hermes_affiliate")
    dialect = SimpleNamespace(name="postgresql")

    def connect(self):  # pragma: no cover - must never be called
        raise AssertionError("connected to a non-staging database")


STAGING = SimpleNamespace(
    db_name="hermes_affiliate_staging", ads_sub_id_prefix="meta",
    ads_max_campaign_daily_budget=50000, ads_max_account_daily_budget=50000,
)


def _fake_runner(monkeypatch, session):
    def fake_execute(arguments, *, configured_database, engine, summarize):
        return summarize(session, arguments.start_date, arguments.end_date)
    monkeypatch.setattr(cli, "execute_report", fake_execute)


def test_cli_refuses_non_staging_before_connecting(capsys):
    code = cli.main(
        ["alerts", "--start-date", "2026-12-01", "--end-date", "2026-12-03"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate"), engine_obj=NoConnectEngine(),
    )
    assert code == 2
    assert "restricted to the staging database" in capsys.readouterr().err


def test_cli_rejects_reversed_dates():
    with pytest.raises(SystemExit):
        cli.parse_arguments(["dashboard", "--start-date", "2026-12-03", "--end-date", "2026-12-01"])


def test_cli_report_defaults_to_yesterday(monkeypatch, capsys, session):
    _fake_runner(monkeypatch, session)
    arguments = cli.parse_arguments(["report", "--period", "daily"], today=date(2026, 12, 4))
    assert (arguments.start_date, arguments.end_date, arguments.previous_start) == (D3, D3, D2)

    code = cli.main(["report", "--period", "daily"], settings_obj=STAGING,
                    engine_obj=SimpleNamespace(), today=date(2026, 12, 4))

    assert code == 0
    assert capsys.readouterr().out.startswith("Hermes — laporan harian 2026-12-03")


def test_cli_alerts_fail_on_critical(monkeypatch, capsys, session):
    _fake_runner(monkeypatch, session)
    argv = ["alerts", "--start-date", "2026-12-01", "--end-date", "2026-12-03"]

    assert cli.main(argv, settings_obj=STAGING, engine_obj=SimpleNamespace()) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["alerts"][0]["severity"] == "critical"
    assert cli.main(argv + ["--fail-on-critical"], settings_obj=STAGING, engine_obj=SimpleNamespace()) == 3


def test_cli_dashboard_writes_file(monkeypatch, capsys, session, tmp_path):
    _fake_runner(monkeypatch, session)
    out = tmp_path / "nested" / "dash.html"

    code = cli.main(
        ["dashboard", "--start-date", "2026-12-01", "--end-date", "2026-12-03", "--out", str(out)],
        settings_obj=STAGING, engine_obj=SimpleNamespace(),
    )

    assert code == 0
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert str(out) in capsys.readouterr().out


def test_freshness_reports_latest_data_and_flags_stale_commissions(session):
    fresh = data_freshness(session, D3)
    assert fresh == {"last_commission_date": D3, "last_spend_date": D3, "commissions_stale": False}
    assert data_freshness(session, date(2026, 12, 5))["commissions_stale"] is False  # 2 days tolerated
    assert data_freshness(session, date(2026, 12, 6))["commissions_stale"] is True

    text = render_period_report("daily", build_monitoring(session, D3, D3), build_monitoring(session, D2, D2))
    assert "Data terakhir: komisi s/d 2026-12-03 · spend Meta s/d 2026-12-03" in text
    assert "Komisi belum mutakhir" not in text
    late = build_monitoring(session, date(2026, 12, 9), date(2026, 12, 9))
    assert "Komisi belum mutakhir" in render_period_report("daily", late, late)
    assert "Data terakhir" in render_dashboard(late, generated_at="now")


def test_freshness_on_empty_database():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        result = data_freshness(db, D1)
    engine.dispose()
    assert result == {"last_commission_date": None, "last_spend_date": None, "commissions_stale": True}


def test_alerts_text_is_empty_without_alerts():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        assert render_alerts_text(build_monitoring(db, D1, D1)) == ""
    engine.dispose()


def test_cli_alerts_text_format(monkeypatch, capsys, session):
    _fake_runner(monkeypatch, session)
    argv = ["alerts", "--start-date", "2026-12-01", "--end-date", "2026-12-03", "--format", "text"]

    assert cli.main(argv + ["--fail-on-critical"], settings_obj=STAGING, engine_obj=SimpleNamespace()) == 3
    out = capsys.readouterr().out
    assert out.startswith("Hermes — ") and "alert (2026-12-01 s/d 2026-12-03)" in out
    assert "[CRITICAL]" in out and "Data terakhir" in out


def test_cli_alerts_text_prints_nothing_when_quiet(monkeypatch, capsys):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        _fake_runner(monkeypatch, db)
        code = cli.main(["alerts", "--start-date", "2026-12-01", "--end-date", "2026-12-01", "--format", "text"],
                        settings_obj=STAGING, engine_obj=SimpleNamespace())
    engine.dispose()
    assert code == 0
    assert capsys.readouterr().out == ""
