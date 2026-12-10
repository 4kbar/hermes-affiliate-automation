from datetime import date, timedelta
from decimal import Decimal

import pytest

from src.affiliate_automation.analytics.decisions import (
    DecisionRules,
    recommend,
)
from src.affiliate_automation.analytics.performance import AnalyticsInputError

START = date(2026, 12, 1)


def series(*pairs, start=START):
    return [
        {"date": start + timedelta(days=index), "spend": Decimal(spend), "revenue": Decimal(revenue)}
        for index, (spend, revenue) in enumerate(pairs)
    ]


def test_too_few_spend_days_is_insufficient_data():
    result = recommend(series(("100000", "500000"), ("100000", "500000")))

    assert result["decision"] == "insufficient_data"
    assert "2 day(s)" in result["reasons"][0]
    assert result["advisory"] is True


def test_low_total_spend_is_insufficient_data():
    result = recommend(series(("10000", "0"), ("10000", "0"), ("10000", "0")))

    assert result["decision"] == "insufficient_data"
    assert "below the minimum" in result["reasons"][0]


def test_roas_below_one_recommends_stop():
    result = recommend(series(("60000", "50000"), ("60000", "50000"), ("60000", "50000")))

    assert result["decision"] == "stop"
    assert result["evidence"]["roas"] == Decimal("0.8333")


def test_roas_exactly_one_is_not_stop():
    result = recommend(series(("60000", "60000"), ("60000", "60000"), ("60000", "60000")))

    assert result["decision"] == "maintain"


def test_three_consecutive_high_roas_days_recommend_scale():
    result = recommend(series(("50000", "75000"), ("50000", "80000"), ("50000", "100000")))

    assert result["decision"] == "scale"
    assert [day["roas"] for day in result["evidence"]["recent_daily_roas"]] == [
        Decimal("1.5000"), Decimal("1.6000"), Decimal("2.0000"),
    ]


def test_one_weak_recent_day_keeps_maintain():
    result = recommend(series(("50000", "100000"), ("50000", "70000"), ("50000", "100000")))

    assert result["decision"] == "maintain"


def test_gap_between_spend_days_blocks_scale():
    daily = series(("50000", "100000"), ("0", "0"), ("50000", "100000"), ("50000", "100000"))

    assert recommend(daily)["decision"] == "maintain"


def test_only_most_recent_days_count_for_scale():
    daily = series(
        ("50000", "10000"), ("50000", "10000"),  # weak start
        ("50000", "150000"), ("50000", "150000"), ("50000", "150000"),
    )

    result = recommend(daily)
    assert result["evidence"]["roas"] >= Decimal("1.0")
    assert result["decision"] == "scale"


def test_custom_rules_are_applied():
    rules = DecisionRules(min_spend_days=1, min_total_spend=Decimal("0"), scale_consecutive_days=1)

    assert recommend(series(("1000", "2000")), rules)["decision"] == "scale"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"min_spend_days": 0},
        {"scale_consecutive_days": 0},
        {"min_total_spend": Decimal("-1")},
        {"scale_roas_at_least": Decimal("1.0"), "stop_roas_below": Decimal("1.0")},
    ],
)
def test_invalid_rules_are_rejected(kwargs):
    with pytest.raises(AnalyticsInputError):
        DecisionRules(**kwargs)


def test_empty_series_is_insufficient_data():
    result = recommend([])

    assert result["decision"] == "insufficient_data"
    assert result["evidence"]["roas"] is None
