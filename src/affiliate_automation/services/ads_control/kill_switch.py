"""File-based kill switch. Fail-closed: anything but an explicit release blocks execution."""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_KILL_SWITCH_PATH = Path("control") / "kill_switch.json"


class KillSwitchError(RuntimeError):
    """Raised when the kill switch state cannot be changed."""


class KillSwitch:
    def __init__(self, path: Path = DEFAULT_KILL_SWITCH_PATH):
        self.path = Path(path)

    def status(self) -> dict:
        """Return {engaged, reason, ...}; a missing or unreadable file counts as engaged."""
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"engaged": True, "reason": "Kill switch file is missing; execution stays blocked."}
        except (OSError, ValueError):
            return {"engaged": True, "reason": "Kill switch file is unreadable; execution stays blocked."}
        if not isinstance(state, dict) or state.get("engaged") is not False:
            reason = state.get("reason") if isinstance(state, dict) else None
            return {
                "engaged": True,
                "reason": reason or "Kill switch is engaged.",
                "changed_by": state.get("changed_by") if isinstance(state, dict) else None,
                "changed_at": state.get("changed_at") if isinstance(state, dict) else None,
            }
        return {
            "engaged": False,
            "reason": state.get("reason"),
            "changed_by": state.get("changed_by"),
            "changed_at": state.get("changed_at"),
        }

    def is_engaged(self) -> bool:
        return self.status()["engaged"]

    def set(self, *, engaged: bool, actor: str, reason: str, now: datetime | None = None) -> dict:
        actor, reason = (actor or "").strip(), (reason or "").strip()
        if not actor or not reason:
            raise KillSwitchError("Kill switch changes require an actor and a reason.")
        state = {
            "engaged": engaged,
            "reason": reason,
            "changed_by": actor,
            "changed_at": (now or datetime.now(timezone.utc)).isoformat(),
        }
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError as exc:
            raise KillSwitchError("Kill switch file could not be written.") from exc
        return state
