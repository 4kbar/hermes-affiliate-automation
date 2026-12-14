import json
import os
import runpy
from datetime import date
from pathlib import Path

import pytest

from src.affiliate_automation.agent_tools import cron_jobs
from src.affiliate_automation.pilot import cli as pilot_cli
from src.affiliate_automation.reporting import cli as reporting_cli
from src.affiliate_automation.services import ingest_cli
from src.affiliate_automation.services.ads_control import cli as ads_cli

TODAY = date(2026, 12, 14)


def fake_main(code=0, out="", err="", calls=None):
    def main(argv, **kwargs):
        if calls is not None:
            calls.append((argv, kwargs))
        if out:
            print(out)
        if err:
            import sys
            print(err, file=sys.stderr)
        return code
    return main


@pytest.fixture(autouse=True)
def keep_db_name(monkeypatch):
    monkeypatch.setenv("DB_NAME", "something_else")


def test_weekly_report_forces_staging_and_prints_text(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(reporting_cli, "main", fake_main(out="Hermes — laporan mingguan", calls=calls))
    assert cron_jobs.main(["weekly-report"], today=TODAY) == 0
    assert os.environ["DB_NAME"] == "hermes_affiliate_staging"
    assert calls == [(["report", "--period", "weekly"], {"today": TODAY})]
    assert capsys.readouterr().out == "Hermes — laporan mingguan\n"


def test_alerts_cover_yesterday_and_today_and_stay_silent(monkeypatch, capsys):
    calls = []
    monkeypatch.setattr(reporting_cli, "main", fake_main(calls=calls))
    assert cron_jobs.main(["alerts"], today=TODAY) == 0
    assert calls[0][0] == ["alerts", "--start-date", "2026-12-13", "--end-date", "2026-12-14", "--format", "text"]
    assert capsys.readouterr().out == ""


def test_pilot_stop_signal_is_a_message_not_a_failure(monkeypatch, capsys):
    monkeypatch.setattr(pilot_cli, "main", fake_main(code=pilot_cli.STOP_EXIT_CODE, out="TINDAKAN: STOP"))
    assert cron_jobs.main(["pilot-status"], today=TODAY) == 0
    assert "TINDAKAN: STOP" in capsys.readouterr().out


@pytest.mark.parametrize("message", ["No pilot defined; run 'pilot init'", "The pilot starts on 2026-12-20."])
def test_pilot_status_silent_before_pilot(monkeypatch, capsys, message):
    monkeypatch.setattr(pilot_cli, "main", fake_main(code=2, err=message))
    assert cron_jobs.main(["pilot-status"], today=TODAY) == 0
    assert capsys.readouterr().out == ""


def test_real_failures_exit_non_zero(monkeypatch, capsys):
    monkeypatch.setattr(pilot_cli, "main", fake_main(code=2, err="Pilot file is malformed."))
    assert cron_jobs.main(["pilot-status"], today=TODAY) == 1
    assert "malformed" in capsys.readouterr().err
    monkeypatch.setattr(reporting_cli, "main", fake_main(code=1, err="database unavailable"))
    assert cron_jobs.main(["daily-report"], today=TODAY) == 1


def test_meta_ingest_commits_and_stays_silent_on_success(monkeypatch, capsys):
    ingest_calls, report_calls = [], []
    monkeypatch.setattr(ingest_cli, "main", fake_main(
        out=json.dumps({"result": {"campaigns": 1, "performance_rows": 7}}), calls=ingest_calls))
    monkeypatch.setattr(reporting_cli, "main", fake_main(out="Hermes — 1 alert", calls=report_calls))
    assert cron_jobs.main(["meta-ingest"], today=TODAY) == 0
    assert ingest_calls[0][0] == ["meta", "--commit"]
    assert capsys.readouterr().out == ""
    assert report_calls == []  # alerts come only from the alerts job


def test_meta_ingest_failure_exits_non_zero(monkeypatch, capsys):
    monkeypatch.setattr(ingest_cli, "main", fake_main(
        code=1, err="Meta access token is invalid or expired. Refresh it locally."))
    assert cron_jobs.main(["meta-ingest"], today=TODAY) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and "Ingestion Meta gagal" in captured.err and "token" in captured.err


def test_approval_expiry_reports_only_when_something_expired(monkeypatch, capsys):
    monkeypatch.setattr(ads_cli, "main", fake_main(out=json.dumps({"result": {"expired": [4, 7]}})))
    assert cron_jobs.main(["approval-expiry"], today=TODAY) == 0
    assert "2 approval kedaluwarsa: #4, #7" in capsys.readouterr().out
    monkeypatch.setattr(ads_cli, "main", fake_main(out=json.dumps({"result": {"expired": []}})))
    assert cron_jobs.main(["approval-expiry"], today=TODAY) == 0
    assert capsys.readouterr().out == ""


def test_unknown_job_and_usage(capsys):
    assert cron_jobs.main(["deploy"]) == 1
    assert "tidak dikenal" in capsys.readouterr().err
    assert cron_jobs.main([]) == 2


def test_every_job_has_a_launcher_and_stage():
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    assert set(cron_jobs.STAGES) == set(cron_jobs.JOBS)
    for job in cron_jobs.JOBS:
        text = (scripts / f"hermes_cron_{job.replace('-', '_')}.py").read_text(encoding="utf-8")
        assert f'JOB = "{job}"' in text
        assert 'os.environ["DB_NAME"] = "hermes_affiliate_staging"' in text


def test_launcher_runs_the_job(monkeypatch, capsys):
    monkeypatch.setattr(reporting_cli, "main", fake_main(out="laporan"))
    monkeypatch.chdir(Path.cwd())  # launcher changes cwd; restored by monkeypatch
    script = Path(__file__).resolve().parents[1] / "scripts" / "hermes_cron_daily_report.py"
    if not Path(r"D:\Hermes\hermes-affiliate-automation").exists():
        pytest.skip("launcher points at the default project path")
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(script), run_name="__main__")
    assert exit_info.value.code == 0
    assert "laporan" in capsys.readouterr().out
