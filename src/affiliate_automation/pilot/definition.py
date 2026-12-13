"""Pilot definition stored as a local JSON file (``control/pilot.json``).

The file is operator state, not application data: it is git-ignored and never
written to the database. See ``spec/SPEC-live-pilot-v1.md``.
"""

import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from pathlib import Path

CREATIVE_SOURCES = ("own", "licensed")
BUDGET_MODES = ("daily", "total")
MIN_PLANNED_DAYS, MAX_PLANNED_DAYS = 7, 30
DEFAULT_STOP_ROAS = Decimal("1.2")
MIN_STOP_ROAS, MAX_STOP_ROAS = Decimal("1.0"), Decimal("1.5")
# Without an explicit value the ROAS stop waits for three average days of spend.
DEFAULT_MIN_SPEND_DAYS_BEFORE_STOP = 3
# Shopee Affiliate accepts only letters and digits in link tags.
_SUB_ID = re.compile(r"^[A-Za-z0-9]{1,50}$")
_DIGITS = re.compile(r"^\d{1,32}$")


class PilotDefinitionError(ValueError):
    """Raised when a pilot definition is missing or invalid."""

    def __init__(self, problems: list[str]):
        self.problems = list(problems)
        super().__init__("; ".join(self.problems))


@dataclass(frozen=True)
class Creative:
    source: str
    reference: str


@dataclass(frozen=True)
class PilotDefinition:
    shop_product_id: str
    meta_campaign_id: str
    sub_id: str
    daily_budget: Decimal
    start_date: date
    planned_days: int
    creative: Creative
    created_by: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    # "daily": Ads Manager daily budget = daily_budget.
    # "total": Ads Manager lifetime budget = total_budget; daily_budget is its daily average.
    budget_mode: str = "daily"
    total_budget: Decimal | None = None
    stop_roas: Decimal = DEFAULT_STOP_ROAS
    min_spend_before_stop: Decimal | None = None

    @property
    def end_date(self) -> date:
        return date.fromordinal(self.start_date.toordinal() + self.planned_days - 1)

    @property
    def budget_limit(self) -> Decimal:
        """Most the whole pilot may spend."""
        if self.budget_mode == "total" and self.total_budget is not None:
            return self.total_budget
        return self.daily_budget * self.planned_days

    @property
    def stop_min_spend(self) -> Decimal:
        """Spend needed before the ROAS stop rule may fire."""
        if self.min_spend_before_stop is not None:
            return self.min_spend_before_stop
        return self.daily_budget * DEFAULT_MIN_SPEND_DAYS_BEFORE_STOP

    def as_dict(self) -> dict:
        data = asdict(self)
        for key in ("daily_budget", "total_budget", "stop_roas", "min_spend_before_stop"):
            data[key] = None if data[key] is None else str(data[key])
        data["start_date"] = self.start_date.isoformat()
        return data


def average_daily_budget(total_budget: Decimal, planned_days: int) -> Decimal:
    """Daily average of a lifetime budget, rounded down to whole Rupiah."""
    if planned_days <= 0:
        raise PilotDefinitionError(["planned_days must be positive."])
    return (total_budget / planned_days).quantize(Decimal("1"), rounding=ROUND_FLOOR)


