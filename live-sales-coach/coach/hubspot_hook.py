"""HubSpot hook: OFF. A placeholder for a future sync of reviewed prospect records.

Nothing here writes to HubSpot. apply_review() calls push() after a review is
saved; with hubspot.enabled false (the default) it returns immediately. Even when
enabled it only reports what *would* be sent, because HubSpot writes aren't built
yet. When they are, the record is the Rev Ops record (no phone numbers or emails),
matched to HubSpot by its record ID.
"""
from __future__ import annotations

import logging

from .config import get

log = logging.getLogger(__name__)


def enabled(cfg: dict) -> bool:
    return bool(get(cfg, "hubspot.enabled", False))


def push(cfg: dict, revops_record: dict) -> dict:
    if not enabled(cfg):
        return {"sent": False, "reason": "HubSpot hook is off (hubspot.enabled: false)"}
    rid = revops_record.get("hubspot_record_id")
    log.info("HubSpot hook enabled, but writes aren't implemented; would update %s", rid or "(no record id)")
    return {"sent": False, "reason": "HubSpot writes aren't implemented yet", "would_update": rid}
