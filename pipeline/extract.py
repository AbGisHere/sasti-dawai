"""Step 1 orchestrator: OCR -> rule parser -> optional LLM fallbacks -> Extraction.

Fallbacks, both only when an `llm` is supplied (offline callers pass None and stay deterministic):
  * vision (extract() only, needs the original file): when the OCR looks unreliable, the image is
    sent once to a multimodal model; see pipeline.vision for trigger / grounding / merge rules.
  * text LLM (structure_lines): for candidate lines the parser could not handle and vision did
    not cover. At most one vision call plus one structure call per prescription.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Callable, Optional

from pipeline.models import Extraction, ExtractedMedicine
from pipeline.ocr import OcrLine, ocr_document
from pipeline import vision
from pipeline.parser import has_rx_symbol, parse_lines

log = logging.getLogger(__name__)

# `llm` may be the pipeline.llm module, any object with .structure_lines(list[str]),
# or a plain callable list[str] -> list[ExtractedMedicine].


def _call_llm(llm: Any, texts: list[str]) -> list[ExtractedMedicine]:
    fn: Optional[Callable] = getattr(llm, "structure_lines", None) or (llm if callable(llm) else None)
    if fn is None:
        return []
    try:
        return list(fn(texts))
    except Exception as e:  # the LLM layer must never break extraction
        log.warning("extract: llm fallback failed (%s)", type(e).__name__)
        return []


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _cap(med: ExtractedMedicine, line_conf: float) -> ExtractedMedicine:
    """LLM output is capped at medium, and at low if the underlying OCR line was shaky."""
    ceiling = "medium" if line_conf >= 80 else "low"
    conf = med.confidence
    if conf == "high" or (ceiling == "low" and conf == "medium"):
        conf = ceiling
    return med.model_copy(update={"confidence": conf, "source": "llm"})


def _recover(llm: Any, unparsed: list[OcrLine]) -> tuple[list[ExtractedMedicine], list[OcrLine]]:
    """Run the LLM on unparsed lines. Returns (recovered meds, lines still unrecovered)."""
    returned = _call_llm(llm, [l.text for l in unparsed])
    recovered: list[ExtractedMedicine] = []
    covered: set[int] = set()
    for m in returned:
        brand = _norm(m.brand_name)
        idx = next((i for i, l in enumerate(unparsed) if brand and brand in _norm(l.text)), None)
        if idx is None:
            continue  # cannot be tied to an input line -> drop rather than trust
        covered.add(idx)
        recovered.append(_cap(m, unparsed[idx].confidence))
    return recovered, [l for i, l in enumerate(unparsed) if i not in covered]


def _assemble(
    lines: list[OcrLine],
    parsed: tuple[list[ExtractedMedicine], list[OcrLine], list[str]],
    llm: Any,
    vision_meds: Optional[list[ExtractedMedicine]] = None,
) -> Extraction:
    medicines, unparsed, unreadable = parsed
    unreadable = list(unreadable)
    if vision_meds:
        medicines = vision.merge(medicines, vision_meds)
        # lines vision already read must not cost another LLM call or show up as unreadable
        unparsed = [l for l in unparsed if not vision.covered_by(vision_meds, l)]
        unreadable = [t for t in unreadable if not vision.covered_by(vision_meds, OcrLine(text=t))]
    if unparsed:
        still = unparsed
        if llm is not None:
            recovered, still = _recover(llm, unparsed)
            medicines = medicines + recovered
        unreadable.extend(l.text for l in still)
    is_rx = bool(medicines) or bool(unparsed) or has_rx_symbol(lines)
    log.info(
        "extract: %d lines, %d medicines (%d vision), %d unparsed, %d unreadable",
        len(lines), len(medicines), len(vision_meds or []), len(unparsed), len(unreadable),
    )
    return Extraction(is_prescription=is_rx, medicines=medicines, unreadable_segments=unreadable)


def extract_from_lines(lines: list[OcrLine], llm: Any = None) -> Extraction:
    return _assemble(lines, parse_lines(lines), llm)


def extract(
    file_bytes: bytes,
    mime_type: str,
    ocr_fn: Callable[..., list[OcrLine]] = ocr_document,
    llm: Any = None,
    **s3: Any,
) -> Extraction:
    """OCR the document then extract medicines. `s3` = s3_bucket / s3_key for multi-page PDFs."""
    lines = ocr_fn(file_bytes, mime_type, **s3)
    parsed = parse_lines(lines)
    vision_meds: Optional[list[ExtractedMedicine]] = None
    if hasattr(llm, "transcribe_image") and vision.should_use_vision(lines, *parsed):
        log.info("extract: OCR looks unreliable, trying vision")
        got = vision.call_vision(llm, file_bytes, mime_type)
        if got:
            vision_meds = vision.ground(got, lines)
    return _assemble(lines, parsed, llm, vision_meds)
