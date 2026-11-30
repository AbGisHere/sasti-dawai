from pipeline.composition import fuzzy_family, resolve_composition
from pipeline.repository import LocalJsonRepository
from tests._fixtures import BRANDS, brand, comp, med, repo


def salts(c):
    return sorted((x.salt, x.strength_value, x.strength_unit) for x in c.components)


def test_exact_variant_high_confidence():
    c = resolve_composition(med("Telma 40"), repo())
    assert c.source == "dataset" and c.confidence == "high"
    assert salts(c) == [("telmisartan", 40.0, "mg")]
    assert c.form == "tablet" and c.matched_brand == "Telma 40 Tablet"


def test_brand_plus_written_strength_picks_variant():
    c = resolve_composition(med("Telma", strength="80 mg"), repo())
    assert c.confidence == "high" and salts(c) == [("telmisartan", 80.0, "mg")]


def test_variant_name_without_number():
    c = resolve_composition(med("Telma H"), repo())
    assert c.confidence == "high"
    assert salts(c) == [("hydrochlorothiazide", 12.5, "mg"), ("telmisartan", 40.0, "mg")]
    c80 = resolve_composition(med("Telma H 80"), repo())
    assert ("telmisartan", 80.0, "mg") in salts(c80) and c80.confidence == "high"


def test_ambiguous_variant_is_low_confidence():
    c = resolve_composition(med("Telma"), repo())          # 20 / 40 / 80 all fit
    assert c is not None and c.confidence == "low"
    # both 40/12.5 and 80/12.5 present, no name match: "12.5 mg" doesn't disambiguate
    c3 = resolve_composition(med("Telma-H", strength="12.5mg"), LocalJsonRepository(
        brands=[brand("Telma-H 40 Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Hydrochlorothiazide", "12.5mg"))),
                brand("Telma-H 80 Tablet", "tablet", comp(("Telmisartan", "80mg"), ("Hydrochlorothiazide", "12.5mg")))],
        generics=[]))
    assert c3.confidence == "low"


def test_duplicate_packs_are_not_ambiguous():
    r = LocalJsonRepository(brands=[
        brand("Telma H Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Hydrochlorothiazide", "12.5mg")), 530, 30),
        brand("Telma H Tablet", "tablet", comp(("Telmisartan", "40mg"), ("Hydrochlorothiazide", "12.5mg")), 290, 15),
    ], generics=[])
    c = resolve_composition(med("Telma H"), r)
    assert c.confidence == "high"
    assert c.brand_pack_size == 30          # cheaper per unit (17.67 vs 19.33)


def test_written_strength_conflict_blocks():
    c = resolve_composition(med("Telma 40", strength="80 mg"), repo())
    assert c is not None and c.confidence == "low"
    # "Telma H" names the 40/12.5 variant; "80 mg" contradicts it and only covers one salt
    c2 = resolve_composition(med("Telma H", strength="80 mg"), repo())
    assert c2.confidence == "low"
    # ...but a written strength covering every salt may select the other variant
    c5 = resolve_composition(med("Telma H", strength="80/12.5 mg"), repo())
    assert c5.confidence == "high" and ("telmisartan", 80.0, "mg") in salts(c5)
    c4 = resolve_composition(med("Telma H 40", strength="80 mg"), repo())
    assert c4.confidence == "low"
    c3 = resolve_composition(med("Thyronorm 50", strength="100 mcg"), repo())
    assert c3.confidence == "low"


def test_unitless_number_matches_labelled_unit():
    c = resolve_composition(med("Thyronorm 50"), repo())
    assert c.confidence == "high" and salts(c) == [("levothyroxine", 50.0, "mcg")]


def test_release_type_from_prescription_must_match():
    ir = resolve_composition(med("Glycomet 500"), repo())
    assert ir.form == "tablet" and ir.confidence == "high"
    sr = resolve_composition(med("Glycomet SR 500"), repo())
    assert sr.form == "tablet_sr" and sr.confidence == "high"
    # SR written in the form field but the 'glycomet' family has only IR rows -> block
    bad = resolve_composition(med("Glycomet 500", form="SR tablet"), repo())
    assert bad.confidence == "low"


def test_brand_defined_release_is_kept():
    c = resolve_composition(med("Glycomet GP 1"), repo())
    assert c.form == "tablet_pr" and c.confidence == "high"
    assert salts(c) == [("glimepiride", 1.0, "mg"), ("metformin", 500.0, "mg")]


def test_form_conflict_is_low():
    c = resolve_composition(med("Telma 40", form="syrup"), repo())
    assert c.confidence == "low"


def test_fuzzy_typo_is_medium():
    c = resolve_composition(med("Thyronorrm 50"), repo())
    assert c is not None and c.source == "dataset_fuzzy" and c.confidence == "medium"


