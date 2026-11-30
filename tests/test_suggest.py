"""Brand suggestions: prefix first, typo fallback, dedupe, flagged/discontinued handling."""
import pytest

from pipeline import suggest as sg
from pipeline.repository import LocalJsonRepository
from tests._fixtures import BRANDS, GENERICS, brand, comp, repo


@pytest.fixture(autouse=True)
def _clear_cache():
    sg._variant_cache.clear()
    yield
    sg._variant_cache.clear()


def S(q, limit=8, r=None):
    return sg.suggest(q, limit, repo=r or repo())


def test_short_or_numeric_query_empty():
    assert S("") == [] and S("t") == [] and S("  a ") == [] and S("40") == []


def test_prefix_ranks_family_variants_first():
    out = S("telma")
    assert out and out[0]["family"] == "telma"
    assert {o["family"] for o in out} >= {"telma", "telma h", "telma am"}
    assert all(set(o) >= {"brand", "family", "form"} for o in out)


def test_typed_strength_ranks_variant():
    out = S("Telma 80")
    assert out[0]["brand"] == "Telma 80 Tablet"
    assert out[0]["composition"] == "Telmisartan 80 mg"
    out2 = S("telma 4")                       # digit-prefix of 40
    assert out2[0]["brand"] == "Telma 40 Tablet"


def test_combination_composition_display():
    out = S("telma h")
    h = next(o for o in out if o["brand"] == "Telma H Tablet")
    assert h["composition"] == "Telmisartan 40 mg + Hydrochlorothiazide 12.5 mg"


def test_flagged_variant_has_no_composition_and_sorts_last():
    r = repo(brands=BRANDS + [brand("Telma-AM H 40 Tablet", "tablet", comp(("Telmisartan", "40mg")),
                                    flags=["name_mismatch"], pack=15)])
    out = sg.suggest("telma am", 15, repo=r)
    flagged = [o for o in out if o["family"] == "telma am h"]
    assert flagged and all("composition" not in o for o in flagged)
    assert out[-1]["family"] == "telma am h"
    assert all("composition" in o for o in out if o["family"] != "telma am h")


def test_discontinued_demoted_and_dedupe_by_brand():
    brands = [
        brand("Zolfresh 10 Tablet", "tablet", comp(("Zolpidem", "10mg")), discontinued=True),
        brand("Zolfresh 5 Tablet", "tablet", comp(("Zolpidem", "5mg"))),
        brand("Zolfresh 5 Tablet", "tablet", comp(("Zolpidem", "5mg")), pack=30),   # other pack: same brand
    ]
    out = sg.suggest("zolfresh", 8, repo=LocalJsonRepository(brands=brands, generics=GENERICS))
    assert [o["brand"] for o in out] == ["Zolfresh 5 Tablet", "Zolfresh 10 Tablet"]


def test_typo_falls_back_to_fuzzy():
    out = S("telmaa")
    assert out and out[0]["family"] == "telma"
    assert S("glycomt")[0]["family"].startswith("glycomet")


def test_unknown_returns_empty():
    assert S("qqqzzzxx") == []


def test_limit_clamped():
    assert sg.clamp_limit(None) == 8 and sg.clamp_limit("x") == 8
    assert sg.clamp_limit(0) == 1 and sg.clamp_limit(99) == 15 and sg.clamp_limit("5") == 5
    assert len(S("telma", limit=2)) == 2
    assert len(sg.suggest("telma", 500, repo=repo())) <= 15


def test_form_word_prefix_query_not_swallowed():
    r = LocalJsonRepository(brands=[brand("Tabrin 10 Tablet", "tablet", comp(("Zolpidem", "10mg")))],
                            generics=GENERICS)
    assert sg.suggest("tab", repo=r)[0]["family"] == "tabrin"


def test_handler_contract(monkeypatch):
    import importlib.util
    from pathlib import Path
    import json
    monkeypatch.setattr(sg, "_repo", repo())
    spec = importlib.util.spec_from_file_location(
        "suggest_app", Path(__file__).parent.parent / "functions" / "suggest" / "app.py")
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)

    r = app.handler({"queryStringParameters": {"q": "telma", "limit": "3"}}, None)
    body = json.loads(r["body"])
    assert r["statusCode"] == 200 and len(body["suggestions"]) == 3
    assert json.loads(app.handler({"queryStringParameters": None}, None)["body"]) == {"suggestions": []}
    assert json.loads(app.handler({"queryStringParameters": {"q": "t"}}, None)["body"]) == {"suggestions": []}
    assert len(json.loads(app.handler({"queryStringParameters": {"q": "telma", "limit": "zz"}}, None)["body"])
               ["suggestions"]) == 7   # default limit 8; only 7 fixture rows
