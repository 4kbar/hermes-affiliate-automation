from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, ApprovalAuditLog, ApprovalRequest, Base
from src.affiliate_automation.services.ads_control import engine as control
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch
from src.affiliate_automation.services.ads_control.policy import ControlPolicy, PolicyViolation

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
POLICY = ControlPolicy()
REASON = "ROAS stabil di atas 1,5 selama tiga hari"


@pytest.fixture
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([
            AdCampaign(meta_campaign_id="1001", campaign_name="Kettle", status="ACTIVE",
                       daily_budget=Decimal("40000")),
            AdCampaign(meta_campaign_id="1002", campaign_name="Blender", status="PAUSED",
                       daily_budget=Decimal("30000")),
        ])
        db.commit()
        yield db
    engine.dispose()


@pytest.fixture
def released_switch(tmp_path):
    switch = KillSwitch(tmp_path / "kill.json")
    switch.set(engaged=False, actor="akbar", reason="test")
    return switch


def propose_budget(session, new_budget="45000", campaign="1001", now=NOW, **kwargs):
    return control.propose(session, action="set_daily_budget", meta_campaign_id=campaign, reason=REASON,
                           requested_by="hermes", policy=POLICY, new_budget=new_budget, now=now, **kwargs)


def events(session, request_id):
    return [e["event"] for e in control.audit_trail(session, request_id)["events"]]


class RecordingWriter:
    def __init__(self, error=None):
        self.calls, self.error = [], error

    def apply(self, action, meta_campaign_id, payload):
        self.calls.append((action, meta_campaign_id, payload))
        if self.error:
            raise self.error
        return {"ok": True}


def test_propose_creates_pending_request_with_expiry_and_audit(session):
    request = propose_budget(session)
    assert request["status"] == "pending"
    assert request["old_budget"] == Decimal("40000") and request["new_budget"] == Decimal("45000")
    assert request["expires_at"] == NOW + timedelta(hours=24)
    assert request["meta_campaign_id"] == "1001"
    assert events(session, request["id"]) == ["proposed"]


def test_propose_rejects_policy_violation_without_writing(session):
    with pytest.raises(PolicyViolation):
        propose_budget(session, new_budget="60000")
    assert session.scalar(select(ApprovalRequest.id)) is None
    assert session.scalar(select(ApprovalAuditLog.id)) is None


@pytest.mark.parametrize("budget", ["abc", "-5", "0", "NaN", "45000.123"])
def test_propose_rejects_invalid_budget(session, budget):
    with pytest.raises(control.ApprovalError):
        propose_budget(session, new_budget=budget)


def test_propose_requires_known_numeric_campaign(session):
    with pytest.raises(control.ApprovalError, match="numeric"):
        propose_budget(session, campaign="abc")
    with pytest.raises(control.ApprovalError, match="ingest it first"):
        propose_budget(session, campaign="9999")


def test_only_one_open_request_per_campaign(session):
    propose_budget(session)
    with pytest.raises(control.ApprovalError, match="already has an open request"):
        control.propose(session, action="pause_campaign", meta_campaign_id="1001", reason=REASON,
                        requested_by="hermes", policy=POLICY, now=NOW)


def test_approve_requires_human_actor(session):
    request = propose_budget(session)
    for actor in ("hermes", "System", " ", "x" * 101):
        with pytest.raises(control.ApprovalError):
            control.approve(session, request["id"], actor=actor, policy=POLICY, now=NOW)


def test_approve_records_actor_time_and_audit(session):
    request = propose_budget(session)
    approved = control.approve(session, request["id"], actor="akbar", policy=POLICY, note="ok", now=NOW)
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "akbar" and approved["approved_at"] == NOW
    assert events(session, request["id"]) == ["proposed", "approved"]


def test_approve_twice_is_refused(session):
    request = propose_budget(session)
    control.approve(session, request["id"], actor="akbar", policy=POLICY, now=NOW)
    with pytest.raises(control.ApprovalError, match="Only pending"):
        control.approve(session, request["id"], actor="akbar", policy=POLICY, now=NOW)


