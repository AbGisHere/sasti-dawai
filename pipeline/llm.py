"""LLM fallback (provider-pluggable) for lines the rule parser could not handle,
and for composition inference when a brand is missing from the dataset.

Provider chosen by env LLM_PROVIDER = gemini (default) | bedrock.

Hard rules (also stated in the prompts):
  * ONLY transcribe what is written; never invent or infer a medicine, dose,
    timing or composition. If unsure: low confidence / empty result.
  * Every LLM-structured medicine is capped at confidence "medium", source="llm".
  * Nothing here ever raises into the pipeline: failures return [].
  * Prescription text is never logged (only counts / step names).

Tests inject a transport: `set_transport(fn)` for Gemini, where
`fn(url, headers, body) -> dict` returns the parsed JSON response, and
`set_bedrock_client(obj)` for Bedrock (object with `.converse(**kw)`).
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.request
from typing import Any, Callable, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from pipeline.models import ExtractedMedicine

log = logging.getLogger(__name__)

Transport = Callable[[str, dict, dict], dict]

_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_DEFAULT_GEMINI_MODEL = "gemini-flash-lite-latest"
_TIMEOUT_S = 8   # must fit inside the 29s /process Lambda

# ---- injectable seams (tests) and caches
_transport: Optional[Transport] = None
_bedrock_client: Any = None
_api_key_cache: Optional[str] = None


def set_transport(fn: Optional[Transport]) -> None:
    global _transport
    _transport = fn


def set_bedrock_client(client: Any) -> None:
    global _bedrock_client
    _bedrock_client = client


def reset_caches() -> None:
    global _api_key_cache
    _api_key_cache = None


# ------------------------------------------------------------------ prompts
_RULES = (
    "You are a careful transcription assistant for printed or handwritten Indian medical "
    "prescriptions. ONLY transcribe what is written in the supplied text. Never invent or infer a "
    "medicine, a dose, a timing or a composition that is not explicitly written. Do not correct a "
    "brand name to another product. If you are unsure about a field, leave it as an empty string; if "
    "you are unsure whether a line is a medicine at all, return nothing for it. Output JSON only."
)

_STRUCTURE_SYSTEM = _RULES + (
    " Each input line is OCR text that a rule-based parser could not handle. For every line that is "
    "clearly a medicine order, return one object with fields: raw_text (the line as given), "
    "brand_name (exactly as written), strength (as written, e.g. '40 mg'), form (tablet, capsule, "
    "syrup, injection, ... only if written or given by a prefix like Tab/Cap/Syp), dose_pattern "
    "(as written, e.g. '1-0-1'), frequency_raw (as written, e.g. 'BD'), food_relation (one of "
    "after_food, before_food, with_food, unspecified), special_instructions, duration (as written), "
    "confidence (high, medium or low - use low when text is garbled or you guessed anything). "
    "Return {\"medicines\": []} if there is nothing certain."
)

_COMPOSITION_SYSTEM = _RULES + (
    " Given a brand name, strength and form, list the active salts ONLY if you are certain of the "
    "standard Indian formulation of that exact brand. Each item has salt (generic name, lower case) "
    "and strength (as a string, e.g. '40 mg'). If you are not certain, return {\"components\": []}. "
    "Never guess from similar-sounding names."
)

_FOOD = ["after_food", "before_food", "with_food", "unspecified"]
_CONF = ["high", "medium", "low"]

_MED_PROPS = {
    "raw_text": {"type": "STRING"},
    "brand_name": {"type": "STRING"},
    "strength": {"type": "STRING"},
    "form": {"type": "STRING"},
    "dose_pattern": {"type": "STRING"},
    "frequency_raw": {"type": "STRING"},
    "food_relation": {"type": "STRING", "enum": _FOOD},
    "special_instructions": {"type": "STRING"},
    "duration": {"type": "STRING"},
    "confidence": {"type": "STRING", "enum": _CONF},
}
STRUCTURE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "medicines": {
            "type": "ARRAY",
            "items": {"type": "OBJECT", "properties": _MED_PROPS, "required": ["brand_name", "raw_text"]},
        }
    },
    "required": ["medicines"],
}
COMPOSITION_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "components": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {"salt": {"type": "STRING"}, "strength": {"type": "STRING"}},
                "required": ["salt", "strength"],
            },
        }
    },
    "required": ["components"],
}


# ------------------------------------------------------------------ validation models
class _LlmMed(BaseModel):
    raw_text: str = ""
    brand_name: str
    strength: str = ""
    form: str = ""
    dose_pattern: str = ""
    frequency_raw: str = ""
    food_relation: Literal["after_food", "before_food", "with_food", "unspecified"] = "unspecified"
    special_instructions: str = ""
    duration: str = ""
    confidence: Literal["high", "medium", "low"] = "low"


class _LlmMeds(BaseModel):
    medicines: list[_LlmMed] = Field(default_factory=list)


class _LlmComponent(BaseModel):
    salt: str
    strength: str = ""


class _LlmComposition(BaseModel):
    components: list[_LlmComponent] = Field(default_factory=list)


# ------------------------------------------------------------------ providers
def _provider() -> str:
    return (os.environ.get("LLM_PROVIDER") or "gemini").strip().lower()


def _urllib_transport(url: str, headers: dict, body: dict) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as resp:  # noqa: S310 (fixed https URL)
        return json.loads(resp.read().decode("utf-8"))


def _gemini_key() -> str:
    global _api_key_cache
    if _api_key_cache:
        return _api_key_cache
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        param = os.environ.get("GEMINI_KEY_PARAM")
        if not param:
            raise RuntimeError("No GEMINI_API_KEY or GEMINI_KEY_PARAM configured")
        import boto3  # lazy

        ssm = boto3.client("ssm", region_name=os.environ.get("AWS_REGION") or None)
        key = ssm.get_parameter(Name=param, WithDecryption=True)["Parameter"]["Value"]
    _api_key_cache = key
    return key


def _call_gemini(system: str, user: str, schema: dict, transport: Optional[Transport]) -> str:
    model = os.environ.get("GEMINI_MODEL") or _DEFAULT_GEMINI_MODEL
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": schema,
        },
    }
    # Thinking settings differ across Gemini generations (and some reject them with 400),
    # so none are sent; use a lite/flash model for speed.
    headers = {"x-goog-api-key": _gemini_key()}
    send = transport or _transport or _urllib_transport
    data = send(_GEMINI_URL.format(model=model), headers, body)
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _call_bedrock(system: str, user: str, schema: dict) -> str:
    # Model id comes only from env, e.g. an Amazon Nova Lite id or inference profile.
    model_id = os.environ.get("BEDROCK_MODEL_ID")
    if not model_id:
        raise RuntimeError("BEDROCK_MODEL_ID is not set")
    client = _bedrock_client
    if client is None:
        import boto3  # lazy

        client = boto3.client("bedrock-runtime", region_name=os.environ.get("BEDROCK_REGION") or None)
    prompt = user + "\n\nReturn ONLY JSON matching this schema (no prose, no code fences):\n" + json.dumps(schema)
    resp = client.converse(
        modelId=model_id,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"temperature": 0, "maxTokens": 2000},
    )
    return resp["output"]["message"]["content"][0]["text"]


def _generate(system: str, user: str, schema: dict, transport: Optional[Transport]) -> str:
    if _provider() == "bedrock":
        return _call_bedrock(system, user, schema)
    return _call_gemini(system, user, schema, transport)


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def _loads(text: str) -> Any:
    return json.loads(_FENCE.sub("", text.strip()))


def _generate_validated(system: str, user: str, schema: dict, model_cls: type, transport: Optional[Transport]):
    """Call the model; validate; retry once on any failure; None if both attempts fail."""
    for attempt in (1, 2):
        try:
            return model_cls.model_validate(_loads(_generate(system, user, schema, transport)))
        except (ValueError, ValidationError, KeyError, IndexError, TypeError) as e:
            # ValueError covers json.JSONDecodeError. Log the class only, never content.
            log.warning("llm: attempt %d invalid response (%s)", attempt, type(e).__name__)
        except Exception as e:  # network / auth / SDK errors
            log.warning("llm: attempt %d call failed (%s %s)", attempt, type(e).__name__, getattr(e, "code", ""))
    return None


# ------------------------------------------------------------------ public API
def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _grounded(brand: str, source_text: str) -> bool:
    """Reject medicines whose brand does not appear in the input (anti-hallucination)."""
    b, src = _norm(brand), _norm(source_text)
    if len(b) < 2:
        return False
    if b in src:
        return True
    try:
        from rapidfuzz import fuzz

        return fuzz.partial_ratio(b, src) >= 85
    except Exception:  # pragma: no cover
        return False


def structure_lines(lines: list[str], *, transport: Optional[Transport] = None) -> list[ExtractedMedicine]:
    """Structure OCR lines the rule parser could not handle. Never raises."""
    lines = [l for l in lines if l and l.strip()]
    if not lines:
        return []
    user = "Prescription lines (one per line):\n" + "\n".join(lines)
    parsed = _generate_validated(_STRUCTURE_SYSTEM, user, STRUCTURE_SCHEMA, _LlmMeds, transport)
    if parsed is None:
        log.warning("llm: structure_lines gave up")
        return []
    source_text = " ".join(lines)
    out: list[ExtractedMedicine] = []
    for m in parsed.medicines:
        brand = m.brand_name.strip()
        if not brand or not _grounded(brand, source_text):
            continue
        conf = "medium" if m.confidence == "high" else m.confidence  # cap at medium
        raw = m.raw_text.strip()
        if not raw:
            raw = next((l for l in lines if _norm(brand) in _norm(l)), "")
        out.append(
            ExtractedMedicine(
                raw_text=raw,
                brand_name=brand,
                strength=m.strength.strip(),
                form=m.form.strip(),
                dose_pattern=m.dose_pattern.strip(),
                frequency_raw=m.frequency_raw.strip(),
                food_relation=m.food_relation,
                special_instructions=m.special_instructions.strip(),
                duration=m.duration.strip(),
                confidence=conf,  # type: ignore[arg-type]
                source="llm",
            )
        )
    log.info("llm: structured %d of %d returned", len(out), len(parsed.medicines))
    return out


def infer_composition(
    brand: str, strength: str, form: str, *, transport: Optional[Transport] = None
) -> list[dict]:
    """Best-effort active salts for a brand missing from the dataset. [] when unsure. Never raises."""
    if not brand or not brand.strip():
        return []
    user = "Brand: %s\nStrength: %s\nForm: %s" % (brand.strip(), strength.strip(), form.strip())
    parsed = _generate_validated(_COMPOSITION_SYSTEM, user, COMPOSITION_SCHEMA, _LlmComposition, transport)
    if parsed is None:
        return []
    return [
        {"salt": c.salt.strip(), "strength": c.strength.strip()}
        for c in parsed.components
        if c.salt.strip()
    ]
