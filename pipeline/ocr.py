"""Step 1a: Amazon Textract OCR.

`ocr_document` turns an image or PDF into a list of `OcrLine` (LINE blocks only).

Routing
  - images and single-page PDFs  -> DetectDocumentText on the raw bytes (sync)
  - multi-page PDFs              -> StartDocumentTextDetection from S3 + polling

The boto3 client is injectable (`client=`) so tests never touch the network.
Prescription text is never logged; only counts and step names.
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Callable, Optional

from pydantic import BaseModel, Field

log = logging.getLogger(__name__)

SYNC_MAX_BYTES = 10 * 1024 * 1024  # Textract sync API limit for raw bytes
IMAGE_MIMES = {"image/jpeg", "image/jpg", "image/png", "image/tiff", "image/tif"}
PDF_MIME = "application/pdf"


class OcrError(RuntimeError):
    """Raised for unsupported input or an OCR job that failed / timed out."""


class OcrLine(BaseModel):
    text: str
    confidence: float = Field(default=100.0, ge=0, le=100)  # Textract scale 0-100
    page: int = 1
    top: float = 0.0   # normalised 0-1 bounding-box top
    left: float = 0.0  # normalised 0-1 bounding-box left


# ---------------------------------------------------------------- helpers
def _region() -> Optional[str]:
    return os.environ.get("TEXTRACT_REGION") or os.environ.get("AWS_REGION") or None


def _make_client() -> Any:
    import boto3  # imported lazily so tests / offline CLI need no AWS config

    return boto3.client("textract", region_name=_region())


def is_pdf(file_bytes: bytes, mime_type: str) -> bool:
    return mime_type == PDF_MIME or file_bytes[:5] == b"%PDF-"


_PAGE_OBJ = re.compile(rb"/Type\s*/Page(?![A-Za-z])")
_PAGES_COUNT = re.compile(rb"/Type\s*/Pages\b[^>]*?/Count\s+(\d+)|/Count\s+(\d+)[^>]*?/Type\s*/Pages\b")


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Cheap page count without a PDF library. Never returns less than 1."""
    objs = len(_PAGE_OBJ.findall(pdf_bytes))
    counts = [int(a or b) for a, b in _PAGES_COUNT.findall(pdf_bytes)]
    # Page objects can hide inside compressed object streams; /Count on the
    # root /Pages node survives, so take whichever signal is larger.
    return max(objs, max(counts, default=0), 1)


def _lines_from_blocks(blocks: list[dict]) -> list[OcrLine]:
    out: list[OcrLine] = []
    for b in blocks:
        if b.get("BlockType") != "LINE":
            continue
        text = (b.get("Text") or "").strip()
        if not text:
            continue
        box = (b.get("Geometry") or {}).get("BoundingBox") or {}
        out.append(
            OcrLine(
                text=text,
                confidence=float(b.get("Confidence", 0.0)),
                page=int(b.get("Page", 1)),
                top=float(box.get("Top", 0.0)),
                left=float(box.get("Left", 0.0)),
            )
        )
    return out


def _sync_detect(client: Any, file_bytes: bytes) -> list[OcrLine]:
    if len(file_bytes) > SYNC_MAX_BYTES:
        raise OcrError("File exceeds the 10 MB limit for synchronous OCR.")
    resp = client.detect_document_text(Document={"Bytes": file_bytes})
    return _lines_from_blocks(resp.get("Blocks", []))


def _async_detect(
    client: Any,
    bucket: str,
    key: str,
    poll_interval: float,
    timeout: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> list[OcrLine]:
    job = client.start_document_text_detection(
        DocumentLocation={"S3Object": {"Bucket": bucket, "Name": key}}
    )
    job_id = job["JobId"]
    deadline = clock() + timeout
    while True:
        resp = client.get_document_text_detection(JobId=job_id)
        status = resp.get("JobStatus")
        if status in ("SUCCEEDED", "PARTIAL_SUCCESS"):
            break
        if status == "FAILED":
            raise OcrError("Textract job failed: %s" % resp.get("StatusMessage", "unknown"))
        if clock() >= deadline:
            raise OcrError("Textract job timed out after %ss." % timeout)
        sleep(poll_interval)

    blocks = list(resp.get("Blocks", []))
    token = resp.get("NextToken")
    while token:
        page = client.get_document_text_detection(JobId=job_id, NextToken=token)
        blocks.extend(page.get("Blocks", []))
        token = page.get("NextToken")
    return _lines_from_blocks(blocks)


# ---------------------------------------------------------------- public
def ocr_document(
    file_bytes: bytes,
    mime_type: str,
    s3_bucket: Optional[str] = None,
    s3_key: Optional[str] = None,
    *,
    client: Any = None,
    poll_interval: float = 2.0,
    timeout: Optional[float] = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[OcrLine]:
    """OCR an image or PDF with Textract and return LINE blocks in reading order."""
    mime = (mime_type or "").lower().split(";")[0].strip()
    pdf = is_pdf(file_bytes, mime)
    if not pdf and mime not in IMAGE_MIMES:
        raise OcrError("Unsupported file type: %s" % (mime or "unknown"))

    multipage = pdf and count_pdf_pages(file_bytes) > 1
    if multipage and not (s3_bucket and s3_key):
        raise OcrError(
            "Multi-page PDFs need s3_bucket and s3_key (Textract async API reads from S3)."
        )

    client = client if client is not None else _make_client()
    if timeout is None:
        timeout = float(os.environ.get("TEXTRACT_TIMEOUT_SECONDS", "120"))

    if multipage:
        log.info("ocr: async multi-page")
        lines = _async_detect(client, s3_bucket, s3_key, poll_interval, timeout, sleep, clock)
    else:
        log.info("ocr: sync single document")
        lines = _sync_detect(client, file_bytes)
    log.info("ocr: %d lines", len(lines))
    return lines