def test_concurrent_transition_is_detected(session):
    request = propose_budget(session)
    loaded = session.get(ApprovalRequest, request["id"])
    session.execute(update(ApprovalRequest).values(status="rejected"))  # another process won
    with pytest.raises(control.ApprovalError, match="another process"):
        control._transition(session, loaded, "pending", {"status": "approved"})


def test_approve_revalidates_policy(session):
    request = propose_budget(session)
    session.get(AdCampaign, 2).status = "ACTIVE"  # other campaign now spends 30000
    session.flush()
    with pytest.raises(PolicyViolation, match="Account daily spending"):
        control.approve(session, request["id"], actor="akbar", policy=POLICY, now=NOW)
    assert session.get(ApprovalRequest, request["id"]).status == "pending"


def test_expired_request_cannot_be_approved(session):
    request = propose_budget(session)
    later = NOW + timedelta(hours=24)
    result = control.approve(session, request["id"], actor="akbar", policy=POLICY, now=later)
    assert result["status"] == "expired"
    assert events(session, request["id"]) == ["proposed", "expired"]


def test_reject_and_cancel_close_open_requests(session):
    first = propose_budget(session)
    assert control.reject(session, first["id"], actor="akbar", note="tunggu data", now=NOW)["status"] == "rejected"
    with pytest.raises(control.ApprovalError, match="already closed"):
        control.cancel(session, first["id"], actor="akbar", now=NOW)
    second = propose_budget(session)
    control.approve(session, second["id"], actor="akbar", policy=POLICY, now=NOW)
    assert control.cancel(session, second["id"], actor="akbar", now=NOW)["status"] == "cancelled"
    assert events(session, second["id"]) == ["proposed", "approved", "cancelled"]


def test_expire_due_marks_only_overdue_open_requests(session):
    old = propose_budget(session, now=NOW - timedelta(hours=30))
    session.get(AdCampaign, 2).daily_budget = Decimal("10000")  # 40000 + 10000 fits the limit
    session.flush()
    fresh = control.propose(session, action="resume_campaign", meta_campaign_id="1002",
                            reason=REASON, requested_by="hermes", policy=POLICY, now=NOW)
    assert control.expire_due(session, now=NOW) == {"expired": [old["id"]]}
    assert session.get(ApprovalRequest, fresh["id"]).status == "pending"


def test_list_requests_flags_overdue(session):
    propose_budget(session, now=NOW - timedelta(hours=30))
    listed = control.list_requests(session, now=NOW)["requests"]
    assert listed[0]["overdue"] is True and listed[0]["meta_campaign_id"] == "1001"
    assert control.list_requests(session, status="executed", now=NOW) == {"requests": []}
    with pytest.raises(control.ApprovalError):
        control.list_requests(session, status="bogus")
    with pytest.raises(control.ApprovalError):
        control.list_requests(session, limit=0)


def approved_request(session):
    request = propose_budget(session)
    control.approve(session, request["id"], actor="akbar", policy=POLICY, now=NOW)
    return request["id"]


def test_execute_is_blocked_while_meta_write_is_disabled(session, released_switch):
    request_id = approved_request(session)
    writer = RecordingWriter()
    result = control.execute(session, request_id, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=False, writer=writer, now=NOW)
    assert result["status"] == "blocked" and "ENABLE_META_WRITE" in result["blocked_reason"]
    assert writer.calls == []
    assert events(session, request_id)[-1] == "execution_blocked"


def test_execute_with_default_writer_never_writes(session, released_switch):
    request_id = approved_request(session)
    result = control.execute(session, request_id, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=True, now=NOW)
    assert result["status"] == "blocked" and "no ad was changed" in result["blocked_reason"]


def test_execute_is_blocked_by_kill_switch_first(session, tmp_path):
    request_id = approved_request(session)
    writer = RecordingWriter()
    result = control.execute(session, request_id, actor="akbar", policy=POLICY,
                             kill_switch=KillSwitch(tmp_path / "missing.json"),
                             meta_write_enabled=True, writer=writer, now=NOW)
    assert result["status"] == "blocked" and result["blocked_reason"].startswith("Kill switch")
    assert writer.calls == []


def test_execute_revalidates_policy(session, released_switch):
    request_id = approved_request(session)
    session.get(AdCampaign, 2).status = "ACTIVE"
    session.flush()
    writer = RecordingWriter()
    result = control.execute(session, request_id, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=True, writer=writer, now=NOW)
    assert result["status"] == "blocked" and writer.calls == []
    trail = control.audit_trail(session, request_id)["events"]
    assert "Account daily spending" in trail[-1]["details"]["violations"][0]


