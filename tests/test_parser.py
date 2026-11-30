import json
from pathlib import Path

import pytest

from pipeline.extract import extract, extract_from_lines
from pipeline.ocr import OcrLine
from pipeline.parser import parse_lines

FIX = Path(__file__).parent / "fixtures"


def L(*items):
    out = []
    for it in items:
        text, conf = (it, 99.0) if isinstance(it, str) else it
        out.append(OcrLine(text=text, confidence=conf))
    return out


def one(text, conf=99.0):
    meds, unparsed, unreadable = parse_lines(L((text, conf)))
    assert len(meds) == 1, (meds, unparsed, unreadable)
    return meds[0]


def test_basic_line_all_fields():
    m = one("Tab Telma 40 mg 1-0-1 after food x 30 days")
    assert (m.brand_name, m.strength, m.form) == ("Telma", "40 mg", "tablet")
    assert m.dose_pattern == "1-0-1"
    assert m.food_relation == "after_food"
    assert m.duration == "30 days"
    assert m.confidence == "high" and m.source == "rules"


@pytest.mark.parametrize("text,strength", [
    ("Tab Telma 40 1-0-1", "40"),
    ("Tab Telma 40mg 1-0-1", "40mg"),
    ("Tab Glycomet 500 mg BD", "500 mg"),
    ("Tab Thyronorm 0.5g OD", "0.5g"),
    ("Syp Sample 5mg/5ml TDS", "5mg/5ml"),
    ("Oint Sample 1% BD", "1%"),
    ("Tab Telma-H 40/12.5 OD", "40/12.5"),
])
def test_strength_variants(text, strength):
    assert one(text).strength == strength


@pytest.mark.parametrize("pattern", ["1-0-1", "½-0-½", "1/2-0-1/2", "0.5-0-0.5", "1-1-1-1", "0-0-1"])
def test_dose_patterns(pattern):
    assert one("Tab Pan 40 " + pattern).dose_pattern == pattern


def test_spaced_dose_pattern_is_compacted():
    assert one("Tab Zyntrol 20 mg 1 - 0 - 1").dose_pattern == "1-0-1"


@pytest.mark.parametrize("code", ["OD", "BD", "BID", "TDS", "TID", "QID", "HS", "SOS", "PRN", "STAT", "B.D.", "T.D.S.", "o.d."])
def test_frequency_codes(code):
    m = one("Tab Pan 40 " + code)
    assert m.frequency_raw.lower() == code.lower()


@pytest.mark.parametrize("phrase,rel", [
    ("AC", "before_food"), ("PC", "after_food"), ("before food", "before_food"),
    ("after food", "after_food"), ("with food", "with_food"), ("empty stomach", "before_food"),
    ("khane ke baad", "after_food"), ("khane se pehle", "before_food"),
])
def test_food_relation(phrase, rel):
    assert one("Tab Pan 40 1-0-0 " + phrase).food_relation == rel


@pytest.mark.parametrize("phrase,dur", [
    ("x 30 days", "30 days"), ("for 1 month", "1 month"), ("x 2 wks", "2 wks"),
    ("1M", "1M"), ("cont.", "cont"),
])
def test_duration(phrase, dur):
    assert one("Tab Pan 40 1-0-0 " + phrase).duration == dur


@pytest.mark.parametrize("text,brand", [
    ("Tab Glycomet SR 500 BD", "Glycomet SR"),
    ("Tab Glycomet 500 SR BD", "Glycomet SR"),
    ("Tab Telma-H 40 OD", "Telma-H"),
    ("Tab Ecosprin AV 75 OD", "Ecosprin AV"),
    ("Tab Dolo 650 SOS", "Dolo"),
    ("1) Pan 40 1-0-0", "Pan"),
    ("T. Pan 40 1-0-0", "Pan"),
    ("Cap Fakemox 500mg tds", "Fakemox"),
])
def test_brand_and_suffix(text, brand):
    assert one(text).brand_name == brand


