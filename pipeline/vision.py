"""Vision-fallback policy for handwritten prescriptions: when to use it, how far to trust it,
and how to merge it with the rule parser's output. The model call itself is
`pipeline.llm.transcribe_image`.

Trust model
  * A vision model reads handwriting far better than Textract, but it can hallucinate.
  * GROUNDING: a vision medicine is "grounded" when its brand fuzzily appears (rapidfuzz
    partial_ratio >= GROUND_MIN) in at least one Textract line (any confidence, because garbled
    OCR of a real word is still similar to it). Grounded -> confidence at most "medium".
    Ungrounded (including when Textract returned almost nothing) -> forced to "low". Low means the
    matcher never substitutes a generic, and the UI asks the user to verify / edit the name.
  * Vision never produces "high": that needs a clean Textract read from the rule parser.

Nothing here logs prescription text (counts only).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Optional

from pipeline.models import ExtractedMedicine
from pipeline.ocr import OcrLine

log = logging.getLogger(__name__)

MEAN_CONF_MIN = 80.0     # Textract mean line confidence below this -> use vision
UNPLACED_MIN = 2         # this many unparsed/unreadable candidate lines -> use vision
GROUND_MIN = 70          # partial_ratio of vision brand vs an OCR line
MATCH_MIN = 85           # brand similarity for "same medicine as the rules parser found"
_MIN_BRAND_LEN = 3       # normalised brand shorter than this can never be grounded / matched


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _partial(a: str, b: str) -> float:
    try:
        from rapidfuzz import fuzz

        return float(fuzz.partial_ratio(a, b))
    except Exception:  # pragma: no cover - rapidfuzz is a hard dependency
        return 100.0 if a and a in b else 0.0


def _ratio(a: str, b: str) -> float:
    try:
        from rapidfuzz import fuzz

        return float(fuzz.ratio(a, b))
    except Exception:  # pragma: no cover
        return 100.0 if a == b else 0.0


# ------------------------------------------------------------------ trigger
def should_use_vision(
    lines: list[OcrLine], medicines: list[ExtractedMedicine], unparsed: list[OcrLine], unreadable: list[str]
) -> bool:
    """True when the Textract + rules result looks unreliable (typical of handwriting)."""
    if not lines:
        return True
    mean_conf = sum(l.confidence for l in lines) / len(lines)
    return (
        mean_conf < MEAN_CONF_MIN
        or not medicines
        or len(unparsed) + len(unreadable) >= UNPLACED_MIN
    )


# ------------------------------------------------------------------ grounding
def is_grounded(brand: str, lines: list[OcrLine]) -> bool:
    b = _norm(brand)
    if len(b) < _MIN_BRAND_LEN:
        return False
    return any(_partial(b, _norm(l.text)) >= GROUND_MIN for l in lines if _norm(l.text))


def ground(meds: list[ExtractedMedicine], lines: list[OcrLine]) -> list[ExtractedMedicine]:
    """Cap vision confidence: grounded -> at most medium; ungrounded -> low. Also tags source."""
    out: list[ExtractedMedicine] = []
    for m in meds:
        if is_grounded(m.brand_name, lines):
            conf = "medium" if m.confidence == "high" else m.confidence
        else:
            conf = "low"
        out.append(m.model_copy(update={"confidence": conf, "source": "vision"}))
    return out


# ------------------------------------------------------------------ merge
def _same_brand(a: str, b: str) -> bool:
    na, nb = _norm(a), _norm(b)
    if min(len(na), len(nb)) < _MIN_BRAND_LEN:
        return False
    if _ratio(na, nb) >= MATCH_MIN:
        return True
    # "Hairfact" vs "Hairfact Gympat": one name wholly inside the other
    short, long_ = sorted((na, nb), key=len)
    return len(short) >= 5 and _partial(short, long_) >= MATCH_MIN


_FILL = ("dose_pattern", "frequency_raw", "duration")


def _fill(rule: ExtractedMedicine, vis: ExtractedMedicine) -> ExtractedMedicine:
    upd: dict[str, Any] = {f: getattr(vis, f) for f in _FILL if not getattr(rule, f) and getattr(vis, f)}
    if rule.food_relation == "unspecified" and vis.food_relation != "unspecified":
        upd["food_relation"] = vis.food_relation
    return rule.model_copy(update=upd) if upd else rule


def merge(rules: list[ExtractedMedicine], vision: list[ExtractedMedicine]) -> list[ExtractedMedicine]:
    """Prefer vision medicines (in page order), keep trustworthy rules medicines.

    * A rules medicine with confidence high/medium (clean Textract read) that matches a vision
      medicine by brand is kept, and its empty dose_pattern / frequency_raw / duration /
      food_relation are filled from vision.
    * A matching rules medicine with low confidence (garbled read) is replaced by the vision one.
    * Rules medicines that vision did not see are kept (appended after the vision ones).
    * Repeated vision entries for the same medicine collapse to the first.
    """
    out: list[ExtractedMedicine] = []
    claimed: set[int] = set()
    for v in vision:
        idx = next((i for i, r in enumerate(rules) if _same_brand(r.brand_name, v.brand_name)), None)
        if idx is not None and idx in claimed:
            continue  # duplicate vision entry for a medicine already placed
        if idx is None:
            if any(_same_brand(o.brand_name, v.brand_name) and o.strength == v.strength for o in out):
                continue
            out.append(v)
            continue
        claimed.add(idx)
        r = rules[idx]
        out.append(_fill(r, v) if r.confidence in ("high", "medium") else v)
    out.extend(r for i, r in enumerate(rules) if i not in claimed)
    return out


def covered_by(meds: list[ExtractedMedicine], line: OcrLine) -> bool:
    """True when any (vision) medicine's brand appears in this OCR line."""
    n = _norm(line.text)
    return any(
        len(_norm(m.brand_name)) >= _MIN_BRAND_LEN and _partial(_norm(m.brand_name), n) >= GROUND_MIN for m in meds
    )


# ------------------------------------------------------------------ call
def call_vision(llm: Any, file_bytes: bytes, mime_type: str) -> Optional[list[ExtractedMedicine]]:
    """Run llm.transcribe_image if the llm object offers it. None = not available. Never raises."""
    fn = getattr(llm, "transcribe_image", None) if llm is not None else None
    if fn is None:
        return None
    try:
        return list(fn(file_bytes, mime_type))
    except Exception as e:  # the vision layer must never break extraction
        log.warning("vision: failed (%s)", type(e).__name__)
        return []
