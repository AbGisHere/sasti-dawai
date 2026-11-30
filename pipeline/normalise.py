"""The ONE place for normalisation: salt names, strengths, dosage forms, brand keys.

Everything that decides "is this the same medicine?" funnels through
`composition_signature`, so two products substitute for each other only when
their signatures are byte-identical.

Design rule: FAIL CLOSED. Anything we don't recognise is left distinct (or
rejected outright) rather than guessed, because a false "same medicine" can
hurt a patient while a missed match only costs money.
"""
from __future__ import annotations

import re
from itertools import permutations
from typing import Iterable, NamedTuple, Optional, Sequence

from pipeline.models import SaltComponent

# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
_MICRO = ("µ", "μ")  # MICRO SIGN and GREEK SMALL LETTER MU — both occur in the wild


def _basic_clean(text: str) -> str:
    text = (text or "").lower()
    for ch in _MICRO:
        text = text.replace(ch + "g", "mcg").replace(ch, "mc")
    text = text.replace("®", " ").replace("™", " ")
    return text


def _collapse(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def fmt_num(value: float) -> str:
    """Stable decimal text for a number: 500.0 -> '500', 12.5 -> '12.5', 0.05 -> '0.05'.

    Rounds to 6 decimal places so float noise (0.1 * 3) never splits a signature.
    """
    s = f"{round(float(value), 6):.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


# --------------------------------------------------------------------------- #
# Salt names
# --------------------------------------------------------------------------- #
# Pharmacopoeia markers carry no chemical information.
_PHARMACOPOEIA = re.compile(r"\b(?:ip|bp|usp|nf|ph\s*eur|eur\s*ph)\b")

# Spelling folds applied token-wise BEFORE the alias lookup.
_TOKEN_FOLDS = {
    "hcl": "hydrochloride",
    "hydrochlor": "hydrochloride",
    "na": "sodium",
    "sulphate": "sulfate",
    "bisulphate": "bisulfate",
    "besilate": "besylate",
    "fumerate": "fumarate",
    # misspellings seen in the public PMBJP product list (spelling only, same substance)
    "hydrchloride": "hydrochloride",
    "hydrochoride": "hydrochloride",
    "glimipride": "glimepiride",
    "chlorthalidon": "chlorthalidone",
}

# Hydrate / solvate words. Indian (IP) labels state strength as the active
# moiety ("Pantoprazole Sodium Sesquihydrate eq. to Pantoprazole 40 mg"), so the
# water of crystallisation never changes the labelled dose.
_HYDRATE_WORDS = {"monohydrate", "dihydrate", "trihydrate", "sesquihydrate",
                  "hemihydrate", "anhydrous", "hydrate"}

# EXPLICIT per-salt aliases: salt form as labelled -> active moiety name.
# Only entries where Indian labelling convention states the strength as the
# moiety AND there is a single salt form on the market are listed. Anything not
# here keeps its full name (fail closed). In particular:
#   * metoprolol succinate (ER) and metoprolol tartrate (IR) are NOT merged.
#   * omeprazole magnesium is NOT merged into omeprazole.
#   * no generic "strip any counter-ion" rule exists on purpose.
SALT_ALIASES: dict[str, str] = {
    # diabetes
    "metformin hydrochloride": "metformin",
    "pioglitazone hydrochloride": "pioglitazone",
    "sitagliptin phosphate": "sitagliptin",
    "dapagliflozin propanediol": "dapagliflozin",
    # blood pressure / cardiac
    "amlodipine besylate": "amlodipine",
    "losartan potassium": "losartan",
    "olmesartan medoxomil": "olmesartan",
    "bisoprolol fumarate": "bisoprolol",
    "clopidogrel bisulfate": "clopidogrel",
    "clopidogrel hydrogen sulfate": "clopidogrel",
    "acetylsalicylic acid": "aspirin",
    # lipids
    "atorvastatin calcium": "atorvastatin",
    "rosuvastatin calcium": "rosuvastatin",
    # thyroid (IP name is "Thyroxine Sodium")
    "levothyroxine sodium": "levothyroxine",
    "thyroxine sodium": "levothyroxine",
    "thyroxine": "levothyroxine",
    "l thyroxine": "levothyroxine",
    "l thyroxine sodium": "levothyroxine",
    "levo thyroxine": "levothyroxine",
    "levo thyroxine sodium": "levothyroxine",
    # acid
    "pantoprazole sodium": "pantoprazole",
    "rabeprazole sodium": "rabeprazole",
    "esomeprazole magnesium": "esomeprazole",
}


def normalise_salt(name: str) -> str:
    """Canonical salt name. 'Metformin Hydrochloride IP' -> 'metformin'."""
    text = _basic_clean(name)
    # drop "(as ...)" / "eq. to ..." trailers? No: keep the labelled substance only
    text = re.sub(r"\(.*?\)", " ", text)            # "(40mg)" or "(as trihydrate)"
    text = _PHARMACOPOEIA.sub(" ", text)
    text = re.sub(r"[^a-z0-9 ]+", " ", text)        # punctuation incl. hyphen in "l-thyroxine"
    tokens = [_TOKEN_FOLDS.get(t, t) for t in text.split()]
    tokens = [t for t in tokens if t not in _HYDRATE_WORDS]
    canon = " ".join(tokens)
    return SALT_ALIASES.get(canon, canon)


# --------------------------------------------------------------------------- #
# Strengths
# --------------------------------------------------------------------------- #
class Strength(NamedTuple):
    value: float
    unit: Optional[str]          # None = number written without a unit ("Telma 40")


# raw unit text -> storage unit
_UNIT_MAP = {
    "mg": "mg", "milligram": "mg", "milligrams": "mg",
    "mcg": "mcg", "ug": "mcg", "microgram": "mcg", "micrograms": "mcg",
    "g": "g", "gm": "g", "gms": "g", "gram": "g", "grams": "g",
    "iu": "iu", "i.u.": "iu", "i.u": "iu",
    "unit": "unit", "units": "unit",
    "%": "%",
    "ml": "ml",
}
_NUM = r"(?:\d+(?:\.\d+)?|\.\d+)"
_UNIT_RE = (r"(?:(?:micrograms?|milligrams?|grams?|mcg|ug|mg|gms|gm|g|i\.u\.?|iu|units?|ml)"
            r"(?![a-z])|%)")
_STRENGTH_RE = re.compile(
    rf"(?P<num>{_NUM})\s*(?P<unit>{_UNIT_RE})?"
    r"(?:\s*(?:w/w|w/v|v/v))?"
    rf"(?:\s*(?:/|per|in)\s*(?P<den>{_NUM})?\s*(?P<denunit>ml)(?![a-z]))?"
)

MASS_UNITS = {"mg", "mcg"}
CANONICAL_UNITS = {"mg", "mcg", "iu", "unit", "%", "ml", "mg/ml", "iu/ml", "unit/ml"}


def _storage(value: float, unit: Optional[str]) -> Strength:
    """Map to storage units: g -> mg; everything else as labelled."""
    if unit == "g":
        return Strength(round(value * 1000, 6), "mg")
    return Strength(round(value, 6), unit)


def parse_strengths(text: str) -> list[Strength]:
    """Parse every strength in a string, in order.

    '40 mg'         -> [(40, mg)]
    '0.5 gm'        -> [(500, mg)]
    '500 µg'        -> [(500, mcg)]
    '40/12.5 mg'    -> [(40, mg), (12.5, mg)]   (trailing unit back-filled)
    '250mg/5ml'     -> [(50, mg/ml)]            (concentrations -> per 1 ml)
    '1% w/w'        -> [(1, %)]   (w/w vs w/v is dropped; the form — cream vs
                                   solution — already separates those)
    '40'            -> [(40, None)]
    """
    text = _basic_clean(text)
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)       # 1,000 IU -> 1000 IU
    found: list[Strength] = []
    for m in _STRENGTH_RE.finditer(text):
        value = float(m.group("num"))
        unit_raw = m.group("unit")
        unit = _UNIT_MAP.get(unit_raw.rstrip(".") if unit_raw not in ("i.u.",) else unit_raw) if unit_raw else None
        if unit_raw and unit is None:
            unit = _UNIT_MAP.get(unit_raw)
        if m.group("denunit"):
            den = float(m.group("den")) if m.group("den") else 1.0
            if den <= 0 or unit in (None, "%", "ml"):
                continue
            mass = _storage(value, unit)
            num_unit = mass.unit
            num_val = mass.value
            if num_unit == "mcg":
                num_val, num_unit = num_val / 1000.0, "mg"
            found.append(Strength(round(num_val / den, 6), f"{num_unit}/ml"))
        else:
            found.append(_storage(value, unit))
    # back-fill unitless numbers from the next number that has a plain unit
    out: list[Strength] = []
    for i, s in enumerate(found):
        if s.unit is None:
            nxt = next((f.unit for f in found[i + 1:] if f.unit is not None), None)
            if nxt in ("mg", "mcg", "iu", "unit"):
                s = Strength(s.value, nxt)
        out.append(s)
    return out


