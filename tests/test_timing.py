import pytest

from pipeline.models import ExtractedMedicine
from pipeline.timing import normalise_timing


def med(pattern="", freq="", food="unspecified", special="", raw="Tab X 10mg"):
    return ExtractedMedicine(
        raw_text=raw, brand_name="X", dose_pattern=pattern, frequency_raw=freq,
        food_relation=food, special_instructions=special,
    )


def slots(t):
    return [(s.slot, s.count) for s in t.slots]


# ---------- dose patterns ----------
def test_pattern_101():
    t = normalise_timing(med("1-0-1"))
    assert slots(t) == [("breakfast", 1.0), ("dinner", 1.0)]
    assert t.doses_per_day == 2 and t.as_directed and not t.needs_confirmation


def test_pattern_111():
    t = normalise_timing(med("1-1-1"))
    assert [s for s, _ in slots(t)] == ["breakfast", "lunch", "dinner"]
    assert t.doses_per_day == 3


def test_pattern_001():
    t = normalise_timing(med("0-0-1"))
    assert slots(t) == [("dinner", 1.0)]
    assert t.doses_per_day == 1


def test_pattern_unicode_half():
    t = normalise_timing(med("½-0-½"))
    assert slots(t) == [("breakfast", 0.5), ("dinner", 0.5)]
    assert t.doses_per_day == 1.0


def test_pattern_slash_half():
    t = normalise_timing(med("1/2-0-1/2"))
    assert slots(t) == [("breakfast", 0.5), ("dinner", 0.5)]


def test_pattern_decimal_half():
    t = normalise_timing(med("0.5-0-0.5"))
    assert slots(t) == [("breakfast", 0.5), ("dinner", 0.5)]


def test_pattern_four_part_bedtime():
    t = normalise_timing(med("1-1-1-1"))
    assert [s for s, _ in slots(t)] == ["breakfast", "lunch", "dinner", "bedtime"]
    assert t.doses_per_day == 4


def test_pattern_four_part_only_bedtime_no_as_directed():
    t = normalise_timing(med("0-0-0-1"))
    assert slots(t) == [("bedtime", 1.0)]
    assert not t.as_directed


def test_pattern_spaces_and_en_dash():
    t = normalise_timing(med("1 – 0 – 1"))
    assert [s for s, _ in slots(t)] == ["breakfast", "dinner"]


def test_pattern_double_dose():
    t = normalise_timing(med("2-0-1"))
    assert slots(t) == [("breakfast", 2.0), ("dinner", 1.0)]
    assert t.doses_per_day == 3


def test_pattern_mixed_fraction_1_and_half():
    t = normalise_timing(med("1½-0-1"))
    assert slots(t)[0] == ("breakfast", 1.5)


def test_pattern_found_in_raw_text():
    t = normalise_timing(med(raw="Tab Telma 40 1-0-1 x 30 days"))
    assert [s for s, _ in slots(t)] == ["breakfast", "dinner"]


def test_date_is_not_a_pattern():
    t = normalise_timing(med(raw="Tab X 10-12-2024"))
    assert t.slots == [] and t.needs_confirmation


# ---------- frequency codes ----------
@pytest.mark.parametrize("code,expected,dpd", [
    ("OD", ["breakfast"], 1),
    ("od", ["breakfast"], 1),
    ("BD", ["breakfast", "dinner"], 2),
    ("B.D.", ["breakfast", "dinner"], 2),
    ("BID", ["breakfast", "dinner"], 2),
    ("TDS", ["breakfast", "lunch", "dinner"], 3),
    ("t.d.s.", ["breakfast", "lunch", "dinner"], 3),
    ("TID", ["breakfast", "lunch", "dinner"], 3),
    ("QID", ["breakfast", "lunch", "dinner", "bedtime"], 4),
])
def test_frequency_codes(code, expected, dpd):
    t = normalise_timing(med(freq=code))
    assert [s for s, _ in slots(t)] == expected
    assert t.doses_per_day == dpd and not t.needs_confirmation


def test_hs():
    t = normalise_timing(med(freq="HS"))
    assert slots(t) == [("bedtime", 1.0)]
    assert not t.as_directed


def test_sos():
    t = normalise_timing(med(freq="SOS"))
    assert slots(t) == [("as_needed", 1.0)]
    assert t.doses_per_day is None and not t.as_directed


def test_prn():
    assert slots(normalise_timing(med(freq="PRN"))) == [("as_needed", 1.0)]


def test_stat():
    t = normalise_timing(med(freq="STAT"))
    assert slots(t) == [("immediately", 1.0)]
    assert t.doses_per_day == 1 and not t.as_directed


