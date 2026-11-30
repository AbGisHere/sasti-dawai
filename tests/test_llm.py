import json

import pytest

from pipeline import llm


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_KEY_PARAM", raising=False)
    llm.reset_caches()
    llm.set_transport(None)
    llm.set_bedrock_client(None)
    yield
    llm.set_transport(None)
    llm.set_bedrock_client(None)
    llm.reset_caches()


def gem(payload):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


class Mock:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, body):
        self.calls.append((url, headers, body))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


GOOD = {"medicines": [{
    "raw_text": "Tab Zyntrol twenty mg 1-0-1", "brand_name": "Zyntrol", "strength": "20 mg",
    "form": "tablet", "dose_pattern": "1-0-1", "frequency_raw": "", "food_relation": "unspecified",
    "special_instructions": "", "duration": "", "confidence": "high"}]}
LINES = ["Tab Zyntrol twenty mg 1-0-1"]


def test_structure_ok_and_request_shape(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-test")
    t = Mock(gem(GOOD))
    out = llm.structure_lines(LINES, transport=t)
    assert len(out) == 1 and out[0].brand_name == "Zyntrol" and out[0].source == "llm"
    url, headers, body = t.calls[0]
    assert "gemini-test:generateContent" in url and "key=" not in url
    assert headers["x-goog-api-key"] == "test-key"
    gc = body["generationConfig"]
    assert gc["responseMimeType"] == "application/json" and "responseSchema" in gc
    system = body["systemInstruction"]["parts"][0]["text"]
    assert "ONLY transcribe" in system and "Never invent" in system


def test_default_model(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    t = Mock(gem(GOOD))
    llm.structure_lines(LINES, transport=t)
    assert "gemini-flash-lite-latest:generateContent" in t.calls[0][0]


def test_confidence_capped_at_medium():
    out = llm.structure_lines(LINES, transport=Mock(gem(GOOD)))
    assert out[0].confidence == "medium"
    low = json.loads(json.dumps(GOOD)); low["medicines"][0]["confidence"] = "low"
    assert llm.structure_lines(LINES, transport=Mock(gem(low)))[0].confidence == "low"


def test_retry_once_on_invalid_json_then_success():
    t = Mock(gem("not json {"), gem(GOOD))
    out = llm.structure_lines(LINES, transport=t)
    assert len(t.calls) == 2 and len(out) == 1


def test_invalid_twice_returns_empty_and_does_not_raise():
    t = Mock(gem("nope"), gem("still nope"))
    assert llm.structure_lines(LINES, transport=t) == []
    assert len(t.calls) == 2  # exactly one retry


def test_schema_violation_is_invalid():
    bad = {"medicines": [{"raw_text": "x", "brand_name": "Zyntrol", "food_relation": "sometimes"}]}
    t = Mock(gem(bad), gem(bad))
    assert llm.structure_lines(LINES, transport=t) == [] and len(t.calls) == 2


def test_transport_errors_are_swallowed():
    t = Mock(OSError("down"), OSError("down"))
    assert llm.structure_lines(LINES, transport=t) == []


def test_hallucinated_brand_dropped():
    inv = {"medicines": [{"raw_text": "x", "brand_name": "Totallyinvented", "confidence": "high"}]}
    assert llm.structure_lines(LINES, transport=Mock(gem(inv))) == []


def test_empty_input_makes_no_call():
    t = Mock()
    assert llm.structure_lines([], transport=t) == [] and t.calls == []


def test_code_fenced_json_accepted():
    t = Mock(gem("```json\n" + json.dumps(GOOD) + "\n```"))
    assert len(llm.structure_lines(LINES, transport=t)) == 1


def test_infer_composition_ok_and_empty():
    t = Mock(gem({"components": [{"salt": "telmisartan", "strength": "40 mg"}]}))
    assert llm.infer_composition("Telma", "40 mg", "tablet", transport=t) == [
        {"salt": "telmisartan", "strength": "40 mg"}]
    assert "Never guess" in t.calls[0][2]["systemInstruction"]["parts"][0]["text"]
    assert llm.infer_composition("Zzz", "", "", transport=Mock(gem({"components": []}))) == []
    assert llm.infer_composition("Telma", "", "", transport=Mock(gem("x"), gem("y"))) == []


def test_injected_module_transport():
    t = Mock(gem(GOOD))
    llm.set_transport(t)
    assert len(llm.structure_lines(LINES)) == 1


def test_api_key_from_ssm_cached(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("GEMINI_KEY_PARAM", "/sasti/gemini")
    calls = []

    class FakeSSM:
        def get_parameter(self, **kw):
            calls.append(kw)
            return {"Parameter": {"Value": "ssm-key"}}

    import boto3
    monkeypatch.setattr(boto3, "client", lambda *a, **k: FakeSSM())
    t = Mock(gem(GOOD), gem(GOOD))
    llm.structure_lines(LINES, transport=t)
    llm.structure_lines(LINES, transport=t)
    assert t.calls[0][1]["x-goog-api-key"] == "ssm-key"
    assert len(calls) == 1 and calls[0] == {"Name": "/sasti/gemini", "WithDecryption": True}


def test_missing_key_returns_empty(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert llm.structure_lines(LINES, transport=Mock()) == []


def test_bedrock_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "test-model")

    class FakeBedrock:
        def __init__(self):
            self.kw = []

        def converse(self, **kw):
            self.kw.append(kw)
            return {"output": {"message": {"content": [{"text": json.dumps(GOOD)}]}}}

    fb = FakeBedrock()
    llm.set_bedrock_client(fb)
    out = llm.structure_lines(LINES)
    assert len(out) == 1 and out[0].confidence == "medium"
    assert fb.kw[0]["modelId"] == "test-model"
    assert "ONLY transcribe" in fb.kw[0]["system"][0]["text"]


def test_bedrock_without_model_id_returns_empty(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    assert llm.structure_lines(LINES) == []
