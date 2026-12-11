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
from decimal import Decimal, InvalidOperation
from pathlib import Path

CREATIVE_SOURCES = ("own", "licensed")
MIN_PLANNED_DAYS, MAX_PLANNED_DAYS = 7, 30
_SUB_ID = re.compile(r"^[A-Za-z0-9_-]{1,50}$")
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

    @property
    def end_date(self) -> date:
        return date.fromordinal(self.start_date.toordinal() + self.planned_days - 1)

    def as_dict(self) -> dict:
        data = asdict(self)
        data["daily_budget"] = str(self.daily_budget)
        data["start_date"] = self.start_date.isoformat()
        return data


def validate(definition: PilotDefinition, *, ads_sub_id_prefix: str, policy) -> list[str]:
    """Problems with the definition against settings and the ads policy."""
    problems = []
    if not _DIGITS.match(definition.shop_product_id or ""):
        problems.append("shop_product_id must be the numeric Shopee product ID.")
    if not _DIGITS.match(definition.meta_campaign_id or ""):
        problems.append("meta_campaign_id must be the numeric Meta campaign ID.")
    if not _SUB_ID.match(definition.sub_id or ""):
        problems.append("sub_id may use letters, digits, '_' and '-' (max 50).")
    elif not definition.sub_id.lower().startswith(ads_sub_id_prefix.strip().lower()):
        problems.append(f"sub_id must start with the ads prefix '{ads_sub_id_prefix}'.")
    if definition.daily_budget > policy.max_campaign_daily_budget:
        problems.append(
            f"daily_budget {definition.daily_budget} exceeds the policy cap {policy.max_campaign_daily_budget}."
        )
    if definition.daily_budget < policy.min_daily_budget:
        problems.append(f"daily_budget {definition.daily_budget} is below the minimum {policy.min_daily_budget}.")
    if not MIN_PLANNED_DAYS <= definition.planned_days <= MAX_PLANNED_DAYS:
        problems.append(f"planned_days must be between {MIN_PLANNED_DAYS} and {MAX_PLANNED_DAYS}.")
    if definition.creative.source not in CREATIVE_SOURCES:
        problems.append("creative source must be 'own' or 'licensed'.")
    if len((definition.creative.reference or "").strip()) < 5:
        problems.append("creative reference (file location or licence proof) is required.")
    if len((definition.created_by or "").strip()) < 2:
        problems.append("created_by (the responsible person) is required.")
    return problems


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