@pytest.mark.parametrize("phrase,expected", [
    ("once daily", ["breakfast"]),
    ("once a day", ["breakfast"]),
    ("twice a day", ["breakfast", "dinner"]),
    ("twice daily", ["breakfast", "dinner"]),
    ("thrice a day", ["breakfast", "lunch", "dinner"]),
    ("at night", ["bedtime"]),
    ("before sleep", ["bedtime"]),
])
def test_phrases(phrase, expected):
    t = normalise_timing(med(freq=phrase))
    assert [s for s, _ in slots(t)] == expected
    assert not t.needs_confirmation


def test_od_at_night_is_bedtime():
    t = normalise_timing(med(freq="OD", special="at night"))
    assert slots(t) == [("bedtime", 1.0)]


def test_empty_stomach_defaults_before_breakfast():
    t = normalise_timing(med(special="empty stomach"))
    assert slots(t) == [("before_breakfast", 1.0)]
    assert not t.as_directed


def test_messy_case_and_spaces():
    t = normalise_timing(med(freq="  Bd  ", special="  After   Food "))
    assert slots(t) == [("after_breakfast", 1.0), ("after_dinner", 1.0)]


# ---------- food relation ----------
def test_food_field_before():
    t = normalise_timing(med("1-0-1", food="before_food"))
    assert [s for s, _ in slots(t)] == ["before_breakfast", "before_dinner"]
    assert not t.as_directed


def test_food_field_after():
    t = normalise_timing(med("1-1-1", food="after_food"))
    assert [s for s, _ in slots(t)] == ["after_breakfast", "after_lunch", "after_dinner"]


def test_food_with_food_plain_not_as_directed():
    t = normalise_timing(med("1-0-1", food="with_food"))
    assert [s for s, _ in slots(t)] == ["breakfast", "dinner"]
    assert not t.as_directed


def test_food_ac_pc_in_frequency():
    assert slots(normalise_timing(med(freq="OD AC")))[0][0] == "before_breakfast"
    assert slots(normalise_timing(med(freq="BD P.C.")))[0][0] == "after_breakfast"


def test_food_text_before_and_after_meals():
    t = normalise_timing(med("1-0-1", special="before food"))
    assert slots(t)[0][0] == "before_breakfast"
    t = normalise_timing(med("1-0-1", special="after meals"))
    assert slots(t)[0][0] == "after_breakfast"


def test_food_in_raw_text():
    t = normalise_timing(med(raw="Tab Y 1-0-1 after food"))
    assert [s for s, _ in slots(t)] == ["after_breakfast", "after_dinner"]


def test_hindi_after():
    t = normalise_timing(med("1-0-1", special="khane ke baad"))
    assert [s for s, _ in slots(t)] == ["after_breakfast", "after_dinner"]


def test_hindi_before():
    t = normalise_timing(med("1-1-1", special="Khane se pehle"))
    assert [s for s, _ in slots(t)] == ["before_breakfast", "before_lunch", "before_dinner"]


def test_hindi_night():
    t = normalise_timing(med(special="raat ko"))
    assert slots(t) == [("bedtime", 1.0)]


def test_food_does_not_affect_bedtime_or_sos():
    assert slots(normalise_timing(med(freq="HS", food="after_food"))) == [("bedtime", 1.0)]
    assert slots(normalise_timing(med(freq="SOS", food="before_food"))) == [("as_needed", 1.0)]


def test_conflicting_food_words_flag():
    t = normalise_timing(med("1-0-1", special="before food after food"))
    assert t.needs_confirmation


# ---------- conflicts ----------
def test_pattern_wins_over_conflicting_frequency():
    t = normalise_timing(med("1-0-1", freq="TDS"))
    assert [s for s, _ in slots(t)] == ["breakfast", "dinner"]
    assert t.needs_confirmation


def test_pattern_and_matching_frequency_no_flag():
    t = normalise_timing(med("1-0-1", freq="BD"))
    assert not t.needs_confirmation
    t = normalise_timing(med("0-0-1", freq="OD"))
    assert not t.needs_confirmation


def test_pattern_with_sos_flags():
    t = normalise_timing(med("1-0-1", freq="SOS"))
    assert t.needs_confirmation and [s for s, _ in slots(t)] == ["breakfast", "dinner"]


# ---------- unparseable / raw ----------
def test_unparseable():
    t = normalise_timing(med(raw="Tab Mystery 10mg", special="as advised"))
    assert t.slots == [] and t.needs_confirmation
    assert t.doses_per_day is None and not t.as_directed


def test_all_zero_pattern_unparseable():
    t = normalise_timing(med("0-0-0"))
    assert t.slots == [] and t.needs_confirmation


def test_two_part_pattern_unparseable():
    t = normalise_timing(med("1-0"))
    assert t.slots == [] and t.needs_confirmation


def test_empty_everything():
    t = normalise_timing(med(raw=""))
    assert t.slots == [] and t.needs_confirmation and t.raw == ""


def test_raw_always_kept():
    r = "  Tab Telma 40  1-0-1 AF "
    assert normalise_timing(med("1-0-1", raw=r)).raw == r
    assert normalise_timing(med(raw="junk ???")).raw == "junk ???"