def test_forms():
    assert one("Cap Fakemox 500mg TDS").form == "capsule"
    assert one("Syp Sample-Cough 5mg/5ml TDS").form == "syrup"
    assert one("Inj Sample 500 mg OD").form == "injection"


def test_syrup_volume_is_dose_not_strength():
    m = one("Syp Ascoril 5 ml TDS")
    assert m.strength == "" and "5 ml" in m.special_instructions


def test_two_line_medicine():
    meds, unparsed, unreadable = parse_lines(L("Tab Telma-H 40/12.5", "1-0-0 before food x 1 month"))
    assert len(meds) == 1 and not unparsed and not unreadable
    m = meds[0]
    assert m.strength == "40/12.5" and m.dose_pattern == "1-0-0"
    assert m.food_relation == "before_food" and m.duration == "1 month"
    assert "x 1 month" in m.raw_text


def test_two_line_strength_on_second_line():
    meds, _, _ = parse_lines(L("Tab Glycomet", "500 mg 1-0-1"))
    assert meds[0].strength == "500 mg" and meds[0].dose_pattern == "1-0-1"


def test_headers_footers_ignored():
    meds, unparsed, unreadable = parse_lines(L(
        "Dr. Fakename Testington, MBBS, MD",
        "Imaginary Clinic, 12 Nowhere Road",
        "Reg. No: XX-00000    Ph: 0000000000",
        "Date: 12/03/2025",
        "Name: Test Patient One    Age/Sex: 54/M",
        "Signature: ____",
        "Rx",
        "Tab Pan 40 1-0-0",
    ))
    assert [m.brand_name for m in meds] == ["Pan"]
    assert not unparsed and not unreadable


def test_date_is_not_dose_pattern():
    meds, _, _ = parse_lines(L("Date: 12-03-2025"))
    assert meds == []


def test_confidence_levels():
    assert one("Tab Telma 40 mg 1-0-1", 97).confidence == "high"
    assert one("Tab Telma 40 mg 1-0-1", 85).confidence == "medium"
    assert one("Tab Telma 40 mg 1-0-1", 70).confidence == "low"


def test_confidence_is_min_over_lines():
    meds, _, _ = parse_lines(L(("Tab Telma 40 mg", 99), ("1-0-1 x 30 days", 82)))
    assert meds[0].confidence == "medium"


def test_missing_strength_or_instructions_caps_at_medium():
    assert one("Tab Telma 1-0-1", 99).confidence == "medium"
    assert one("Tab Telma 40", 99).confidence == "medium"  # no dose / frequency


def test_numbered_list_and_multiple_per_line():
    meds, _, _ = parse_lines(L("1) Telma 40 1-0-1", "2) Tab Pan 40 OD"))
    assert [m.brand_name for m in meds] == ["Telma", "Pan"]
    meds, _, _ = parse_lines(L("Cap Fakemox 500mg tds x 5 days, Tab Pan 40 OD"))
    assert [m.brand_name for m in meds] == ["Fakemox", "Pan"]


def test_unparsed_candidate_goes_to_llm_list():
    meds, unparsed, unreadable = parse_lines(L("Tab Telmisartan forty mg once a day"))
    assert meds == [] and [u.text for u in unparsed] == ["Tab Telmisartan forty mg once a day"]


def test_very_low_confidence_candidate_is_unreadable_not_llm():
    meds, unparsed, unreadable = parse_lines(L(("Tab ####", 30)))
    assert meds == [] and unparsed == [] and unreadable == ["Tab ####"]


def test_garbled_low_confidence_line_unreadable():
    meds, unparsed, unreadable = parse_lines(L("Tab Pan 40 OD", ("T@b Pan4O 1-0-?", 41)))
    assert len(meds) == 1 and meds[0].dose_pattern == "" and unreadable == ["T@b Pan4O 1-0-?"]