def test_execute_requires_approval_and_human(session, released_switch):
    request = propose_budget(session)
    with pytest.raises(control.ApprovalError, match="Only approved"):
        control.execute(session, request["id"], actor="akbar", policy=POLICY, kill_switch=released_switch,
                        meta_write_enabled=True, now=NOW)
    with pytest.raises(control.ApprovalError, match="system actor"):
        control.execute(session, request["id"], actor="hermes", policy=POLICY, kill_switch=released_switch,
                        meta_write_enabled=True, now=NOW)


def test_execute_after_expiry_expires(session, released_switch):
    request_id = approved_request(session)
    writer = RecordingWriter()
    result = control.execute(session, request_id, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=True, writer=writer, now=NOW + timedelta(days=2))
    assert result["status"] == "expired" and writer.calls == []


def test_execute_success_and_failure_paths_with_a_permitted_writer(session, released_switch):
    request_id = approved_request(session)
    writer = RecordingWriter()
    result = control.execute(session, request_id, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=True, writer=writer, now=NOW)
    assert result["status"] == "executed"
    assert writer.calls == [("set_daily_budget", "1001", {"new_budget": "45000.00"})]

    # Executed budget (45000) is now current, so the next change must differ from it.
    failing = propose_budget(session, new_budget="50000")["id"]
    control.approve(session, failing, actor="akbar", policy=POLICY, now=NOW)
    result = control.execute(session, failing, actor="akbar", policy=POLICY, kill_switch=released_switch,
                             meta_write_enabled=True, writer=RecordingWriter(RuntimeError("token=secret")),
                             now=NOW)
    assert result["status"] == "failed"
    details = control.audit_trail(session, failing)["events"][-1]["details"]
    assert details == {"error_type": "RuntimeError"}  # raw error text is never stored


def test_approved_budget_counts_toward_account_limit(session):
    request_id = approved_request(session)  # 1001 → 45000 approved
    session.get(AdCampaign, 2).status = "ACTIVE"
    session.get(AdCampaign, 2).daily_budget = Decimal("10000")
    session.flush()
    with pytest.raises(PolicyViolation, match="Account daily spending would be 56000"):
        control.propose(session, action="set_daily_budget", meta_campaign_id="1002", reason=REASON,
                        requested_by="hermes", policy=POLICY, new_budget="11000", now=NOW)
    assert session.get(ApprovalRequest, request_id).status == "approved"


def test_unknown_budget_of_active_campaign_fails_closed(session):
    session.get(AdCampaign, 2).status = "ACTIVE"
    session.get(AdCampaign, 2).daily_budget = None
    session.flush()
    with pytest.raises(PolicyViolation, match="unknown for active campaign"):
        propose_budget(session)


def test_record_campaign_budget_is_audited(session):
    result = control.record_campaign_budget(session, "1001", "35000", actor="akbar")
    assert result["previous"] == Decimal("40000") and result["daily_budget"] == Decimal("35000")
    audit = session.scalars(select(ApprovalAuditLog)).one()
    assert audit.event_type == "campaign_budget_recorded" and audit.approval_request_id is None
    with pytest.raises(control.ApprovalError):
        control.record_campaign_budget(session, "1001", "35000", actor="hermes")


def test_writes_refuse_non_staging_postgres():
    fake_bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"),
                                url=SimpleNamespace(database="hermes_affiliate"))
    fake_session = SimpleNamespace(get_bind=lambda: fake_bind)
    with pytest.raises(control.ApprovalError, match="restricted to hermes_affiliate_staging"):
        control.propose(fake_session, action="pause_campaign", meta_campaign_id="1001", reason=REASON,
                        requested_by="hermes", policy=POLICY)
    with pytest.raises(control.ApprovalError, match="restricted"):
        control.approve(fake_session, 1, actor="akbar", policy=POLICY)
    with pytest.raises(control.ApprovalError, match="restricted"):
        control.execute(fake_session, 1, actor="akbar", policy=POLICY, kill_switch=None,
                        meta_write_enabled=False)
