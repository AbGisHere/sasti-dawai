"""POST /match {"medicines": [...], "corrections": [...]} -> same JSON as /process.

Re-runs matching on a user-corrected medicine list. Never log medicine names or text:
only counts and error types.
"""
import base64
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

MAX_BODY_BYTES = 200_000


def _resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body, ensure_ascii=False),
    }


def handler(event, context):
    body = (event or {}).get("body") or "{}"
    if event.get("isBase64Encoded"):
        try:
            body = base64.b64decode(body).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            return _resp(400, {"error": "invalid_json"})
    if len(body) > MAX_BODY_BYTES:
        return _resp(400, {"error": "too_large"})
    try:
        payload = json.loads(body)
    except ValueError:
        return _resp(400, {"error": "invalid_json"})

    try:
        from pydantic import ValidationError

        from pipeline.core import process_medicines
        from pipeline.corrections import record_corrections
        from pipeline.formatters import format_web
        from pipeline.match_request import MatchRequest
        from pipeline.models import ExtractedMedicine

        try:
            req = MatchRequest.model_validate(payload)
        except ValidationError as e:
            # field locations only: pydantic errors embed the offending input values
            fields = sorted({".".join(str(p) for p in err["loc"]) for err in e.errors()})[:10]
            logger.warning("match invalid_request errors=%d", len(e.errors()))
            return _resp(400, {"error": "invalid_request", "fields": fields})

        meds = [ExtractedMedicine.model_validate(m.model_dump()) for m in req.medicines]
        result = process_medicines(meds)
        if req.corrections:
            record_corrections(req.corrections)      # best-effort, swallows its own failures
        return _resp(200, format_web(result))
    except Exception as e:  # noqa: BLE001 - never leak details/content
        logger.error("match failed type=%s", type(e).__name__)
        return _resp(500, {"error": "internal_error"})
