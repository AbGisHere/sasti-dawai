from pipeline.composition import resolve_composition
from pipeline.matcher import NO_GENERIC_REASON, find_generic
from pipeline.models import Composition, GenericProduct, SaltComponent
from pipeline.repository import GenericRepository, LocalJsonRepository
from tests._fixtures import BRANDS, comp, generic, med, repo


def run(m, r=None, infer=None):
    r = r or repo()
    c = resolve_composition(m, r, infer)
    return c, find_generic(m, c, r)


def sc(salt, v, u="mg"):
    return SaltComponent(salt=salt, strength_value=v, strength_unit=u)


def C(components, form="tablet", confidence="high", source="dataset"):
    return Composition(components=components, form=form, source=source, confidence=confidence)


def test_exact_match_substitutes():
    _, res = run(med("Telma 40"))
    assert res.generic is not None and res.generic.drug_code == "G-T40"
    assert "Exact match" in res.reason


def test_different_strength_no_match():
    _, res = run(med("Telma 80"))                   # only 20 / 40 generics exist
    assert res.generic is None and res.reason == NO_GENERIC_REASON


def test_no_split_doses_40_to_2x20():
    c, res = run(med("Atorva 40"))                   # only atorvastatin 20 generic exists
    assert c.confidence == "high"
    assert res.generic is None and res.reason == NO_GENERIC_REASON


def test_ir_vs_sr_no_match():
    c, res = run(med("Glycomet SR 500"))            # only IR metformin 500 generic
    assert c.form == "tablet_sr" and res.generic is None
    r = LocalJsonRepository(brands=BRANDS, generics=[
        generic("G-MSR", "Metformin SR 500", "tablet_sr", comp(("Metformin", "500mg")))])
    _, res2 = run(med("Glycomet 500"), r)          # IR brand vs only SR generic
    assert res2.generic is None
    _, res3 = run(med("Glycomet SR 500"), r)
    assert res3.generic is not None and res3.generic.drug_code == "G-MSR"


def test_combination_requires_all_salts():
    _, res = run(med("Telma H"))
    assert res.generic is not None and res.generic.drug_code == "G-TH"
    assert len(res.generic.components) == 2


def test_combination_partial_salt_no_match():
    r = LocalJsonRepository(brands=BRANDS, generics=[g for g in repo_generics() if g["drug_code"] != "G-TH"])
    _, res = run(med("Telma H"), r)                 # telmisartan 40 alone exists; must NOT be offered
    assert res.generic is None and res.reason == NO_GENERIC_REASON
    _, res2 = run(med("Telma AM"))                  # amlodipine half missing
    assert res2.generic is None


def repo_generics():
    from tests._fixtures import GENERICS
    return GENERICS


def test_low_extraction_confidence_blocks():
    m = med("Telma 40", confidence="low")
    c, res = run(m)
    assert c.confidence == "high"
    assert res.generic is None and res.reason != NO_GENERIC_REASON


def test_low_composition_confidence_blocks():
    _, res = run(med("Telma"))                      # ambiguous variant
    assert res.generic is None


def test_none_composition_blocks():
    res = find_generic(med("Whatever"), None, repo())
    assert res.generic is None and res.reason


def test_ai_inferred_low_blocks():
    infer = lambda b, s, f: [{"salt": "Telmisartan", "strength": "40 mg"}]   # noqa: E731
    c, res = run(med("Unlisted", confidence="low"), infer=infer)
    assert c.source == "ai_inferred" and c.confidence == "low"
    assert res.generic is None
    c2, res2 = run(med("Unlisted", strength="80 mg"), infer=infer)   # conflicts with AI answer
    assert c2.confidence == "low" and res2.generic is None


def test_ai_inferred_capped_at_medium():
    infer = lambda b, s, f: [{"salt": "Telmisartan", "strength": "40 mg", "confidence": "high"}]  # noqa: E731
    c, res = run(med("Unlisted", strength="40 mg"), infer=infer)
    assert c.source == "ai_inferred" and c.confidence == "medium"
    assert res.generic is None                      # AI-inferred never auto-substitutes
    assert "Possible Jan Aushadhi generic" in res.reason and "Telmisartan" in res.reason


def test_no_generic_keeps_original_reason():
    _, res = run(med("Glycomet GP 1"))
    assert res.generic is None
    assert res.reason == NO_GENERIC_REASON == "no Jan Aushadhi equivalent found"


def test_mcg_brand_matches_mg_generic():
    _, res = run(med("Thyronorm 50"))
    assert res.generic is not None and res.generic.drug_code == "G-L50"


def test_succinate_not_substituted_by_tartrate():
    _, res = run(med("Met XL 25"))                   # generic is tartrate (even with ER form)
    assert res.generic is None


def test_written_strength_conflict_blocks_at_matcher_too():
    m = med("Telma 40", strength="80 mg")
    res = find_generic(m, C([sc("telmisartan", 40)]), repo())
    assert res.generic is None


def test_missing_strength_or_form_blocks():
    assert find_generic(med("x"), C([SaltComponent(salt="telmisartan")]), repo()).generic is None
    assert find_generic(med("x"), C([sc("telmisartan", 40)], form=""), repo()).generic is None


def test_cheapest_exact_generic_chosen_deterministically():
    gens = [generic("B2", "b", "tablet", comp(("Telmisartan", "40mg")), 20.0),
            generic("A1", "a", "tablet", comp(("Telmisartan", "40 mg")), 12.0),
            generic("A0", "a0", "tablet", comp(("Telmisartan", "40mg")), 12.0)]
    r = LocalJsonRepository(brands=BRANDS, generics=gens)
    _, res = run(med("Telma 40"), r)
    assert res.generic.drug_code == "A0"


class MisKeyedRepo(GenericRepository):
    """Simulates a corrupted store that returns the wrong product for a signature."""
    def get_by_signature(self, sig):
        return [GenericProduct(drug_code="BAD", name="Telmisartan 20", form="tablet",
                               components=[sc("telmisartan", 20)])]


def test_matcher_reverifies_store_results():
    res = find_generic(med("Telma 40"), C([sc("telmisartan", 40)]), MisKeyedRepo())
    assert res.generic is None and res.reason == NO_GENERIC_REASON


def test_seed_end_to_end_examples():
    r = LocalJsonRepository()
    expect = {
        "Telma 40": "Telmisartan Tablets IP 40 mg",
        "Telma H": "Telmisartan 40mg and Hydrochlorothiazide 12.5mg Tablets IP",
        "Glycomet GP 1": "Metformin Hydrochloride 500mg (Prolonged release) and Glimepiride 1mg Tablets IP",
        "Thyronorm 100": "Thyroxine Sodium Tablets IP 0.1 mg",
        "Pan 40": "Pantoprazole Gastro-resistant Tablets IP 40 mg",
        "Glycomet 1gm": "Metformin Hydrochloride Sustained Release Tablets IP 1000 mg",
    }
    for name, gname in expect.items():
        _, res = run(med(name), r)
        assert res.generic is not None and res.generic.name == gname, name
    for name in ["Glycomet GP 2", "Atorva 40", "Januvia 50", "Telma 80 H", "Losar H", "Glycomet 850",
                 "Telma AM H 40", "Telma", "Pan D"]:
        _, res = run(med(name, form="" if name == "Pan D" else "tablet"), r)
        assert res.generic is None, name
