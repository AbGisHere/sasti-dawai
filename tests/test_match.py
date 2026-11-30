"""POST /match: re-matching a user-corrected list, guardrails intact, corrections log."""
import base64
import importlib.util
import json
from pathlib import Path

import pytest

from pipeline import core
from pipeline import suggest as sg
from pipeline.corrections import TTL_DAYS, record_corrections
from pipeline.core import process_medicines
from pipeline.matcher import (NO_GENERIC_REASON, REASON_LOW_COMPOSITION, REASON_LOW_EXTRACTION,
                              REASON_UNKNOWN_COMPOSITION)
from pipeline.models import ExtractedMedicine
from tests._fixtures import repo


def user(brand_name, strength="", form="", **kw):
    return ExtractedMedicine(raw_text="", brand_name=brand_name, strength=strength, form=form,
                             source="user", confidence="low", **kw)


def one(m):
    r = process_medicines([m], repo=repo())
    assert r.is_prescription and len(r.medicines) == 1
    return r.medicines[0]


def test_user_typed_telma_40_substitutes():
    m = one(user("Telma 40"))
    assert m.generic is not None and m.generic.drug_code == "G-T40"
    assert m.confidence == "high"
    assert not any("couldn't read" in w for w in process_medicines([user("Telma 40")], repo=repo()).warnings)


def test_override_is_what_unblocks_it():
    rules_low = ExtractedMedicine(raw_text="x", brand_name="Telma 40", confidence="low", source="rules")
    m = one(rules_low)
    assert m.generic is None and m.reason == REASON_LOW_EXTRACTION


def test_user_unknown_brand_no_generic():
    m = one(user("Fakemox 500"))
    assert m.generic is None and m.reason == REASON_UNKNOWN_COMPOSITION


def test_user_bare_telma_ambiguous_stays_blocked():
    m = one(user("Telma"))
    assert m.generic is None and m.reason == REASON_LOW_COMPOSITION
    assert m.composition is None          # a guessed variant is never shown as fact


def test_user_strength_conflict_blocks():
    m = one(user("Telma 40", strength="80 mg"))
    assert m.generic is None and m.reason == REASON_LOW_COMPOSITION


def test_user_bare_name_plus_strength_resolves():
    m = one(user("Telma", strength="40 mg"))
    assert m.generic is not None and m.generic.drug_code == "G-T40"


def test_user_flagged_variant_blocked():
    m = one(user("Telma-AM H 40"))
    assert m.generic is None


def test_user_no_generic_for_strength_without_generic():
    m = one(user("Telma 80"))
    assert m.generic is None and m.reason == NO_GENERIC_REASON


def test_suggestion_round_trip_finds_generic():
    """Pick a /suggest result and send its brand + form back as a user medicine."""
    sg._variant_cache.clear()
    found = False
    for s in sg.suggest("telma", 15, repo=repo()):
        if s["brand"] == "Telma 40 Tablet":
            m = one(user(s["brand"], form=s["form"]))
            assert m.generic is not None and m.generic.drug_code == "G-T40"
            found = True
    assert found
    # canonical SR/PR forms returned by /suggest are accepted back
    for s in sg.suggest("glycomet", 15, repo=repo()):
        assert one(user(s["brand"], form=s["form"])).confidence == "high"
    sg._variant_cache.clear()


# ---------------- corrections log ---------------- #
class StubTable:
    def __init__(self, fail=False):
        self.items, self.fail = [], fail

    def put_item(self, Item):
        if self.fail:
            raise RuntimeError("boom")
        self.items.append(Item)


def test_record_corrections_item_shape_and_ttl():
    t = StubTable()
    n = record_corrections([
        {"ocr_text": "Tab Telmaa 40 1-0-0", "corrected_brand": "Telma 40", "action": "edit"},
        {"ocr_text": "", "corrected_brand": "Glycomet 500", "action": "add"},
        {"ocr_text": "Tab Junk 10", "corrected_brand": "", "action": "remove"},
        {"ocr_text": "same", "corrected_brand": "SAME", "action": "edit"},          # no-op
        {"ocr_text": "Tab Junk 10", "corrected_brand": "", "action": "remove"},     # duplicate
        {"ocr_text": "", "corrected_brand": "", "action": "add"},                   # empty
    ], table=t, now=1_700_000_000)
    assert n == 3 and len(t.items) == 3
    it = t.items[0]
    assert it["pk"].startswith("corr#") and it["action"] == "edit"
    assert it["expires_at"] == 1_700_000_000 + TTL_DAYS * 86400
    assert it["created_at"].startswith("2023-11-14T")
    assert set(it) == {"pk", "created_at", "expires_at", "ocr_text", "corrected_brand", "action"}
    assert len({i["pk"] for i in t.items}) == 3


