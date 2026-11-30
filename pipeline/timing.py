"""Deterministic timing normaliser: raw dose/frequency text -> Timing.

No LLM, no I/O, no logging of prescription content.
"""
from __future__ import annotations

import re
from fractions import Fraction
from typing import Optional

from pipeline.models import ExtractedMedicine, ScheduleSlot, Timing

_FRAC_CHARS = {"½": " 1/2", "¼": " 1/4", "¾": " 3/4"}

_T = r"(?:\d+\s*[½¼¾]|\d+\s*/\s*\d+|\d+(?:\.\d+)?|[½¼¾])"
_SEP = r"\s*[-–—+]\s*"
_PATTERN_RE = re.compile(
    rf"(?<![\d/.])({_T})((?:{_SEP}{_T}){{2,3}})(?![\d/]|\.\d|\s*[-–—+]\s*\d)"
)
_TOKEN_RE = re.compile(_T)

_MEAL_SLOTS = ("breakfast", "lunch", "dinner")

# ---- frequency vocabulary (matched on lowercased, dot-stripped text) ----
_COUNT_CODES: list[tuple[str, re.Pattern[str]]] = [
    ("QID", re.compile(r"\b(qid|qds|four times|4 times|4x|four\s+times\s+(a|per)\s+day)\b")),
    ("TDS", re.compile(r"\b(tds|tid|thrice|three times|3 times|3x)\b")),
    ("BD", re.compile(r"\b(bd|bid|twice|two times|2 times|2x)\b")),
    ("OD", re.compile(
        r"\b(od|qd|once|one time|1 time|1x|daily|every day|everyday)\b")),
    ("HS", re.compile(r"\b(hs|at bedtime|bedtime|before sleep|before sleeping)\b")),
]
_SOS_RE = re.compile(r"\b(sos|prn|as needed|if needed|when needed|when required)\b")
_STAT_RE = re.compile(r"\b(stat|immediately)\b")
_NIGHT_RE = re.compile(
    r"\b(at night|night|bedtime|before sleep|before sleeping|raat ko|raat mein|"
    r"sone se pehle|sone se pahle|sote waqt)\b"
)
_EMPTY_STOMACH_RE = re.compile(r"\bempty stomach\b|\bkhali pet\b")

_BEFORE_RE = re.compile(
    r"\b(ac|a\s*/\s*c|before\s+(food|meals?|breakfast|lunch|dinner|eating)|"
    r"khane\s+(se|ke)\s+(pehle|pahle|phle)|bhojan\s+(se|ke)\s+(pehle|pahle)|"
    r"empty stomach|khali pet)\b"
)
_AFTER_RE = re.compile(
    r"\b(pc|p\s*/\s*c|after\s+(food|meals?|breakfast|lunch|dinner|eating)|"
    r"post\s*(meal|food)s?|khane\s+ke\s+(baad|bad|baad)|bhojan\s+ke\s+(baad|bad))\b"
)
_WITH_RE = re.compile(r"\b(with\s+(food|meals?)|during\s+meals?)\b")


def _clean(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"(?<=[a-z])\.", "", t)      # "b.d." -> "bd", "tab." -> "tab"
    return re.sub(r"\s+", " ", t).strip()


def _token_value(tok: str) -> Optional[float]:
    s = tok
    for ch, rep in _FRAC_CHARS.items():
        s = s.replace(ch, rep)
    s = re.sub(r"\s*/\s*", "/", s)
    total = Fraction(0)
    try:
        for part in s.split():
            total += Fraction(part)
    except (ValueError, ZeroDivisionError):
        return None
    return float(total)


def _parse_pattern(text: str) -> Optional[list[float]]:
    for m in _PATTERN_RE.finditer(text or ""):
        toks = _TOKEN_RE.findall(m.group(0))
        vals = [_token_value(t) for t in toks]
        if any(v is None for v in vals) or len(vals) not in (3, 4):
            continue
        if any(v > 10 for v in vals):          # looks like a date, not a dose
            continue
        if not any(v > 0 for v in vals):
            continue
        return [float(v) for v in vals]
    return None


def _apply_food(base: str, food: str) -> str:
    if base not in _MEAL_SLOTS:
        return base
    if food == "before_food":
        return f"before_{base}"
    if food == "after_food":
        return f"after_{base}"
    return base