def parse_strength(text: str) -> Optional[Strength]:
    """Exactly one strength, or None if zero / several."""
    s = parse_strengths(text)
    return s[0] if len(s) == 1 else None


_PER_VOLUME_UNIT = re.compile(
    r"^(?P<num>mg|mcg|ug|g|gm|iu|units?)\s*/\s*(?P<den>\d+(?:\.\d+)?)?\s*ml$")


def canonical_unit(value: float, unit: Optional[str]) -> tuple[float, Optional[str]]:
    """Value+unit -> storage units. Accepts the models.py spelling 'mg/5ml' and
    reduces every concentration to per-1-ml: (250, 'mg/5ml') -> (50, 'mg/ml')."""
    if unit is None:
        return value, None
    u = re.sub(r"\s+", "", _basic_clean(unit))
    m = _PER_VOLUME_UNIT.match(u)
    if m:
        den = float(m.group("den")) if m.group("den") else 1.0
        num = _UNIT_MAP.get(m.group("num"), m.group("num"))
        v = float(value) / den
        if num == "g":
            v, num = v * 1000.0, "mg"
        elif num == "mcg":
            v, num = v / 1000.0, "mg"
        return round(v, 6), f"{num}/ml"
    u = _UNIT_MAP.get(u, u)
    s = _storage(float(value), u)
    return s.value, s.unit


