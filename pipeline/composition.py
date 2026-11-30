"""Step 3: brand -> exact salt composition, variant-aware.

Confidence ladder (dataset path):
  high    exact family (no fuzzy), ONE composition fits, identified by the full
          variant name ("Telma 40", "Telma H") or by written strengths covering
          every salt, and the form is determined.
  medium  one composition fits but identification is weaker (partial strength,
          fuzzy name, form not determined).
  low     >1 different compositions fit (ambiguous variant), the written
          strength/form conflicts with the brand's variants, or the dataset row
          is known to be untrustworthy (truncated / name-composition mismatch).
AI path: confidence capped at medium; low if inputs are low or incomplete.

The matcher refuses to substitute on low, so every doubtful case lands there.
"""
from __future__ import annotations

from typing import Callable, Optional

from rapidfuzz import fuzz, process

from pipeline.models import Composition, ExtractedMedicine, SaltComponent
from pipeline.normalise import (
    CANONICAL_FORMS,
    Strength,
    compose_form,
    make_component,
    parse_brand,
    parse_form,
    parse_strengths,
    split_form,
    strength_fit,
    try_signature,
)
from pipeline.repository import BrandRepository, BrandVariant

InferComposition = Callable[[str, str, str], list[dict]]

FUZZY_THRESHOLD = 90
FUZZY_MIN_LEN = 4
_RANK = {"low": 0, "medium": 1, "high": 2}


def _min_conf(*levels: str) -> str:
    return min(levels, key=lambda c: _RANK[c])


# --------------------------------------------------------------------------- #
# Fuzzy family lookup
# --------------------------------------------------------------------------- #
def fuzzy_family(family: str, repo: BrandRepository,
                 threshold: int = FUZZY_THRESHOLD) -> Optional[str]:
    """Typo-tolerant family lookup that can NEVER absorb a suffix.

    * only the FIRST token is fuzzy-compared (fuzz.ratio, not partial/token-set);
    * every other token must match exactly and the token count must be equal,
      so 'telma' never reaches 'telma h' / 'telma am', 'glycomet' never reaches
      'glycomet gp';
    * a candidate that merely extends (or truncates) the query ('telmah' vs
      'telma', 'telmax' vs 'telmaxx') is rejected — that is a suffix, not a typo;
    * more than one equally good candidate -> None (ambiguous).
    """
    toks = family.split()
    if not toks or len(toks[0]) < FUZZY_MIN_LEN:
        return None
    first, rest = toks[0], tuple(toks[1:])
    pool = repo.fuzzy_index().get((len(toks), rest), [])
    if not pool:
        return None
    hits = process.extract(first, pool, scorer=fuzz.ratio, score_cutoff=threshold, limit=10)
    good = [(c, s) for c, s, _ in hits
            if c != first and not c.startswith(first) and not first.startswith(c)]
    if not good:
        return None
    best = max(s for _, s in good)
    top = {c for c, s in good if s == best}
    if len(top) != 1:
        return None
    return " ".join((top.pop(),) + rest)


# --------------------------------------------------------------------------- #
# Variant selection
# --------------------------------------------------------------------------- #
def _comp_key(v: BrandVariant) -> str:
    sig = try_signature(v.components, v.form)
    if sig:
        return sig
    return repr(sorted((c.salt, c.strength_value, c.strength_unit) for c in v.components)) + v.form


def _pick_representative(variants: list[BrandVariant]) -> BrandVariant:
    """Same composition, several rows (pack sizes): prefer marketed, then cheapest per unit."""
    def key(v: BrandVariant):
        up = v.unit_price
        return (v.discontinued, up is None, up if up is not None else 0.0, v.brand)
    return sorted(variants, key=key)[0]


def _to_composition(v: BrandVariant, source: str, confidence: str) -> Composition:
    return Composition(
        components=[c.model_copy() for c in v.components],
        form=v.form,
        source=source,  # type: ignore[arg-type]
        confidence=confidence,  # type: ignore[arg-type]
        matched_brand=v.brand,
        brand_price=v.price,
        brand_pack_size=v.pack_size,
    )


def _form_ok(v: BrandVariant, med_base: Optional[str], med_release: Optional[str]) -> bool:
    base, release = split_form(v.form)
    if not base:
        return False
    if med_base and base != med_base:
        return False
    if med_release and release != med_release:
        return False
    return True


