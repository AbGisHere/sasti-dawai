"""GET /suggest?q=<text>&limit=<n> -> {"suggestions": [{brand, family, form, composition?}]}.

Never log the query or any medicine name.
"""
import json
import logging
import os

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def _resp(code, body, cache=False):
    headers = {"Content-Type": "application/json"}
    if cache:
        headers["Cache-Control"] = "public, max-age=300"
    return {"statusCode": code, "headers": headers, "body": json.dumps(body, ensure_ascii=False)}


def handler(event, context):
    params = (event or {}).get("queryStringParameters") or {}
    q = params.get("q") or ""
    try:
        from pipeline.suggest import MIN_QUERY_LEN, clamp_limit, suggest

        if len(q.strip()) < MIN_QUERY_LEN:
            return _resp(200, {"suggestions": []})
        out = suggest(q, clamp_limit(params.get("limit")))
        logger.info("suggest: results=%d", len(out))
        return _resp(200, {"suggestions": out}, cache=True)
    except Exception as e:  # noqa: BLE001 - never leak details/content
        logger.error("suggest failed type=%s", type(e).__name__)
        return _resp(500, {"error": "internal_error"})