def canonical_compare(value: float, unit: str) -> tuple[str, str]:
    """Comparison form: mass -> mg, concentrations -> per ml. Returns (text, unit)."""
    value, unit = canonical_unit(value, unit)  # type: ignore[assignment]
    if unit == "mcg":
        return fmt_num(value / 1000.0), "mg"
    if unit == "g":
        return fmt_num(value * 1000.0), "mg"
    return fmt_num(value), unit


def _component_strength(c: SaltComponent) -> Optional[Strength]:
    if c.strength_value is None or not c.strength_unit:
        return None
    return Strength(c.strength_value, c.strength_unit)


def strength_equal(written: Strength, comp: SaltComponent) -> bool:
    """Does a written strength equal a component's strength?

    A unitless written number is compared to the component's value in its
    labelled unit ("Thyronorm 50" vs 50 mcg -> True).
    """
    cs = _component_strength(comp)
    if cs is None:
        return False
    if written.unit is None:
        return fmt_num(written.value) == fmt_num(cs.value)
    return canonical_compare(written.value, written.unit) == canonical_compare(cs.value, cs.unit)


def strength_fit(written: Sequence[Strength], components: Sequence[SaltComponent]) -> str:
    """How written strengths relate to a composition.

    'none'     nothing written
    'full'     one written strength per component, all equal (any order)
    'partial'  fewer written than components, each equals a distinct component
    'conflict' anything else (blocks substitution)
    """
    if not written:
        return "none"
    comps = list(components)
    if len(written) > len(comps):
        return "conflict"
    for perm in permutations(range(len(comps)), len(written)):
        if all(strength_equal(w, comps[j]) for w, j in zip(written, perm)):
            return "full" if len(written) == len(comps) else "partial"
    return "conflict"


def make_component(salt: str, strength_text: str = "",
                   value: Optional[float] = None, unit: Optional[str] = None) -> SaltComponent:
    """Build a normalised SaltComponent from either strength text or value+unit."""
    if value is None and strength_text:
        s = parse_strength(strength_text)
        if s is not None:
            value, unit = s.value, s.unit
    elif value is not None and unit:
        value, unit = canonical_unit(float(value), unit)
    return SaltComponent(salt=normalise_salt(salt), strength_value=value, strength_unit=unit)


# --------------------------------------------------------------------------- #
# Dosage forms
# --------------------------------------------------------------------------- #
# Canonical base forms. Distinct entries are NEVER interchangeable.
BASE_FORMS = (
    "tablet", "capsule",
    "syrup", "dry_syrup", "suspension", "oral_solution", "oral_drops",
    "eye_drops", "ear_drops", "eye_ear_drops", "nasal_drops", "nasal_spray", "eye_ointment",
    "injection", "infusion",
    "ointment", "cream", "gel", "lotion", "topical_solution",
    "inhaler", "inhalation_capsule", "respules",
    "powder", "granules", "suppository", "patch", "mouthwash", "lozenge",
)