def test_fuzzy_does_not_absorb_suffix_H():
    only_h = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Telma H")], generics=[])
    assert resolve_composition(med("Telma", strength="40 mg"), only_h) is None
    assert fuzzy_family("telma", only_h) is None
    # glued suffix: 'TelmaH' must not become plain 'telma'
    only_plain = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Telma 40")], generics=[])
    assert resolve_composition(med("TelmaH"), only_plain) is None
    assert resolve_composition(med("Telma H"), only_plain) is None


def test_fuzzy_does_not_absorb_suffix_AM():
    assert fuzzy_family("telmaam", repo()) is None             # glued suffix never reaches 'telma'
    only_am = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Telma-AM T")], generics=[])
    assert resolve_composition(med("Telma", strength="40 mg"), only_am) is None
    only_plain = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Telma 40")], generics=[])
    assert resolve_composition(med("Telma AM"), only_plain) is None
    assert resolve_composition(med("TelmaAM"), only_plain) is None


def test_fuzzy_does_not_absorb_glycomet_gp():
    only_plain = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Glycomet 500 T")], generics=[])
    assert resolve_composition(med("Glycomet GP 1"), only_plain) is None
    only_gp = LocalJsonRepository(brands=[b for b in BRANDS if b["brand"].startswith("Glycomet-GP")], generics=[])
    assert resolve_composition(med("Glycomet", strength="500 mg"), only_gp) is None


def test_untrustworthy_row_is_low():
    c = resolve_composition(med("Telma AM H 40"), repo())
    assert c is not None and c.confidence == "low"


def test_unknown_brand_without_ai_is_none():
    assert resolve_composition(med("Zzyzx 10"), repo()) is None


# ---------------- AI fallback ----------------
def test_ai_inferred_capped_at_medium():
    def infer(b, s, f):
        return [{"salt": "Rosuvastatin Calcium", "strength": "10 mg", "confidence": "high"}]
    c = resolve_composition(med("Unknownbrand", strength="10 mg"), repo(), infer)
    assert c.source == "ai_inferred" and c.confidence == "medium"
    assert salts(c) == [("rosuvastatin", 10.0, "mg")] and c.form == "tablet"


def test_ai_inferred_low_when_inputs_low():
    infer = lambda b, s, f: [{"salt": "Rosuvastatin", "strength": "10 mg"}]   # noqa: E731
    assert resolve_composition(med("Unknownbrand", confidence="low"), repo(), infer).confidence == "low"
    assert resolve_composition(med("Unknownbrand", form=""), repo(), infer).confidence == "low"
    assert resolve_composition(med("Unknownbrand", strength="20 mg"), repo(), infer).confidence == "low"
    no_strength = lambda b, s, f: [{"salt": "Rosuvastatin"}]   # noqa: E731
    assert resolve_composition(med("Unknownbrand"), repo(), no_strength).confidence == "low"


def test_ai_release_type_wins_over_plain_form():
    infer = lambda b, s, f: [{"salt": "Metformin", "strength": "500 mg", "form": "SR tablet"}]   # noqa: E731
    c = resolve_composition(med("Unknownbrand"), repo(), infer)
    assert c.form == "tablet_sr"


def test_ai_errors_are_swallowed():
    def boom(b, s, f):
        raise RuntimeError("x")
    assert resolve_composition(med("Unknownbrand"), repo(), boom) is None
    assert resolve_composition(med("Unknownbrand"), repo(), lambda b, s, f: []) is None


def test_ai_not_called_when_dataset_knows_brand():
    called = []
    resolve_composition(med("Telma"), repo(), lambda b, s, f: called.append(1) or [])
    assert called == []


def test_seed_loads_and_all_generics_sign():
    r = LocalJsonRepository()
    assert len(r.all_names()) >= 20
    for fam in r.all_names():
        for v in r.get_exact(fam):
            assert v.form and v.components
    total = sum(len(v) for v in r._by_sig.values())
    assert total >= 25


def test_bare_family_name_with_written_strength_uses_other_variants():
    r = LocalJsonRepository(brands=[
        brand("Omez Capsule", "capsule", comp(("Omeprazole", "20mg"))),
        brand("Omez 10 Capsule", "capsule", comp(("Omeprazole", "10mg"))),
    ], generics=[])
    c = resolve_composition(med("Omez", strength="10 mg", form="capsule"), r)
    assert c.confidence == "high" and c.components[0].strength_value == 10
    assert c.form == "capsule_dr"                     # PPI implied delayed release
    assert resolve_composition(med("Omez", form="capsule"), r).components[0].strength_value == 20
    assert resolve_composition(med("Omez", strength="40 mg", form="capsule"), r).confidence == "low"


def test_fuzzy_match_needs_full_strength_confirmation():
    assert resolve_composition(med("Thyronorrm", form="tablet"), repo()).confidence == "low"
    assert resolve_composition(med("Thyronorrm", strength="50 mcg"), repo()).confidence == "medium"
