import json
from types import SimpleNamespace

import pytest

from src.affiliate_automation.meta.client import MetaAuthenticationError
from src.affiliate_automation.services import ingest_cli
from src.affiliate_automation.services.meta_ingestion import MetaIngestionError


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one(self):
        return self.value


class FakeSession:
    def __init__(self, active_database, events, connect_error=None):
        self.active_database = active_database
        self.events = events
        self.connect_error = connect_error

    def execute(self, statement):
        self.events.append("select current_database")
        if self.connect_error:
            raise self.connect_error
        return FakeResult(self.active_database)

    def commit(self):
        self.events.append("commit")

    def rollback(self):
        self.events.append("rollback")

    def close(self):
        self.events.append("close")


def engine(database="hermes_affiliate_staging", dialect="postgresql"):
    return SimpleNamespace(
        url=SimpleNamespace(database=database),
        dialect=SimpleNamespace(name=dialect),
    )


def run(job, *, commit=False, configured="hermes_affiliate_staging", engine_obj=None,
        active="hermes_affiliate_staging", connect_error=None):
    events = []
    result = ingest_cli.execute_ingestion(
        job,
        configured_database=configured,
        engine=engine_obj or engine(),
        commit=commit,
        session_factory=lambda bind: FakeSession(active, events, connect_error),
    )
    return result, events


def recording_job(session):
    session.events.append("job")
    return {"campaigns": 1, "performance_rows": 3}


def test_dry_run_rolls_back_and_never_commits():
    result, events = run(recording_job)

    assert result == {"campaigns": 1, "performance_rows": 3}
    assert events == ["select current_database", "job", "rollback", "close"]


def test_commit_flag_commits_after_successful_job():
    _, events = run(recording_job, commit=True)

    assert events == ["select current_database", "job", "commit", "close"]


@pytest.mark.parametrize(
    "configured, engine_obj",
    [
        ("hermes_affiliate", engine()),
        ("hermes_affiliate_staging", engine(database="hermes_affiliate")),
        ("hermes_affiliate_staging", engine(dialect="sqlite")),
    ],
)
def test_non_staging_target_is_refused_before_session_is_opened(configured, engine_obj):
    def factory(bind):
        raise AssertionError("session must not be opened")

    with pytest.raises(ingest_cli.IngestionSafetyError):
        ingest_cli.execute_ingestion(
            recording_job, configured_database=configured, engine=engine_obj,
            commit=True, session_factory=factory,
        )


def test_live_database_mismatch_stops_before_job_and_rolls_back():
    def job(session):
        raise AssertionError("job must not run")

    with pytest.raises(ingest_cli.IngestionSafetyError, match="Active database"):
        run(job, commit=True, active="hermes_affiliate")


def test_job_failure_rolls_back_even_with_commit_flag():
    events = []

    def job(session):
        raise MetaIngestionError("Meta returned a duplicate campaign ID")

    with pytest.raises(MetaIngestionError):
        ingest_cli.execute_ingestion(
            job, configured_database="hermes_affiliate_staging", engine=engine(), commit=True,
            session_factory=lambda bind: FakeSession("hermes_affiliate_staging", events),
        )
    assert "commit" not in events
    assert events[-2:] == ["rollback", "close"]


def test_connection_failure_message_hides_raw_details():
    secret_error = RuntimeError("password=hunter2 host=10.0.0.5")

    with pytest.raises(ingest_cli.IngestionExecutionError) as caught:
        run(recording_job, connect_error=secret_error)
    assert "hunter2" not in str(caught.value)


def test_shopee_file_is_validated_before_any_database_access(tmp_path, capsys):
    bad = tmp_path / "report.csv"
    bad.write_text("Order ID,Commission\nORD-1,10\n", encoding="utf-8")

    code = ingest_cli.main(
        ["shopee", "--file", str(bad)],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=SimpleNamespace(),  # any access would fail the staging guard
    )

    assert code == 2
    assert "missing required columns" in capsys.readouterr().err


def test_shopee_missing_file_gives_safe_error(tmp_path, capsys):
    code = ingest_cli.main(["shopee", "--file", str(tmp_path / "nope.csv")])

    assert code == 2
    assert capsys.readouterr().err.strip() == "Report file could not be read."


def test_shopee_column_mapping_is_parsed(tmp_path):
    report = tmp_path / "report.csv"
    report.write_text("No Order,Status,Nilai\nORD-1,estimated,10.00\n", encoding="utf-8")

    rows = ingest_cli.load_shopee_rows(
        report,
        ["order_ref=No Order", "commission_status=Status", "estimated_commission=Nilai"],
    )

    assert [row.order_ref for row in rows] == ["ORD-1"]


@pytest.mark.parametrize("value", ["order_ref", "=Header", "order_ref="])
def test_invalid_column_mapping_is_rejected(tmp_path, value):
    report = tmp_path / "report.csv"
    report.write_text("Order ID,Commission Status,Commission\nORD-1,estimated,1\n", encoding="utf-8")

    with pytest.raises(ingest_cli.ShopeeReportError, match="FIELD=HEADER"):
        ingest_cli.load_shopee_rows(report, [value])


def test_main_prints_json_summary_for_dry_run(monkeypatch, capsys):
    monkeypatch.setattr(
        ingest_cli, "execute_ingestion",
        lambda job, **kwargs: {"campaigns": 0, "performance_rows": 0},
    )

    code = ingest_cli.main(
        ["meta", "--level", "campaign"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=engine(),
    )

    assert code == 0
    output = json.loads(capsys.readouterr().out)
    assert output == {
        "source": "meta", "mode": "dry_run",
        "result": {"campaigns": 0, "performance_rows": 0},
    }


def test_main_maps_meta_auth_error_to_safe_message(monkeypatch, capsys):
    def failing(job, **kwargs):
        raise MetaAuthenticationError("token EAAB-secret rejected")

    monkeypatch.setattr(ingest_cli, "execute_ingestion", failing)

    code = ingest_cli.main(
        ["meta", "--commit"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate_staging"),
        engine_obj=engine(),
    )

    err = capsys.readouterr().err
    assert code == 1
    assert "EAAB" not in err
    assert "invalid or expired" in err


def test_main_refuses_production_settings(capsys):
    code = ingest_cli.main(
        ["meta"],
        settings_obj=SimpleNamespace(db_name="hermes_affiliate"),
        engine_obj=engine(database="hermes_affiliate"),
    )

    assert code == 2
    assert "restricted to the staging database" in capsys.readouterr().err