# Release / special-tablet modifiers. Each is its own distinct form: tablet_sr
# never equals tablet, tablet_er, tablet_pr, ... (SR/ER/PR are often the same
# technology in practice, but we only merge true spelling synonyms here).
RELEASE_TYPES = {
    "sr": "sustained release",
    "er": "extended release",
    "xr": "extended release (XR)",
    "xl": "extended release (XL)",
    "cr": "controlled release",
    "mr": "modified release",
    "pr": "prolonged release",
    "dr": "delayed release / enteric-coated / gastro-resistant",
    "odt": "orally disintegrating / mouth dissolving",
    "dt": "dispersible",
    "chewable": "chewable",
}
_RELEASE_ALLOWED = {
    "tablet": set(RELEASE_TYPES),
    "capsule": {"sr", "er", "xr", "xl", "cr", "mr", "pr", "dr"},
}

CANONICAL_FORMS: frozenset[str] = frozenset(
    list(BASE_FORMS)
    + [f"{b}_{r}" for b, rs in _RELEASE_ALLOWED.items() for r in rs]
)

# Phrase -> base form. Longest/most specific phrases first.
_BASE_PHRASES: list[tuple[str, str]] = [
    (r"eye\s*/?\s*ear drops?", "eye_ear_drops"),
    (r"eye drops?|ophthalmic (?:solution|drops?|suspension)|e d", "eye_drops"),
    (r"ear drops?|otic (?:solution|drops?)", "ear_drops"),
    (r"nasal drops?", "nasal_drops"),
    (r"nasal spray", "nasal_spray"),
    (r"oral drops?|paediatric drops?|pediatric drops?", "oral_drops"),
    (r"eye ointment|ophthalmic ointment", "eye_ointment"),
    (r"rotacaps?|inhalation capsules?|dry powder inhaler capsules?", "inhalation_capsule"),
    (r"respules?|nebuli[sz]er solution|nebuli[sz]ing solution|respirator solution", "respules"),
    (r"inhalers?|mdi|metered dose inhaler|inhalation aerosol", "inhaler"),
    (r"dry syrup|powder for oral suspension", "dry_syrup"),
    (r"oral suspension|suspension|susp", "suspension"),
    (r"syrup|syp|syr", "syrup"),
    (r"oral solution|solution oral|oral liquid", "oral_solution"),
    (r"infusion|iv fluid", "infusion"),
    (r"injection|inj|injectable|vial|ampoule|amp|prefilled syringe", "injection"),
    (r"ointment|oint", "ointment"),
    (r"cream", "cream"),
    (r"gel", "gel"),
    (r"lotion", "lotion"),
    (r"topical solution|external solution|scalp solution", "topical_solution"),
    (r"suppositor(?:y|ies)", "suppository"),
    (r"transdermal patch|patch(?:es)?", "patch"),
    (r"mouth ?wash|gargle", "mouthwash"),
    (r"lozenges?", "lozenge"),
    (r"granules?|sachet", "granules"),
    (r"powder", "powder"),
    (r"soft gelatin capsules?|softgels?|hard gelatin capsules?|capsules?|caps?", "capsule"),
    (r"tablets?|tabs?|caplets?|film coated|filmcoated|fc|uncoated|sugar coated", "tablet"),
]
_BASE_RES = [(re.compile(rf"(?<![a-z])(?:{p})(?![a-z])"), f) for p, f in _BASE_PHRASES]

_RELEASE_PHRASES: list[tuple[str, str]] = [
    (r"orally disintegrating|orodispersible|mouth dissolving|mouth dissolve|odt|md", "odt"),
    (r"dispersible|dt", "dt"),
    (r"chewable|chew", "chewable"),
    (r"sustained release|sustained|sr", "sr"),
    (r"extended release|extended|er", "er"),
    (r"xr", "xr"),
    (r"xl", "xl"),
    (r"controlled release|controlled|cr", "cr"),
    (r"modified release|modified|mr", "mr"),
    (r"prolonged release|prolonged|pr", "pr"),
    (r"delayed release|delayed|enteric coated|enteric|ec|gastro resistan(?:t|ce)|gastroresistant|dr",
     "dr"),
]
_RELEASE_RES = [(re.compile(rf"(?<![a-z])(?:{p})(?![a-z])"), r) for p, r in _RELEASE_PHRASES]


