"""POST /upload -> presigned S3 PUT URL for a prescription file."""
import json
import os
import uuid

import boto3
from botocore.config import Config

BUCKET = os.environ.get("UPLOAD_BUCKET", "")
ALLOWED = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
}
MAX_BYTES = 10 * 1024 * 1024
EXPIRES = 300

# SigV4 + regional endpoint so presigned URLs work from browsers immediately.
# Regional endpoint + virtual-hosted addressing: a global-endpoint presigned URL
# gets a 307 redirect for new buckets, which breaks browser PUTs.
_REGION = os.environ.get("AWS_REGION", "ap-south-1")
_s3 = boto3.client("s3", region_name=_REGION,
                   endpoint_url=f"https://s3.{_REGION}.amazonaws.com",
                   config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))


def _resp(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def handler(event, context):
    try:
        payload = json.loads(event.get("body") or "{}")
        if not isinstance(payload, dict):
            raise ValueError
    except ValueError:
        return _resp(400, {"error": "invalid_json"})

    content_type = str(payload.get("content_type", "")).lower().strip()
    if content_type not in ALLOWED:
        return _resp(400, {"error": "unsupported_content_type", "allowed": sorted(ALLOWED)})

    size = payload.get("size")
    if size is not None:
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > MAX_BYTES:
            return _resp(400, {"error": "invalid_size", "max_bytes": MAX_BYTES})

    key = f"uploads/{uuid.uuid4().hex}.{ALLOWED[content_type]}"
    # NOTE: presigned PUT cannot enforce max size (only presigned POST can, via
    # content-length-range). We bind ContentType and, if the client declares size,
    # ContentLength so the signature fails for other sizes. For hard enforcement
    # switch to generate_presigned_post with a content-length-range condition.
    params = {"Bucket": BUCKET, "Key": key, "ContentType": content_type}
    if size is not None:
        params["ContentLength"] = size
    url = _s3.generate_presigned_url("put_object", Params=params, ExpiresIn=EXPIRES)
    return _resp(200, {
        "upload_url": url,
        "s3_key": key,
        "content_type": content_type,
        "expires_in": EXPIRES,
        "max_bytes": MAX_BYTES,
    })
