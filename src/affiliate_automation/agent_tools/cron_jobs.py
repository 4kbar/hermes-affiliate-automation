"""Hermes cron jobs (no-agent mode): one entry point, plain text out.

Hermes delivers a no-agent job's stdout verbatim, stays silent on empty
stdout and sends a failure notice on a non-zero exit. So every job here:

* forces the staging database (``DB_NAME=hermes_affiliate_staging``) before
  any settings are loaded;
* prints Indonesian plain text, or nothing when there is nothing to say;
* exits 0 for business signals (stop/pause advice, alerts) — those belong in
  the message text — and non-zero only when the job itself failed.

Jobs, grouped by rollout stage (see docs/PILOT_RUNBOOK.md):

  now    weekly-report     weekly KPI report (read-only)
  now    daily-report      daily KPI report (read-only)
  now    alerts            alerts for yesterday and today; silent when none (read-only)
  pilot  pilot-status      pilot day N status and stop advice; silent before the pilot (read-only)
  pilot  meta-ingest       Meta campaigns + insights into staging (WRITES staging); silent on success
  pilot  approval-expiry   expire overdue approval requests (WRITES staging); silent when none

Nothing here can change Meta ads: ingestion uses the read-only Meta client and
ENABLE_META_WRITE stays false.
"""

import io
import json
import os
import sys
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from typing import Callable

STAGING_DATABASE = "hermes_affiliate_staging"
STAGES = {
    "weekly-report": "now", "daily-report": "now", "alerts": "now",
    "pilot-status": "pilot", "meta-ingest": "pilot", "approval-expiry": "pilot",
}
# pilot CLI messages that mean "no pilot running yet": stay silent.
_NO_PILOT_MARKERS = ("No pilot defined", "The pilot starts on")


class JobFailed(RuntimeError):
    """The underlying command failed; message is safe to show."""


def force_staging() -> None:
    os.environ["DB_NAME"] = STAGING_DATABASE


def _call(main: Callable[..., int], argv: list[str], **kwargs) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(argv, **kwargs)
    return code, out.getvalue().strip(), err.getvalue().strip()


def _require_ok(code: int, err: str, what: str, allowed=(0,)) -> None:
    if code not in allowed:
        raise JobFailed(f"{what} gagal (exit {code}): {err or 'tanpa pesan'}")


def _report(period: str, today: date) -> str:
    from src.affiliate_automation.reporting import cli as reporting_cli

    code, out, err = _call(reporting_cli.main, ["report", "--period", period], today=today)
    _require_ok(code, err, f"Laporan {period}")
    return out


def _alerts(today: date) -> str:
    from src.affiliate_automation.reporting import cli as reporting_cli

    argv = ["alerts", "--start-date", str(today - timedelta(days=1)), "--end-date", str(today),
            "--format", "text"]
    code, out, err = _call(reporting_cli.main, argv)
    _require_ok(code, err, "Alert")
    return out


def _pilot_status(today: date) -> str:
    from src.affiliate_automation.pilot import cli as pilot_cli

    code, out, err = _call(pilot_cli.main, ["status", "--format", "text"], today=today)
    if code == 2 and any(marker in err for marker in _NO_PILOT_MARKERS):
        return ""
    _require_ok(code, err, "Status pilot", allowed=(0, pilot_cli.STOP_EXIT_CODE))
    return out


def _meta_ingest(today: date) -> str:
    """Silent on success; a failure exits non-zero so Hermes sends its notice.

    Alerts are left to the ``alerts`` job: repeating them after each of the
    three daily ingestions sent the same message up to four times a day.
    """
    from src.affiliate_automation.services import ingest_cli

    code, _out, err = _call(ingest_cli.main, ["meta", "--commit"])
    _require_ok(code, err, "Ingestion Meta")
    return ""


def _approval_expiry(today: date) -> str:
    from src.affiliate_automation.services.ads_control import cli as ads_cli

    code, out, err = _call(ads_cli.main, ["expire", "--commit"])
    _require_ok(code, err, "Expire approval")
    expired = json.loads(out).get("result", {}).get("expired", [])
    if not expired:
        return ""
    ids = ", ".join(f"#{item}" for item in expired)
    return (f"Hermes — {len(expired)} approval kedaluwarsa: {ids}.\n"
            "Ajukan ulang lewat ads_control propose bila masih diperlukan.")


JOBS: dict[str, Callable[[date], str]] = {
    "weekly-report": lambda today: _report("weekly", today),
    "daily-report": lambda today: _report("daily", today),
    "alerts": _alerts,
    "pilot-status": _pilot_status,
    "meta-ingest": _meta_ingest,
    "approval-expiry": _approval_expiry,
}


def run_job(name: str, *, today: date | None = None) -> str:
    if name not in JOBS:
        raise JobFailed(f"Job tidak dikenal: {name}. Pilihan: {', '.join(JOBS)}.")
    return JOBS[name](today or date.today())


def main(argv: list[str] | None = None, *, today: date | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Pemakaian: cron_jobs <job>. Pilihan: " + ", ".join(JOBS), file=sys.stderr)
        return 2
    force_staging()
    try:
        text = run_job(args[0], today=today)
    except JobFailed as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print(f"Job {args[0]} gagal; cek konfigurasi lokal dan log.", file=sys.stderr)
        return 1
    if text:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