def _form_text(text: str) -> str:
    text = _basic_clean(text)
    text = re.sub(r"[^a-z0-9%]+", " ", text)
    return _collapse(text)


class FormParse(NamedTuple):
    base: Optional[str]
    release: Optional[str]
    ambiguous: bool            # several different bases or release types found


def parse_form(text: str) -> FormParse:
    """Find base form and release type in free text. Never guesses."""
    raw = (text or "").strip().lower()
    if raw in CANONICAL_FORMS:
        base, _, rel = raw.partition("_") if raw.split("_")[0] in _RELEASE_ALLOWED else (raw, "", "")
        if base in _RELEASE_ALLOWED and rel in RELEASE_TYPES:
            return FormParse(base, rel, False)
        return FormParse(raw, None, False)
    t = _form_text(text)
    if not t:
        return FormParse(None, None, False)
    bases: list[str] = []
    rest = t
    for rx, base in _BASE_RES:
        if rx.search(rest):
            bases.append(base)
            rest = rx.sub(" ", rest)
    releases: set[str] = set()
    for rx, rel in _RELEASE_RES:
        if rx.search(rest):
            releases.add(rel)
            rest = rx.sub(" ", rest)
    base_set = set(bases)
    ambiguous = len(base_set) > 1 or len(releases) > 1
    base = bases[0] if len(base_set) == 1 else None
    release = next(iter(releases)) if len(releases) == 1 else None
    return FormParse(base, release, ambiguous)


def compose_form(base: Optional[str], release: Optional[str]) -> str:
    """Canonical form string, or '' if the combination is invalid/unknown."""
    if not base:
        return ""
    if not release:
        return base
    if release in _RELEASE_ALLOWED.get(base, set()):
        return f"{base}_{release}"
    return ""


def normalise_form(text: str, extra: str = "") -> str:
    """Canonical dosage form, e.g. 'Film coated tab' -> 'tablet', 'SR tablets' -> 'tablet_sr'.

    `extra` (e.g. a product name) is searched for a base form only if `text`
    has none, and for a release marker only if `text` has none. Returns '' when
    unknown or ambiguous: an unknown form can never match anything.
    """
    p = parse_form(text)
    if p.ambiguous:
        return ""
    base, release = p.base, p.release
    if extra and (base is None or release is None):
        q = parse_form(extra)
        if q.ambiguous and (base is None or release is None):
            # Only trust the parts of `extra` that are unambiguous.
            q = FormParse(q.base, q.release, False)
        base = base or q.base
        release = release or q.release
    return compose_form(base, release)


def split_form(form: str) -> tuple[str, Optional[str]]:
    """'tablet_sr' -> ('tablet', 'sr'); 'eye_drops' -> ('eye_drops', None)."""
    p = parse_form(form) if form in CANONICAL_FORMS else FormParse(None, None, True)
    return (p.base or "", p.release)


# Salts with no plain (immediate-release) oral solid on the Indian market: proton
# pump inhibitors are acid-labile and are always gastro-resistant / enteric-coated
# (IP: "Pantoprazole Gastro-resistant Tablets"). Source datasets often omit the
# word (Kaggle "Pan 40 Tablet", PMBJP "Lansoprazole Capsules IP"), so a
# SINGLE-salt PPI tablet/capsule with no stated release type is read as _dr on
# both sides. Combinations and any other release type are left untouched.
INHERENTLY_DELAYED_RELEASE = frozenset({
    "pantoprazole", "rabeprazole", "omeprazole", "esomeprazole", "lansoprazole", "ilaprazole",
})


def apply_implied_release(components: Sequence[SaltComponent], form: str) -> str:
    if len(components) != 1 or form not in ("tablet", "capsule"):
        return form
    if normalise_salt(components[0].salt) in INHERENTLY_DELAYED_RELEASE:
        return f"{form}_dr"
    return form


# --------------------------------------------------------------------------- #
# Composition signature
# --------------------------------------------------------------------------- #
class SignatureError(ValueError):
    """Composition is not specific enough to be compared (fail closed)."""


