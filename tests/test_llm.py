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


# ------------------------------------------------------------------ vision
VGOOD = {"medicines": [
    {"raw_text": "Hairfact Gympat 0-0-2 x 4 months", "brand_name": "Hairfact Gympat", "form": "tablet",
     "dose_pattern": "0-0-2", "duration": "4 months", "confidence": "high"},
    {"raw_text": "Ketoral shampoo", "brand_name": "Ketoral", "form": "shampoo", "confidence": "low"},
]}
IMG = b"\xff\xd8\xff" + b"0" * 100


def test_vision_request_shape_no_thinking(monkeypatch):
    monkeypatch.delenv("GEMINI_VISION_MODEL", raising=False)
    monkeypatch.setenv("GEMINI_MODEL", "gem-text")
    t = Mock(gem(VGOOD))
    out = llm.transcribe_image(IMG, "image/jpeg", transport=t)
    url, headers, body = t.calls[0]
    assert "gem-text:generateContent" in url and headers["x-goog-api-key"] == "test-key"
    gc = body["generationConfig"]
    assert "thinkingConfig" not in gc and "thinkingConfig" not in json.dumps(body)
    assert gc["responseMimeType"] == "application/json" and "responseSchema" in gc
    inline = body["contents"][0]["parts"][0]["inline_data"]
    assert inline["mime_type"] == "image/jpeg"
    import base64
    assert base64.b64decode(inline["data"]) == IMG
    system = body["systemInstruction"]["parts"][0]["text"]
    assert "ONLY transcribe" in system and "Never invent" in system
    assert [m.brand_name for m in out] == ["Hairfact Gympat", "Ketoral"]
    assert all(m.source == "vision" for m in out)
    assert out[0].confidence == "medium" and out[1].confidence == "low"   # capped at medium
    assert out[0].dose_pattern == "0-0-2" and out[0].duration == "4 months"


def test_vision_model_precedence(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gem-text")
    monkeypatch.setenv("GEMINI_VISION_MODEL", "gem-vision")
    t = Mock(gem(VGOOD))
    llm.transcribe_image(IMG, "image/png", transport=t)
    assert "gem-vision:generateContent" in t.calls[0][0]
    monkeypatch.delenv("GEMINI_VISION_MODEL")
    monkeypatch.delenv("GEMINI_MODEL")
    t = Mock(gem(VGOOD))
    llm.transcribe_image(IMG, "image/png", transport=t)
    assert "gemini-flash-lite-latest:generateContent" in t.calls[0][0]


def test_vision_pdf_mime_and_jpg_alias():
    t = Mock(gem(VGOOD), gem(VGOOD))
    llm.transcribe_image(b"%PDF-1.4 x", "application/pdf", transport=t)
    assert t.calls[0][2]["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "application/pdf"
    llm.transcribe_image(IMG, "image/jpg", transport=t)
    assert t.calls[1][2]["contents"][0]["parts"][0]["inline_data"]["mime_type"] == "image/jpeg"


def test_vision_retries_once_on_invalid_json():
    t = Mock(gem("nope {"), gem(VGOOD))
    assert len(llm.transcribe_image(IMG, "image/jpeg", transport=t)) == 2 and len(t.calls) == 2
    t = Mock(gem("nope"), gem("still nope"))
    assert llm.transcribe_image(IMG, "image/jpeg", transport=t) == [] and len(t.calls) == 2


def test_vision_timeout_and_http_errors_no_retry():
    import socket
    import urllib.error
    t = Mock(socket.timeout("timed out"), gem(VGOOD))
    assert llm.transcribe_image(IMG, "image/jpeg", transport=t) == [] and len(t.calls) == 1
    err = urllib.error.HTTPError("u", 503, "x", {}, None)
    t = Mock(err, gem(VGOOD))
    assert llm.transcribe_image(IMG, "image/jpeg", transport=t) == [] and len(t.calls) == 1


def test_vision_size_guard_and_unsupported_type():
    t = Mock(gem(VGOOD))
    big = b"0" * (llm.VISION_MAX_BYTES + 1)
    assert llm.transcribe_image(big, "image/jpeg", transport=t) == []
    assert llm.transcribe_image(IMG, "image/tiff", transport=t) == []
    assert llm.transcribe_image(b"", "image/jpeg", transport=t) == []
    assert t.calls == []


def test_vision_missing_key_returns_empty(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY")
    assert llm.transcribe_image(IMG, "image/jpeg", transport=Mock()) == []


def test_vision_default_timeout_is_15s(monkeypatch):
    seen = {}

    class R:
        def read(self):
            return json.dumps(gem(VGOOD)).encode()

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        seen["timeout"] = timeout
        seen["body"] = json.loads(req.data)
        return R()

    monkeypatch.setattr(llm.urllib.request, "urlopen", fake_urlopen)
    assert len(llm.transcribe_image(IMG, "image/jpeg")) == 2
    assert seen["timeout"] == 15 and "thinkingConfig" not in json.dumps(seen["body"])
    llm.structure_lines(LINES)
    assert seen["timeout"] == 8


def test_vision_bedrock_image_and_pdf(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "bedrock")
    monkeypatch.setenv("BEDROCK_MODEL_ID", "test-model")

    class FakeBedrock:
        def __init__(self):
            self.kw = []

        def converse(self, **kw):
            self.kw.append(kw)
            return {"output": {"message": {"content": [{"text": json.dumps(VGOOD)}]}}}

    fb = FakeBedrock()
    llm.set_bedrock_client(fb)
    assert len(llm.transcribe_image(IMG, "image/jpeg")) == 2
    assert fb.kw[0]["messages"][0]["content"][0]["image"]["format"] == "jpeg"
    llm.transcribe_image(b"%PDF-1.4", "application/pdf")
    assert fb.kw[1]["messages"][0]["content"][0]["document"]["format"] == "pdf"
    monkeypatch.delenv("BEDROCK_MODEL_ID")
    assert llm.transcribe_image(IMG, "image/jpeg") == [] and len(fb.kw) == 2
