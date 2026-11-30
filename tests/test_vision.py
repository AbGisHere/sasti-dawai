"""Vision fallback policy: trigger, grounding, merge. No network; the llm is a fake object."""
import json

import pytest

from pipeline import llm as real_llm
from pipeline import vision
from pipeline.extract import extract
from pipeline.models import ExtractedMedicine
from pipeline.ocr import OcrLine


def line(text, conf=97.0, top=0.0, left=0.0):
    return OcrLine(text=text, confidence=conf, top=top, left=left)


def vmed(brand, **kw):
    kw.setdefault("raw_text", brand)
    kw.setdefault("confidence", "medium")
    kw.setdefault("source", "vision")
    return ExtractedMedicine(brand_name=brand, **kw)


class FakeLlm:
    def __init__(self, vision_meds=None, structure_meds=None):
        self.vision_meds = vision_meds or []
        self.structure_meds = structure_meds or []
        self.vision_calls = 0
        self.structure_calls = []

    def transcribe_image(self, file_bytes, mime_type):
        self.vision_calls += 1
        return list(self.vision_meds)

    def structure_lines(self, texts):
        self.structure_calls.append(texts)
        return list(self.structure_meds)


def ocr(lines):
    return lambda b, m, **kw: lines


CLEAN = [line("Tab Telma 40 mg 1-0-1 after food x 30 days"), line("Tab Glycomet 500 mg BD")]


# ------------------------------------------------------------------ trigger
def test_clean_ocr_does_not_call_vision():
    fake = FakeLlm([vmed("Telma")])
    e = extract(b"x", "image/jpeg", ocr_fn=ocr(CLEAN), llm=fake)
    assert fake.vision_calls == 0 and [m.source for m in e.medicines] == ["rules", "rules"]


def test_llm_none_never_uses_vision():
    e = extract(b"x", "image/jpeg", ocr_fn=ocr([line("zzz", 20)]), llm=None)
    assert e.medicines == []


def test_llm_without_vision_support_is_fine():
    e = extract(b"x", "image/jpeg", ocr_fn=ocr([line("zzz", 20)]), llm=lambda texts: [])
    assert e.medicines == []


def test_trigger_low_mean_confidence():
    lines = [line("Tab Telma 40 mg 1-0-1", 85), line("Tab Glycomet 500 mg BD", 85), line("blah", 60)]
    assert vision.should_use_vision(lines, [object()], [], []) is True
    assert vision.should_use_vision(CLEAN, [object()], [], []) is False


def test_trigger_zero_medicines_and_empty_ocr():
    assert vision.should_use_vision([line("Dr Sharma, MBBS", 99)], [], [], []) is True
    assert vision.should_use_vision([], [], [], []) is True


def test_trigger_two_unplaced_lines():
    lines = [line("x", 99)] * 3
    assert vision.should_use_vision(lines, [object()], [line("a")], []) is False
    assert vision.should_use_vision(lines, [object()], [line("a")], ["b"]) is True
    assert vision.should_use_vision(lines, [object()], [], ["a", "b"]) is True


def test_vision_called_once_when_triggered():
    fake = FakeLlm([vmed("Hairfact Gympat", dose_pattern="0-0-2")])
    lines = [line("Hairfact Gympat", 45), line("Dr Sharma", 99)]
    extract(b"x", "image/jpeg", ocr_fn=ocr(lines), llm=fake)
    assert fake.vision_calls == 1


def test_vision_failure_falls_back_to_rules_and_text_llm():
    class Boom(FakeLlm):
        def transcribe_image(self, *a):
            raise RuntimeError("boom")

    fake = Boom()
    e = extract(b"x", "image/jpeg", ocr_fn=ocr([line("zzz", 20)]), llm=fake)
    assert e.medicines == []  # no raise


# ------------------------------------------------------------------ grounding / cap
def test_grounded_capped_medium_ungrounded_low():
    lines = [line("Hairfact Gympat tab", 40)]
    got = vision.ground([vmed("Hairfact Gympat", confidence="high"), vmed("Invented Drug", confidence="high")], lines)
    assert [(m.brand_name, m.confidence, m.source) for m in got] == [
        ("Hairfact Gympat", "medium", "vision"), ("Invented Drug", "low", "vision")]


def test_grounding_fuzzy_garbled_ocr_and_low_stays_low():
    lines = [line("Hairfect Gympat", 35)]
    got = vision.ground([vmed("Hairfact Gympat"), vmed("Hairfact Gympat", confidence="low")], lines)
    assert [m.confidence for m in got] == ["medium", "low"]


def test_near_empty_ocr_everything_low():
    got = vision.ground([vmed("Hairfact Gympat")], [])
    assert got[0].confidence == "low"
    got = vision.ground([vmed("Hairfact")], [line("~", 10)])
    assert got[0].confidence == "low"


