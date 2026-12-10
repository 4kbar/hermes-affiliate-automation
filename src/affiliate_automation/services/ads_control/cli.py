"""Operator CLI for the approval & ads control engine (staging only).

Database writes are dry-run (rolled back) unless ``--commit`` is given.
``kill-switch engage`` is the one exception: stopping is always immediate.
No command changes Meta ads: the V1 executor refuses every write.

    python -m src.affiliate_automation.services.ads_control.cli --help
"""

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from sqlalchemy.orm import Session

from src.affiliate_automation.analytics.report import (
    ReportExecutionError,
    ReportSafetyError,
    execute_report,
    serialize_report,
)
from src.affiliate_automation.services.ads_control import engine as control
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitch, KillSwitchError
from src.affiliate_automation.services.ads_control.policy import (
    SUPPORTED_ACTIONS,
    PolicyViolation,
    policy_from_settings,
)
from src.affiliate_automation.services.ingest_cli import (
    IngestionExecutionError,
    IngestionSafetyError,
    execute_ingestion,
)

_SAFE_ERRORS = (control.ApprovalError, PolicyViolation, KillSwitchError, IngestionSafetyError,
                ReportSafetyError)


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=(
        "Approval & ads control for hermes_affiliate_staging. Writes are rolled back unless "
        "--commit is given. Meta ads are never changed in this release."
    ))
    commands = parser.add_subparsers(dest="command", required=True)

    propose = commands.add_parser("propose", help="propose an ad change for human approval")
    propose.add_argument("--action", required=True, choices=SUPPORTED_ACTIONS)
    propose.add_argument("--campaign-id", required=True, help="numeric Meta campaign ID")
    propose.add_argument("--reason", required=True)
    propose.add_argument("--new-budget", help="new daily budget (set_daily_budget only)")
    propose.add_argument("--requested-by", default="operator")

    listing = commands.add_parser("list", help="list approval requests (read-only)")
    listing.add_argument("--status", choices=control.ALL_STATUSES)
    listing.add_argument("--limit", type=_positive_int, default=50)

    show = commands.add_parser("show", help="show one request's audit trail (read-only)")
    show.add_argument("--id", type=_positive_int, required=True)

    for name, help_text in (("approve", "approve a pending request"),
                            ("reject", "reject an open request"),
                            ("cancel", "cancel an open request"),
                            ("execute", "execute an approved request (blocked in this release)")):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("--id", type=_positive_int, required=True)
        sub.add_argument("--actor", required=True, help="human operator name")
        if name != "execute":
            sub.add_argument("--note")

    commands.add_parser("expire", help="expire open requests past their deadline")

    budget = commands.add_parser("record-budget", help="record a campaign's current daily budget")
    budget.add_argument("--campaign-id", required=True)
    budget.add_argument("--daily-budget", required=True)
    budget.add_argument("--actor", required=True)

    switch = commands.add_parser("kill-switch", help="show, engage or release the kill switch")
    switch.add_argument("operation", choices=("status", "engage", "release"))
    switch.add_argument("--actor")
    switch.add_argument("--reason")

    for sub in commands.choices.values():
        if sub.prog.split()[-1] not in ("list", "show"):
            sub.add_argument("--commit", action="store_true",
                             help="persist changes; without it the transaction is rolled back")
    return parser


class Runtime:
    """Injectable settings, engine and kill switch so tests never touch real resources."""

    def __init__(self, settings_obj: Any | None = None, engine_obj: Any | None = None,
                 kill_switch: KillSwitch | None = None):
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        self.settings = settings_obj
        self._engine = engine_obj
        self.kill_switch = kill_switch or KillSwitch(Path(settings_obj.ads_kill_switch_path))
        self.policy = policy_from_settings(settings_obj)

    @property
    def engine(self) -> Any:
        if self._engine is None:
            from src.affiliate_automation.db import engine
            self._engine = engine
        return self._engine

    def write(self, job: Callable[[Session], dict], commit: bool) -> dict:
        return execute_ingestion(job, configured_database=self.settings.db_name,
                                 engine=self.engine, commit=commit)

    def read(self, job: Callable[[Session], dict]) -> dict:
        placeholder = SimpleNamespace(start_date=None, end_date=None, group_by=None, campaign_id=None)
        result = execute_report(placeholder, configured_database=self.settings.db_name,
                                engine=self.engine,
                                summarize=lambda session, *_a, **_k: job(session))
        return json.loads(serialize_report(result))


