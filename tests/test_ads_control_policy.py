from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.affiliate_automation.services.ads_control.policy import (
    PAUSE,
    RESUME,
    SET_DAILY_BUDGET,
    ControlPolicy,
    PolicyViolation,
    check_proposal,
    policy_from_settings,
)

POLICY = ControlPolicy()
REASON = "ROAS turun tiga hari berturut-turut"


def check(**overrides):
    values = dict(action=SET_DAILY_BUDGET, reason=REASON, campaign_status="ACTIVE",
                  current_budget=Decimal("40000"), new_budget=Decimal("45000"),
                  other_campaigns_daily_budget=Decimal("0"))
    values.update(overrides)
    check_proposal(POLICY, **values)


def violations(**overrides):
    with pytest.raises(PolicyViolation) as caught:
        check(**overrides)
    return " | ".join(caught.value.violations)


def test_valid_budget_increase_within_limits_passes():
    check()


def test_budget_decrease_is_allowed():
    check(new_budget=Decimal("20000"))


def test_increase_above_twenty_percent_is_rejected():
    assert "Increase exceeds 20%" in violations(new_budget=Decimal("48001"))


def test_increase_of_exactly_twenty_percent_is_allowed():
    check(new_budget=Decimal("48000"))


def test_per_campaign_cap_is_enforced():
    assert "per-campaign cap" in violations(current_budget=Decimal("45000"), new_budget=Decimal("50001"))


def test_budget_at_cap_is_allowed():
    check(current_budget=Decimal("45000"), new_budget=Decimal("50000"))


def test_minimum_budget_is_enforced():
    assert "below the minimum" in violations(new_budget=Decimal("9999"))


def test_account_spending_limit_counts_other_campaigns():
    assert "Account daily spending would be" in violations(other_campaigns_daily_budget=Decimal("5001"))
    check(other_campaigns_daily_budget=Decimal("5000"))


def test_unknown_current_budget_fails_closed():
    assert "Current daily budget is unknown" in violations(current_budget=None)


def test_same_budget_is_rejected():
    assert "equals the current budget" in violations(new_budget=Decimal("40000"))


def test_missing_new_budget_is_rejected():
    assert "new daily budget is required" in violations(new_budget=None)


def test_short_reason_is_rejected():
    assert "Reason must have" in violations(reason="  turun  ")


def test_unsupported_action_is_rejected():
    assert "Unsupported action" in violations(action="create_campaign")


def test_paused_campaign_budget_change_checks_only_its_own_caps():
    check(campaign_status="PAUSED", other_campaigns_daily_budget=Decimal("50000"))
    assert "per-campaign cap" in violations(campaign_status="PAUSED", current_budget=Decimal("50000"),
                                            new_budget=Decimal("55000"))


def test_deleted_campaign_cannot_be_changed():
    assert "cannot be changed" in violations(campaign_status="DELETED")


def test_pause_rules():
    check(action=PAUSE, new_budget=None)
    assert "already paused" in violations(action=PAUSE, new_budget=None, campaign_status="PAUSED")
    assert "must not change the budget" in violations(action=PAUSE)


def test_pause_ignores_budget_limits():
    check(action=PAUSE, new_budget=None, current_budget=None,
          other_campaigns_daily_budget=Decimal("999999"))


def test_resume_rules():
    check(action=RESUME, new_budget=None, campaign_status="paused")
    assert "Only a paused campaign" in violations(action=RESUME, new_budget=None)
    assert "cannot be resumed" in violations(action=RESUME, new_budget=None, campaign_status="ARCHIVED")
    assert "must not change the budget" in violations(action=RESUME, campaign_status="PAUSED")


def test_resume_checks_spending_limit_and_known_budget():
    assert "Account daily spending" in violations(
        action=RESUME, new_budget=None, campaign_status="PAUSED",
        other_campaigns_daily_budget=Decimal("20000"),
    )
    assert "budget is unknown" in violations(
        action=RESUME, new_budget=None, campaign_status="PAUSED", current_budget=None,
    )


def test_all_violations_are_reported_together():
    with pytest.raises(PolicyViolation) as caught:
        check(reason="x", new_budget=Decimal("90000"))
    assert len(caught.value.violations) >= 3


@pytest.mark.parametrize("kwargs", [
    {"min_daily_budget": Decimal("0")},
    {"max_campaign_daily_budget": Decimal("5000")},
    {"max_account_daily_budget": Decimal("40000")},
    {"max_budget_increase_pct": Decimal("-1")},
    {"approval_ttl": timedelta(0)},
    {"approval_ttl": timedelta(days=8)},
    {"min_reason_length": 0},
])
def test_invalid_policy_is_rejected(kwargs):
    with pytest.raises(ValueError):
        ControlPolicy(**kwargs)


def test_policy_from_settings():
    settings = SimpleNamespace(ads_max_campaign_daily_budget=60000, ads_max_account_daily_budget=100000,
                               ads_min_daily_budget=15000, ads_max_budget_increase_pct=10,
                               ads_approval_ttl_hours=12)
    policy = policy_from_settings(settings)
    assert policy.max_campaign_daily_budget == Decimal("60000")
    assert policy.max_account_daily_budget == Decimal("100000")
    assert policy.approval_ttl == timedelta(hours=12)