def test_no_unit_normalisation():
    m = one("Tab Thyronorm 50 mcg 1-0-0")
    assert m.strength == "50 mcg"  # raw, not "50 mcg" -> µg etc.


# ---------------------------------------------------------------- fixtures / extract
def load(n):
    return [OcrLine(**d) for d in json.loads((FIX / f"rx_sample_{n}.ocr.json").read_text())]


@pytest.mark.skipif(not (FIX / "rx_sample_1.ocr.json").exists(), reason="run scripts/make_samples.py")
def test_fixture_samples():
    exp = {1: 3, 2: 3, 3: 5, 4: 5}
    for n, count in exp.items():
        e = extract_from_lines(load(n))
        assert e.is_prescription and len(e.medicines) == count, n
    e2 = extract_from_lines(load(2))
    assert e2.unreadable_segments == ["T@b Pan4O 1-0-?"]
    assert [m.brand_name for m in e2.medicines] == ["Telma-H", "Thyronorm", "Glycomet SR"]


def test_not_a_prescription():
    e = extract_from_lines(L("Invoice 1234", "Thank you for shopping"))
    assert not e.is_prescription and e.medicines == []


def test_extract_uses_ocr_fn_and_llm_fallback_only_for_unparsed():
    calls = []

    def fake_ocr(b, mime, **kw):
        assert kw == {"s3_bucket": "b", "s3_key": "k"}
        return L("Tab Pan 40 OD", "Tab Telmisartan forty mg once a day")

    def fake_llm(texts):
        calls.append(texts)
        from pipeline.models import ExtractedMedicine
        return [ExtractedMedicine(raw_text=texts[0], brand_name="Telmisartan", strength="40 mg",
                                  confidence="high", source="llm")]

    e = extract(b"x", "image/png", ocr_fn=fake_ocr, llm=fake_llm, s3_bucket="b", s3_key="k")
    assert calls == [["Tab Telmisartan forty mg once a day"]]
    assert [m.source for m in e.medicines] == ["rules", "llm"]
    assert e.medicines[1].confidence == "medium"  # capped


def test_unparsed_without_llm_becomes_unreadable():
    e = extract_from_lines(L("Tab Telmisartan forty mg once a day"))
    assert e.medicines == [] and e.unreadable_segments == ["Tab Telmisartan forty mg once a day"]


def test_llm_failure_never_raises():
    def boom(texts):
        raise RuntimeError("x")
    e = extract_from_lines(L("Tab Telmisartan forty mg once a day"), llm=boom)
    assert e.medicines == [] and len(e.unreadable_segments) == 1


# ---------------------------------------------------------------- parser <-> LLM handoff
def test_continuation_after_unparsed_candidate_is_sent_together():
    seen = []

    def fake_llm(texts):
        seen.append(texts)
        from pipeline.models import ExtractedMedicine
        return [ExtractedMedicine(raw_text=texts[0], brand_name="Telmisartan", confidence="high", source="llm")]

    e = extract_from_lines(L("Tab Telmisartan forty mg", "1-0-0 after food x 30 days"), llm=fake_llm)
    assert len(seen) == 1 and len(seen[0]) == 1
    assert "Telmisartan forty mg" in seen[0][0] and "x 30 days" in seen[0][0]
    assert len(e.medicines) == 1 and e.unreadable_segments == []


def test_partial_llm_recovery_keeps_other_lines_as_unreadable_and_caps_per_line():
    def fake_llm(texts):
        from pipeline.models import ExtractedMedicine
        return [ExtractedMedicine(raw_text="", brand_name="Telmisartan", confidence="high", source="llm")]

    e = extract_from_lines(L(
        ("Tab Telmisartan forty mg", 97),
        ("Tab Metformin five hundred mg", 70),
        ("Tab Amlodipine five mg", 90),
    ), llm=fake_llm)
    assert [m.brand_name for m in e.medicines] == ["Telmisartan"]
    assert e.medicines[0].confidence == "medium"  # not dragged to low by the 70 line
    assert sorted(e.unreadable_segments) == ["Tab Amlodipine five mg", "Tab Metformin five hundred mg"]


