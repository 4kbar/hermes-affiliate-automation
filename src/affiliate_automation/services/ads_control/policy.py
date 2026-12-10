"""Policy rules every ads-control proposal must pass, at proposal and at execution."""

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

PAUSE = "pause_campaign"
RESUME = "resume_campaign"
SET_DAILY_BUDGET = "set_daily_budget"
SUPPORTED_ACTIONS = (PAUSE, RESUME, SET_DAILY_BUDGET)

# Meta statuses (any case) after which a campaign no longer spends.
INACTIVE_CAMPAIGN_STATUSES = frozenset({"paused", "deleted", "archived"})


class PolicyViolation(ValueError):
    """Raised when a proposal breaks one or more policy rules."""

    def __init__(self, violations: list[str]):
        self.violations = list(violations)
        super().__init__("Policy violation: " + "; ".join(self.violations))


@dataclass(frozen=True)
class ControlPolicy:
    max_campaign_daily_budget: Decimal = Decimal("50000")
    max_account_daily_budget: Decimal = Decimal("50000")
    min_daily_budget: Decimal = Decimal("10000")
    max_budget_increase_pct: Decimal = Decimal("20")
    approval_ttl: timedelta = timedelta(hours=24)
    min_reason_length: int = 10

    def __post_init__(self) -> None:
        if self.min_daily_budget <= 0:
            raise ValueError("min_daily_budget must be positive.")
        if self.max_campaign_daily_budget < self.min_daily_budget:
            raise ValueError("max_campaign_daily_budget must be at least min_daily_budget.")
        if self.max_account_daily_budget < self.max_campaign_daily_budget:
            raise ValueError("max_account_daily_budget must be at least max_campaign_daily_budget.")
        if self.max_budget_increase_pct < 0:
            raise ValueError("max_budget_increase_pct must not be negative.")
        if self.approval_ttl <= timedelta(0) or self.approval_ttl > timedelta(days=7):
            raise ValueError("approval_ttl must be between 0 and 7 days.")
        if self.min_reason_length < 1:
            raise ValueError("min_reason_length must be at least 1.")


def policy_from_settings(settings_obj) -> ControlPolicy:
    return ControlPolicy(
        max_campaign_daily_budget=Decimal(str(settings_obj.ads_max_campaign_daily_budget)),
        max_account_daily_budget=Decimal(str(settings_obj.ads_max_account_daily_budget)),
        min_daily_budget=Decimal(str(settings_obj.ads_min_daily_budget)),
        max_budget_increase_pct=Decimal(str(settings_obj.ads_max_budget_increase_pct)),
        approval_ttl=timedelta(hours=settings_obj.ads_approval_ttl_hours),
    )


def check_proposal(
    policy: ControlPolicy,
    *,
    action: str,
    reason: str,
    campaign_status: str | None,
    current_budget: Decimal | None,
    new_budget: Decimal | None,
    other_campaigns_daily_budget: Decimal,
) -> None:
    """Raise ``PolicyViolation`` listing every broken rule; return None when allowed.

    ``current_budget`` is the campaign's daily budget now; ``other_campaigns_daily_budget``
    is the committed daily budget of every other active campaign (the spending limit base).
    """
    violations: list[str] = []
    if action not in SUPPORTED_ACTIONS:
        raise PolicyViolation([f"Unsupported action {action!r}."])
    if len((reason or "").strip()) < policy.min_reason_length:
        violations.append(f"Reason must have at least {policy.min_reason_length} characters.")

    status = (campaign_status or "").strip().lower()
    if action == PAUSE:
        if status in INACTIVE_CAMPAIGN_STATUSES:
            violations.append(f"Campaign is already {status}.")
        if new_budget is not None:
            violations.append("Pause must not change the budget.")
    elif action == RESUME:
        if status in ("deleted", "archived"):
            violations.append(f"A {status} campaign cannot be resumed.")
        elif status != "paused":
            violations.append("Only a paused campaign can be resumed.")
        if new_budget is not None:
            violations.append("Resume must not change the budget; propose a budget change first.")
        _check_budget_limits(policy, current_budget, other_campaigns_daily_budget, violations)
    else:  # SET_DAILY_BUDGET
        if status in ("deleted", "archived"):
            violations.append(f"A {status} campaign cannot be changed.")
        if new_budget is None:
            violations.append("A new daily budget is required.")
        else:
            if current_budget is None:
                violations.append("Current daily budget is unknown; the increase limit cannot be checked.")
            elif new_budget == current_budget:
                violations.append("New budget equals the current budget.")
            elif new_budget > current_budget:
                ceiling = current_budget * (1 + policy.max_budget_increase_pct / 100)
                if new_budget > ceiling:
                    violations.append(
                        f"Increase exceeds {policy.max_budget_increase_pct}% "
                        f"(maximum {ceiling.quantize(Decimal('0.01'))})."
                    )
            if status in INACTIVE_CAMPAIGN_STATUSES:
                # Budget of a paused campaign only counts once it is resumed.
                _check_single_budget(policy, new_budget, violations)
            else:
                _check_budget_limits(policy, new_budget, other_campaigns_daily_budget, violations)

    if violations:
        raise PolicyViolation(violations)


def _check_single_budget(policy: ControlPolicy, budget: Decimal | None, violations: list[str]) -> None:
    if budget is None:
        violations.append("Campaign daily budget is unknown.")
        return
    if budget < policy.min_daily_budget:
        violations.append(f"Daily budget is below the minimum {policy.min_daily_budget}.")
    if budget > policy.max_campaign_daily_budget:
        violations.append(f"Daily budget exceeds the per-campaign cap {policy.max_campaign_daily_budget}.")


def _check_budget_limits(
    policy: ControlPolicy, budget: Decimal | None, others: Decimal, violations: list[str],
) -> None:
    _check_single_budget(policy, budget, violations)
    if budget is not None and others + budget > policy.max_account_daily_budget:
        violations.append(
            f"Account daily spending would be {others + budget}, above the limit "
            f"{policy.max_account_daily_budget}."
        )