def test_record_corrections_caps_text_and_noop_without_table(monkeypatch):
    t = StubTable()
    record_corrections([{"ocr_text": "x" * 500, "corrected_brand": "y" * 500, "action": "edit"}], table=t)
    assert len(t.items[0]["ocr_text"]) == 200 and len(t.items[0]["corrected_brand"]) == 200
    monkeypatch.delenv("CORRECTIONS_TABLE", raising=False)
    assert record_corrections([{"ocr_text": "a", "corrected_brand": "b", "action": "edit"}]) == 0


def test_record_corrections_failure_swallowed():
    assert record_corrections([{"ocr_text": "a", "corrected_brand": "b", "action": "edit"}],
                              table=StubTable(fail=True)) == 0


# ---------------- handler ---------------- #
@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(core, "_repo", repo())
    spec = importlib.util.spec_from_file_location(
        "match_app", Path(__file__).parent.parent / "functions" / "match" / "app.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def call(app, payload, **ev):
    r = app.handler({"body": payload if isinstance(payload, str) else json.dumps(payload), **ev}, None)
    return r["statusCode"], json.loads(r["body"])


def med_json(**kw):
    d = {"raw_text": "Tab Telma 40 1-0-0", "brand_name": "Telma 40", "source": "user"}
    d.update(kw)
    return d


def test_handler_returns_format_web_shape(app, monkeypatch):
    stub = StubTable()
    monkeypatch.setenv("CORRECTIONS_TABLE", "t")
    import pipeline.corrections as c
    monkeypatch.setattr(c, "_table_from_env", lambda: stub)
    code, body = call(app, {"medicines": [med_json(dose_pattern="1-0-0")],
                            "corrections": [{"ocr_text": "Tab Telmaa 40", "corrected_brand": "Telma 40",
                                             "action": "edit"}, {"bogus": 1}]})
    assert code == 200
    assert body["is_prescription"] and body["medicines"][0]["generic"]["drug_code"] == "G-T40"
    assert {"schedule", "total_savings", "warnings", "disclaimer", "slot_labels"} <= set(body)
    assert len(stub.items) == 1                       # malformed correction skipped, valid one stored


def test_handler_ignores_extra_fields_and_blank_names(app):
    code, body = call(app, {"medicines": [med_json(extra_junk=1, original={"x": 1}),
                                          med_json(brand_name="  ")]})
    assert code == 200 and len(body["medicines"]) == 1


def test_handler_validation(app):
    assert call(app, "not json")[0] == 400
    assert call(app, {"medicines": [med_json()] * 31})[0] == 400
    code, body = call(app, {"medicines": [med_json(brand_name="x" * 201)]})
    assert code == 400 and body["error"] == "invalid_request"
    assert "x" * 20 not in json.dumps(body)           # no input echoed back
    assert call(app, {"medicines": [med_json(source="admin")]})[0] == 400
    assert call(app, {"nope": 1})[0] == 400
    assert call(app, [1, 2])[0] == 400
    assert call(app, {"medicines": [med_json()] * 30})[0] == 200


def test_handler_base64_body(app):
    raw = base64.b64encode(json.dumps({"medicines": [med_json()]}).encode()).decode()
    code, body = call(app, raw, isBase64Encoded=True)
    assert code == 200 and body["medicines"][0]["generic"] is not None


def test_handler_corrections_failure_does_not_break_match(app, monkeypatch):
    monkeypatch.setenv("CORRECTIONS_TABLE", "t")
    import pipeline.corrections as c
    monkeypatch.setattr(c, "_table_from_env", lambda: StubTable(fail=True))
    code, _ = call(app, {"medicines": [med_json()],
                         "corrections": [{"ocr_text": "a", "corrected_brand": "b", "action": "edit"}]})
    assert code == 200
