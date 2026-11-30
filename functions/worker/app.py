"""WhatsApp worker, async-invoked by the webhook. Phase 3 stub."""
import logging

logger = logging.getLogger()
logger.setLevel("INFO")


def handler(event, context):
    # TODO Phase 3: download media via Graph API (token from SSM prefix), run
    # pipeline.core.process_s3_object / bytes pipeline, format reply, send via
    # Graph API messages endpoint. Never log prescription content.
    logger.info("worker invoked (stub)")
    return {"status": "not_implemented"}
