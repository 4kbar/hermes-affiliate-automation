"""Read models for the approval and budget pages.

Writes are not here: the UI calls the Phase 5 engine
(``services/ads_control/engine.py``) directly, the same functions as the CLI.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, ApprovalAuditLog, ApprovalRequest
from src.affiliate_automation.reporting.monitoring import ACTIVE_CAMPAIGN_STATUSES
from src.affiliate_automation.services.ads_control import engine as control
from src.affiliate_automation.services.ads_control.policy import INACTIVE_CAMPAIGN_STATUSES

_ZERO = Decimal("0")


def campaign_choices(session: Session) -> list[dict]:
    """Campaigns an operator can act on (deleted/archived ones are left out)."""
    return [
        {"meta_campaign_id": campaign.meta_campaign_id, "campaign_name": campaign.campaign_name,
         "status": campaign.status, "daily_budget": campaign.daily_budget}
        for campaign in session.scalars(select(AdCampaign).order_by(AdCampaign.meta_campaign_id))
        if (campaign.status or "").lower() not in {"deleted", "archived"}
    ]


def approval_detail(session: Session, request_id: int, *, now: datetime) -> dict | None:
    request = session.get(ApprovalRequest, request_id)
    if request is None:
        return None
    campaign = session.get(AdCampaign, request.campaign_id) if request.campaign_id else None
    item = control.serialize_request(request, campaign.meta_campaign_id if campaign else None)
    expires_at = item["expires_at"]
    item["overdue"] = request.status in control.OPEN_STATUSES and (expires_at is None or expires_at <= now)
    item["campaign_name"] = campaign.campaign_name if campaign else None
    return {"request": item, "events": control.audit_trail(session, request_id)["events"]}


def budget_overview(session: Session) -> dict:
    latest: dict[str, dict] = {}
    for event in session.scalars(
        select(ApprovalAuditLog)
        .where(ApprovalAuditLog.event_type == "campaign_budget_recorded")
        .order_by(ApprovalAuditLog.id.desc())
    ):
        meta_id = (event.details or {}).get("meta_campaign_id")
        if meta_id and meta_id not in latest:
            latest[meta_id] = {"actor": event.actor, "created_at": event.created_at}

    open_requests: dict[int, int] = {}
    for campaign_id in session.scalars(
        select(ApprovalRequest.campaign_id).where(ApprovalRequest.status.in_(control.OPEN_STATUSES))
    ):
        open_requests[campaign_id] = open_requests.get(campaign_id, 0) + 1

    rows, active_total = [], _ZERO
    for campaign in session.scalars(select(AdCampaign).order_by(AdCampaign.meta_campaign_id)):
        status = (campaign.status or "").lower()
        if status in {"deleted", "archived"}:
            continue
        active = status in ACTIVE_CAMPAIGN_STATUSES
        if active and campaign.daily_budget is not None:
            active_total += campaign.daily_budget
        rows.append({
            "meta_campaign_id": campaign.meta_campaign_id,
            "campaign_name": campaign.campaign_name,
            "status": campaign.status,
            "active": active,
            "inactive": status in INACTIVE_CAMPAIGN_STATUSES,
            "daily_budget": campaign.daily_budget,
            "last_recorded": latest.get(campaign.meta_campaign_id),
            "open_requests": open_requests.get(campaign.id, 0),
        })
    return {"campaigns": rows, "active_total": active_total}
