"""POST /process {"s3_key": "..."} -> pipeline result JSON.

Never log prescription content (OCR text, medicine names): log only ids/status.
"""
import json
import logging
import os
import re

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

BUCKET = os.environ.get("UPLOAD_BUCKET", "")
KEY_RE = re.compile(r"^uploads/[0-9a-f]{32}\.(pdf|jpg|png)$")


def _resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def handler(event, context):
    try:
        payload = json.loads(event.get("body") or "{}")
        key = payload["s3_key"] if isinstance(payload, dict) else None
    except (ValueError, KeyError):
        key = None
    if not isinstance(key, str) or not KEY_RE.match(key):
        return _resp(400, {"error": "invalid_s3_key"})

    try:
        from pipeline.core import process_s3_object
        from pipeline.formatters import format_web

        return _resp(200, format_web(process_s3_object(BUCKET, key)))
    except (ValueError, FileNotFoundError, KeyError) as e:
        logger.warning("client error key=%s type=%s", key, type(e).__name__)
        return _resp(422, {"error": "unprocessable_document"})
    except Exception as e:  # noqa: BLE001 - never leak details/content
        logger.error("process failed key=%s type=%s", key, type(e).__name__)
        return _resp(500, {"error": "internal_error"})
