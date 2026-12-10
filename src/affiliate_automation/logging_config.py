import json
import logging
import re
from datetime import datetime, timezone

from src.affiliate_automation.config import settings


class JsonLogFormatter(logging.Formatter):
    """Emit JSON logs and redact configured credentials and common secret fields."""

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        for secret in (
            settings.meta_access_token.get_secret_value(),
            settings.db_password.get_secret_value(),
        ):
            if secret:
                message = message.replace(secret, "[REDACTED]")
        message = re.sub(
            r"(?i)(authorization\s*[:=]\s*bearer\s+)[^\s,;]+",
            r"\1[REDACTED]",
            message,
        )
        message = re.sub(
            r"(?i)((?:access[_-]?token|password)\s*[:=]\s*)[^\s,;]+",
            r"\1[REDACTED]",
            message,
        )

        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname.lower(),
            "logger": record.name,
            "event": getattr(record, "event", "log"),
            "message": message,
        }
        for key in ("operation", "status_code", "error_type"):
            value = getattr(record, key, None)
            if value is not None:
                payload[key] = value
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)
