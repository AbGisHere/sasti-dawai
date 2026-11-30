"""Pipeline entry points: prescription file -> Result.

Never logs prescription content: only counts and step names.
"""
from __future__ import annotations

import logging
import re
import os
from typing import Any, Optional

from . import composition as composition_mod
from . import matcher
from .extract import extract, extract_from_lines
from .models import (Composition, Extraction, ExtractedMedicine, GenericProduct,
                     MedicineResult, Result, Savings, Timing)
from .ocr import OcrLine
from .repository import get_repository
from .timing import normalise_timing

log = logging.getLogger(__name__)

DAYS_PER_MONTH = 30
SLOT_ORDER = [
    "immediately", "before_breakfast", "breakfast", "after_breakfast",
    "before_lunch", "lunch", "after_lunch",
    "before_dinner", "dinner", "after_dinner", "bedtime", "as_needed",
]

_repo = None


def _get_repo():
    global _repo
    if _repo is None:
        _repo = get_repository()
    return _repo


def default_llm() -> Any:
    """The LLM module if a provider is configured, else None (rules only)."""
    provider = os.environ.get("LLM_PROVIDER", "gemini").lower()
    if provider == "none":
        return None
    if provider == "bedrock" and not os.environ.get("BEDROCK_MODEL_ID"):
        return None
    if provider == "gemini" and not (os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_KEY_PARAM")):
        return None
    from . import llm
    return llm


# --------------------------------------------------------------------------- #
def _dedupe(meds: list[ExtractedMedicine]) -> list[ExtractedMedicine]:
    """Drop LLM items that repeat a medicine the rule parser already read.

    Rules-parsed items are never dropped: a doctor may list the same medicine twice
    with different timings, and both doses must be kept.
    """
    def key(m):
        return (m.brand_name.lower().replace(" ", "").replace("-", ""),
                m.strength.lower().replace(" ", ""))
    seen = {key(m) for m in meds if m.source == "rules"}
    out = []
    for m in meds:
        if m.source == "llm":
            if key(m) in seen:
                continue
            seen.add(key(m))
        out.append(m)
    return out


def _per_unit(price: Optional[float], pack: Optional[int]) -> Optional[float]:
    if price is None or not pack:
        return None
    return price / pack


_COUNTABLE_FORMS = ("tablet", "capsule")
_DURATION_RE = re.compile(r"(\d+)\s*(d|day|days|w|wk|wks|week|weeks)\b", re.IGNORECASE)


def _course_days(duration: str) -> Optional[int]:
    m = _DURATION_RE.search(duration or "")
    if not m:
        return None
    n = int(m.group(1))
    return n * 7 if m.group(2).lower().startswith("w") else n


def _savings(comp: Optional[Composition], generic: Optional[GenericProduct],
             timing: Timing, duration: str = "") -> Savings:
    if generic is None or comp is None:
        return Savings()
    if not comp.form.startswith(_COUNTABLE_FORMS):
        return Savings(note="Savings only calculated for tablets and capsules.")
    days = _course_days(duration)
    if days is not None and days < DAYS_PER_MONTH:
        return Savings(note=f"Short course ({days} days), so not counted in monthly savings.")
    brand_unit = _per_unit(comp.brand_price, comp.brand_pack_size)
    gen_unit = _per_unit(generic.mrp, generic.pack_size)
    if brand_unit is None or gen_unit is None:
        return Savings(note="Price unknown, so not counted in savings.")
    if not timing.doses_per_day or timing.needs_confirmation:
        return Savings(note="Dose per day unclear, so not counted in savings.")
    monthly = round((brand_unit - gen_unit) * timing.doses_per_day * DAYS_PER_MONTH, 2)
    return Savings(monthly=monthly, yearly=round(monthly * 12, 2))


def _display(m: MedicineResult) -> str:
    o = m.original
    name = f"{o.brand_name} {o.strength}".strip()
    if m.generic:
        return f"{m.generic.name} (instead of {name})"
    return name


def build_result(extraction: Extraction, llm: Any = None, repo=None) -> Result:
    repo = repo or _get_repo()
    # AI composition guessing is OFF (user decision): Gemini invented compositions for
    # unknown brands in testing. Compositions come only from the verified datasets.
    infer = None
    if not extraction.is_prescription:
        return Result(is_prescription=False,
                      warnings=["This doesn't look like a prescription. Please send a clear photo or PDF."])

    results: list[MedicineResult] = []
    warnings: list[str] = []
    for med in _dedupe(extraction.medicines):
        timing = normalise_timing(med)
        comp = composition_mod.resolve_composition(med, repo, infer)
        match = matcher.find_generic(med, comp, repo)
        conf = med.confidence
        if comp is not None and comp.confidence == "low":
            conf = "low"
        shown_comp = None if comp is not None and comp.confidence == "low" else comp  # never present a guessed variant as fact
        mr = MedicineResult(original=med, composition=shown_comp, generic=match.generic,
                            reason=match.reason, timing=timing, confidence=conf,
                            savings=_savings(comp, match.generic, timing, med.duration))
        results.append(mr)
        label = f"{med.brand_name} {med.strength}".strip()
        if timing.needs_confirmation:
            warnings.append(f"{label}: confirm timing with your pharmacist (prescription says: \"{timing.raw}\").")
        if conf == "low":
            warnings.append(f"{label}: we couldn't read this clearly. Please check it against the prescription.")

    for seg in extraction.unreadable_segments:
        warnings.append("Part of the prescription couldn't be read. Please check it with your pharmacist.")
        break

    schedule: dict[str, list[str]] = {}
    for slot in SLOT_ORDER:
        names = [_display(m) for m in results if any(s.slot == slot for s in m.timing.slots)]
        if names:
            schedule[slot] = names
    unscheduled = [_display(m) for m in results if not m.timing.slots]
    if unscheduled:
        schedule["as_directed"] = unscheduled

    counted = [m.savings for m in results if m.savings.monthly is not None]
    total = Savings()
    if counted:
        monthly = round(sum(s.monthly for s in counted), 2)
        total = Savings(monthly=monthly, yearly=round(monthly * 12, 2))
    excluded = sum(1 for m in results if m.generic and m.savings.monthly is None)
    if excluded:
        total.note = f"{excluded} medicine(s) not counted (short course, non-tablet, or unknown price/dose)."

    log.info("pipeline: medicines=%d generics=%d warnings=%d",
             len(results), sum(1 for m in results if m.generic), len(warnings))
    return Result(is_prescription=True, medicines=results, schedule=schedule,
                  total_savings=total, warnings=warnings)


# --------------------------------------------------------------------------- #
def process_prescription(file_bytes: bytes, mime_type: str, llm: Any = "default", **s3: Any) -> Result:
    llm = default_llm() if llm == "default" else llm
    log.info("pipeline: start mime=%s bytes=%d", mime_type, len(file_bytes))
    extraction = extract(file_bytes, mime_type, llm=llm, **s3)
    return build_result(extraction, llm=llm)


def process_lines(lines: list[OcrLine], llm: Any = "default") -> Result:
    llm = default_llm() if llm == "default" else llm
    return build_result(extract_from_lines(lines, llm=llm), llm=llm)


def process_medicines(meds: list[ExtractedMedicine], repo=None) -> Result:
    """Re-run matching on a (possibly user-corrected) medicine list.

    source == "user" means the patient typed or confirmed the entry, so its extraction
    confidence counts as high. Composition still has to resolve from the dataset and every
    matcher guardrail (exact signature, low composition confidence, strength conflict)
    applies unchanged.
    """
    meds = [m.model_copy(update={"confidence": "high"}) if m.source == "user" else m for m in meds]
    log.info("pipeline: rematch medicines=%d user=%d", len(meds), sum(1 for m in meds if m.source == "user"))
    return build_result(Extraction(is_prescription=True, medicines=meds), repo=repo)


_MIME_BY_EXT = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg",
                "png": "image/png", "webp": "image/webp"}


def process_s3_object(bucket: str, key: str) -> Result:
    import boto3
    obj = boto3.client("s3").get_object(Bucket=bucket, Key=key)
    mime = obj.get("ContentType") or _MIME_BY_EXT.get(key.rsplit(".", 1)[-1].lower(), "application/octet-stream")
    return process_prescription(obj["Body"].read(), mime, s3_bucket=bucket, s3_key=key)
