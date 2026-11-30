"""Step 1b: deterministic rule parser for OCR'd Indian prescriptions.

`parse_lines` returns (medicines, unparsed, unreadable):
  medicines   ExtractedMedicine list, source="rules", RAW strings (no unit normalisation)
  unparsed    OcrLine candidates that look like medicine lines but could not be
              parsed -> the only lines ever sent to the LLM fallback
  unreadable  text of low-confidence / garbled lines we will not guess at

Nothing here logs prescription text.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from pipeline.models import ExtractedMedicine
from pipeline.ocr import OcrLine

UNREADABLE_CONF = 60.0   # non-medicine lines below this -> unreadable
LLM_MIN_CONF = 50.0      # unparsed candidates below this are not shown to the LLM

# ------------------------------------------------------------------ prefixes
_FORMS = {
    "tab": "tablet", "tabs": "tablet", "tablet": "tablet", "tablets": "tablet",
    "cap": "capsule", "caps": "capsule", "capsule": "capsule", "capsules": "capsule",
    "syp": "syrup", "syr": "syrup", "syrup": "syrup",
    "inj": "injection", "injection": "injection",
    "oint": "ointment", "ointment": "ointment",
    "cream": "cream", "drop": "drops", "drops": "drops", "gel": "gel",
    "susp": "suspension", "suspension": "suspension", "lotion": "lotion",
    "sachet": "sachet", "powder": "powder",
}
_WORD_FORMS = "|".join(sorted(_FORMS, key=len, reverse=True))
# Word prefixes ("Tab", "Tab.", "Cap") and dotted single letters ("T.", "C.").
_PREFIX_RE = re.compile(
    r"^(?:(?P<word>%s)\b\.?|(?P<letter>[TtCc])\.)\s*(?=[A-Za-z0-9])" % _WORD_FORMS,
    re.IGNORECASE,
)
_LETTER_FORMS = {"t": "tablet", "c": "capsule"}
_MID_PREFIX_RE = re.compile(
    r"(?:(?<=\s)|(?<=[,;]))(?=(?:tab|tablet|cap|capsule|syp|syr|inj|oint)\b\.?\s*[A-Za-z])",
    re.IGNORECASE,
)

_NUM_PREFIX_RE = re.compile(r"^\s*\(?\d{1,2}\s*[).]\s+|^\s*[-*•●]\s+")
_RX_RE = re.compile(r"^\W*(?:rx|℞|r/)(?![A-Za-z])\s*[:.\-]?\s*", re.IGNORECASE)
_RX_ANY_RE = re.compile(r"(?:^|\s)(?:rx|℞)(?![A-Za-z])", re.IGNORECASE)

# ------------------------------------------------------------------ headers
_HEADER_START = re.compile(
    r"^\W*(?:dr\b|doctor\b|patient\b|name\b|pt\b|age\b|sex\b|gender\b|date\b|dated\b|"
    r"reg\b|regn\b|registration\b|phone\b|ph\b|mob\b|mobile\b|tel\b|email\b|e-mail\b|address\b|"
    r"addr\b|sign\b|signature\b|clinic\b|hospital\b|diagnosis\b|dx\b|c/o\b|bp\b|weight\b|wt\b|"
    r"pulse\b|temp\b|follow\b|review\b|advice\b|valid\b|next\b|opd\b|uhid\b|mrn\b|timings?\b|"
    r"consultation\b|height\b|ht\b|spo2\b|sample\b|stamp\b|seal\b)",
    re.IGNORECASE,
)
_HEADER_ANY = re.compile(
    r"\breg(?:istration|n)?\.?\s*(?:no|number|#)|\b(?:clinic|hospital|nursing home|medical cent(?:er|re)|"
    r"polyclinic|diagnostic)\b|\b(?:mbbs|bams|bhms|b\.?d\.?s\b|m\.?d\.?\b|m\.?s\.?\b|dnb|mci|nmc)\b|"
    r"\b\d{10}\b|\+91|\S+@\S+\.\w+|\bpin\s*(?:code)?\s*:?\s*\d{6}\b|\b\d{6}\b|"
    r"\b\d{1,2}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*(?:\d{4}|\d{2})\b|"
    r"\b(?:signature|stamp|synthetic)\b|\bage\s*[:/]|\bpatient\b|\bwww\.",
    re.IGNORECASE,
)

# ------------------------------------------------------------------ tokens
_FRAC = r"(?:\d?[½¼¾]|\d/\d|\d(?:\.\d+)?)"
_DOSE_RE = re.compile(
    r"(?<![\d.\w/])%s(?:\s*[-–—]\s*%s){1,3}(?![\d./]|\w)" % (_FRAC, _FRAC)
)

_FREQ_CODES = (
    r"O\.?D|B\.?D|B\.?I\.?D|T\.?D\.?S|T\.?I\.?D|Q\.?I\.?D|Q\.?D|H\.?S|S\.?O\.?S|P\.?R\.?N|STAT"
)
_FREQ_WORDS = (
    r"once\s+(?:a\s+)?(?:day|daily)|twice\s+(?:a\s+)?(?:day|daily)|thrice\s+(?:a\s+)?(?:day|daily)|"
    r"three\s+times\s+(?:a\s+)?(?:day|daily)|at\s+(?:night|bedtime)|bed\s*time|nocte|"
    r"every\s+\d+\s*(?:hours?|hrs?|h)|\bq\d+h\b|in\s+the\s+(?:morning|evening|night)"
)
_FREQ_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:%s)\.?(?![A-Za-z0-9])|\b(?:%s)\b" % (_FREQ_CODES, _FREQ_WORDS),
    re.IGNORECASE,
)

# (regex, relation, keep_phrase_in_special_instructions)
_FOOD_PATTERNS = [
    (r"khana\s+khane\s+(?:ke\s+)?(?:baad|bad)|khane\s+ke\s+(?:baad|bad)|baad\s+mein", "after_food", False),
    (r"khane\s+(?:se\s+|ke\s+)?(?:pehle|pahle)|khali\s+pet", "before_food", False),
    (r"after\s+(?:food|meals?|eating)|post\s+prandial|\bP\.?C\.?(?![A-Za-z0-9])", "after_food", False),
    (r"after\s+(?:breakfast|lunch|dinner)", "after_food", True),
    (r"before\s+(?:food|meals?|eating)|empty\s+stomach|\bA\.?C\.?(?![A-Za-z0-9])", "before_food", False),
    (r"before\s+(?:breakfast|lunch|dinner)", "before_food", True),
    (r"with\s+(?:food|meals?)|along\s+with\s+food", "with_food", False),
]
_FOOD_RE = [(re.compile(p, re.IGNORECASE), rel, keep) for p, rel, keep in _FOOD_PATTERNS]
_FOOD_KEEP_SLOT = re.compile(r"breakfast|lunch|dinner|empty\s+stomach|khali\s+pet", re.IGNORECASE)

_UNIT = r"(?:mcg|µg|ug|mg|gms?|g|ml|iu|i\.u\.|units?|%)"
_NUM = r"\d+(?:\.\d+)?"
_STRENGTH_UNIT_RE = re.compile(
    r"(?<![\d.])%s\s*%s(?![A-Za-z])(?:\s*[/+]\s*(?:%s)?\s*%s(?![A-Za-z]))*" % (_NUM, _UNIT, _NUM, _UNIT),
    re.IGNORECASE,
)
_STRENGTH_COMBO_RE = re.compile(r"(?<![\w.])%s\s*[/+]\s*%s(?![\w.])" % (_NUM, _NUM))
_BARE_NUM_RE = re.compile(r"(?<![\w.])%s(?![\w.%%/])" % _NUM)

_DUR_UNIT = r"(?:days?|d|weeks?|wks?|w|months?|mths?|mon|m|years?|yrs?)"
_DURATION_RE = re.compile(
    r"(?:\b(?:x|×|for(?:\s+next)?|upto|up\s+to|till)\s*(?P<a>\d+)\s*(?P<au>%s)(?![A-Za-z]))|"
    r"(?:(?<![\w.])(?P<b>\d{1,3})\s*(?P<bu>days?|wks?|weeks?|months?|mths?)(?![A-Za-z]))|"
    r"(?:(?<![\w.])(?P<c>[1-9]|1[0-2])(?P<cu>[MWD])(?![A-Za-z0-9/]))|"
    r"(?P<cont>\b(?:cont(?:inue)?\b\.?|ongoing|life\s*long|lifelong|regularly)\b\.?)"
    % _DUR_UNIT,
    re.IGNORECASE,
)
# bare 1M / 2W / 5D must be upper case (re.IGNORECASE above would also accept "1d"/"5m")
_QTY_RE = re.compile(
    r"(?<![\w.])(?:\d+(?:\.\d+)?|[½¼¾]|\d[½¼¾])\s*"
    r"(?:tabs?|tablets?|caps?|capsules?|puffs?|drops?|tsp|teaspoons?|spoons?)\b\.?",
    re.IGNORECASE,
)

_RELEASE_SUFFIX = {
    "SR", "ER", "XR", "MR", "CR", "XL", "H", "AM", "MT", "PLUS", "FORTE", "DS", "LS", "GP", "SP", "D", "M",
}
_FILLER = {"take", "taken", "to", "be", "the", "a", "and", "in", "on", "of", "is", "are", "tablet", "tab", "daily"}
_NOT_BRAND = {
    "take", "continue", "cont", "advice", "advised", "use", "apply", "give", "for", "to", "with", "after",
    "before", "x", "once", "twice", "thrice", "daily", "at", "every", "dose", "sos",
}
_LIQUID_FORMS = {"syrup", "suspension", "drops"}

_STRIP_CHARS = " \t-–—:;,.|/()[]*_"


# ------------------------------------------------------------------ extraction
@dataclass
class _Span:
    kind: str
    start: int
    end: int
    value: str


@dataclass
class _Fields:
    strength: str = ""
    dose_pattern: str = ""
    frequency: list[str] = field(default_factory=list)
    food: str = "unspecified"
    duration: str = ""
    extra: list[str] = field(default_factory=list)  # special instructions
    spans: list[_Span] = field(default_factory=list)


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _overlaps(spans: list[_Span], start: int, end: int) -> bool:
    return any(start < s.end and end > s.start for s in spans)


def _add(spans: list[_Span], kind: str, m: "re.Match[str]", value: Optional[str] = None) -> bool:
    if _overlaps(spans, m.start(), m.end()):
        return False
    spans.append(_Span(kind, m.start(), m.end(), _norm_ws(value if value is not None else m.group(0))))
    return True


def _scan(text: str, form: str, allow_bare_strength: bool) -> list[_Span]:
    """Locate instruction tokens in `text`. Spans never overlap."""
    spans: list[_Span] = []
    for m in _DOSE_RE.finditer(text):
        _add(spans, "dose", m)
    for m in _DURATION_RE.finditer(text):
        raw = m.group(0)
        if m.group("cu") and not (m.group("c") and m.group("cu").isupper()):
            continue
        if m.group("cont"):
            _add(spans, "duration", m, raw.strip(" ."))
        elif m.group("a"):
            _add(spans, "duration", m, "%s %s" % (m.group("a"), m.group("au")))
        elif m.group("b"):
            _add(spans, "duration", m, "%s %s" % (m.group("b"), m.group("bu")))
        else:
            _add(spans, "duration", m, "%s%s" % (m.group("c"), m.group("cu")))
    for rx, rel, keep in _FOOD_RE:
        for m in rx.finditer(text):
            if _add(spans, "food", m, rel):
                if keep or _FOOD_KEEP_SLOT.search(m.group(0)):
                    spans[-1].value = rel + "|" + _norm_ws(m.group(0))
    for m in _FREQ_RE.finditer(text):
        _add(spans, "freq", m)
    for m in _QTY_RE.finditer(text):
        _add(spans, "qty", m)
    for m in _STRENGTH_UNIT_RE.finditer(text):
        val = _norm_ws(m.group(0))
        # syrup "5 ml TDS": a lone volume is a dose, not a strength
        if form in _LIQUID_FORMS and re.fullmatch(r"%s\s*ml" % _NUM, val, re.IGNORECASE):
            _add(spans, "qty", m)
        else:
            _add(spans, "strength", m)
    for m in _STRENGTH_COMBO_RE.finditer(text):
        a, b = re.split(r"[/+]", m.group(0))
        if re.fullmatch(r"\d", a.strip()) and re.fullmatch(r"\d", b.strip()):
            continue  # "1/2" style fraction, not a strength
        _add(spans, "strength", m)
    if allow_bare_strength and not any(s.kind == "strength" for s in spans):
        for m in _BARE_NUM_RE.finditer(text):
            if m.group(0) == "1" or _overlaps(spans, m.start(), m.end()):
                continue
            spans.append(_Span("strength", m.start(), m.end(), m.group(0)))
            break
    spans.sort(key=lambda s: s.start)
    return spans


def _collect(spans: list[_Span], f: _Fields) -> None:
    for s in spans:
        if s.kind == "strength" and not f.strength:
            f.strength = s.value
        elif s.kind == "dose" and not f.dose_pattern:
            f.dose_pattern = re.sub(r"\s*([-\u2013\u2014])\s*", r"\1", s.value)
        elif s.kind == "freq":
            f.frequency.append(s.value)
        elif s.kind == "food":
            rel, _, phrase = s.value.partition("|")
            if f.food == "unspecified":
                f.food = rel
            if phrase:
                f.extra.append(phrase)
        elif s.kind == "duration" and not f.duration:
            f.duration = s.value
        elif s.kind == "qty":
            f.extra.append(s.value)


def _leftover(text: str, spans: list[_Span], start: int = 0) -> str:
    parts, pos = [], start
    for s in spans:
        if s.end <= start:
            continue
        if s.start > pos:
            parts.append(text[pos:s.start])
        pos = max(pos, s.end)
    parts.append(text[pos:])
    words = [w for w in re.split(r"\s+", " ".join(parts)) if w.strip(_STRIP_CHARS)]
    words = [w.strip(_STRIP_CHARS) for w in words]
    words = [w for w in words if w and w.lower() not in _FILLER]
    return " ".join(words)


# ------------------------------------------------------------------ line classes
@dataclass
class _Parsed:
    fields: _Fields
    form: str
    brand: str
    leftover: str


def _strip_rx(text: str) -> tuple[str, bool]:
    m = _RX_RE.match(text)
    if m:
        return text[m.end():], True
    return text, False


def _is_header(text: str) -> bool:
    return bool(_HEADER_START.match(text) or _HEADER_ANY.search(text))


def _split_segments(text: str) -> list[str]:
    parts = [p for p in _MID_PREFIX_RE.split(text) if p and p.strip(_STRIP_CHARS)]
    return parts if len(parts) > 1 else [text]


def _parse_medicine_segment(seg: str, form: str) -> Optional[_Parsed]:
    """Parse the body of a medicine line (number / Rx / form prefix already stripped)."""
    body = seg.strip()
    spans = _scan(body, form, allow_bare_strength=True)
    if any(s.start == 0 for s in spans):
        return None  # an instruction token is the very first thing -> no brand
    brand_end = min((s.start for s in spans), default=len(body))
    brand = body[:brand_end]
    # release suffix written after the strength: "Glycomet 500 SR"
    st = next((s for s in spans if s.kind == "strength"), None)
    if st is not None:
        m = re.match(r"\s*([A-Za-z]{1,5})(?![A-Za-z0-9])", body[st.end:])
        if m and m.group(1).upper() in _RELEASE_SUFFIX:
            a0, b0 = st.end + m.start(1), st.end + m.end(1)
            if not _overlaps(spans, a0, b0):
                brand = brand.rstrip() + " " + m.group(1)
                spans.append(_Span("suffix", a0, b0, m.group(1)))
                spans.sort(key=lambda x: x.start)
    brand = _norm_ws(brand.strip(_STRIP_CHARS))
    if len(re.findall(r"[A-Za-z]", brand)) < 2 or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 \-.&']*", brand):
        return None
    n_tokens = sum(1 for s in spans if s.kind != "suffix")
    words = brand.split()
    if (len(words) > 5 and n_tokens == 0) or (len(words) > 3 and not any(s.kind == "strength" for s in spans)):
        return None  # a sentence, not a drug name
    if any(re.fullmatch(r"%s|tablets?|capsules?|times|daily|day" % _UNIT, w.strip(_STRIP_CHARS), re.IGNORECASE) for w in words[1:]):
        return None  # "Telmisartan forty mg": spelled-out / garbled strength -> leave to LLM
    f = _Fields(spans=spans)
    _collect([s for s in spans if s.kind != "suffix"], f)
    return _Parsed(f, form, brand, _leftover(body, spans, brand_end))


def _confidence(med_brand: str, strength: str, dose: str, freq: str, lines: list[OcrLine]) -> str:
    conf_min = min(l.confidence for l in lines)
    complete = bool(med_brand and strength and (dose or freq))
    if conf_min >= 95 and complete:
        return "high"
    if conf_min >= 80:
        return "medium"
    return "low"


def _build(p: _Parsed, line: OcrLine, raw: str) -> ExtractedMedicine:
    f = p.fields
    extra = list(f.extra)
    if p.leftover:
        extra.append(p.leftover)
    freq = " ".join(f.frequency)
    return ExtractedMedicine(
        raw_text=raw,
        brand_name=p.brand,
        strength=f.strength,
        form=p.form,
        dose_pattern=f.dose_pattern,
        frequency_raw=freq,
        food_relation=f.food,  # type: ignore[arg-type]
        special_instructions="; ".join(dict.fromkeys(e for e in extra if e)),
        duration=f.duration,
        confidence=_confidence(p.brand, f.strength, f.dose_pattern, freq, [line]),  # type: ignore[arg-type]
        source="rules",
    )


def _is_instruction_only(line: OcrLine) -> bool:
    text = line.text.strip()
    if line.confidence < UNREADABLE_CONF or _is_header(text):
        return False
    spans = _scan(text, "", allow_bare_strength=False)
    if not spans:
        return False
    left = _leftover(text, spans)
    return len(left.split()) <= 5 and bool(re.fullmatch(r"[A-Za-z .,'\-]*", left))


def _merge_continuation(
    med: ExtractedMedicine, line: OcrLine, form: str,
    min_conf: float = UNREADABLE_CONF, allow_strength: bool = True,
) -> Optional[ExtractedMedicine]:
    """Merge an instruction-only line into the preceding medicine. None if it is not one."""
    text = line.text.strip()
    spans = _scan(text, form, allow_bare_strength=False)
    # Allow a leading bare strength ("500 mg" already handled; "500 1-0-1" here).
    if allow_strength and not med.strength:
        m = re.match(r"\s*(%s)(?![\w.%%/])" % _NUM, text)
        if m and m.group(1) != "1" and not _overlaps(spans, m.start(1), m.end(1)):
            spans.append(_Span("strength", m.start(1), m.end(1), m.group(1)))
            spans.sort(key=lambda s: s.start)
    if not spans:
        return None
    left = _leftover(text, spans)
    if len(left.split()) > 5 or not re.fullmatch(r"[A-Za-z .,'\-]*", left):
        return None  # prose / garbled text, not a pure instruction line
    if line.confidence < min_conf:
        return None
    f = _Fields()
    _collect(spans, f)
    if left:
        f.extra.append(left)
    extra = [e for e in [med.special_instructions] + f.extra if e]
    freq = med.frequency_raw if med.frequency_raw else " ".join(f.frequency)
    strength = med.strength or f.strength
    dose = med.dose_pattern or f.dose_pattern
    updated = med.model_copy(update={
        "raw_text": med.raw_text + " " + text,
        "strength": strength,
        "dose_pattern": dose,
        "frequency_raw": freq,
        "food_relation": med.food_relation if med.food_relation != "unspecified" else f.food,
        "duration": med.duration or f.duration,
        "special_instructions": "; ".join(dict.fromkeys(extra)),
    })
    return updated


# ------------------------------------------------------------------ public API
def has_rx_symbol(lines: list[OcrLine]) -> bool:
    return any(_RX_ANY_RE.search(l.text) for l in lines)


def parse_lines(lines: list[OcrLine]) -> tuple[list[ExtractedMedicine], list[OcrLine], list[str]]:
    meds: list[ExtractedMedicine] = []
    unparsed: list[OcrLine] = []
    unreadable: list[str] = []
    # per emitted medicine: [lines used, form]; used to recompute confidence after merges
    used: list[list] = []
    last_idx: Optional[int] = None  # index into meds of a medicine directly eligible for continuation
    pending: Optional[int] = None   # index into `unparsed` of a candidate directly eligible for continuation
    anchors: dict[int, OcrLine] = {}      # med index -> the single OCR line it came from (for geometry linking)
    orphans: list[tuple[OcrLine, str]] = []  # non-medicine, non-header lines not placed sequentially

    for line in lines:
        raw_text = line.text.strip()
        if not raw_text:
            continue
        prev_pending, pending = pending, None
        text, _rx = _strip_rx(raw_text)
        text = text.strip()
        if not text:
            last_idx = None
            continue

        num_m = _NUM_PREFIX_RE.match(text)
        numbered = bool(num_m)
        stripped = text[num_m.end():] if num_m else text
        stripped, _rx2 = _strip_rx(stripped)
        pm = _PREFIX_RE.match(stripped)
        has_prefix = bool(pm)
        form = ""
        if pm:
            form = _FORMS.get((pm.group("word") or "").lower()) or _LETTER_FORMS[(pm.group("letter") or "t").lower()]
            body = stripped[pm.end():]
        else:
            body = stripped

        # ---- is this a medicine line?
        is_med = False
        if has_prefix:
            is_med = True
        elif _is_header(text):
            is_med = False
        elif _DOSE_RE.search(body) and re.match(r"\s*[A-Za-z]", body) \
                and body.split()[0].lower().strip(_STRIP_CHARS) not in _NOT_BRAND:
            is_med = True
        elif numbered and re.match(r"\s*[A-Za-z]", body):
            sp = _scan(body, "", allow_bare_strength=True)
            is_med = any(s.kind in ("strength", "dose", "freq") for s in sp)

        if not is_med:
            if _is_header(text):
                last_idx = None
                continue
            # instruction line following an unparsed candidate: hand both to the LLM together
            if prev_pending is not None and last_idx is None and _is_instruction_only(line):
                prev = unparsed[prev_pending]
                unparsed[prev_pending] = OcrLine(
                    text=prev.text.strip() + " " + raw_text,
                    confidence=min(prev.confidence, line.confidence),
                    page=prev.page, top=prev.top, left=prev.left,
                )
                pending = prev_pending
                continue
            # continuation of the previous medicine?
            if last_idx is not None:
                merged = _merge_continuation(meds[last_idx], line, used[last_idx][1])
                if merged is not None:
                    merged_lines = used[last_idx][0] + [line]
                    used[last_idx][0] = merged_lines
                    meds[last_idx] = _recompute_conf(merged, merged_lines)
                    continue
            last_idx = None
            orphans.append((line, raw_text))
            if line.confidence < UNREADABLE_CONF and re.search(r"[A-Za-z0-9]", text):
                unreadable.append(raw_text)
            continue

        # ---- medicine line(s)
        segs = _split_segments(body) if has_prefix or numbered else [body]
        seg_prefix_form = form
        produced = 0
        for i, seg in enumerate(segs):
            seg_form = seg_prefix_form
            if i > 0:
                pm2 = _PREFIX_RE.match(seg.strip())
                if pm2:
                    seg_form = _FORMS.get((pm2.group("word") or "").lower()) or _LETTER_FORMS[(pm2.group("letter") or "t").lower()]
                    seg = seg.strip()[pm2.end():]
            parsed = _parse_medicine_segment(seg, seg_form)
            if parsed is None:
                if line.confidence >= LLM_MIN_CONF:
                    if not any(u is line for u in unparsed):
                        unparsed.append(line)
                elif raw_text not in unreadable:
                    unreadable.append(raw_text)
                continue
            med = _build(parsed, line, raw_text if len(segs) == 1 else seg.strip())
            meds.append(med)
            used.append([[line], seg_form])
            if len(segs) == 1:
                anchors[len(meds) - 1] = line
            produced += 1
        last_idx = len(meds) - 1 if produced == 1 and len(segs) == 1 else None
        if produced == 0 and len(segs) == 1 and unparsed and unparsed[-1] is line:
            pending = len(unparsed) - 1

    _link_by_geometry(meds, used, anchors, orphans, unreadable)
    return meds, unparsed, unreadable


# ------------------------------------------------------------------ geometry linking
# Handwritten prescriptions often put the dose / duration on its own line, below or to the
# right of the medicine, with other (garbled) lines in between in Textract's reading order.
GEO_MIN_CONF = 40.0      # lowest OCR confidence accepted for a geometry-linked dose line
_GEO_H_MIN, _GEO_H_MAX, _GEO_H_DEFAULT = 0.025, 0.05, 0.03


def _has_geometry(line: OcrLine) -> bool:
    return line.top > 0.0 or line.left > 0.0


def _line_height(lines: list[OcrLine]) -> float:
    """Estimate line pitch (normalised) from gaps between consecutive line tops on a page."""
    tops = sorted({round(l.top, 4) for l in lines if _has_geometry(l)})
    gaps = sorted(b - a for a, b in zip(tops, tops[1:]) if b - a > 0.004)
    if not gaps:
        return _GEO_H_DEFAULT
    return min(max(gaps[len(gaps) // 2], _GEO_H_MIN), _GEO_H_MAX)


def _link_by_geometry(
    meds: list[ExtractedMedicine],
    used: list[list],
    anchors: dict[int, OcrLine],
    orphans: list[tuple[OcrLine, str]],
    unreadable: list[str],
) -> None:
    """Attach stray dose/duration/frequency lines to the nearest medicine above or to the left.

    A line is linked when it has no medicine prefix, is instruction-only, and sits on the same
    row to the right of a medicine line or up to ~2 line-heights below it. It only ever fills
    fields the medicine does not have yet. Mutates `meds`, `used` and `unreadable` in place.
    """
    if not anchors or not orphans:
        return
    all_lines = [l for l, _ in orphans] + list(anchors.values())
    h_by_page = {pg: _line_height([l for l in all_lines if l.page == pg]) for pg in {l.page for l in all_lines}}
    for line, raw in sorted(orphans, key=lambda o: (o[0].page, o[0].top, o[0].left)):
        if not _has_geometry(line) or line.confidence < GEO_MIN_CONF:
            continue
        h = h_by_page[line.page]
        best: Optional[tuple[float, int]] = None
        for idx, a in anchors.items():
            if a.page != line.page or not _has_geometry(a):
                continue
            dy = line.top - a.top
            same_row = abs(dy) <= 0.5 * h
            below = 0.5 * h < dy <= 2.0 * h
            if not (same_row or below):
                continue
            if same_row and line.left <= a.left:
                continue
            if below and line.left < a.left - 0.1:
                continue
            dist = abs(dy) + (0.0 if same_row else 0.001)
            if best is None or dist < best[0]:
                best = (dist, idx)
        if best is None:
            continue
        idx = best[1]
        before = meds[idx]
        merged = _merge_continuation(before, line, used[idx][1], min_conf=GEO_MIN_CONF, allow_strength=False)
        if merged is None:
            continue
        if (merged.dose_pattern, merged.frequency_raw, merged.duration, merged.food_relation) == (
            before.dose_pattern, before.frequency_raw, before.duration, before.food_relation
        ):
            continue  # nothing new for this medicine
        used[idx][0] = used[idx][0] + [line]
        meds[idx] = _recompute_conf(merged, used[idx][0])
        if raw in unreadable:
            unreadable.remove(raw)


def _recompute_conf(med: ExtractedMedicine, lines: list[OcrLine]) -> ExtractedMedicine:
    conf = _confidence(med.brand_name, med.strength, med.dose_pattern, med.frequency_raw, lines)
    return med.model_copy(update={"confidence": conf})
