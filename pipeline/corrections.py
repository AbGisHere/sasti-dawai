"""Anonymous log of user corrections to the scanned medicine list (to improve OCR later).

Stored per item: a random id, timestamp, the single medicine line text the OCR produced
(<= 200 chars), what the user corrected it to, and the action. Never images, patient names
or other prescription text. Rows expire after 180 days (DynamoDB TTL on `expires_at`).

Best-effort: no table configured -> no-op; any failure is swallowed and logged as a count.
"""
from __future__ import annotations

import logging
import os
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict

log = logging.getLogger(__name__)

TTL_DAYS = 180
MAX_TEXT = 200
MAX_ITEMS = 30


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="ignore", str_max_length=MAX_TEXT)
    ocr_text: str = ""
    corrected_brand: str = ""
    action: Literal["edit", "add", "remove"]


def _clean(items: list[Any]) -> list[dict]:
    """Normalise, drop no-ops and duplicates, cap the count."""
    out, seen = [], set()
    for it in items:
        d = it.model_dump() if isinstance(it, BaseModel) else dict(it)
        action = d.get("action")
        if action not in ("edit", "add", "remove"):
            continue
        ocr = str(d.get("ocr_text") or "").strip()[:MAX_TEXT]
        new = str(d.get("corrected_brand") or "").strip()[:MAX_TEXT]
        if not ocr and not new:
            continue
        if action == "edit" and ocr.lower() == new.lower():
            continue
        k = (ocr.lower(), new.lower(), action)
        if k in seen:
            continue
        seen.add(k)
        out.append({"ocr_text": ocr, "corrected_brand": new, "action": action})
        if len(out) >= MAX_ITEMS:
            break
    return out


def _table_from_env() -> Optional[Any]:
    name = os.environ.get("CORRECTIONS_TABLE")
    if not name:
        return None
    import boto3  # lazy: keeps tests and local runs free of AWS
    return boto3.resource("dynamodb").Table(name)


def record_corrections(items: list[Any], table: Any = None, now: Optional[float] = None) -> int:
    """Write corrections; returns how many rows were stored (0 when disabled or on failure)."""
    try:
        rows = _clean(items or [])
        if not rows:
            return 0
        table = table if table is not None else _table_from_env()
        if table is None:
            return 0
        ts = time.time() if now is None else now
        created = datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
        expires = int(ts) + TTL_DAYS * 86400
        stored = 0
        for r in rows:
            table.put_item(Item={"pk": f"corr#{uuid.uuid4()}", "created_at": created,
                                 "expires_at": expires, **r})
            stored += 1
        log.info("corrections: stored=%d", stored)
        return stored
    except Exception as e:  # noqa: BLE001 - never affect the user's result; no content logged
        log.warning("corrections: failed type=%s", type(e).__name__)
        return 0