def composition_signature(components: Iterable[SaltComponent], form: str) -> str:
    """'salt:value+unit' pairs (sorted) joined by '+', then '|form'.

    Identical iff every salt, every strength and the form match exactly after
    normalisation. Raises SignatureError when any part is missing — two
    unknown strengths must never compare equal.
    """
    comps = list(components)
    if not comps:
        raise SignatureError("no components")
    form_c = (form or "").strip().lower()
    if form_c not in CANONICAL_FORMS:
        form_c = normalise_form(form or "")
    if not form_c or form_c not in CANONICAL_FORMS:
        raise SignatureError("unknown form")
    form_c = apply_implied_release(comps, form_c)
    parts = []
    for c in comps:
        salt = normalise_salt(c.salt)
        if not salt:
            raise SignatureError("empty salt")
        if c.strength_value is None or not c.strength_unit:
            raise SignatureError("missing strength")
        if c.strength_value <= 0:
            raise SignatureError("non-positive strength")
        cv, cu = canonical_unit(c.strength_value, c.strength_unit)
        if cu not in CANONICAL_UNITS:
            raise SignatureError("unknown unit")
        value, unit = canonical_compare(cv, cu)
        parts.append(f"{salt}:{value}{unit}")
    if len({p.split(":")[0] for p in parts}) != len(parts):
        raise SignatureError("duplicate salt")
    return "+".join(sorted(parts)) + "|" + form_c


def try_signature(components: Iterable[SaltComponent], form: str) -> Optional[str]:
    try:
        return composition_signature(components, form)
    except SignatureError:
        return None


# --------------------------------------------------------------------------- #
# Brand names
# --------------------------------------------------------------------------- #
# Words that mean "this is the form", used to split "Telma 40 Tablet" into
# name ("telma 40") and form part. Leading ones ("Tab Telma") are stripped.
_FORM_WORDS = {
    "tab", "tabs", "tablet", "tablets", "cap", "caps", "capsule", "capsules",
    "syp", "syr", "syrup", "susp", "suspension", "inj", "injection", "cream",
    "ointment", "oint", "gel", "drop", "drops", "inhaler", "rotacap", "rotacaps",
    "respules", "lotion", "solution", "powder", "sachet", "spray", "infusion",
    "vial", "softgel", "softgels",
}
_LEADING_PREFIX = _FORM_WORDS
_UNIT_TOKENS = {"mg", "mcg", "ug", "g", "gm", "gms", "ml", "iu", "%"}


class BrandKey(NamedTuple):
    family: str                     # e.g. "telma h", "glycomet gp forte", "glycomet sr"
    numbers: tuple[float, ...]      # numbers in the name, e.g. (40.0,) — variant ids / strength hints
    form_text: str                  # anything after the first form word, e.g. "tablet pr"


def parse_brand(name: str) -> BrandKey:
    """Split a brand string into family key, numbers and trailing form text.

    'Telma-H 40 Tablet'   -> ('telma h', (40.0,), 'tablet')
    'Tab. TELMA40'        -> ('telma', (40.0,), '')
    'Glycomet-GP 1 Tablet PR' -> ('glycomet gp', (1.0,), 'tablet pr')
    Release markers that are part of the brand name ('Glycomet-SR') stay in
    the family key so 'Glycomet' and 'Glycomet SR' are different families.
    """
    text = _basic_clean(name)
    # "T. Telma" / "C. Omez" (prescription shorthand). A bare "T"/"C" is kept:
    # "T Pan" is a different brand from "Pan".
    text = re.sub(r"^\s*[tc]\s*\.\s*", "", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)          # keep decimal points only
    text = re.sub(r"[^a-z0-9.%]+", " ", text)
    text = re.sub(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z%])", " ", text)
    tokens = text.split()
    while tokens and tokens[0] in _LEADING_PREFIX:
        tokens = tokens[1:]
    cut = next((i for i, t in enumerate(tokens) if t in _FORM_WORDS), len(tokens))
    name_part, form_part = tokens[:cut], tokens[cut:]
    words: list[str] = []
    numbers: list[float] = []
    for t in name_part:
        if re.fullmatch(_NUM, t):
            numbers.append(round(float(t), 6))
        elif t in _UNIT_TOKENS:
            continue
        else:
            words.append(t)
    return BrandKey(" ".join(words), tuple(numbers), " ".join(form_part))


def brand_family_key(name: str) -> str:
    return parse_brand(name).family


def brand_number_hints(name: str) -> list[Strength]:
    return [Strength(n, None) for n in parse_brand(name).numbers]
