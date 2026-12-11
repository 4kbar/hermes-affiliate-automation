"""Data access for the local UI: staging-only reads and the overview model.

Reads go through ``analytics.report.execute_report``: staging configuration,
PostgreSQL engine, live ``current_database()`` check and a READ ONLY
transaction, exactly as the reporting CLIs.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import DEFAULT_ADS_SUB_ID_PREFIX
from src.affiliate_automation.analytics.report import execute_report
from src.affiliate_automation.pilot import analysis as pilot_analysis
from src.affiliate_automation.pilot.definition import PilotDefinition, PilotDefinitionError, load
from src.affiliate_automation.reporting.monitoring import SpendCaps, build_monitoring
from src.affiliate_automation.services.ads_control import engine as control
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch
from src.affiliate_automation.services.ads_control.policy import policy_from_settings

OVERVIEW_DAYS = 7
OPEN_REQUEST_LIMIT = 500


class Backend:
    """Settings, staging reader and local control files; injectable for tests."""

    def __init__(
        self,
        settings_obj: Any,
        *,
        engine_obj: Any | None = None,
        reader: Callable[[Callable[[Session], dict]], dict] | None = None,
        today: Callable[[], date] = date.today,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.settings = settings_obj
        self._engine = engine_obj
        self._reader = reader
        self.today = today
        self.clock = clock
        self.policy = policy_from_settings(settings_obj)
        self.caps = SpendCaps(
            max_campaign_daily=Decimal(str(settings_obj.ads_max_campaign_daily_budget)),
            max_account_daily=Decimal(str(settings_obj.ads_max_account_daily_budget)),
        )
        self.ads_sub_id_prefix = getattr(settings_obj, "ads_sub_id_prefix", DEFAULT_ADS_SUB_ID_PREFIX)
        self.kill_switch = KillSwitch(Path(settings_obj.ads_kill_switch_path))
        self.pilot_path = Path(settings_obj.pilot_file_path)

    @property
    def engine(self) -> Any:
        if self._engine is None:
            from src.affiliate_automation.db import engine
            self._engine = engine
        return self._engine

    def read(self, job: Callable[[Session], dict]) -> dict:
        if self._reader is not None:
            return self._reader(job)
        placeholder = SimpleNamespace(start_date=None, end_date=None, group_by=None, campaign_id=None)
        return execute_report(
            placeholder, configured_database=self.settings.db_name, engine=self.engine,
            summarize=lambda session, *_args, **_kwargs: job(session),
        )

    def load_pilot(self) -> tuple[PilotDefinition | None, str | None]:
        """The pilot definition, or None and a message (missing, unreadable, malformed)."""
        try:
            return load(self.pilot_path), None
        except PilotDefinitionError as exc:
            return None, "; ".join(exc.problems)
        except Exception:
            return None, f"Pilot file {self.pilot_path} could not be read."

    def overview(self) -> dict:
        end = self.today() - timedelta(days=1)
        start = end - timedelta(days=OVERVIEW_DAYS - 1)
        pilot, pilot_message = self.load_pilot()
        now = self.clock()

        def job(session: Session) -> dict:
            return build_overview(
                session, start=start, end=end, now=now, pilot=pilot, pilot_message=pilot_message,
                caps=self.caps, policy=self.policy, ads_sub_id_prefix=self.ads_sub_id_prefix,
            )

        result = self.read(job)
        result["kill_switch"] = self.kill_switch.status()
        return result


def build_overview(
    session: Session,
    *,
    start: date,
    end: date,
    now: datetime,
    pilot: PilotDefinition | None,
    pilot_message: str | None,
    caps: SpendCaps,
    policy: Any,
    ads_sub_id_prefix: str = DEFAULT_ADS_SUB_ID_PREFIX,
) -> dict:
    monitoring = build_monitoring(session, start, end, caps=caps, ads_sub_id_prefix=ads_sub_id_prefix)
    pending = control.list_requests(session, status=control.PENDING, limit=OPEN_REQUEST_LIMIT, now=now)
    approved = control.list_requests(session, status=control.APPROVED, limit=OPEN_REQUEST_LIMIT, now=now)
    open_requests = sorted(pending["requests"] + approved["requests"], key=lambda item: item["id"])

    if pilot is None:
        pilot_block = {"defined": False, "message": pilot_message}
    else:
        try:
            status = pilot_analysis.pilot_status(session, pilot, end, caps=policy)
        except AnalyticsInputError:  # the pilot starts after the last full day
            pilot_block = {"defined": True, "started": False, "start_date": pilot.start_date,
                           "meta_campaign_id": pilot.meta_campaign_id}
        else:
            pilot_block = {"defined": True, "started": True, "status": status,
                           "meta_campaign_id": pilot.meta_campaign_id}

    return {
        "period": monitoring["period"],
        "currency": monitoring["currency"],
        "kpis": monitoring["kpis"],
        "alerts": monitoring["alerts"],
        "freshness": monitoring["freshness"],
        "approvals": {
            "pending": len(pending["requests"]),
            "approved": len(approved["requests"]),
            "overdue": sum(1 for item in open_requests if item["overdue"]),
            "open": open_requests,
        },
        "pilot": pilot_block,
    }