def run(arguments: argparse.Namespace, runtime: Runtime) -> dict:
    command, commit = arguments.command, getattr(arguments, "commit", False)
    policy = runtime.policy

    if command == "list":
        return runtime.read(lambda s: control.list_requests(s, status=arguments.status, limit=arguments.limit))
    if command == "show":
        return runtime.read(lambda s: control.audit_trail(s, arguments.id))
    if command == "kill-switch":
        return _kill_switch(arguments, runtime)

    jobs: dict[str, Callable[[Session], dict]] = {
        "propose": lambda s: control.propose(
            s, action=arguments.action, meta_campaign_id=arguments.campaign_id,
            reason=arguments.reason, requested_by=arguments.requested_by,
            policy=policy, new_budget=arguments.new_budget,
        ),
        "approve": lambda s: control.approve(s, arguments.id, actor=arguments.actor, policy=policy,
                                             note=arguments.note),
        "reject": lambda s: control.reject(s, arguments.id, actor=arguments.actor, note=arguments.note),
        "cancel": lambda s: control.cancel(s, arguments.id, actor=arguments.actor, note=arguments.note),
        "expire": lambda s: control.expire_due(s),
        "execute": lambda s: control.execute(
            s, arguments.id, actor=arguments.actor, policy=policy, kill_switch=runtime.kill_switch,
            meta_write_enabled=bool(runtime.settings.enable_meta_write),
        ),
        "record-budget": lambda s: control.record_campaign_budget(
            s, arguments.campaign_id, arguments.daily_budget, actor=arguments.actor,
        ),
    }
    return runtime.write(jobs[command], commit)


def _kill_switch(arguments: argparse.Namespace, runtime: Runtime) -> dict:
    switch = runtime.kill_switch
    if arguments.operation == "status":
        return switch.status()
    if not (arguments.actor or "").strip() or not (arguments.reason or "").strip():
        raise KillSwitchError("--actor and --reason are required to change the kill switch.")

    def audit(engaged: bool) -> Callable[[Session], dict]:
        def job(session: Session) -> dict:
            control.record_kill_switch_change(session, engaged=engaged, actor=arguments.actor,
                                              reason=arguments.reason)
            return {}
        return job

    if arguments.operation == "engage":
        # Stopping never waits for the database or --commit.
        state = switch.set(engaged=True, actor=arguments.actor, reason=arguments.reason)
        try:
            runtime.write(audit(True), commit=True)
        except Exception:
            return state | {"audit": "not recorded; database unavailable"}
        return state | {"audit": "recorded"}

    if not arguments.commit:
        control._actor(arguments.actor, human=True)
        return {"engaged": switch.is_engaged(), "would_release": True}
    # Audit first; the switch is released only after the audit row is committed.
    runtime.write(audit(False), commit=True)
    return switch.set(engaged=False, actor=arguments.actor, reason=arguments.reason) | {"audit": "recorded"}


def _safe_message(error: Exception) -> tuple[str, int]:
    if isinstance(error, _SAFE_ERRORS):
        return str(error), 2
    if isinstance(error, (IngestionExecutionError, ReportExecutionError)):
        return str(error), 1
    return "Ads control command failed; no changes were committed.", 1


def _mode(arguments: argparse.Namespace) -> str:
    operation = getattr(arguments, "operation", None)
    if arguments.command in ("list", "show") or operation == "status":
        return "read_only"
    if operation == "engage":
        return "immediate"
    return "committed" if arguments.commit else "dry_run"


def main(argv: list[str] | None = None, *, runtime: Runtime | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        runtime = runtime or Runtime()
        result = run(arguments, runtime)
    except Exception as exc:
        message, code = _safe_message(exc)
        print(message, file=sys.stderr)
        return code
    print(serialize_report({"command": arguments.command, "mode": _mode(arguments), "result": result}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
