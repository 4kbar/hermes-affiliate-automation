from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import (
    AnalyticsInputError,
    summarize_ad_performance,
)
from src.affiliate_automation.models import AdCampaign, AdPerformance, Base


@pytest.fixture
def analytics_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            campaign = AdCampaign(
                meta_campaign_id="1001",
                campaign_name="Campaign One",
                status="PAUSED",
                currency="IDR",
            )
            session.add(campaign)
            session.flush()
            session.add_all([
                AdPerformance(
                    campaign_id=campaign.id,
                    meta_ad_id=None,
                    report_date=date(2026, 12, 8),
                    spend=Decimal("10.00"), impressions=100, clicks=5,
                ),
                AdPerformance(
                    campaign_id=campaign.id,
                    meta_ad_id=None,
                    report_date=date(2026, 12, 9),
                    spend=Decimal("20.00"), impressions=200, clicks=10,
                ),
                AdPerformance(
                    campaign_id=campaign.id,
                    meta_ad_id="7001",
                    report_date=date(2026, 12, 8),
                    spend=Decimal("7.00"), impressions=100, clicks=10,
                ),
                AdPerformance(
                    campaign_id=campaign.id,
                    meta_ad_id="7002",
                    report_date=date(2026, 12, 8),
                    spend=Decimal("3.00"), impressions=100, clicks=5,
                ),
            ])
            session.commit()
            yield session
    finally:
        engine.dispose()


def test_campaign_analytics_uses_campaign_rows_and_weighted_ratios(analytics_session):
    result = summarize_ad_performance(
        analytics_session,
        date(2026, 12, 8),
        date(2026, 12, 9),
        group_by="campaign",
    )

    assert result["totals"] == {
        "spend": Decimal("30.00"),
        "impressions": 300,
        "clicks": 15,
        "ctr_percent": Decimal("5.0000"),
        "cpc": Decimal("2.00"),
        "cpm": Decimal("100.00"),
        "records": 2,
        "days_reported": 2,
    }
    assert result["currency"] == "IDR"
    assert len(result["groups"]) == 1
    assert result["groups"][0]["meta_campaign_id"] == "1001"


def test_ad_analytics_excludes_campaign_rows_to_prevent_double_counting(analytics_session):
    result = summarize_ad_performance(
        analytics_session,
        date(2026, 12, 8),
        date(2026, 12, 9),
        group_by="ad",
    )

    assert result["totals"]["spend"] == Decimal("10.00")
    assert result["totals"]["impressions"] == 200
    assert result["totals"]["clicks"] == 15
    assert result["totals"]["ctr_percent"] == Decimal("7.5000")
    assert {row["meta_ad_id"] for row in result["groups"]} == {"7001", "7002"}
    assert all("meta_ad_id" in row for row in result["groups"])


def test_performance_analytics_filters_campaign_and_inclusive_dates(analytics_session):
    result = summarize_ad_performance(
        analytics_session,
        date(2026, 12, 9),
        date(2026, 12, 9),
        meta_campaign_id="1001",
    )

    assert result["totals"]["spend"] == Decimal("20.00")
    assert result["totals"]["records"] == 1


def test_performance_analytics_returns_zero_totals_for_empty_range(analytics_session):
    result = summarize_ad_performance(
        analytics_session,
        date(2026, 12, 1),
        date(2026, 12, 1),
    )

    assert result["groups"] == []
    assert result["totals"]["spend"] == Decimal("0.00")
    assert result["totals"]["impressions"] == 0
    assert result["totals"]["ctr_percent"] is None
    assert result["totals"]["cpc"] is None
    assert result["currency"] is None


def test_performance_analytics_refuses_to_sum_mixed_currencies(analytics_session):
    second_campaign = AdCampaign(
        meta_campaign_id="1002",
        campaign_name="Campaign Two",
        status="PAUSED",
        currency="USD",
    )
    analytics_session.add(second_campaign)
    analytics_session.flush()
    analytics_session.add(
        AdPerformance(
            campaign_id=second_campaign.id,
            meta_ad_id=None,
            report_date=date(2026, 12, 8),
            spend=Decimal("1.00"),
            impressions=10,
            clicks=1,
        )
    )
    analytics_session.commit()

    with pytest.raises(AnalyticsInputError, match="multiple currencies"):
        summarize_ad_performance(
            analytics_session,
            date(2026, 12, 8),
            date(2026, 12, 9),
        )


@pytest.mark.parametrize(
    ("start_date", "end_date", "group_by", "campaign_id"),
    [
        (date(2026, 12, 10), date(2026, 12, 9), "campaign", None),
        (date(2026, 12, 8), date(2026, 12, 9), "account", None),
        (date(2026, 12, 8), date(2026, 12, 9), "campaign", "invalid"),
    ],
)
def test_performance_analytics_rejects_invalid_filters(
    analytics_session, start_date, end_date, group_by, campaign_id
):
    with pytest.raises(AnalyticsInputError):
        summarize_ad_performance(
            analytics_session,
            start_date,
            end_date,
            group_by=group_by,
            meta_campaign_id=campaign_id,
        )