def validate(definition: PilotDefinition, *, ads_sub_id_prefix: str, policy) -> list[str]:
    """Problems with the definition against settings and the ads policy."""
    problems = []
    if not _DIGITS.match(definition.shop_product_id or ""):
        problems.append("shop_product_id must be the numeric Shopee product ID.")
    if not _DIGITS.match(definition.meta_campaign_id or ""):
        problems.append("meta_campaign_id must be the numeric Meta campaign ID.")
    if not _SUB_ID.match(definition.sub_id or ""):
        problems.append("sub_id may use only letters and digits, as Shopee requires (max 50).")
    elif not definition.sub_id.lower().startswith(ads_sub_id_prefix.strip().lower()):
        problems.append(f"sub_id must start with the ads prefix '{ads_sub_id_prefix}'.")
    if definition.budget_mode not in BUDGET_MODES:
        problems.append("budget_mode must be 'daily' or 'total'.")
    elif definition.budget_mode == "total":
        if definition.total_budget is None or definition.total_budget <= 0:
            problems.append("total_budget is required when budget_mode is 'total'.")
        elif definition.planned_days > 0 and definition.daily_budget != average_daily_budget(
                definition.total_budget, definition.planned_days):
            problems.append("daily_budget must be the average of total_budget over planned_days.")
    elif definition.total_budget is not None:
        problems.append("total_budget is only used when budget_mode is 'total'.")
    label = "daily_budget" if definition.budget_mode != "total" else "average daily budget"
    if definition.daily_budget > policy.max_campaign_daily_budget:
        problems.append(
            f"{label} {definition.daily_budget} exceeds the policy cap {policy.max_campaign_daily_budget}."
        )
    if definition.daily_budget < policy.min_daily_budget:
        problems.append(f"{label} {definition.daily_budget} is below the minimum {policy.min_daily_budget}.")
    if not MIN_STOP_ROAS <= definition.stop_roas <= MAX_STOP_ROAS:
        problems.append(f"stop_roas must be between {MIN_STOP_ROAS} and {MAX_STOP_ROAS}.")
    if definition.min_spend_before_stop is not None and not (
            0 < definition.min_spend_before_stop <= definition.budget_limit):
        problems.append("min_spend_before_stop must be positive and within the pilot's total budget.")
    if not MIN_PLANNED_DAYS <= definition.planned_days <= MAX_PLANNED_DAYS:
        problems.append(f"planned_days must be between {MIN_PLANNED_DAYS} and {MAX_PLANNED_DAYS}.")
    if definition.creative.source not in CREATIVE_SOURCES:
        problems.append("creative source must be 'own' or 'licensed'.")
    if len((definition.creative.reference or "").strip()) < 5:
        problems.append("creative reference (file location or licence proof) is required.")
    if len((definition.created_by or "").strip()) < 2:
        problems.append("created_by (the responsible person) is required.")
    return problems


def _optional_decimal(value) -> Decimal | None:
    if value is None or value == "":
        return None
    parsed = Decimal(str(value))
    if not parsed.is_finite():
        raise ValueError("not a finite number")
    return parsed


def from_dict(data: dict) -> PilotDefinition:
    try:
        creative = data["creative"]
        return PilotDefinition(
            shop_product_id=str(data["shop_product_id"]),
            meta_campaign_id=str(data["meta_campaign_id"]),
            sub_id=str(data["sub_id"]),
            daily_budget=Decimal(str(data["daily_budget"])),
            start_date=date.fromisoformat(str(data["start_date"])),
            planned_days=int(data["planned_days"]),
            creative=Creative(source=str(creative["source"]), reference=str(creative["reference"])),
            created_by=str(data["created_by"]),
            created_at=str(data.get("created_at") or ""),
            budget_mode=str(data.get("budget_mode") or "daily"),
            total_budget=_optional_decimal(data.get("total_budget")),
            stop_roas=_optional_decimal(data.get("stop_roas")) or DEFAULT_STOP_ROAS,
            min_spend_before_stop=_optional_decimal(data.get("min_spend_before_stop")),
        )
    except (KeyError, TypeError, ValueError, InvalidOperation) as exc:
        raise PilotDefinitionError([f"Pilot file is incomplete or malformed ({type(exc).__name__})."]) from exc


def load(path: Path) -> PilotDefinition:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise PilotDefinitionError([f"No pilot defined; run 'pilot init' ({path} is missing)."]) from exc
    except (OSError, ValueError) as exc:
        raise PilotDefinitionError([f"Pilot file {path} is unreadable."]) from exc
    if not isinstance(data, dict):
        raise PilotDefinitionError([f"Pilot file {path} is malformed."])
    return from_dict(data)


def save(definition: PilotDefinition, path: Path, *, overwrite: bool = False) -> None:
    path = Path(path)
    if path.exists() and not overwrite:
        raise PilotDefinitionError([f"{path} already exists; use --force to replace the pilot definition."])
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".pilot-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(definition.as_dict(), stream, indent=2)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise
