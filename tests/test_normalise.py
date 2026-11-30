import pytest

from pipeline.models import SaltComponent
from pipeline.normalise import (
    CANONICAL_FORMS,
    SignatureError,
    Strength,
    composition_signature,
    normalise_form,
    normalise_salt,
    parse_brand,
    parse_strengths,
    strength_fit,
    try_signature,
)


def sc(salt, value, unit):
    return SaltComponent(salt=salt, strength_value=value, strength_unit=unit)


# ---------------- strengths ----------------
def test_unit_normalisation_g_mg_mcg():
    assert parse_strengths("40mg") == [Strength(40, "mg")]
    assert parse_strengths("40 mg") == [Strength(40, "mg")]
    assert parse_strengths("0.5 gm") == [Strength(500, "mg")]
    assert parse_strengths("0.5g") == [Strength(500, "mg")]
    assert parse_strengths("1 g") == [Strength(1000, "mg")]
    assert parse_strengths("500mcg") == [Strength(500, "mcg")]
    assert parse_strengths("500 µg") == [Strength(500, "mcg")]   # micro sign
    assert parse_strengths("500 μg") == [Strength(500, "mcg")]   # greek mu
    assert parse_strengths("500 ug") == [Strength(500, "mcg")]
    assert parse_strengths("1000 IU") == [Strength(1000, "iu")]
    assert parse_strengths("60,000 IU") == [Strength(60000, "iu")]
    # signatures: 0.05 mg == 50 mcg == 50 µg; 0.5 g == 500 mg
    a = composition_signature([sc("levothyroxine", 50, "mcg")], "tablet")
    b = composition_signature([sc("levothyroxine", 0.05, "mg")], "tablet")
    assert a == b
    c = composition_signature([sc("metformin", 500, "mg")], "tablet")
    d = composition_signature([sc("metformin", 0.5, "g")], "tablet")
    assert c == d


def test_percent_and_per_ml_strengths():
    assert parse_strengths("2%") == [Strength(2, "%")]
    assert parse_strengths("1% w/w") == [Strength(1, "%")]
    assert parse_strengths("0.1 %w/v") == [Strength(0.1, "%")]
    assert parse_strengths("5 mg/5 ml") == [Strength(1, "mg/ml")]
    assert parse_strengths("250mg/5ml") == [Strength(50, "mg/ml")]
    assert parse_strengths("50 mg/ml") == [Strength(50, "mg/ml")]
    assert parse_strengths("3mg per ml") == [Strength(3, "mg/ml")]
    assert parse_strengths("40 IU per ml") == [Strength(40, "iu/ml")]
    s1 = composition_signature([sc("paracetamol", 50, "mg/ml")], "suspension")
    (v, u), = parse_strengths("250 mg / 5 ml")
    assert composition_signature([sc("paracetamol", v, u)], "suspension") == s1
    # a concentration is never equal to a plain mass
    assert try_signature([sc("paracetamol", 250, "mg")], "suspension") != s1


def test_combination_strength_parsing_and_backfill():
    assert parse_strengths("40/12.5 mg") == [Strength(40, "mg"), Strength(12.5, "mg")]
    assert parse_strengths("1mg/500mg") == [Strength(1, "mg"), Strength(500, "mg")]
    assert parse_strengths("40") == [Strength(40, None)]


def test_float_noise_does_not_split_signature():
    a = composition_signature([sc("x", 0.1 + 0.2, "mg")], "tablet")
    b = composition_signature([sc("x", 0.3, "mg")], "tablet")
    assert a == b


# ---------------- salts ----------------
@pytest.mark.parametrize("raw,expected", [
    ("Metformin Hydrochloride IP", "metformin"),
    ("Metformin HCl", "metformin"),
    ("metformin", "metformin"),
    ("Amlodipine Besilate BP", "amlodipine"),
    ("Amlodipine Besylate", "amlodipine"),
    ("Thyroxine Sodium", "levothyroxine"),
    ("Levo-Thyroxine Sodium", "levothyroxine"),
    ("Pantoprazole Sodium Sesquihydrate", "pantoprazole"),
    ("Clopidogrel Bisulphate", "clopidogrel"),
    ("Acetylsalicylic Acid", "aspirin"),
    ("  Telmisartan  USP ", "telmisartan"),
])
def test_salt_aliases(raw, expected):
    assert normalise_salt(raw) == expected