def _resolve_from_variants(med: ExtractedMedicine, variants: list[BrandVariant],
                           fuzzy: bool) -> Optional[Composition]:
    source = "dataset_fuzzy" if fuzzy else "dataset"
    key = parse_brand(med.brand_name)
    fp = parse_form(med.form)
    tail = parse_form(key.form_text) if key.form_text else None
    med_base = fp.base or (tail.base if tail else None)
    med_release = fp.release or (tail.release if tail else None)
    form_ambiguous = fp.ambiguous or (tail.ambiguous if tail else False)
    form_unknown = bool(med.form.strip()) and fp.base is None and fp.release is None

    written: list[Strength] = parse_strengths(med.strength)
    # numbers in the brand name carrying a unit ("Glycomet 1gm") are real strengths
    name_strengths = [s for s in parse_strengths(med.brand_name) if s.unit is not None]
    hints = [Strength(n, None) for n in key.numbers]

    def fallback_low(pool: list[BrandVariant]) -> Composition:
        return _to_composition(_pick_representative(pool), source, "low")

    cands = [v for v in variants if _form_ok(v, med_base, med_release)]
    if not cands or form_ambiguous:
        return fallback_low(variants)        # form conflicts with every variant -> block

    exact = [v for v in cands if v.numbers == key.numbers]
    if exact and not key.numbers and written and all(
            strength_fit(written, v.components) == "conflict" for v in exact):
        # "Omez" + "10 mg": the bare family name plus a written strength means
        # "the 10 mg variant", not a conflict with the number-less "Omez" (20 mg).
        # Only allowed when the written strength pins EVERY salt of the new variant.
        bare_fallback = list(exact)
        exact = []
    else:
        bare_fallback = []
    if exact:
        pool = exact                         # numbers identify the variant by name
    else:
        pool = [v for v in cands if strength_fit(hints, v.components) != "conflict"]
    by_name = bool(exact)
    if name_strengths:
        pool = [v for v in pool if strength_fit(name_strengths, v.components) != "conflict"]
    if written:
        pool = [v for v in pool if strength_fit(written, v.components) != "conflict"]
    if bare_fallback:
        pool = [v for v in pool if strength_fit(written, v.components) == "full"]
        if not pool:
            return fallback_low(bare_fallback)   # written strength conflicts with the named variant
    if not pool:
        return fallback_low(exact or cands)  # written strength conflicts -> block

    groups: dict[str, list[BrandVariant]] = {}
    for v in pool:
        groups.setdefault(_comp_key(v), []).append(v)
    if len(groups) > 1:
        return fallback_low(pool)            # ambiguous variant
    group = next(iter(groups.values()))
    chosen = _pick_representative(group)

    if any(v.flags for v in group) or try_signature(chosen.components, chosen.form) is None:
        return _to_composition(chosen, source, "low")

    fits = [strength_fit(written, chosen.components), strength_fit(name_strengths, chosen.components)]
    hint_fit = strength_fit(hints, chosen.components)
    if not by_name:
        fits.append(hint_fit)
    strength_full = "full" in fits
    if fuzzy and not (strength_full or hint_fit == "full"):
        # a typo-corrected name must be confirmed by a strength covering every salt
        return _to_composition(chosen, source, "low")
    form_determined = bool(med_base) or len({split_form(v.form)[0] for v in variants}) == 1

    if by_name or strength_full:
        conf = "high" if form_determined else "medium"
    else:
        conf = "medium"
    if fuzzy or form_unknown:
        conf = _min_conf(conf, "medium")
    return _to_composition(chosen, source, conf)


# --------------------------------------------------------------------------- #
# AI fallback
# --------------------------------------------------------------------------- #
def _from_ai(med: ExtractedMedicine, infer: InferComposition) -> Optional[Composition]:
    """infer(brand, strength, form) -> [{"salt": str, "strength": "40 mg"} | {"salt", "strength_value",
    "strength_unit"}, optional "form": str, optional "confidence": high|medium|low]."""
    try:
        raw = infer(med.brand_name, med.strength, med.form)
    except Exception:          # never let the fallback crash the pipeline; no details logged
        return None
    if not raw or not isinstance(raw, list):
        return None
    comps: list[SaltComponent] = []
    conf = "medium"
    ai_form = ""
    for d in raw:
        if not isinstance(d, dict) or not d.get("salt"):
            return None
        if "strength_value" in d:
            comps.append(make_component(str(d["salt"]), value=d.get("strength_value"),
                                        unit=d.get("strength_unit")))
        else:
            comps.append(make_component(str(d["salt"]), strength_text=str(d.get("strength", ""))))
        if d.get("confidence") in _RANK:
            conf = _min_conf(conf, d["confidence"])
        if d.get("form"):
            ai_form = str(d["form"])

    fp = parse_form(med.form)
    ap = parse_form(ai_form)
    if fp.ambiguous or ap.ambiguous:
        conf = "low"
    base = fp.base or ap.base
    if fp.base and ap.base and fp.base != ap.base:
        conf = "low"
    if fp.release and ap.release and fp.release != ap.release:
        conf = "low"
    release = fp.release or ap.release
    if not fp.base:
        conf = "low"          # form came only from the model (or nowhere): don't trust it
    form = compose_form(base, release)

    written = parse_strengths(med.strength)
    if strength_fit(written, comps) == "conflict":
        conf = "low"
    if try_signature(comps, form) is None:
        conf = "low"
    conf = _min_conf(conf, med.confidence)
    return Composition(components=comps, form=form if form in CANONICAL_FORMS else "",
                       source="ai_inferred", confidence=conf)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #
def resolve_composition(med: ExtractedMedicine, repo: BrandRepository,
                        infer_composition: Optional[InferComposition] = None
                        ) -> Optional[Composition]:
    family = parse_brand(med.brand_name).family
    if not family:
        return None
    variants = repo.get_exact(family)
    if variants:
        return _resolve_from_variants(med, variants, fuzzy=False)
    fam2 = fuzzy_family(family, repo)
    if fam2:
        variants = repo.get_exact(fam2)
        if variants:
            return _resolve_from_variants(med, variants, fuzzy=True)
    if infer_composition is not None:
        return _from_ai(med, infer_composition)
    return None
