"""End-to-end tests on synthetic fixtures with the seed dataset (offline, no LLM)."""
import json
from pathlib import Path

import pytest

from pipeline.core import _dedupe, process_lines
from pipeline.formatters import WA_LIMIT, format_web, format_whatsapp
from pipeline.models import DISCLAIMER, ExtractedMedicine
from pipeline.ocr import OcrLine

FIX = Path(__file__).parent / "fixtures"


def _run(n):
    lines = [OcrLine(**d) for d in json.loads((FIX / f"rx_sample_{n}.ocr.json").read_text())]
    return process_lines(lines, llm=None)


@pytest.mark.parametrize("n", [1, 2, 3, 4])
def test_samples_run_end_to_end(n):
    r = _run(n)
    assert r.is_prescription and r.medicines
    assert r.disclaimer == DISCLAIMER
    chunks = format_whatsapp(r)
    assert all(len(c) <= WA_LIMIT for c in chunks)
    assert DISCLAIMER in chunks[-1]
    assert format_web(r)["disclaimer"] == DISCLAIMER


def test_sr_never_swapped_for_plain():
    for n in [1, 2, 3, 4]:
        for m in _run(n).medicines:
            if " SR" in m.original.brand_name.upper() and m.generic:
                assert "release" in m.generic.name.lower() or "sr" in m.generic.name.lower()


def test_unknown_brand_kept_and_dose_unchanged():
    r = _run(4)
    unknown = [m for m in r.medicines if m.original.brand_name.startswith("Fakemox")]
    assert unknown and unknown[0].generic is None
    o = unknown[0].original
    assert o.dose_pattern or o.frequency_raw  # original instructions preserved
    assert unknown[0].timing.raw == o.raw_text


def test_low_confidence_never_substituted():
    for n in [1, 2, 3, 4]:
        for m in _run(n).medicines:
            if m.confidence == "low":
                assert m.generic is None


def test_dedupe_drops_repeat():
    a = ExtractedMedicine(raw_text="x", brand_name="Telma", strength="40 mg")
    b = ExtractedMedicine(raw_text="y", brand_name="telma", strength="40mg", source="llm")
    assert len(_dedupe([a, b])) == 1


def test_not_prescription():
    r = process_lines([OcrLine(text="Grocery list: milk, eggs", confidence=99, page=1, top=0.1, left=0.1)], llm=None)
    assert not r.is_prescription
    assert "prescription" in format_whatsapp(r)[0]


def test_dedupe_keeps_rules_repeats_with_different_timing():
    a = ExtractedMedicine(raw_text="x", brand_name="Glycomet", strength="500 mg", dose_pattern="1-0-0")
    b = ExtractedMedicine(raw_text="y", brand_name="Glycomet", strength="500 mg", dose_pattern="0-0-1")
    assert len(_dedupe([a, b])) == 2


def test_course_days():
    from pipeline.core import _course_days
    assert _course_days("5 days") == 5 and _course_days("x 2 wks") == 14 and _course_days("cont.") is None