def test_succinate_and_tartrate_are_different():
    assert normalise_salt("Metoprolol Succinate") != normalise_salt("Metoprolol Tartrate")
    assert normalise_salt("Metoprolol Succinate") != normalise_salt("Metoprolol")
    a = try_signature([sc("Metoprolol Succinate", 25, "mg")], "tablet")
    b = try_signature([sc("Metoprolol Tartrate", 25, "mg")], "tablet")
    assert a and b and a != b


def test_unknown_counter_ion_is_kept():
    assert normalise_salt("Omeprazole Magnesium") == "omeprazole magnesium"
    assert normalise_salt("S(-)Amlodipine") != "amlodipine"


# ---------------- forms ----------------
@pytest.mark.parametrize("raw,expected", [
    ("Tab", "tablet"), ("tablets", "tablet"), ("Film coated tablet", "tablet"),
    ("FC", "tablet"), ("uncoated tablet", "tablet"),
    ("cap", "capsule"), ("Capsules", "capsule"),
    ("syp", "syrup"), ("Susp", "suspension"), ("inj", "injection"), ("oint", "ointment"),
    ("Eye Drops", "eye_drops"), ("ear drop", "ear_drops"),
    ("SR tablet", "tablet_sr"), ("Tablet SR", "tablet_sr"), ("sustained release tablets", "tablet_sr"),
    ("Tablet ER", "tablet_er"), ("XR tab", "tablet_xr"), ("CR tablet", "tablet_cr"),
    ("MR tablet", "tablet_mr"), ("Prolonged-release Tablets", "tablet_pr"),
    ("Gastro-resistant Tablets", "tablet_dr"), ("enteric coated tablet", "tablet_dr"),
    ("Gastro-Resistance Tablets", "tablet_dr"),
    ("orally disintegrating tablet", "tablet_odt"), ("dispersible tablet", "tablet_dt"),
    ("chewable tablet", "tablet_chewable"), ("Capsule PR", "capsule_pr"),
    ("Rotacap", "inhalation_capsule"),
    ("tablet_sr", "tablet_sr"),
])
def test_forms(raw, expected):
    assert normalise_form(raw) == expected
    assert expected in CANONICAL_FORMS


def test_release_types_are_distinct_forms():
    forms = {normalise_form(f) for f in ["tablet", "SR tablet", "ER tablet", "XR tablet",
                                         "CR tablet", "MR tablet", "PR tablet", "DR tablet",
                                         "ODT tablet", "dispersible tablet", "chewable tablet"]}
    assert len(forms) == 11


def test_unknown_or_ambiguous_form_is_empty():
    assert normalise_form("") == ""
    assert normalise_form("foo") == ""
    assert normalise_form("SR ER tablet") == ""        # conflicting release markers


# ---------------- signature ----------------
def test_signature_order_independent_and_exact():
    a = composition_signature([sc("telmisartan", 40, "mg"), sc("hydrochlorothiazide", 12.5, "mg")], "tablet")
    b = composition_signature([sc("Hydrochlorothiazide", 12.5, "mg"), sc("Telmisartan", 40, "mg")], "Tab")
    assert a == b == "hydrochlorothiazide:12.5mg+telmisartan:40mg|tablet"


def test_metformin_sr_differs_from_ir():
    assert (composition_signature([sc("metformin", 500, "mg")], "tablet_sr")
            != composition_signature([sc("metformin", 500, "mg")], "tablet"))


@pytest.mark.parametrize("components,form", [
    ([], "tablet"),
    ([SaltComponent(salt="telmisartan")], "tablet"),                       # strength unknown
    ([sc("telmisartan", 40, "mg")], ""),                                    # form unknown
    ([sc("telmisartan", 40, "mg")], "weird form"),
    ([sc("telmisartan", 40, None)], "tablet"),
    ([sc("telmisartan", 0, "mg")], "tablet"),
])
def test_signature_refuses_incomplete(components, form):
    with pytest.raises(SignatureError):
        composition_signature(components, form)
    assert try_signature(components, form) is None


def test_two_unknown_strengths_never_equal():
    assert try_signature([SaltComponent(salt="telmisartan")], "tablet") is None


# ---------------- brands ----------------
def test_brand_keys():
    assert parse_brand("Telma-H 40 Tablet") == ("telma h", (40.0,), "tablet")
    assert parse_brand("Tab. TELMA40").family == "telma"
    assert parse_brand("Telma 80-H Tablet").family == "telma h"
    assert parse_brand("Glycomet-GP 1 Tablet PR") == ("glycomet gp", (1.0,), "tablet pr")
    assert parse_brand("Glycomet 500 SR Tablet").family == "glycomet sr"
    assert parse_brand("Glycomet GP 0.5").numbers == (0.5,)


def test_strength_fit():
    comps = [sc("telmisartan", 40, "mg"), sc("hydrochlorothiazide", 12.5, "mg")]
    assert strength_fit([], comps) == "none"
    assert strength_fit(parse_strengths("40/12.5 mg"), comps) == "full"
    assert strength_fit(parse_strengths("12.5mg/40mg"), comps) == "full"
    assert strength_fit(parse_strengths("40 mg"), comps) == "partial"
    assert strength_fit(parse_strengths("80 mg"), comps) == "conflict"
    assert strength_fit(parse_strengths("40/12.5/5 mg"), comps) == "conflict"
    assert strength_fit([Strength(50, None)], [sc("levothyroxine", 50, "mcg")]) == "full"
    assert strength_fit(parse_strengths("0.05 mg"), [sc("levothyroxine", 50, "mcg")]) == "full"


def test_prescription_prefix_vs_brand_letter():
    assert parse_brand("T. Telma 40").family == "telma"
    assert parse_brand("Tab Telma 40").family == "telma"
    assert parse_brand("T Pan 40mg Tablet").family == "t pan"      # a real, different brand


def test_ppi_single_salt_is_inherently_delayed_release():
    plain = composition_signature([sc("Pantoprazole Sodium", 40, "mg")], "tablet")
    gr = composition_signature([sc("pantoprazole", 40, "mg")], "Gastro-resistant tablets")
    assert plain == gr == "pantoprazole:40mg|tablet_dr"
    # not applied to other salts, combinations or other release types
    assert composition_signature([sc("aspirin", 75, "mg")], "tablet") == "aspirin:75mg|tablet"
    assert composition_signature([sc("pantoprazole", 40, "mg"), sc("domperidone", 30, "mg")],
                                 "capsule").endswith("|capsule")
    assert composition_signature([sc("dexlansoprazole", 60, "mg")], "MR capsule").endswith("|capsule_mr")


# ---------------- real public PMBJP rows (scripts/load_generics.py) ----------------
@pytest.mark.parametrize("name,sig", [
    ("Telmisartan Tablets IP 40mg", "telmisartan:40mg|tablet"),
    ("Telmisartan 40mg and Hydrochlorothiazide 12.5mg Tablets IP",
     "hydrochlorothiazide:12.5mg+telmisartan:40mg|tablet"),
    ("Metformin Hydrochloride Prolonged-release 500mg and Glimepiride 2mg Tablets IP",
     "glimepiride:2mg+metformin:500mg|tablet_pr"),
    ("Metformin Hydrochloride Sustained Release Tablets IP 1000 mg", "metformin:1000mg|tablet_sr"),
    ("Metformin Hydrochloride Prolonged release Tablets IP 500 mg", "metformin:500mg|tablet_pr"),
    ("Aspirin Gastro-resistant Tablets IP 150 mg", "aspirin:150mg|tablet_dr"),
    ("Pioglitazone 15mg and Metformin 500mg Sustained Release Tablets",
     "metformin:500mg+pioglitazone:15mg|tablet_sr"),
    ("Thyroxine Sodium Tablets IP 50mcg", "levothyroxine:0.05mg|tablet"),
    ("Amlodipine + Enalapril Tablet (5/5 Mg)", "amlodipine:5mg+enalapril:5mg|tablet"),
    ("Atorvastatin (10mg) + Aspirin (75mg) + Ramipril (5mg) Capsule",
     "aspirin:75mg+atorvastatin:10mg+ramipril:5mg|capsule"),
    ("Metformin Hydrchloride 500mg (Sustained-release) and Glimipride 3mg Tablet IP",
     "glimepiride:3mg+metformin:500mg|tablet_sr"),
    ("Metformin Hydrochloride 500mg (Sustained Release), Voglibose 0.3mg and Glimepiride 1mg and Tablets",
     "glimepiride:1mg+metformin:500mg+voglibose:0.3mg|tablet_sr"),
    ("Cefixime Oral Suspension IP 100 mg per 5ml", "cefixime:20mg/ml|suspension"),
    ("Pantoprazole Gastro-Resistance Tablets IP 20mg", "pantoprazole:20mg|tablet_dr"),
    ("Lansoprazole Capsules IP 15 mg", "lansoprazole:15mg|capsule_dr"),
])
def test_real_pmbjp_rows_parse(name, sig):
    from scripts.load_generics import parse_generic_name
    comps, form = parse_generic_name(name)
    assert composition_signature(comps, form) == sig