def test_is_prescription_true_when_only_unparsed_candidates():
    e = extract_from_lines(L("Tab Telmisartan forty mg once a day"))
    assert e.is_prescription


# ------------------------------------------------------------------ geometry linking
def G(text, top, left, conf=90.0, page=1):
    return OcrLine(text=text, confidence=conf, top=top, left=left, page=page)


def test_geometry_links_handwritten_dose_and_duration():
    # junk line in reading order breaks sequential continuation; dose lines are low-confidence
    lines = [
        G("Tab. Hairfact Gympat", 0.45, 0.10, 97),
        G("~~ y", 0.46, 0.30, 30),
        G("4 months", 0.47, 0.80, 52),
        G("0-0-2 x", 0.48, 0.60, 55),
    ]
    meds, unparsed, unreadable = parse_lines(lines)
    assert len(meds) == 1
    m = meds[0]
    assert m.brand_name == "Hairfact Gympat" and m.form == "tablet"
    assert m.dose_pattern == "0-0-2" and m.duration == "4 months"
    assert m.confidence == "low"  # linked from shaky lines: user must verify
    assert "0-0-2 x" not in unreadable and "4 months" not in unreadable


def test_geometry_same_row_to_the_right():
    lines = [G("Tab Foo 10 mg", 0.30, 0.05, 95), G("junk", 0.31, 0.4, 20), G("1-0-1", 0.30, 0.7, 70)]
    m = parse_lines(lines)[0][0]
    assert m.dose_pattern == "1-0-1"


def test_geometry_too_far_below_not_linked():
    lines = [G("Tab. Hairfact Gympat", 0.20, 0.1, 97), G("junk", 0.22, 0.3, 20), G("0-0-2 x", 0.60, 0.6, 55)]
    meds, _, unreadable = parse_lines(lines)
    assert meds[0].dose_pattern == "" and "0-0-2 x" in unreadable


def test_geometry_goes_to_nearest_medicine_above():
    lines = [
        G("Tab Aaaa 10 mg", 0.20, 0.1, 95), G("Tab Bbbb 20 mg", 0.30, 0.1, 95),
        G("junk", 0.31, 0.4, 20), G("0-1-0", 0.33, 0.5, 60),
    ]
    meds = parse_lines(lines)[0]
    assert meds[0].dose_pattern == "" and meds[1].dose_pattern == "0-1-0"


def test_geometry_does_not_overwrite_existing_fields():
    lines = [G("Tab Foo 10 mg 1-0-1", 0.30, 0.05, 95), G("junk", 0.31, 0.4, 20), G("0-0-2", 0.33, 0.5, 60)]
    assert parse_lines(lines)[0][0].dose_pattern == "1-0-1"


def test_geometry_ignored_without_coordinates_or_very_low_conf():
    lines = [L(("Tab Foo 10 mg", 95), ("junk", 20), ("0-0-2", 60))]
    assert parse_lines(lines[0])[0][0].dose_pattern == ""      # no geometry (top=left=0)
    lines = [G("Tab Foo 10 mg", 0.30, 0.05, 95), G("junk", 0.31, 0.4, 20), G("0-0-2", 0.33, 0.5, 20)]
    assert parse_lines(lines)[0][0].dose_pattern == ""         # below GEO_MIN_CONF


def test_geometry_spec_example_without_junk():
    lines = [G("Tab. Hairfact Gympat", 0.45, 0.1, 97), G("0-0-2 x", 0.48, 0.6, 90), G("4 months", 0.47, 0.8, 90)]
    m = parse_lines(lines)[0][0]
    assert (m.dose_pattern, m.duration) == ("0-0-2", "4 months")