def _food_relation(med: ExtractedMedicine, texts: list[str]) -> tuple[str, bool]:
    """Return (relation, conflict)."""
    if med.food_relation != "unspecified":
        return med.food_relation, False
    combined = " ".join(texts)
    before = bool(_BEFORE_RE.search(combined))
    after = bool(_AFTER_RE.search(combined))
    if before and after:
        return "unspecified", True
    if before:
        return "before_food", False
    if after:
        return "after_food", False
    if _WITH_RE.search(combined):
        return "with_food", False
    return "unspecified", False


def _count_codes(text: str) -> list[str]:
    found: list[tuple[int, str, str]] = []
    for code, rx in _COUNT_CODES:
        m = rx.search(text)
        if m:
            found.append((m.start(), code, m.group(0)))
    main = {c for _, c, _ in found if c in ("BD", "TDS", "QID")}
    out = []
    for pos, code, word in sorted(found):
        if code == "OD" and main and word in ("daily", "every day", "everyday"):
            continue
        if code == "HS" and any(c != "HS" for _, c, _ in found):
            continue
        out.append(code)
    return out


_CODE_BASE_SLOTS = {
    "OD": ["breakfast"],
    "BD": ["breakfast", "dinner"],
    "TDS": ["breakfast", "lunch", "dinner"],
    "QID": ["breakfast", "lunch", "dinner", "bedtime"],
    "HS": ["bedtime"],
}


def normalise_timing(med: ExtractedMedicine) -> Timing:
    raw = med.raw_text
    fields = [med.dose_pattern, med.frequency_raw, med.special_instructions, med.raw_text]
    texts = [_clean(f) for f in fields]
    combined = " ".join(texts)

    needs_conf = False
    food, food_conflict = _food_relation(med, texts)
    needs_conf = needs_conf or food_conflict

    sos = bool(_SOS_RE.search(combined))
    stat = bool(_STAT_RE.search(combined))

    # frequency codes: first field that yields any
    codes: list[str] = []
    for t in texts:
        codes = _count_codes(t)
        if codes:
            break
    if len(set(codes)) > 1:
        needs_conf = True

    # ---------------- dose pattern wins ----------------
    pattern = None
    for f in fields:
        pattern = _parse_pattern(f)
        if pattern:
            break

    base: list[tuple[str, float]] = []   # (base slot, count)
    if pattern:
        names = ["breakfast", "lunch", "dinner", "bedtime"]
        base = [(names[i], c) for i, c in enumerate(pattern) if c > 0]
        occasions = len(base)
        if codes:
            freq_occ = len(_CODE_BASE_SLOTS[codes[0]])
            if freq_occ != occasions:
                needs_conf = True
        if sos or stat:
            needs_conf = True
    else:
        if codes:
            code = codes[0]
            night = bool(_NIGHT_RE.search(combined))
            if code == "OD" and night:
                code = "HS"
            if not sos:
                base = [(s, 1.0) for s in _CODE_BASE_SLOTS[code]]
            elif code in _CODE_BASE_SLOTS:
                needs_conf = True            # e.g. "BD SOS": ambiguous
        elif not sos and not stat:
            if _NIGHT_RE.search(combined):
                base = [("bedtime", 1.0)]
            elif _EMPTY_STOMACH_RE.search(combined):
                base = [("breakfast", 1.0)]

        if sos:
            base = []
        if stat and codes:
            needs_conf = True

    slots: list[ScheduleSlot] = []
    as_directed = False
    for name, cnt in base:
        slots.append(ScheduleSlot(slot=_apply_food(name, food), count=cnt))  # type: ignore[arg-type]
        if name in _MEAL_SLOTS and food == "unspecified":
            as_directed = True
    if not pattern:
        if sos:
            slots.append(ScheduleSlot(slot="as_needed", count=1.0))
        if stat:
            slots.insert(0, ScheduleSlot(slot="immediately", count=1.0))

    if not slots:
        return Timing(needs_confirmation=True, raw=raw)

    sos_only = all(s.slot == "as_needed" for s in slots)
    doses = None if sos_only else float(sum(s.count for s in slots if s.slot != "as_needed"))
    return Timing(
        slots=slots,
        doses_per_day=doses,
        as_directed=as_directed,
        needs_confirmation=needs_conf,
        raw=raw,
    )
