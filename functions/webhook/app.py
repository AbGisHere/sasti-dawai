"""GET/POST /webhook - WhatsApp Cloud API webhook. Phase 3 stub (GET verify implemented)."""
import hmac
import json
import os

import boto3

PREFIX = os.environ.get("WHATSAPP_PARAM_PREFIX", "/sasti-dawai/whatsapp/")
_ssm = boto3.client("ssm")
_cache = {}


def _param(name):
    if name not in _cache:
        _cache[name] = _ssm.get_parameter(Name=PREFIX + name, WithDecryption=True)["Parameter"]["Value"]
    return _cache[name]


def _resp(code, body, ctype="application/json"):
    return {"statusCode": code, "headers": {"Content-Type": ctype}, "body": body}


def handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "")
    if method == "GET":
        q = event.get("queryStringParameters") or {}
        try:
            expected = _param("verify_token")
        except Exception:  # noqa: BLE001
            return _resp(500, json.dumps({"error": "not_configured"}))
        if q.get("hub.mode") == "subscribe" and hmac.compare_digest(
            str(q.get("hub.verify_token", "")), expected
        ):
            return _resp(200, q.get("hub.challenge", ""), "text/plain")
        return _resp(403, json.dumps({"error": "forbidden"}))

    # TODO Phase 3: verify X-Hub-Signature-256 (HMAC of raw body with app secret),
    # dedupe each message id via conditional PutItem on WA_MESSAGES_TABLE (expires_at TTL),
    # async-invoke WORKER_FUNCTION_NAME (InvocationType="Event"), return 200 fast.
    return _resp(200, json.dumps({"status": "ignored_phase1"}))
