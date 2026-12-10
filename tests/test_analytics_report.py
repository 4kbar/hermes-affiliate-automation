import json
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from src.affiliate_automation.analytics import report
from src.affiliate_automation.analytics.performance import AnalyticsInputError


class FakeTransaction:
    def __init__(self, events):
        self.events = events

    def rollback(self):
        self.events.append("rollback")


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class FakeConnection:
    def __init__(self, active_database="hermes_affiliate_staging"):
        self.active_database = active_database
        self.events = []
        self.closed = False

    def begin(self):
        self.events.append("begin")
        return FakeTransaction(self.events)

    def exec_driver_sql(self, statement):
        self.events.append(statement)

    def execute(self, statement):
        self.events.append(str(statement))
        return FakeResult(self.active_database)

    def close(self):
        self.events.append("close")
        self.closed = True


class FakeEngine:
    def __init__(self, database="hermes_affiliate_staging", active_database="hermes_affiliate_staging"):
        self.url = SimpleNamespace(database=database)
        self.dialect = SimpleNamespace(name="postgresql")
        self.connection = FakeConnection(active_database)
        self.connect_calls = 0

    def connect(self):
        self.connect_calls += 1
        return self.connection


class FakeSession:
    def __init__(self, bind, join_transaction_mode=None):
        self.bind = bind
        self.join_transaction_mode = join_transaction_mode
        self.closed = False

    def close(self):
        self.closed = True


def args(**overrides):
    values = {
        "start_date": date(2026, 12, 1),
        "end_date": date(2026, 12, 9),
        "group_by": "campaign",
        "campaign_id": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_cli_parser_requires_iso_dates_and_rejects_reversed_range():
    parsed = report.parse_arguments([
        "--start-date", "2026-12-01", "--end-date", "2026-12-09", "--group-by", "ad",
        "--campaign-id", "123456",
    ])
    assert parsed.start_date == date(2026, 12, 1)
    assert parsed.end_date == date(2026, 12, 9)
    assert parsed.group_by == "ad"
    assert parsed.campaign_id == "123456"

    with pytest.raises(SystemExit):
        report.parse_arguments(["--start-date", "2026-12-01", "--end-date", "2026-12-09", "--campaign-id", "x"])
    with pytest.raises(SystemExit):
        report.parse_arguments(["--start-date", "2026-12-10", "--end-date", "2026-12-09"])


def test_invalid_arguments_exit_before_importing_or_connecting_database():
    engine = FakeEngine()
    with pytest.raises(SystemExit):
        report.main(["--start-date", "not-a-date", "--end-date", "2026-12-09"],
                    settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"), engine_obj=engine)
    assert engine.connect_calls == 0


def test_json_serializer_preserves_decimal_as_string_and_dates_as_iso():
    result = {"date": date(2026, 12, 1), "spend": Decimal("12.30"), "undefined": None}
    parsed = json.loads(report.serialize_report(result))
    assert parsed == {"date": "2026-12-01", "spend": "12.30", "undefined": None}


def test_report_sets_read_only_before_database_check_and_analytics_then_cleans_up():
    engine = FakeEngine()
    summarized = []

    def fake_summary(session, start_date, end_date, *, group_by, meta_campaign_id):
        summarized.append((session, start_date, end_date, group_by, meta_campaign_id))
        return {"totals": {"spend": Decimal("0.00")}, "groups": []}

    output = report.execute_report(
        args(group_by="ad", campaign_id="123"),
        configured_database="hermes_affiliate_staging",
        engine=engine,
        session_factory=FakeSession,
        summarize=fake_summary,
    )

    assert output["totals"]["spend"] == Decimal("0.00")
    events = engine.connection.events
    assert events[0] == "begin"
    assert events[1] == "SET TRANSACTION READ ONLY"
    assert "SELECT current_database()" in events[2]
    assert events[-2:] == ["rollback", "close"]
    assert summarized[0][1:] == (date(2026, 12, 1), date(2026, 12, 9), "ad", "123")
    assert summarized[0][0].closed
    assert summarized[0][0].join_transaction_mode == "create_savepoint"


@pytest.mark.parametrize("configured,engine_database", [
    ("hermes_affiliate", "hermes_affiliate"),
    ("hermes_affiliate_staging", "hermes_affiliate"),
])
def test_report_rejects_non_staging_before_connect(configured, engine_database):
    engine = FakeEngine(database=engine_database)
    with pytest.raises(report.ReportSafetyError, match="staging"):
        report.execute_report(
            args(), configured_database=configured, engine=engine,
            session_factory=FakeSession,
        )
    assert engine.connect_calls == 0


def test_report_rejects_active_database_mismatch_and_rolls_back_before_analytics():
    engine = FakeEngine(active_database="hermes_affiliate")
    analytics_called = False

    def fake_summary(*args, **kwargs):
        nonlocal analytics_called
        analytics_called = True

    with pytest.raises(report.ReportSafetyError, match="staging"):
        report.execute_report(
            args(), configured_database="hermes_affiliate_staging", engine=engine,
            session_factory=FakeSession, summarize=fake_summary,
        )
    assert not analytics_called
    assert engine.connection.events[-2:] == ["rollback", "close"]


def test_database_exception_is_mapped_without_leaking_details():
    engine = FakeEngine()
    secret_detail = "postgresql://user:private-password@host/db"

    def fail_summary(*args, **kwargs):
        raise RuntimeError(secret_detail)

    with pytest.raises(report.ReportExecutionError) as error:
        report.execute_report(
            args(), configured_database="hermes_affiliate_staging", engine=engine,
            session_factory=FakeSession, summarize=fail_summary,
        )
    assert secret_detail not in str(error.value)
    assert engine.connection.events[-2:] == ["rollback", "close"]


def test_empty_report_is_success_and_analytics_validation_is_safe():
    engine = FakeEngine()
    empty_report = {"totals": {"spend": Decimal("0.00")}, "groups": []}
    assert report.execute_report(
        args(), configured_database="hermes_affiliate_staging", engine=engine,
        session_factory=FakeSession, summarize=lambda *a, **k: empty_report,
    ) == empty_report

    failing_engine = FakeEngine()
    with pytest.raises(AnalyticsInputError, match="multiple currencies"):
        report.execute_report(
            args(), configured_database="hermes_affiliate_staging", engine=failing_engine,
            session_factory=FakeSession,
            summarize=lambda *a, **k: (_ for _ in ()).throw(AnalyticsInputError("multiple currencies")),
        )
    assert failing_engine.connection.events[-2:] == ["rollback", "close"]


def test_main_prints_machine_readable_json_and_returns_success(monkeypatch, capsys):
    expected = {"totals": {"spend": Decimal("12.30")}, "groups": []}
    monkeypatch.setattr(report, "execute_report", lambda *a, **k: expected)

    code = report.main(
        ["--start-date", "2026-12-01", "--end-date", "2026-12-09"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=FakeEngine(),
    )

    captured = capsys.readouterr()
    assert code == 0
    assert json.loads(captured.out) == {"totals": {"spend": "12.30"}, "groups": []}
    assert captured.err == ""


def test_main_prints_only_safe_error_and_returns_failure(monkeypatch, capsys):
    monkeypatch.setattr(
        report, "execute_report",
        lambda *a, **k: (_ for _ in ()).throw(report.ReportExecutionError("safe database error")),
    )

    code = report.main(
        ["--start-date", "2026-12-01", "--end-date", "2026-12-09"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=FakeEngine(),
    )

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == "safe database error\n"