@pytest.mark.parametrize("name,reason", [
    ("Pantoprazole 40mg (Gastro-resistant) and Domperidone 30mg (Prolonged Release) Capsules IP", "mixed release"),
    ("Combipack of Mifepristone Tablets IP 200mg  (1 Tablet) & Misoprostol Tablets IP 200mcg (4 Tablets)", "kit"),
    ("Plastic Bedpan", "dosage form"),
    ("Telmisartan 40mg + Cilnidipine 10mg + Metoprolol ER 25 Tablets", "strength"),
])
def test_real_pmbjp_rows_skipped(name, reason):
    from scripts._loader_common import SkipRow
    from scripts.load_generics import parse_generic_name
    with pytest.raises(SkipRow) as e:
        parse_generic_name(name)
    assert reason in str(e.value)


def test_kaggle_rows_parse_and_flag():
    from scripts.load_brands import parse_row
    cols = {k: k for k in ["id", "name", "price", "discontinued", "manufacturer", "pack_label",
                           "composition1", "composition2"]}
    base = dict(id="1", price="290", discontinued="FALSE", manufacturer="m")
    r = parse_row(dict(base, name="Telma H Tablet", pack_label="strip of 15 tablets",
                       composition1="Telmisartan (40mg) ", composition2=" Hydrochlorothiazide (12.5mg)"), cols)
    assert r["family"] == "telma h" and r["form"] == "tablet" and r["pack_size"] == 15 and r["flags"] == []
    assert composition_signature(r["components"], r["form"]) == "hydrochlorothiazide:12.5mg+telmisartan:40mg|tablet"
    # truncated 3-salt combo (trailing whitespace in composition2) and name/composition mismatch
    t = parse_row(dict(base, name="Telma-AM H 40 Tablet", pack_label="strip of 15 tablets",
                       composition1="Telmisartan (40mg) ", composition2=" Amlodipine (5mg) "), cols)
    assert "truncated" in t["flags"] and "name_mismatch" in t["flags"]
    sr = parse_row(dict(base, name="Glycomet 500 SR Tablet", pack_label="strip of 20 tablet sr",
                        composition1="Metformin (500mg)", composition2=""), cols)
    assert sr["family"] == "glycomet sr" and sr["form"] == "tablet_sr"
    er = parse_row(dict(base, name="Met XL 25 Tablet", pack_label="strip of 20 tablet er",
                        composition1="Metoprolol Succinate (23.75mg)", composition2=""), cols)
    assert er["form"] == "tablet_er"


def test_models_mg_per_5ml_unit_spelling_is_accepted():
    from pipeline.normalise import make_component
    a = make_component("Paracetamol", value=250, unit="mg/5ml")
    assert (a.strength_value, a.strength_unit) == (50, "mg/ml")
    raw = SaltComponent(salt="paracetamol", strength_value=250, strength_unit="mg/5ml")
    assert (composition_signature([raw], "syrup")
            == composition_signature([sc("paracetamol", 50, "mg/ml")], "syrup")
            == "paracetamol:50mg/ml|syrup")
    assert try_signature([sc("x", 1, "furlongs")], "tablet") is None
