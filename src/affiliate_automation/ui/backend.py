"""Data access for the local UI.

Reads go through ``analytics.report.execute_report``: staging configuration,
PostgreSQL engine, live ``current_database()`` check and a READ ONLY
transaction, exactly as the reporting CLIs. Writes go through
``ingest_cli.execute_ingestion`` (staging only; rolled back unless committed)
and call the same Phase 5 engine functions as the ``ads_control`` CLI. Nothing
here calls Meta.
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
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch, KillSwitchError
from src.affiliate_automation.services.ingest_cli import execute_ingestion
from src.affiliate_automation.ui import campaigns as campaign_views
from src.affiliate_automation.ui import control as control_views
from src.affiliate_automation.services.ads_control.policy import policy_from_settings

OVERVIEW_DAYS = 7
OPEN_REQUEST_LIMIT = 500
APPROVAL_LIST_LIMIT = 100
DECISIONS = ("approve", "reject", "cancel")
MIN_KILL_SWITCH_REASON = 5


class Backend:
    """Settings, staging reader and local control files; injectable for tests."""

    def __init__(
        self,
        settings_obj: Any,
        *,
        engine_obj: Any | None = None,
        reader: Callable[[Callable[[Session], dict]], dict] | None = None,
        writer: Callable[[Callable[[Session], dict], bool], dict] | None = None,
        today: Callable[[], date] = date.today,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ):
        self.settings = settings_obj
        self._engine = engine_obj
        self._reader = reader
        self._writer = writer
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

    def write(self, job: Callable[[Session], dict], commit: bool) -> dict:
        """Run ``job`` in one staging transaction; rolled back unless ``commit``."""
        if self._writer is not None:
            return self._writer(job, commit)
        return execute_ingestion(job, configured_database=self.settings.db_name,
                                 engine=self.engine, commit=commit)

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

    def _pilot_threshold(self) -> dict:
        pilot, _message = self.load_pilot()
        if pilot is None:
            return {"pilot_campaign_id": None, "pilot_stop_roas": None}
        return {"pilot_campaign_id": pilot.meta_campaign_id, "pilot_stop_roas": pilot.stop_roas}

    def campaigns(self, start: date, end: date, attribution: str) -> dict:
        options = self._pilot_threshold()
        return self.read(lambda session: campaign_views.campaign_effectiveness(
            session, start, end, attribution=attribution, ads_sub_id_prefix=self.ads_sub_id_prefix, **options,
        ))

    def campaign_detail(self, meta_campaign_id: str, start: date, end: date, attribution: str) -> dict | None:
        options = self._pilot_threshold()
        return self.read(lambda session: campaign_views.campaign_detail(
            session, meta_campaign_id, start, end, attribution=attribution,
            ads_sub_id_prefix=self.ads_sub_id_prefix, **options,
        ))

    def approvals(self, status: str | None) -> dict:
        now = self.clock()
        return self.read(lambda session: control.list_requests(
            session, status=status, limit=APPROVAL_LIST_LIMIT, now=now,
        ))

    def approval(self, request_id: int) -> dict | None:
        now = self.clock()
        return self.read(lambda session: control_views.approval_detail(session, request_id, now=now))

    def campaign_choices(self) -> list[dict]:
        return self.read(lambda session: {"campaigns": control_views.campaign_choices(session)})["campaigns"]

    def budget(self) -> dict:
        return self.read(control_views.budget_overview)

    def propose(self, *, action: str, meta_campaign_id: str, reason: str, actor: str,
                new_budget: str | None, commit: bool) -> dict:
        # The UI proposes on behalf of a named human, never as a system actor.
        control._actor(actor, human=True)
        now = self.clock()
        return self.write(lambda session: control.propose(
            session, action=action, meta_campaign_id=meta_campaign_id, reason=reason,
            requested_by=actor, policy=self.policy, new_budget=new_budget or None, now=now,
        ), commit)

    def decide(self, request_id: int, decision: str, *, actor: str, note: str | None,
               commit: bool) -> dict:
        if decision not in DECISIONS:
            raise control.ApprovalError(f"Unknown decision {decision!r}.")
        now, note = self.clock(), (note or "").strip() or None
        extra = {"policy": self.policy} if decision == "approve" else {}
        operation = getattr(control, decision)  # engine.approve / reject / cancel
        return self.write(lambda session: operation(session, request_id, actor=actor, note=note, now=now, **extra),
                          commit)

    def record_budget(self, *, meta_campaign_id: str, daily_budget: str, actor: str,
                      commit: bool) -> dict:
        return self.write(lambda session: control.record_campaign_budget(
            session, meta_campaign_id, daily_budget, actor=actor,
        ), commit)

    def engage_kill_switch(self, *, actor: str, reason: str) -> dict:
        """Engage at once (stopping never waits for the database), then audit it."""
        actor = control._actor(actor, human=True)
        reason = (reason or "").strip()
        if len(reason) < MIN_KILL_SWITCH_REASON:
            raise KillSwitchError(f"Give a reason of at least {MIN_KILL_SWITCH_REASON} characters.")
        state = self.kill_switch.set(engaged=True, actor=actor, reason=reason)

        def audit(session: Session) -> dict:
            control.record_kill_switch_change(session, engaged=True, actor=actor, reason=reason)
            return {}

        try:
            self.write(audit, True)
        except Exception:
            return state | {"audit": "not recorded"}
        return state | {"audit": "recorded"}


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

