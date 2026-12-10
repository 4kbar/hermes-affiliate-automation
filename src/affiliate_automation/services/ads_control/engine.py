"""Approval state machine for ad changes, on approval_requests / approval_audit_logs.

Every transition is a conditional UPDATE (``WHERE status = <expected>``) so two
operators or processes cannot act on the same request twice, and every
transition writes one audit row in the same transaction. Writes are limited to
the staging database (SQLite is allowed for tests).
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, ApprovalAuditLog, ApprovalRequest
from src.affiliate_automation.services.ads_control.executor import (
    AdsWriteDisabled,
    AdsWriter,
    DisabledAdsWriter,
)
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch
from src.affiliate_automation.services.ads_control.policy import (
    INACTIVE_CAMPAIGN_STATUSES,
    RESUME,
    SET_DAILY_BUDGET,
    ControlPolicy,
    PolicyViolation,
    check_proposal,
)
from src.affiliate_automation.services.staging_guard import require_staging_or_sqlite

PENDING, APPROVED, REJECTED, CANCELLED, EXPIRED = "pending", "approved", "rejected", "cancelled", "expired"
EXECUTED, FAILED, BLOCKED = "executed", "failed", "blocked"
OPEN_STATUSES = (PENDING, APPROVED)
ALL_STATUSES = (PENDING, APPROVED, REJECTED, CANCELLED, EXPIRED, EXECUTED, FAILED, BLOCKED)

# Actors that represent software, never a human approver.
SYSTEM_ACTORS = frozenset({"hermes", "system", "agent", "bot", "cron"})
MAX_ACTOR_LENGTH = 100
MAX_REASON_LENGTH = 2000


class ApprovalError(ValueError):
    """Raised for an invalid request, transition or actor. Messages are safe to show."""


def _now(now: datetime | None) -> datetime:
    return now or datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    # SQLite returns naive datetimes; they are stored as UTC.
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _actor(actor: str | None, *, human: bool) -> str:
    actor = (actor or "").strip()
    if not actor:
        raise ApprovalError("An actor name is required.")
    if len(actor) > MAX_ACTOR_LENGTH:
        raise ApprovalError(f"Actor name is limited to {MAX_ACTOR_LENGTH} characters.")
    if human and actor.lower() in SYSTEM_ACTORS:
        raise ApprovalError(f"{actor!r} is a system actor; a human must make this decision.")
    return actor


def _money(value) -> Decimal | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ApprovalError("Budget must be a number.") from exc
    if not amount.is_finite() or amount <= 0:
        raise ApprovalError("Budget must be a positive number.")
    if amount != amount.quantize(Decimal("0.01")):
        raise ApprovalError("Budget allows at most two decimal places.")
    return amount


def _audit(session: Session, request_id: int | None, event: str, actor: str, details: dict | None) -> None:
    session.add(ApprovalAuditLog(
        approval_request_id=request_id, event_type=event, actor=actor, details=details or None,
    ))
    session.flush()


def _campaign(session: Session, meta_campaign_id: str) -> AdCampaign:
    campaign_id = (meta_campaign_id or "").strip()
    if not campaign_id.isdigit():
        raise ApprovalError("Meta campaign ID must be numeric.")
    campaign = session.scalar(select(AdCampaign).where(AdCampaign.meta_campaign_id == campaign_id))
    if campaign is None:
        raise ApprovalError(f"Meta campaign {campaign_id} is not in the database; ingest it first.")
    return campaign


def _latest_budget_change(session: Session, campaign_id: int, exclude_id: int | None) -> Decimal | None:
    query = (
        select(ApprovalRequest.new_budget)
        .where(
            ApprovalRequest.campaign_id == campaign_id,
            ApprovalRequest.action == SET_DAILY_BUDGET,
            ApprovalRequest.status.in_((APPROVED, EXECUTED)),
        )
        .order_by(ApprovalRequest.id.desc())
        .limit(1)
    )
    if exclude_id is not None:
        query = query.where(ApprovalRequest.id != exclude_id)
    return session.scalar(query)


def effective_daily_budget(session: Session, campaign: AdCampaign, exclude_id: int | None = None) -> Decimal | None:
    """Budget the campaign will spend at: latest approved/executed change, else the recorded one."""
    changed = _latest_budget_change(session, campaign.id, exclude_id)
    return changed if changed is not None else campaign.daily_budget


def _will_be_active(session: Session, campaign: AdCampaign, exclude_id: int | None) -> bool:
    if (campaign.status or "").strip().lower() not in INACTIVE_CAMPAIGN_STATUSES:
        return True
    query = select(func.count()).select_from(ApprovalRequest).where(
        ApprovalRequest.campaign_id == campaign.id,
        ApprovalRequest.action == RESUME,
        ApprovalRequest.status == APPROVED,
    )
    if exclude_id is not None:
        query = query.where(ApprovalRequest.id != exclude_id)
    return session.scalar(query) > 0


def _other_campaigns_budget(session: Session, campaign: AdCampaign, exclude_id: int | None) -> Decimal:
    total, unknown = Decimal("0"), []
    for other in session.scalars(select(AdCampaign).where(AdCampaign.id != campaign.id)):
        if not _will_be_active(session, other, exclude_id):
            continue
        budget = effective_daily_budget(session, other, exclude_id)
        if budget is None:
            unknown.append(other.meta_campaign_id)
        else:
            total += budget
    if unknown:
        raise PolicyViolation([
            "Daily budget is unknown for active campaign(s) "
            + ", ".join(sorted(unknown))
            + "; record it with record-budget before the spending limit can be checked."
        ])
    return total


def _validate(session: Session, policy: ControlPolicy, request: ApprovalRequest, campaign: AdCampaign) -> None:
    check_proposal(
        policy,
        action=request.action,
        reason=request.reason,
        campaign_status=campaign.status,
        current_budget=effective_daily_budget(session, campaign, exclude_id=request.id),
        new_budget=request.new_budget,
        other_campaigns_daily_budget=_other_campaigns_budget(session, campaign, request.id),
    )


def serialize_request(request: ApprovalRequest, meta_campaign_id: str | None = None) -> dict:
    return {
        "id": request.id,
        "action": request.action,
        "status": request.status,
        "meta_campaign_id": meta_campaign_id,
        "reason": request.reason,
        "old_budget": request.old_budget,
        "new_budget": request.new_budget,
        "requested_by": request.requested_by,
        "approved_by": request.approved_by,
        "approved_at": _aware(request.approved_at),
        "expires_at": _aware(request.expires_at),
        "created_at": _aware(request.created_at),
        "payload": request.payload,
    }


# -- operations -------------------------------------------------------------


def propose(
    session: Session,
    *,
    action: str,
    meta_campaign_id: str,
    reason: str,
    requested_by: str,
    policy: ControlPolicy,
    new_budget=None,
    now: datetime | None = None,
) -> dict:
    require_staging_or_sqlite(session, ApprovalError)
    requested_by = _actor(requested_by, human=False)
    reason = (reason or "").strip()
    if len(reason) > MAX_REASON_LENGTH:
        raise ApprovalError(f"Reason is limited to {MAX_REASON_LENGTH} characters.")
    campaign = _campaign(session, meta_campaign_id)
    open_count = session.scalar(
        select(func.count()).select_from(ApprovalRequest).where(
            ApprovalRequest.campaign_id == campaign.id, ApprovalRequest.status.in_(OPEN_STATUSES),
        )
    )
    if open_count:
        raise ApprovalError(
            f"Campaign {campaign.meta_campaign_id} already has an open request; resolve it first."
        )
    current = effective_daily_budget(session, campaign)
    request = ApprovalRequest(
        campaign_id=campaign.id,
        action=action,
        reason=reason,
        old_budget=current if action == SET_DAILY_BUDGET else None,
        new_budget=_money(new_budget),
        payload={"meta_campaign_id": campaign.meta_campaign_id, "campaign_status": campaign.status},
        status=PENDING,
        requested_by=requested_by,
        expires_at=_now(now) + policy.approval_ttl,
    )
    _validate(session, policy, request, campaign)  # request.id is None: nothing excluded
    session.add(request)
    session.flush()
    _audit(session, request.id, "proposed", requested_by, {
        "action": action, "new_budget": str(request.new_budget) if request.new_budget else None,
    })
    return serialize_request(request, campaign.meta_campaign_id)


def _load(session: Session, request_id: int) -> tuple[ApprovalRequest, AdCampaign | None]:
    request = session.get(ApprovalRequest, request_id)
    if request is None:
        raise ApprovalError(f"Approval request {request_id} does not exist.")
    campaign = session.get(AdCampaign, request.campaign_id) if request.campaign_id else None
    return request, campaign


def _transition(session: Session, request: ApprovalRequest, expected: str, values: dict) -> None:
    result = session.execute(
        update(ApprovalRequest)
        .where(ApprovalRequest.id == request.id, ApprovalRequest.status == expected)
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise ApprovalError(
            f"Approval request {request.id} is no longer {expected}; another process changed it."
        )
    session.refresh(request)


def _expire_if_due(session: Session, request: ApprovalRequest, now: datetime) -> bool:
    expires_at = _aware(request.expires_at)
    if request.status in OPEN_STATUSES and (expires_at is None or expires_at <= now):
        previous = request.status
        _transition(session, request, previous, {"status": EXPIRED})
        _audit(session, request.id, "expired", "system", {"previous_status": previous})
        return True
    return False


def approve(session: Session, request_id: int, *, actor: str, policy: ControlPolicy,
            note: str | None = None, now: datetime | None = None) -> dict:
    require_staging_or_sqlite(session, ApprovalError)
    actor, now = _actor(actor, human=True), _now(now)
    request, campaign = _load(session, request_id)
    if _expire_if_due(session, request, now):
        return serialize_request(request, campaign.meta_campaign_id if campaign else None)
    if request.status != PENDING:
        raise ApprovalError(f"Only pending requests can be approved (status: {request.status}).")
    if campaign is None:
        raise ApprovalError("Approval request has no campaign.")
    _validate(session, policy, request, campaign)  # limits may have changed since proposal
    _transition(session, request, PENDING, {"status": APPROVED, "approved_by": actor, "approved_at": now})
    _audit(session, request.id, "approved", actor, {"note": note} if note else None)
    return serialize_request(request, campaign.meta_campaign_id)


def _close(session: Session, request_id: int, *, actor: str, note: str | None, status: str,
           event: str, now: datetime | None) -> dict:
    require_staging_or_sqlite(session, ApprovalError)
    actor, now = _actor(actor, human=True), _now(now)
    request, campaign = _load(session, request_id)
    meta_id = campaign.meta_campaign_id if campaign else None
    if _expire_if_due(session, request, now):
        return serialize_request(request, meta_id)
    if request.status not in OPEN_STATUSES:
        raise ApprovalError(f"Request is already closed (status: {request.status}).")
    _transition(session, request, request.status, {"status": status})
    _audit(session, request.id, event, actor, {"note": note} if note else None)
    return serialize_request(request, meta_id)


def reject(session: Session, request_id: int, *, actor: str, note: str | None = None,
           now: datetime | None = None) -> dict:
    return _close(session, request_id, actor=actor, note=note, status=REJECTED, event="rejected", now=now)


def cancel(session: Session, request_id: int, *, actor: str, note: str | None = None,
           now: datetime | None = None) -> dict:
    return _close(session, request_id, actor=actor, note=note, status=CANCELLED, event="cancelled", now=now)


def expire_due(session: Session, *, now: datetime | None = None) -> dict:
    require_staging_or_sqlite(session, ApprovalError)
    now = _now(now)
    expired = []
    for request in list(session.scalars(
        select(ApprovalRequest).where(ApprovalRequest.status.in_(OPEN_STATUSES)).order_by(ApprovalRequest.id)
    )):
        if _expire_if_due(session, request, now):
            expired.append(request.id)
    return {"expired": expired}


def execute(
    session: Session,
    request_id: int,
    *,
    actor: str,
    policy: ControlPolicy,
    kill_switch: KillSwitch,
    meta_write_enabled: bool,
    writer: AdsWriter | None = None,
    now: datetime | None = None,
) -> dict:
    """Run an approved request through every guard, then the writer.

    Any guard failure closes the request as ``blocked`` with the reason in the
    audit trail; the operator must propose again. V1's writer refuses all writes.
    """
    require_staging_or_sqlite(session, ApprovalError)
    actor, now = _actor(actor, human=True), _now(now)
    writer = writer or DisabledAdsWriter()
    request, campaign = _load(session, request_id)
    meta_id = campaign.meta_campaign_id if campaign else None
    if _expire_if_due(session, request, now):
        return serialize_request(request, meta_id)
    if request.status != APPROVED:
        raise ApprovalError(f"Only approved requests can be executed (status: {request.status}).")

    def block(reason: str, violations: list[str] | None = None) -> dict:
        _transition(session, request, APPROVED, {"status": BLOCKED})
        details = {"reason": reason}
        if violations:
            details["violations"] = violations
        _audit(session, request.id, "execution_blocked", actor, details)
        return serialize_request(request, meta_id) | {"blocked_reason": reason}

    switch = kill_switch.status()
    if switch["engaged"]:
        return block(f"Kill switch: {switch['reason']}")
    if campaign is None:
        return block("Approval request has no campaign.")
    try:
        _validate(session, policy, request, campaign)
    except PolicyViolation as exc:
        return block("Policy check failed at execution.", exc.violations)
    if not meta_write_enabled:
        return block("Meta write access is disabled (ENABLE_META_WRITE=false); no ad was changed.")

    payload = {"new_budget": str(request.new_budget)} if request.new_budget is not None else {}
    try:
        outcome = writer.apply(request.action, meta_id, payload)
    except AdsWriteDisabled as exc:
        return block(str(exc))
    except Exception as exc:
        _transition(session, request, APPROVED, {"status": FAILED})
        _audit(session, request.id, "execution_failed", actor, {"error_type": type(exc).__name__})
        return serialize_request(request, meta_id)
    _transition(session, request, APPROVED, {"status": EXECUTED})
    _audit(session, request.id, "executed", actor, {"result": outcome})
    return serialize_request(request, meta_id)


def record_campaign_budget(session: Session, meta_campaign_id: str, daily_budget, *, actor: str) -> dict:
    """Record the daily budget an operator read in Ads Manager (Meta budgets are not ingested yet)."""
    require_staging_or_sqlite(session, ApprovalError)
    actor = _actor(actor, human=True)
    campaign = _campaign(session, meta_campaign_id)
    amount = _money(daily_budget)
    previous = campaign.daily_budget
    campaign.daily_budget = amount
    session.flush()
    _audit(session, None, "campaign_budget_recorded", actor, {
        "meta_campaign_id": campaign.meta_campaign_id,
        "previous": str(previous) if previous is not None else None,
        "daily_budget": str(amount),
    })
    return {"meta_campaign_id": campaign.meta_campaign_id, "previous": previous, "daily_budget": amount}


def record_kill_switch_change(session: Session, *, engaged: bool, actor: str, reason: str) -> None:
    require_staging_or_sqlite(session, ApprovalError)
    _audit(session, None, "kill_switch_engaged" if engaged else "kill_switch_released",
           _actor(actor, human=True), {"reason": reason})


def list_requests(session: Session, *, status: str | None = None, limit: int = 50,
                  now: datetime | None = None) -> dict:
    """Read-only listing; flags open requests that are past their expiry."""
    if status is not None and status not in ALL_STATUSES:
        raise ApprovalError(f"Unknown status {status!r}.")
    if not 1 <= limit <= 500:
        raise ApprovalError("limit must be between 1 and 500.")
    now = _now(now)
    query = (
        select(ApprovalRequest, AdCampaign.meta_campaign_id)
        .outerjoin(AdCampaign, AdCampaign.id == ApprovalRequest.campaign_id)
        .order_by(ApprovalRequest.id.desc())
        .limit(limit)
    )
    if status is not None:
        query = query.where(ApprovalRequest.status == status)
    requests = []
    for request, meta_id in session.execute(query):
        item = serialize_request(request, meta_id)
        expires_at = item["expires_at"]
        item["overdue"] = request.status in OPEN_STATUSES and (expires_at is None or expires_at <= now)
        requests.append(item)
    return {"requests": requests}


def audit_trail(session: Session, request_id: int) -> dict:
    rows = session.scalars(
        select(ApprovalAuditLog)
        .where(ApprovalAuditLog.approval_request_id == request_id)
        .order_by(ApprovalAuditLog.id)
    )
    return {"request_id": request_id, "events": [
        {"event": row.event_type, "actor": row.actor, "details": row.details,
         "created_at": _aware(row.created_at)}
        for row in rows
    ]}
