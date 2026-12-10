import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, ApprovalAuditLog, ApprovalRequest, Base
from src.affiliate_automation.services.ads_control import cli
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch

REASON = "ROAS stabil di atas 1,5 selama tiga hari"


def make_settings(**overrides):
    values = dict(db_name="hermes_affiliate_staging", enable_meta_write=False,
                  ads_max_campaign_daily_budget=50000, ads_max_account_daily_budget=50000,
                  ads_min_daily_budget=10000, ads_max_budget_increase_pct=20,
                  ads_approval_ttl_hours=24, ads_kill_switch_path="unused")
    values.update(overrides)
    return SimpleNamespace(**values)


class SqliteRuntime(cli.Runtime):
    """Runs CLI jobs on SQLite with real commit/rollback; staging runners are tested elsewhere."""

    def __init__(self, engine, kill_switch, **settings):
        super().__init__(settings_obj=make_settings(**settings), engine_obj=engine, kill_switch=kill_switch)
        self.writes = []
        self.fail_writes = False

    def write(self, job, commit):
        if self.fail_writes:
            raise RuntimeError("database down: password=secret")
        self.writes.append(commit)
        with Session(self.engine) as session:
            result = job(session)
            session.commit() if commit else session.rollback()
            return result

    def read(self, job):
        with Session(self.engine) as session:
            return json.loads(cli.serialize_report(job(session)))


@pytest.fixture
def runtime(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(AdCampaign(meta_campaign_id="1001", campaign_name="Kettle", status="ACTIVE",
                          daily_budget=Decimal("40000")))
        db.commit()
    yield SqliteRuntime(engine, KillSwitch(tmp_path / "kill.json"))
    engine.dispose()


def run(runtime, capsys, *argv):
    code = cli.main(list(argv), runtime=runtime)
    captured = capsys.readouterr()
    return code, (json.loads(captured.out) if captured.out else None), captured.err


def count(runtime, model):
    with Session(runtime.engine) as session:
        return len(session.scalars(select(model)).all())


def test_propose_is_dry_run_by_default(runtime, capsys):
    code, output, _ = run(runtime, capsys, "propose", "--action", "set_daily_budget", "--campaign-id", "1001",
                          "--new-budget", "45000", "--reason", REASON)
    assert code == 0 and output["mode"] == "dry_run" and output["result"]["status"] == "pending"
    assert count(runtime, ApprovalRequest) == 0


def test_full_flow_ends_blocked_and_audited(runtime, capsys):
    run(runtime, capsys, "kill-switch", "release", "--actor", "akbar", "--reason", "pilot", "--commit")
    code, output, _ = run(runtime, capsys, "propose", "--action", "set_daily_budget", "--campaign-id", "1001",
                          "--new-budget", "45000", "--reason", REASON, "--commit")
    assert code == 0 and output["mode"] == "committed"
    request_id = str(output["result"]["id"])
    assert run(runtime, capsys, "approve", "--id", request_id, "--actor", "akbar", "--commit")[0] == 0
    code, output, _ = run(runtime, capsys, "execute", "--id", request_id, "--actor", "akbar", "--commit")
    assert code == 0 and output["result"]["status"] == "blocked"
    assert "ENABLE_META_WRITE" in output["result"]["blocked_reason"]

    code, output, _ = run(runtime, capsys, "show", "--id", request_id)
    assert output["mode"] == "read_only"
    assert [e["event"] for e in output["result"]["events"]] == ["proposed", "approved", "execution_blocked"]
    code, output, _ = run(runtime, capsys, "list", "--status", "blocked")
    assert len(output["result"]["requests"]) == 1


def test_policy_violation_exits_2_with_message(runtime, capsys):
    code, output, err = run(runtime, capsys, "propose", "--action", "set_daily_budget", "--campaign-id", "1001",
                            "--new-budget", "90000", "--reason", REASON, "--commit")
    assert code == 2 and output is None and "per-campaign cap" in err


def test_system_actor_cannot_approve(runtime, capsys):
    run(runtime, capsys, "propose", "--action", "pause_campaign", "--campaign-id", "1001",
        "--reason", REASON, "--commit")
    code, _, err = run(runtime, capsys, "approve", "--id", "1", "--actor", "hermes", "--commit")
    assert code == 2 and "system actor" in err


def test_unexpected_errors_are_masked(runtime, capsys):
    runtime.fail_writes = True
    code, _, err = run(runtime, capsys, "expire", "--commit")
    assert code == 1 and "secret" not in err and "no changes were committed" in err


def test_kill_switch_status_is_engaged_without_file(runtime, capsys):
    code, output, _ = run(runtime, capsys, "kill-switch", "status")
    assert code == 0 and output["mode"] == "read_only" and output["result"]["engaged"] is True


def test_kill_switch_engage_is_immediate_even_if_database_fails(runtime, capsys):
    runtime.kill_switch.set(engaged=False, actor="akbar", reason="pilot")
    runtime.fail_writes = True
    code, output, _ = run(runtime, capsys, "kill-switch", "engage", "--actor", "akbar", "--reason", "darurat")
    assert code == 0 and output["mode"] == "immediate"
    assert output["result"]["audit"].startswith("not recorded")
    assert runtime.kill_switch.is_engaged() is True


def test_kill_switch_engage_is_audited(runtime, capsys):
    run(runtime, capsys, "kill-switch", "engage", "--actor", "akbar", "--reason", "darurat")
    with Session(runtime.engine) as session:
        assert session.scalars(select(ApprovalAuditLog.event_type)).all() == ["kill_switch_engaged"]


def test_kill_switch_release_needs_commit(runtime, capsys):
    code, output, _ = run(runtime, capsys, "kill-switch", "release", "--actor", "akbar", "--reason", "siap")
    assert code == 0 and output["result"]["would_release"] is True
    assert runtime.kill_switch.is_engaged() is True
    assert runtime.writes == []


def test_kill_switch_release_stays_engaged_when_audit_fails(runtime, capsys):
    runtime.fail_writes = True
    code, _, _ = run(runtime, capsys, "kill-switch", "release", "--actor", "akbar", "--reason", "siap", "--commit")
    assert code == 1 and runtime.kill_switch.is_engaged() is True


def test_kill_switch_change_requires_actor_and_reason(runtime, capsys):
    code, _, err = run(runtime, capsys, "kill-switch", "engage", "--actor", "akbar")
    assert code == 2 and "--reason" in err


def test_kill_switch_release_rejects_system_actor(runtime, capsys):
    code, _, err = run(runtime, capsys, "kill-switch", "release", "--actor", "hermes", "--reason", "x",
                       "--commit")
    assert code == 2 and runtime.kill_switch.is_engaged() is True


def test_record_budget_command(runtime, capsys):
    code, output, _ = run(runtime, capsys, "record-budget", "--campaign-id", "1001", "--daily-budget", "30000",
                          "--actor", "akbar", "--commit")
    assert code == 0 and output["result"]["daily_budget"] == "30000"


def test_real_runtime_refuses_non_staging_database(capsys, tmp_path):
    engine = SimpleNamespace(url=SimpleNamespace(database="hermes_affiliate"),
                             dialect=SimpleNamespace(name="postgresql"))
    runtime = cli.Runtime(settings_obj=make_settings(db_name="hermes_affiliate"), engine_obj=engine,
                          kill_switch=KillSwitch(tmp_path / "kill.json"))
    code, _, err = run(runtime, capsys, "expire", "--commit")
    assert code == 2 and "staging" in err
    code, _, err = run(runtime, capsys, "list")
    assert code == 2 and "staging" in err
