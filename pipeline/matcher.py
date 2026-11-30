"""Step 4: composition -> EXACT Jan Aushadhi generic, or nothing.

Hard guardrails (all in code, none configurable):
  * substitute only when every salt, every strength and the form are identical
    after normalisation (composition signature equality);
  * never combine or split doses (no 40 mg -> 2 x 20 mg), never cross salts or
    forms (IR != SR, succinate != tartrate);
  * never substitute when the extraction or the composition is low confidence,
    or when the composition is missing / incomplete;
  * never substitute an AI-inferred composition (hint only, pharmacist must confirm);
  * re-verify each generic returned by the store against the signature
    (defence against mis-keyed rows).
This module never sees dose, timing or duration, so it cannot alter them.
"""
from __future__ import annotations

from typing import Optional

from pipeline.models import Composition, ExtractedMedicine, GenericProduct, MatchResult
from pipeline.normalise import parse_strengths, strength_fit, try_signature
from pipeline.repository import GenericRepository

NO_GENERIC_REASON = "no Jan Aushadhi equivalent found"
REASON_MATCH = ("Exact match: same medicine (salt), same strength and same form "
                "as your prescribed brand.")
REASON_UNKNOWN_COMPOSITION = ("We couldn't confirm what this medicine contains, so we haven't "
                              "suggested a substitute. Keep taking it as prescribed.")
REASON_LOW_EXTRACTION = ("We couldn't read this medicine clearly enough to suggest a substitute. "
                         "Please check the name with your pharmacist.")
REASON_LOW_COMPOSITION = ("We couldn't be sure of the exact strength or variant of this medicine, "
                          "so we haven't suggested a substitute. Please check with your pharmacist.")
REASON_INCOMPLETE = ("The strength or form of this medicine isn't clear enough to find an exact "
                     "generic. Please check with your pharmacist.")
REASON_STRENGTH_CONFLICT = ("The strength written on the prescription doesn't match this medicine, "
                            "so we haven't suggested a substitute. Please check with your pharmacist.")

REASON_AI_HINT = ("We couldn't find this brand in our database. Possible Jan Aushadhi generic: "
                  "{name}. Ask your pharmacist to confirm it's the same medicine before switching.")


def _price_key(g: GenericProduct):
    return (g.mrp is None, g.mrp if g.mrp is not None else 0.0, g.drug_code)


def find_generic(med: ExtractedMedicine, comp: Optional[Composition],
                 repo: GenericRepository) -> MatchResult:
    if comp is None or not comp.components:
        return MatchResult(generic=None, reason=REASON_UNKNOWN_COMPOSITION)
    if med.confidence == "low":
        return MatchResult(generic=None, reason=REASON_LOW_EXTRACTION)
    if comp.confidence == "low":
        return MatchResult(generic=None, reason=REASON_LOW_COMPOSITION)

    # Defence in depth: the written strength must still agree with the composition.
    if strength_fit(parse_strengths(med.strength), comp.components) == "conflict":
        return MatchResult(generic=None, reason=REASON_STRENGTH_CONFLICT)

    sig = try_signature(comp.components, comp.form)      # recomputed, never trusted from storage
    if sig is None:
        return MatchResult(generic=None, reason=REASON_INCOMPLETE)

    verified = [g for g in repo.get_by_signature(sig)
                if try_signature(g.components, g.form) == sig]
    if not verified:
        return MatchResult(generic=None, reason=NO_GENERIC_REASON)
    best = sorted(verified, key=_price_key)[0]
    if comp.source == "ai_inferred":
        # AI-inferred compositions NEVER auto-substitute (user decision): only a hint.
        return MatchResult(generic=None, reason=REASON_AI_HINT.format(name=best.name))
    return MatchResult(generic=best, reason=REASON_MATCH)
