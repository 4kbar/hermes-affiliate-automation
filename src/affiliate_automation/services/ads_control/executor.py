"""Ads writers. V1 ships only ``DisabledAdsWriter``: Meta writes stay off."""

from typing import Protocol


class AdsWriteDisabled(RuntimeError):
    """Raised when an approved action reaches a writer that may not write."""


class AdsWriter(Protocol):
    def apply(self, action: str, meta_campaign_id: str, payload: dict) -> dict: ...


class DisabledAdsWriter:
    """Refuses every write. Enabling Meta writes needs separate explicit permission."""

    def apply(self, action: str, meta_campaign_id: str, payload: dict) -> dict:
        raise AdsWriteDisabled(
            "Meta write access is disabled (ENABLE_META_WRITE=false); no ad was changed."
        )