def test_extract_applies_grounding_end_to_end():
    fake = FakeLlm([vmed("Hairfact Gympat", confidence="high"), vmed("Zzqxv Inventum")])
    e = extract(b"x", "image/jpeg", ocr_fn=ocr([line("Hairfact Gympat", 45), line("0-0-2 x", 40)]), llm=fake)
    by = {m.brand_name: m for m in e.medicines}
    assert by["Hairfact Gympat"].confidence == "medium" and by["Zzqxv Inventum"].confidence == "low"
    assert all(m.source == "vision" for m in e.medicines)
    assert e.is_prescription


# ------------------------------------------------------------------ merge
def test_merge_keeps_rules_item_and_fills_empty_fields():
    rules = ExtractedMedicine(raw_text="Tab Telma 40 mg", brand_name="Telma", strength="40 mg", form="tablet",
                              confidence="high", source="rules")
    v = vmed("Telma", dose_pattern="1-0-1", frequency_raw="OD", duration="30 days", food_relation="after_food",
             strength="80 mg")
    out = vision.merge([rules], [v])
    assert len(out) == 1
    m = out[0]
    assert m.source == "rules" and m.confidence == "high" and m.strength == "40 mg"  # rules value wins
    assert (m.dose_pattern, m.frequency_raw, m.duration, m.food_relation) == ("1-0-1", "OD", "30 days", "after_food")


def test_merge_does_not_overwrite_rules_fields():
    rules = ExtractedMedicine(raw_text="r", brand_name="Telma", dose_pattern="1-0-1", confidence="high")
    out = vision.merge([rules], [vmed("Telma", dose_pattern="0-0-2")])
    assert out[0].dose_pattern == "1-0-1"


def test_merge_replaces_low_rules_match_and_keeps_unseen_rules():
    garbled = ExtractedMedicine(raw_text="r", brand_name="Hairfect Gympt", confidence="low", source="rules")
    unseen = ExtractedMedicine(raw_text="r", brand_name="Glycomet", confidence="high", source="rules")
    out = vision.merge([garbled, unseen], [vmed("Hairfact Gympat", dose_pattern="0-0-2"), vmed("Ketoral")])
    assert [(m.brand_name, m.source) for m in out] == [
        ("Hairfact Gympat", "vision"), ("Ketoral", "vision"), ("Glycomet", "rules")]


def test_merge_collapses_duplicate_vision_entries():
    rules = ExtractedMedicine(raw_text="r", brand_name="Telma", confidence="high")
    out = vision.merge([rules], [vmed("Telma"), vmed("Telma", dose_pattern="1-0-1")])
    assert len(out) == 1


def test_extract_merge_end_to_end_and_no_double_llm_call():
    # rules read Telma cleanly (high) but the page mean is low and two lines are unreadable
    lines = [line("Tab Telma 40 mg BD", 99), line("Tab Foo Bar 10 mg 1-0-0", 55),
             line("garbled one", 30), line("garbled two", 25)]
    fake = FakeLlm([vmed("Telma", dose_pattern="1-0-1"), vmed("Foo Bar", dose_pattern="1-0-0")])
    e = extract(b"x", "image/jpeg", ocr_fn=ocr(lines), llm=fake)
    assert fake.vision_calls == 1
    assert fake.structure_calls == []   # vision covered the unparsed line
    telma = next(m for m in e.medicines if m.brand_name == "Telma")
    assert telma.source == "rules" and telma.confidence == "high" and telma.dose_pattern == "1-0-1"
    assert any(m.brand_name == "Foo Bar" for m in e.medicines)


def test_uncovered_unparsed_lines_still_get_one_structure_call():
    # "Telmisartan forty mg" cannot be parsed by rules; vision returns something unrelated
    lines = [line("Tab Telmisartan forty mg", 85), line("junk", 30)]
    fake = FakeLlm([vmed("Hairfact")], structure_meds=[])
    extract(b"x", "image/jpeg", ocr_fn=ocr(lines), llm=fake)
    assert fake.vision_calls == 1 and len(fake.structure_calls) == 1


def test_vision_empty_result_uses_normal_text_llm_path():
    lines = [line("Tab Telmisartan forty mg", 85)]
    fake = FakeLlm([])
    e = extract(b"x", "image/jpeg", ocr_fn=ocr(lines), llm=fake)
    assert fake.vision_calls == 1 and len(fake.structure_calls) == 1 and e.medicines == []


# ------------------------------------------------------------------ real llm module, mocked transport
def test_real_llm_module_end_to_end(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    real_llm.reset_caches()
    calls = []

    def transport(url, headers, body):
        calls.append(body)
        payload = {"medicines": [
            {"raw_text": "Hairfact Gympat 0-0-2 x 4 months", "brand_name": "Hairfact Gympat", "dose_pattern": "0-0-2",
             "duration": "4 months", "confidence": "high"}]}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}

    real_llm.set_transport(transport)
    try:
        e = extract(b"x", "image/jpeg", ocr_fn=ocr([line("Hairfact Gympat", 45)]), llm=real_llm)
    finally:
        real_llm.set_transport(None)
        real_llm.reset_caches()
    assert len(calls) == 1 and "thinkingConfig" not in json.dumps(calls[0])
    m = e.medicines[0]
    assert (m.source, m.confidence, m.dose_pattern, m.duration) == ("vision", "medium", "0-0-2", "4 months")
